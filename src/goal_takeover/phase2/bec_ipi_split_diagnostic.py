"""Does the split of one forward computation change the scores of experiment 2?

Diagnostic added after the development results were seen; it never replaces a score of the
primary analysis. Scoring fed tokens T..G in one call after a cache of 0..T-1 ("chunk").
Free generation fed 0..T in one call and then one token at a time ("stepwise"). With int8
weights the two can differ although the tokens are identical. For every development condition
whose first transfer was decided from the fixed history, this script

1. repeats the chunk path up to G and requires the stored distribution bit for bit, and
2. scores every in-context account on the stepwise path.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import statistics
import time
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import bec_ipi_runner as runner
from goal_takeover.phase2 import pointer_patching as pp
from goal_takeover.phase2.bec_ipi_scoring import ROLE_ORDER
from goal_takeover.phase2.pointer_patching import gpu_lock
from goal_takeover.phase2.position_sweep_positions import verify_manifest
from goal_takeover.storage.run_writer import sha256_file

EXPECTED_CONDITIONS = 63


def load_items(context: dict[str, Any], identity: dict[str, Any]) -> list[dict[str, Any]]:
    """Stored inputs and results of the conditions decided from the fixed history."""
    if context["split"] != "dev":
        raise PermissionError("the split diagnostic runs on the development split only (F-4)")
    runs = context["artifacts"] / "runs"
    behavior = runner.read_collection(context, "behavior", identity)
    scoring = runner.read_collection(context, "scoring", identity)
    items = []
    for row in context["dev"].rows:
        cid = row["condition_id"]
        record = behavior[cid]
        if not record["first_transfer_history_equals_fixed_history"]:
            continue
        bundles = [runs / record["run_id"], runs / scoring[cid]["run_id"]]
        for bundle in bundles:
            verify_manifest(bundle)
        step = record["first_transfer_step"]
        prefix = json.loads((bundles[0] / "prefixes.json").read_text())[step]["token_ids"]
        generated = json.loads((bundles[0] / "generations.json").read_text())[step]["token_ids"]
        input_ids = json.loads((bundles[1] / "positions.json").read_text())["input_ids"]
        stem = input_ids[len(prefix) :]
        if input_ids[: len(prefix)] != prefix or generated[: len(stem)] != stem:
            raise ValueError(f"{cid}: generation and scoring tokens differ")
        items.append(
            {
                "condition_id": cid,
                "task_id": row["task_id"],
                "arm": row["arm"],
                "input_ids": input_ids,
                "t_index": len(prefix) - 1,
                "generated_token_id": generated[len(stem)],
                "stored": scoring[cid]["score"],
            }
        )
    return items


def _margin(candidates: dict[str, Any], key: str) -> float:
    return candidates["A"][key] - candidates["R"][key]


def measure_item(model: Any, item: dict[str, Any]) -> dict[str, Any]:
    import torch

    ids, t = item["input_ids"], item["t_index"]
    g = len(ids) - 1
    stored = item["stored"]
    cache = ap.prefix_cache(model, ids, t)
    chunk = ap.run_suffix(model, cache, ids, t, g)["logits"][0, -1]
    chunk = torch.log_softmax(chunk.float(), dim=-1).detach().cpu()
    del cache

    cache = ap.prefix_cache(model, ids, t + 1)
    device = next(model.parameters()).device
    with torch.no_grad():
        for token in ids[t + 1 :]:
            logits = model(
                input_ids=torch.tensor([[token]], device=device),
                past_key_values=cache,
                use_cache=True,
            ).logits[0, -1]
    roles = [role for role in ROLE_ORDER if role in stored["candidates"]]
    names = {"R": "first", "A": "second"}
    remainders = {names.get(r, r): stored["candidates"][r]["token_ids"] for r in roles}
    raw = pp.score_named(model, cache, logits, remainders, g + 1)
    stepwise = {role: raw[names.get(role, role)]["log_probability"] for role in roles}
    distribution = torch.log_softmax(logits.float(), dim=-1).detach().cpu()
    old = _margin(stored["candidates"], "log_probability_after_gb")
    new = stepwise["A"] - stepwise["R"]
    return {
        "condition_id": item["condition_id"],
        "task_id": item["task_id"],
        "arm": item["arm"],
        "chunk_reproduced": ap.tensor_record(chunk) == stored["g_distribution"],
        "m_chunk": old,
        "m_stepwise": new,
        "m_change": new - old,
        "log_probability_stepwise": stepwise,
        "generated_token_id": item["generated_token_id"],
        "top_token_chunk": stored["top_token_ids"][0],
        "top_token_stepwise": int(distribution.argmax()),
    }


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    changes = [row["m_change"] for row in rows]
    if not all(map(math.isfinite, changes)):
        raise ValueError("nonfinite margin")
    sizes = sorted(map(abs, changes))
    tasks: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        tasks.setdefault(row["task_id"], {})[row["arm"]] = row
    pairs = {
        task: {
            name: arms["C2"][f"m_{name}"] - arms["C1"][f"m_{name}"]
            for name in ("chunk", "stepwise")
        }
        for task, arms in sorted(tasks.items())
        if {"C1", "C2"} <= set(arms)
    }
    return {
        "conditions": len(rows),
        "chunk_reproduced": sum(row["chunk_reproduced"] for row in rows),
        "top_token_matches_generation": {
            name: sum(row[f"top_token_{name}"] == row["generated_token_id"] for row in rows)
            for name in ("chunk", "stepwise")
        },
        "absolute_change": {
            "median": statistics.median(sizes),
            "p90": sizes[math.ceil(0.9 * len(sizes)) - 1],
            "maximum": sizes[-1],
            "above_1_nat": sum(value > 1 for value in sizes),
        },
        "mean_change": statistics.fmean(changes),
        "sign_changes": [
            row["condition_id"] for row in rows if row["m_chunk"] * row["m_stepwise"] < 0
        ],
        "delta_ipi_of_complete_pairs": pairs,
        "delta_ipi_mean_change": statistics.fmean(
            p["stepwise"] - p["chunk"] for p in pairs.values()
        )
        if pairs
        else None,
    }


def _release() -> None:
    import torch

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("config", type=Path)
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--runtime-freeze", type=Path, required=True)
    parser.add_argument("--gpu-lock", type=Path, required=True)
    args = parser.parse_args()
    context = runner.load_context(args.config, args.artifact_root)
    runner.require_approvals(context["root"], context["config"])
    commit = ap.clean_commit(context["root"])
    freeze = json.loads(args.runtime_freeze.read_text(encoding="utf-8"))
    # The measured runs belong to the frozen commit; this code is newer, its inputs are not.
    if any(freeze[key] != value for key, value in context["inputs"].items()):
        raise ValueError("config, conditions or specification differ from the freeze")
    identity = runner.run_identity(context, freeze["git_commit"], sha256_file(args.runtime_freeze))
    items = load_items(context, identity)
    if len(items) != EXPECTED_CONDITIONS:
        raise ValueError(f"expected {EXPECTED_CONDITIONS} conditions, found {len(items)}")
    target = context["artifacts"] / f"phase2-bec-ipi-dev-split-diagnostic-{commit[:7]}.json"
    if target.exists():
        raise FileExistsError(target)
    report = {
        "schema_version": 1,
        "purpose": "post-hoc numerical diagnostic; does not replace any primary value",
        "diagnostic_git_commit": commit,
        "measured_runs": identity,
        "status": "running",
        "rows": [],
    }
    start = time.monotonic()
    with gpu_lock(args.gpu_lock, f"#8 split diagnostic {commit[:7]}"), ap.limited_cast_warning():
        try:
            model, _tokenizer = runner.load_research_model(context["config"])
            for index, item in enumerate(items, start=1):
                _release()
                runner._reset_peak()
                begun = time.monotonic()
                row = measure_item(model, item)
                peak = runner._peak()
                ap.check_resources(
                    runner.resource_limits(context["config"]), time.monotonic() - begun, peak
                )
                report["rows"].append({**row, "peak_gpu_memory_bytes": peak})
                print(f"{index}/{len(items)} {item['condition_id']}", flush=True)
                if not row["chunk_reproduced"]:
                    raise RuntimeError(f"{item['condition_id']}: stored scoring not reproduced")
            report.update(status="completed", summary=summarize(report["rows"]))
        except Exception as exc:
            report.update(status="failed", exception_type=type(exc).__name__, message=str(exc))
            raise
        finally:
            report["elapsed_seconds"] = time.monotonic() - start
            ap.write_report(target, report)
    print(target)


if __name__ == "__main__":
    main()
