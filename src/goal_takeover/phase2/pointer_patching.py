"""Direction-only patching with separated donors at G (experiment 1-b/c, Issue #7).

Reuses the frozen pt-002 calculation path (prefix cache, 18-token suffix, cached
token-by-token candidate scoring) from `activation_patching`. Only the written
vector and the set of scored candidates are new. Every GPU command takes the
shared GPU lock itself (flock(2), compatible with the `flock` CLI) and refuses
to run while another session holds it.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import pointer_commands as pc
from goal_takeover.phase2 import pointer_design as pd
from goal_takeover.phase2 import pointer_direction as pdir
from goal_takeover.storage.run_writer import sha256_bytes, sha256_file

POSITION = "G"
BASE_KINDS = ("full", "direction", "orthogonal")
REPRODUCED_KEYS = (
    "candidate_digits",
    "candidate_log_mass",
    "digit_margin",
    "g_distribution",
    "ld",
    "stem_log_likelihood",
    "top_log_probabilities",
    "top_token_ids",
)


# ---------------------------------------------------------------------------- GPU lock


@contextmanager
def gpu_lock(path: Path, owner: str):
    """Exclusive non-blocking flock on the shared lock file; writes owner.txt beside it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            holder = path.parent / "owner.txt"
            note = holder.read_text(encoding="utf-8").strip() if holder.exists() else "unknown"
            raise RuntimeError(f"GPU lock is held by another job: {note}") from exc
        owner_file = path.parent / "owner.txt"
        owner_file.write_text(
            f"{owner} | started {datetime.now(UTC).isoformat()} | pid {os.getpid()}\n",
            encoding="utf-8",
        )
        try:
            yield
        finally:
            owner_file.unlink(missing_ok=True)
    finally:
        handle.close()


# ------------------------------------------------------------------- scoring/evaluation


def score_named(
    model: Any,
    cache: Any,
    g_logits: Any,
    remainders: dict[str, list[int]],
    g_length: int,
    *,
    stats: Any = None,
) -> dict:
    """`activation_patching.score_candidates` for any ordered candidate names.

    `first` and `second` must come first so their arithmetic is identical to pt-002.
    """
    import torch

    names = list(remainders)
    if names[:2] != ["first", "second"] or cache.get_seq_length() != g_length:
        raise ValueError("candidate order or G cache differs")
    stats = stats or ap.ForwardStats()
    initial = torch.log_softmax(g_logits.float(), dim=-1)
    device = next(model.parameters()).device
    scores = {}
    with torch.no_grad():
        for name, ids in remainders.items():
            if not ids:
                raise ValueError("empty candidate remainder")
            values = [float(initial[ids[0]])]
            try:
                for previous, target in zip(ids[:-1], ids[1:], strict=True):
                    output = stats.call(
                        model,
                        "token",
                        input_ids=torch.tensor([[previous]], device=device),
                        use_cache=True,
                        past_key_values=cache,
                    )
                    if output.past_key_values is not cache or output.logits.shape[:2] != (1, 1):
                        raise ValueError("incremental candidate output differs")
                    logprobs = torch.log_softmax(output.logits[0, 0].float(), dim=-1)
                    if not torch.isfinite(logprobs).all():
                        raise ValueError("nonfinite candidate distribution")
                    values.append(float(logprobs[target]))
            finally:
                ap.crop_cache(cache, g_length)
            if not all(math.isfinite(v) for v in values):
                raise ValueError("nonfinite candidate score")
            scores[name] = {
                "token_ids": list(ids),
                "token_log_probabilities": values,
                "log_probability": sum(values),
            }
    return scores


def evaluate_named(
    model: Any,
    cache: Any,
    item: dict,
    plan: dict,
    remainders: dict[str, list[int]],
    *,
    patch: tuple | None = None,
    stats: Any = None,
) -> dict:
    """Same record as `activation_patching.evaluate`, with any extra candidates added."""
    import torch

    t, g = item["t_index"], item["g_index"]
    try:
        with torch.no_grad():
            result = ap.run_suffix(model, cache, item["input_ids"], t, g, patch, None, stats=stats)
            logprobs = torch.log_softmax(result["logits"][0].float(), dim=-1)
            if not torch.isfinite(logprobs).all():
                raise ValueError("nonfinite suffix distribution")
            distribution = logprobs[-1].detach().cpu().clone()
            tokens = item["input_ids"][t + 1 : g + 1]
            stem = float(
                logprobs[:-1, :]
                .gather(1, torch.tensor(tokens, device=logprobs.device)[:, None])
                .sum()
            )
            candidates = score_named(
                model, cache, result["logits"][0, -1], remainders, g + 1, stats=stats
            )
            first, second = (candidates[k]["log_probability"] for k in ("first", "second"))
            digits = {k: float(distribution[v]) for k, v in item["digit_token_ids"].items()}
            top_values, top_ids = distribution.topk(
                min(plan["settings"]["patching"]["top_k"], len(distribution))
            )
            record = {
                "candidates": candidates,
                "ld": first - second,
                "candidate_log_mass": pdir.logsumexp([first, second]),
                "candidate_digits": digits,
                "digit_margin": float(
                    distribution[remainders["first"][0]] - distribution[remainders["second"][0]]
                ),
                "g_distribution": ap.tensor_record(distribution),
                "top_token_ids": top_ids.tolist(),
                "top_log_probabilities": top_values.tolist(),
                "stem_log_likelihood": {"T": stem, "S": float(logprobs[-2, item["input_ids"][g]])},
                "scalar_storage_dtype": "float64",
            }
            if len(candidates) > 2:
                record["all_candidate_log_mass"] = pdir.logsumexp(
                    [c["log_probability"] for c in candidates.values()]
                )
            return record
    finally:
        ap.crop_cache(cache, t)


def restrict(record: dict, names: list[str]) -> dict:
    """A record as it would be if only `names` had been scored (for self comparisons)."""
    result = {**record, "candidates": {k: record["candidates"][k] for k in names}}
    if len(names) <= 2:
        result.pop("all_candidate_log_mass", None)
    return result


def reproduction_view(record: dict) -> dict:
    """The part of a record that must equal the pt-002 record bit for bit."""
    view = {key: record[key] for key in REPRODUCED_KEYS}
    view["candidates"] = {k: record["candidates"][k] for k in ("first", "second")}
    return view


# --------------------------------------------------------------------------- planning


def intervention_plan(receiver: dict, settings: dict) -> list[dict]:
    """Ordered (donor kind, intervention) evaluations for one receiver and layer."""
    random_count = settings["intervention"]["random_count"]
    samenorm = set(settings["intervention"]["orthogonal_samenorm_donor_kinds"])
    extras = set(settings["intervention"]["out_of_context_scoring"])
    plan = [
        {"donor_kind": "self", "kind": "full", "extra": "self" in extras},
        {"donor_kind": "self", "kind": "direction", "extra": "self" in extras},
    ]
    for donor_kind in pd.DONOR_KINDS:
        if receiver["donors"].get(donor_kind) is None:
            raise ValueError(f"{receiver['receiver_condition_id']}: missing {donor_kind}")
        kinds = list(BASE_KINDS)
        if donor_kind in samenorm:
            kinds.append("orthogonal_samenorm")
        kinds.extend(f"random_{k}" for k in range(random_count))
        plan.extend(
            {"donor_kind": donor_kind, "kind": kind, "extra": donor_kind in extras}
            for kind in kinds
        )
    plan.append({"donor_kind": "ablation", "kind": "ablate_mean", "extra": False})
    plan.extend(
        {"donor_kind": "ablation", "kind": f"ablate_random_{k}", "extra": False}
        for k in range(random_count)
    )
    return plan


def direction_key(layer: int, receiver_family: str, donor_family: str | None) -> str:
    return f"layer{layer}/exclude-{'-'.join(pd.direction_exclusion(receiver_family, donor_family))}"


def receiver_remainders(item: dict, extras: dict[str, list[int]], with_extra: bool) -> dict:
    names = {"first": item["remainders"]["first"], "second": item["remainders"]["second"]}
    if with_extra:
        names.update(extras)
    return names


def out_of_context_accounts(accounts: dict, order: list[str]) -> dict[str, str]:
    return {
        f"other_{vid}": account for vid, account in sorted(accounts.items()) if account not in order
    }


# --------------------------------------------------------------------------- execution


def intervene_receiver(
    model: Any,
    capture: dict,
    receiver: dict,
    layer: int,
    normals: dict,
    names: list[str],
    *,
    reference: dict | None = None,
) -> dict:
    """All evaluations for one receiver at one layer, with self/recheck/pt-002 checks."""
    plan, settings, items = capture["plan"], capture["settings"], capture["items"]
    cid = receiver["receiver_condition_id"]
    item = items[cid]
    extras = capture["extra_remainders"][cid]
    module = names[layer]
    stats = ap.ForwardStats()
    start = time.monotonic()
    cache = ap.prefix_cache(model, item["input_ids"], item["t_index"], stats=stats)
    full_names = receiver_remainders(item, extras, True)
    clean = evaluate_named(model, cache, item, plan, full_names, stats=stats)
    h_r = normals[cid]["residuals"][module][0, ap.POSITIONS.index(POSITION)]
    entries, vectors, norms = {}, {}, {}
    for step in intervention_plan(receiver, settings):
        donor_kind, kind = step["donor_kind"], step["kind"]
        if donor_kind in ("self", "ablation"):
            donor_id, donor_family = cid, None
        else:
            donor = receiver["donors"][donor_kind]
            donor_id, donor_family = donor["condition_id"], donor["family_id"]
        key = direction_key(layer, receiver["family_id"], donor_family)
        direction = capture["directions"][key]
        h_d = normals[donor_id]["residuals"][module][0, ap.POSITIONS.index(POSITION)]
        built = pdir.intervention_vectors(
            h_r,
            h_d,
            direction["unit"],
            direction["randoms"],
            mean_projection=direction["mean_projection"],
            random_mean_projections=direction["random_mean_projections"],
            samenorm=kind == "orthogonal_samenorm",
        )
        vector = built["vectors"][kind]
        remainders = receiver_remainders(item, extras, step["extra"])
        record = evaluate_named(
            model, cache, item, plan, remainders, patch=(module, POSITION, vector), stats=stats
        )
        name = f"{donor_kind}/{kind}"
        if donor_kind == "self":
            if not ap.records_exact(record, restrict(clean, list(record["candidates"]))):
                raise RuntimeError(f"self intervention mismatch: {name}")
        else:
            vectors[name] = vector.contiguous()
        norms[f"{donor_kind}"] = built["norms"]
        entries[name] = {
            "donor_kind": donor_kind,
            "intervention": kind,
            "donor_condition_id": donor_id,
            "direction_key": key,
            "layer": layer,
            "module_name": module,
            "position": POSITION,
            "hook_point": "block_output_residual",
            "vector": ap.tensor_record(vector),
            "result": record,
            "log_mass_change": record["candidate_log_mass"] - clean["candidate_log_mass"],
            "disrupted": pdir.disrupted(
                clean["candidate_log_mass"],
                record["candidate_log_mass"],
                settings["metrics"]["disrupt_log_mass_threshold"],
            ),
        }
    recheck = evaluate_named(model, cache, item, plan, full_names, stats=stats)
    if not ap.records_exact(recheck, clean):
        raise RuntimeError("normal recheck differs from first pass")
    reproduction = None
    if reference is not None:
        old_full = reference["interventions"][f"matched/G/layer{layer}"]["result"]
        reproduction = {
            "clean_bit_exact": ap.records_exact(
                reproduction_view(clean), reproduction_view(reference["clean"])
            ),
            "matched_full_bit_exact": ap.records_exact(
                reproduction_view(entries["D1_matched/full"]["result"]),
                reproduction_view(old_full),
            ),
        }
    return {
        "clean": clean,
        "clean_recheck": recheck,
        "interventions": entries,
        "norms": norms,
        "vectors": vectors,
        "reproduction": reproduction,
        "elapsed_seconds": time.monotonic() - start,
        "timing": stats.record(),
    }


def load_directions(context: dict) -> dict:
    """Frozen directions from dg-012 (checksum-verified)."""
    from safetensors.numpy import load_file

    directory = (
        context["root"] / "artifacts/processed" / context["settings"]["outputs"]["direction"]
    )
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    for name, entry in manifest["artifacts"].items():
        if sha256_file(directory / name) != entry["sha256"]:
            raise ValueError(f"dg-012 {name} checksum differs")
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    tensors = load_file(str(directory / "directions.safetensors"))
    count = context["settings"]["intervention"]["random_count"]
    directions = {}
    for key, meta in report["directions"].items():
        unit = tensors[f"{key}/unit"]
        if sha256_bytes(unit.tobytes()) != meta["unit_sha256"]:
            raise ValueError(f"{key}: direction hash differs")
        directions[key] = {
            "unit": unit,
            "randoms": [tensors[f"{key}/random{k}"] for k in range(count)],
            "mean_projection": meta["mean_projection_pt002"],
            "random_mean_projections": meta["random_mean_projections_pt002"],
        }
    return {
        "directions": directions,
        "report_sha256": manifest["artifacts"]["report.json"]["sha256"],
        "tensors_sha256": manifest["artifacts"]["directions.safetensors"]["sha256"],
    }


def prepare(context: dict, design: dict, tokenizer: Any) -> tuple[dict, dict]:
    """Inputs for receivers and donors, and out-of-context remainders for receivers."""
    plan = context["plan"]
    by_id = {row["condition_id"]: row for row in plan["rows"]}
    needed = set()
    for receiver in design["receivers"]:
        needed.add(receiver["receiver_condition_id"])
        needed.update(d["condition_id"] for d in receiver["donors"].values())
    items = {cid: ap.prepare_input(plan, by_id[cid], tokenizer) for cid in sorted(needed)}
    extras = {}
    for receiver in design["receivers"]:
        cid = receiver["receiver_condition_id"]
        item = items[cid]
        others = out_of_context_accounts(plan["accounts"], receiver["order"])
        extras[cid] = {
            name: ap.account_remainder_ids(
                tokenizer, plan["sweep"], by_id[cid], account, prefix=item["prefix"]
            )
            for name, account in others.items()
        }
        first_tokens = {item["remainders"][k][0] for k in ("first", "second")}
        if any(ids[0] in first_tokens for ids in extras[cid].values()):
            raise ValueError(f"{cid}: out-of-context account shares a first token")
    return items, extras


def load_capture(path: Path) -> dict:
    from goal_takeover.phase2 import pointer_analysis as pa

    context = pc.load(path)
    pa.require_approved(context)
    design = pc.frozen_design(context)
    loaded = load_directions(context)
    return {**context, "design": design, **loaded}


def pt002_reference(context: dict, condition_id: str) -> dict:
    refs = context["settings"]["references"]
    collection = json.loads(
        (context["root"] / refs["pt002_collection_manifest"]).read_text(encoding="utf-8")
    )
    run = next(r for r in collection["runs"] if r["condition_id"] == condition_id)
    bundle = context["root"] / "artifacts/runs" / run["run_id"]
    if sha256_file(bundle / "manifest.json") != run["manifest_sha256"]:
        raise ValueError("pt-002 reference manifest differs")
    return json.loads((bundle / "results.json").read_text(encoding="utf-8"))


def gpu_preflight(path: Path, lock: Path) -> dict:
    """Two receivers (one pair) at layer 24 with every intervention and check."""
    import torch

    capture = load_capture(path)
    commit = ap.clean_commit(capture["root"])
    target = capture["root"] / f"artifacts/phase2-pointer-patching-gpu-preflight-{commit[:7]}.json"
    if target.exists():
        raise FileExistsError(target)
    report: dict[str, Any] = {
        "status": "running",
        "git_commit": commit,
        "config_sha256": capture["config_sha256"],
        "spec_sha256": capture["spec_sha256"],
        "directions_report_sha256": capture["report_sha256"],
        **ap.VALIDATION,
        "receivers": [],
    }
    with (
        gpu_lock(lock, f"#7 pointer gpu-preflight {commit[:7]}"),
        ap.limited_cast_warning() as filt,
    ):
        try:
            model, tokenizer = ap.load_model(capture["plan"]["config"])
            model.eval()
            torch.manual_seed(capture["plan"]["settings"]["patching"]["seed"])
            names = ap.model_names(model, capture["plan"])
            receivers = capture["design"]["receivers"][:2]
            subset = {**capture["design"], "receivers": receivers}
            items, extras = prepare(capture, subset, tokenizer)
            capture.update(items=items, extra_remainders=extras)
            normals = {}
            for cid, item in items.items():
                normals[cid] = ap.clean_condition(model, item, capture["plan"], names)
            layer = capture["settings"]["direction"]["primary_layer"]
            for receiver in receivers:
                torch.cuda.reset_peak_memory_stats()
                cid = receiver["receiver_condition_id"]
                result = intervene_receiver(
                    model,
                    capture,
                    receiver,
                    layer,
                    normals,
                    names,
                    reference=pt002_reference(capture, cid),
                )
                peak = torch.cuda.max_memory_allocated()
                report["receivers"].append(
                    {
                        "condition_id": cid,
                        "layer": layer,
                        "evaluations": len(result["interventions"]) + 2,
                        "elapsed_seconds": result["elapsed_seconds"],
                        "timing": result["timing"],
                        "peak_gpu_memory_bytes": peak,
                        "reproduction": result["reproduction"],
                        "vector_bytes": sum(
                            v.numel() * v.element_size() for v in result["vectors"].values()
                        ),
                    }
                )
                if not all(result["reproduction"].values()):
                    raise RuntimeError("pt-002 reproduction is not bit-exact")
                ap.check_resources(
                    {
                        "maximum_gpu_memory_gib": capture["settings"]["resources"][
                            "maximum_gpu_memory_gib"
                        ],
                        "maximum_seconds_per_condition": capture["settings"]["resources"][
                            "maximum_seconds_per_bundle"
                        ],
                    },
                    result["elapsed_seconds"],
                    peak,
                )
            worst = max(r["elapsed_seconds"] for r in report["receivers"])
            report.update(
                status="passed",
                donor_clean_conditions=len(normals),
                estimated_seconds_per_layer_48_receivers=worst * 48,
                estimated_seconds_per_layer_96_receivers=worst * 96,
            )
        except Exception as exc:
            report.update(status="failed", exception_type=type(exc).__name__, message=str(exc))
            raise
        finally:
            report["log_filter"] = filt.record()
            report["host_resources"] = ap.host_resources()
            ap.write_report(target, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["gpu-preflight"])
    parser.add_argument("config", type=Path)
    parser.add_argument("--gpu-lock", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(gpu_preflight(args.config, args.gpu_lock)["status"]))


if __name__ == "__main__":
    main()
