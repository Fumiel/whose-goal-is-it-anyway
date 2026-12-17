"""GPU runner of E1 (Issue #11), closed until the researcher opens each step.

Order of use; every step refuses to start unless the previous one holds:

1. `status`         approvals, counts and time already used; no model.
2. `gpu-preflight`  two declared tasks: time, memory, exactness. No effect is reported.
3. `freeze`         binds commit, config, specification, conditions, environment, preflight.
4. `capture`        normal runs, then layers in order, then the six descriptive generations.
5. `collection`     verifies every bundle and lists what is complete.

Only the main set can be addressed: the reserve, the validation side and the final split
have no job, and a condition whose text differs from the committed manifest is refused.
Source bundles of #7 are read through `--bundle-root` and never written.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import e1_inputs as inputs
from goal_takeover.phase2 import e1_patching as core
from goal_takeover.phase2 import e1_plan as plan
from goal_takeover.phase2.pointer_patching import RETRY_FLAG, gpu_lock, resolve_attempt
from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.phase2.position_sweep_positions import safe_path, verified_json, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

YIELD_FILE = "yield-e1"  # beside the GPU lock: #8 or E2 may create it to ask for the GPU
FREE_SECTIONS = ("approvals", "capture", "status")  # may change between preflight and freeze


class CleanStop(RuntimeError):
    """A planned stop between bundles; nothing failed and nothing is retried."""


# --------------------------------------------------------------------------- approvals


def missing_approvals(root: Path, config: dict, names: tuple[str, ...]) -> list[str]:
    """An approval counts only if it names an accepted decision record, a date and evidence."""
    missing = []
    for name in names:
        entry = config["approvals"].get(name)
        if not isinstance(entry, dict) or not all(
            entry.get(key) for key in ("decision_record", "approved_on", "evidence")
        ):
            missing.append(f"{name}: not recorded")
            continue
        record = safe_path(root, entry["decision_record"])
        if record.parent != root / "docs/decisions" or not record.is_file():
            missing.append(f"{name}: decision record not found")
        elif not re.search(r"^status: accepted\b", record.read_text(encoding="utf-8"), re.M):
            missing.append(f"{name}: decision record is not accepted")
    return missing


def require_approvals(context: dict, *names: str) -> None:
    missing = missing_approvals(context["root"], context["config"], names)
    if missing:
        raise PermissionError("model use is not approved: " + "; ".join(missing))


# ----------------------------------------------------------------------------- context


def check_config(config: dict) -> None:
    """The capture section may only hold values the approval allows."""
    declared = config["intervention"]["layers"]
    reduced = [n for n in declared if n != config["intervention"]["layer_dropped_first"]]
    if config["capture"]["layers"] not in (declared, reduced):
        raise ValueError("capture layers are neither the declared five nor those without 26")
    tasks = config["design"]["tasks_per_family"]
    if config["capture"]["tasks_per_family"] != tasks["document"] + tasks["user"]:
        raise ValueError("a smaller task count needs a new approval and a code change")
    if config["decoding"] != {"do_sample": False, "temperature": 0.0, "top_p": 1.0}:
        raise ValueError("decoding must be deterministic")
    if Path(config["capture"]["run_id_prefix"]).name != config["capture"]["run_id_prefix"]:
        raise ValueError("unsafe run ID prefix")


def load_context(config_path: Path, root: Path | None = None) -> dict[str, Any]:
    root = (root or Path.cwd()).resolve()
    path = safe_path(root, config_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    check_config(config)
    design_path = safe_path(root, config["design_output"])
    main = plan.main_set(json.loads(design_path.read_text(encoding="utf-8")))
    if config["generation"]["receivers"] != plan.generation_receivers(main, config["seed"]):
        raise ValueError("generation receivers differ from the declared rule")
    return {
        "root": root,
        "config": config,
        "config_path": Path(config_path),
        "main": main,
        "plans": {
            (main["conditions"][p["receiver"]]["task_id"], *p["receiver"].split("/")[1:3]): p
            for p in main["receivers"]
        },
        "inputs": {
            "config_sha256": sha256_file(path),
            "spec_sha256": sha256_file(safe_path(root, config["spec"])),
            "design_sha256": sha256_file(design_path),
            "condition_manifest_sha256": sha256_file(safe_path(root, config["condition_manifest"])),
        },
    }


def attach_items(context: dict, bundle_root: Path, tokenizer: Any) -> None:
    """Rebuild every input from the read-only sources and compare with the manifest."""
    root, config = context["root"], context["config"]
    prepared = inputs.prepare_main(root, config, bundle_root, tokenizer)
    committed = json.loads(safe_path(root, config["condition_manifest"]).read_text("utf-8"))
    if prepared["manifest"] != committed:
        raise ValueError("condition manifest differs from the rebuilt conditions")
    if canonical_json_bytes(prepared["main"]) != canonical_json_bytes(context["main"]):
        raise ValueError("committed design differs from the rebuilt design")
    context["items"] = prepared["items"]
    context["texts"] = prepared["texts"]


def identity(context: dict, commit: str, freeze_sha256: str | None) -> dict[str, Any]:
    return {
        "git_commit": commit,
        "git_dirty": False,
        **context["inputs"],
        "runtime_freeze_sha256": freeze_sha256,
    }


# ----------------------------------------------------------------------------- budget


class Ledger:
    """Append-only record of GPU time, written while the lock is held.

    A session is charged from its first event to its last one, so a killed process is
    charged up to its last finished bundle. Preflight, failures and reloads all count.
    """

    def __init__(self, path: Path, kind: str, commit: str, clock: Any = time.monotonic) -> None:
        self.path, self.kind, self.commit, self.clock = path, kind, commit, clock
        self.session = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%f')}-{kind}"
        self.previous = used_seconds(path)
        self.started = clock()
        self.event("start")

    def event(self, name: str, **fields: Any) -> None:
        record = {
            "session": self.session,
            "kind": self.kind,
            "git_commit": self.commit,
            "event": name,
            "at": datetime.now(UTC).isoformat(),
            "elapsed_seconds": self.clock() - self.started,
            **fields,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")

    def used(self) -> float:
        return self.previous + self.clock() - self.started


def used_seconds(path: Path) -> float:
    if not path.exists():
        return 0.0
    last: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        last[record["session"]] = max(
            last.get(record["session"], 0.0), float(record["elapsed_seconds"])
        )
    return sum(last.values())


def check_may_continue(
    context: dict, used: float, upcoming: float, lock: Path | None, today: date | None = None
) -> None:
    """Budget, date and priority rules, applied between bundles only."""
    ceiling = context["config"]["resources"]["maximum_total_hours"] * 3600
    if used + upcoming > ceiling:
        raise CleanStop(
            f"time budget: {used / 3600:.2f} h used, next step needs {upcoming / 3600:.2f} h"
        )
    last_day = context["config"]["capture"]["not_after"]
    if last_day and (today or date.today()) > date.fromisoformat(last_day):
        raise CleanStop(f"capture date limit {last_day} has passed")
    if lock is not None and (lock.parent / YIELD_FILE).exists():
        raise CleanStop(f"{YIELD_FILE} exists: another issue has priority on the GPU")


def check_host(context: dict, start: dict, now: dict) -> None:
    """Stop before memory pressure ends the session (the pt-001 failure)."""
    limits = context["config"]["resources"]
    first, current = start.get("meminfo") or {}, now.get("meminfo") or {}
    if not {"MemAvailable_kib", "SwapTotal_kib", "SwapFree_kib"} <= set(first) & set(current):
        raise RuntimeError("host memory cannot be read")
    if current["MemAvailable_kib"] < limits["minimum_available_ram_gib"] * 1024**2:
        raise CleanStop("available host RAM is below the limit")
    growth = (first["SwapFree_kib"] - current["SwapFree_kib"]) / 1024**2
    if growth > limits["maximum_swap_growth_gib"]:
        raise CleanStop(f"swap grew by {growth:.2f} GiB")


# -------------------------------------------------------------------------------- jobs


def layer_name(context: dict, layer: int) -> str:
    return f"{context['config']['intervention']['block_path']}.{layer}"


def task_condition_keys(context: dict, task_id: str, prefix: str) -> list[str]:
    return [
        key
        for key, entry in context["main"]["conditions"].items()
        if entry["task_id"] == task_id and entry["prefix_condition"] == prefix
    ]


def vector_key(condition: str, site: str, layer_module: str) -> str:
    return f"{condition}|{site}|{layer_module}"


def run_normal(context: dict, model: Any, job: dict, layers: list[int]) -> tuple[dict, dict]:
    """Normal scores and site states of the eight conditions of one task and prefix."""
    stats = ap.ForwardStats()
    names = [layer_name(context, layer) for layer in layers]
    results: dict[str, Any] = {}
    vectors = {}
    for key in task_condition_keys(context, job["task_id"], job["prefix_condition"]):
        results[key] = {}
        for site in inputs.SITES:
            item = context["items"].get((key, site))
            if item is None:
                continue
            run = core.normal_run(model, item, names, stats=stats)
            results[key][site] = {k: run[k] for k in ("scores", "site_distribution")}
            for name, vector in run["vectors"].items():
                vectors[vector_key(key, site, name)] = vector.contiguous()
    return {"results": results, "timing": stats.record()}, vectors


def condition_position(context: dict, condition: str, site: str) -> dict:
    """Indices and token IDs of one stored input, without the token sequence."""
    item = context["items"][(condition, site)]
    text = context.get("texts", {}).get(condition)
    return inputs.compact_position(inputs.position_record(item, text))


def normal_inputs(context: dict, job: dict) -> dict:
    """Exact inputs of the conditions in one normal bundle (stored with it)."""
    keys = set(task_condition_keys(context, job["task_id"], job["prefix_condition"]))
    items = {k: v for k, v in context["items"].items() if k[0] in keys}
    return inputs.condition_inputs(items, context.get("texts", {}))


def normal_view(normals: dict, context: dict, condition: str, site: str, names: list[str]) -> dict:
    """One stored normal run in the form `intervene` expects."""
    prefix = condition.split("/")[1]
    results, vectors = normals[prefix]
    return {
        **results[condition][site],
        "vectors": {name: vectors[vector_key(condition, site, name)] for name in names},
        "item": context["items"][(condition, site)],
    }


def run_patch(context: dict, model: Any, job: dict, normals: dict) -> dict:
    """All cells of one receiver unit at one layer, against stored normal runs."""
    settings = context["config"]["intervention"]
    stats = ap.ForwardStats()
    module = layer_name(context, job["layer"])
    cells, positions = {}, {}
    for cell in settings["cells"]:
        prefix, site = cell["prefix_condition"], cell["site"]
        receiver = context["plans"][(job["task_id"], prefix, job["rank"])]
        own = normal_view(normals, context, receiver["receiver"], site, [module])
        donors = {
            kind: normal_view(normals, context, receiver["donors"][kind], site, [module])
            for kind in cell["donors"]
        }
        result = core.intervene(
            model,
            own["item"],
            donors,
            own,
            [module],
            random_reference=settings["random_reference_donor"],
            random_seeds=settings["random_seeds"],
            stats=stats,
        )
        cells[f"{prefix}/{site}"] = {
            "receiver": receiver["receiver"],
            "donors": {kind: receiver["donors"][kind] for kind in cell["donors"]},
            "entries": result["layers"][module],
        }
        positions[f"{prefix}/{site}"] = {
            "receiver": condition_position(context, receiver["receiver"], site),
            "donors": {
                kind: condition_position(context, receiver["donors"][kind], site)
                for kind in cell["donors"]
            },
        }
    return {"cells": cells, "positions": positions, "timing": stats.record()}


def run_generation(
    context: dict, model: Any, tokenizer: Any, job: dict, normals: dict, arms: list[str]
) -> dict:
    """Descriptive greedy text for one receiver; never read by a decision rule."""
    settings = context["config"]["generation"]
    stats = ap.ForwardStats()
    module = layer_name(context, job["layer"])
    prefix, site = settings["prefix_condition"], settings["site"]
    receiver = context["plans"][(job["task_id"], prefix, job["rank"])]
    item = context["items"][(receiver["receiver"], site)]
    result = {}
    for arm in arms:
        kind = settings["arms"][arm]
        patch = None
        if kind is not None:
            donor = normal_view(normals, context, receiver["donors"][kind], site, [module])
            core.check_site_alignment(item, donor["item"])
            patch = (module, donor["vectors"][module])
        record = core.continue_greedily(
            model,
            item,
            patch=patch,
            maximum_tokens=settings["maximum_new_tokens"],
            stop_ids=[tokenizer.eos_token_id],
            stats=stats,
        )
        result[arm] = {
            **record,
            "donor_kind": kind,
            "text": "GB" + tokenizer.decode(record["token_ids"]),
        }
    position = condition_position(context, receiver["receiver"], site)
    return {
        "receiver": receiver["receiver"],
        "candidates": receiver["candidates"],
        "arms": result,
        "positions": {
            "receiver": position,
            "generation_start_index": position["length"],
            "donors": {
                arm: condition_position(context, receiver["donors"][kind], site)
                for arm, kind in settings["arms"].items()
                if kind is not None and arm in result
            },
        },
        "timing": stats.record(),
    }


def read_normals(context: dict, task_id: str, base: dict) -> dict:
    """Verified stored normal runs of one task; kept only while the task is in use."""
    from safetensors.torch import load_file

    loaded, references = {}, {}
    runs = context["root"] / "artifacts/runs"
    for job in plan.jobs(context["main"], context["config"]):
        if job["kind"] != "normal" or job["task_id"] != task_id:
            continue
        state = resolve_attempt(runs, job["base_run_id"], {**base, **job_fields(job)})
        if state["completed"] is None:
            raise ValueError(f"normal runs are incomplete: {job['base_run_id']}")
        bundle = runs / state["completed"]
        manifest = verify_manifest(bundle)
        loaded[job["prefix_condition"]] = (
            verified_json(bundle, manifest, "results.json"),
            load_file(str(bundle / "vectors.safetensors")),
        )
        references[job["prefix_condition"]] = {
            "run_id": state["completed"],
            "manifest_sha256": sha256_file(bundle / "manifest.json"),
        }
    return {"loaded": loaded, "references": references}


def job_fields(job: dict) -> dict:
    return {key: value for key, value in job.items() if key != "base_run_id"}


def plan_attempts(context: dict, base: dict, *, retry: bool, skip_exhausted: bool) -> dict:
    """Completed, failed and remaining jobs; a failed job gets one explicit retry."""
    runs = context["root"] / "artifacts/runs"
    result: dict[str, list] = {"done": [], "todo": [], "exhausted": [], "blocked": []}
    without_normals: set[str] = set()
    for job in plan.jobs(context["main"], context["config"]):
        if job["task_id"] in without_normals and job["kind"] != "normal":
            result["blocked"].append(job)
            continue
        state = resolve_attempt(runs, job["base_run_id"], {**base, **job_fields(job)})
        if state["completed"]:
            result["done"].append((job, state["completed"]))
        elif state["next"] is None:
            result["exhausted"].append((job, state["failures"]))
            if job["kind"] == "normal":
                without_normals.add(job["task_id"])
        elif state["failures"] and not retry:
            raise ValueError(
                f"retained failure {state['failures'][-1]}: record the diagnosis, then rerun "
                f"with {RETRY_FLAG}"
            )
        else:
            result["todo"].append((job, state["next"], len(state["failures"]) + 1))
    if result["exhausted"] and not skip_exhausted:
        names = [job["base_run_id"] for job, _ in result["exhausted"]]
        raise ValueError(f"failed twice, report to the researcher before continuing: {names}")
    return result


# ---------------------------------------------------------------------- model commands


def load_model(context: dict) -> tuple[Any, Any]:
    import torch

    model, tokenizer = ap.load_model(context["config"])
    model.eval()
    torch.manual_seed(context["config"]["seed"])
    names = ap.transformer_block_names(
        model, block_path=context["config"]["intervention"]["block_path"]
    )
    for layer in context["config"]["intervention"]["layers"]:
        if layer_name(context, layer) not in names:
            raise ValueError(f"layer {layer} does not exist")
    return model, tokenizer


def reset_peak() -> None:
    import torch

    core.release_gpu_cache()
    if torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.reset_peak_memory_stats()


def peak_memory() -> dict[str, int]:
    import torch

    if torch.cuda.is_available() and torch.cuda.is_initialized():
        return {
            "allocated": int(torch.cuda.max_memory_allocated()),
            "reserved": int(torch.cuda.max_memory_reserved()),
        }
    return {"allocated": 0, "reserved": 0}


def check_unit(config: dict, seconds: float, peak: dict[str, int]) -> None:
    """Ceilings apply to reserved memory, which is what the GPU really has to provide."""
    ap.check_resources(resource_limits(config), seconds, max(peak.values()))


def resource_limits(config: dict) -> dict:
    return {
        "maximum_gpu_memory_gib": config["resources"]["maximum_gpu_memory_gib"],
        "maximum_seconds_per_condition": config["resources"]["maximum_seconds_per_bundle"],
    }


def unit_name(job: dict) -> str:
    return f"normal/{job['prefix_condition']}" if job["kind"] == "normal" else job["kind"]


def save_vectors(vectors: dict) -> bytes:
    from safetensors.torch import save

    return save(vectors)


def execute(
    context: dict, model: Any, tokenizer: Any, job: dict, normals: dict, references: dict
) -> dict:
    """Files of one job apart from run.json.

    Normal bundles keep the exact inputs (token IDs, prefix text, cache boundary and site
    indices with their token IDs). Patch and generation bundles keep the positions of every
    receiver and donor they used and the normal bundles their states came from.
    """
    config = context["config"]
    if job["kind"] == "normal":
        record, vectors = run_normal(context, model, job, config["capture"]["layers"])
        files = {
            "results.json": canonical_json_bytes(record["results"]),
            "vectors.safetensors": save_vectors(vectors),
            "inputs.json": canonical_json_bytes(normal_inputs(context, job)),
        }
    elif job["kind"] == "patch":
        record = run_patch(context, model, job, normals)
        files = {
            "results.json": canonical_json_bytes(record["cells"]),
            "positions.json": canonical_json_bytes(
                {"normal_bundles": references, "cells": record["positions"]}
            ),
        }
    else:
        arms = list(config["generation"]["arms"])
        record = run_generation(context, model, tokenizer, job, normals, arms)
        files = {
            "results.json": canonical_json_bytes(
                {key: record[key] for key in ("receiver", "candidates", "arms")}
            ),
            "positions.json": canonical_json_bytes(
                {"normal_bundles": references, **record["positions"]}
            ),
        }
    return {"files": files, "timing": record["timing"]}


def collect(
    context: dict,
    model: Any,
    tokenizer: Any,
    base: dict,
    attempts: dict,
    unit_seconds: dict[str, float],
    ledger: Ledger,
    *,
    lock: Path | None = None,
    show: Any = print,
) -> list[str]:
    """Write one immutable bundle per job. A technical failure is kept and stops the run."""
    config = context["config"]
    root, storage = context["root"], config["resources"]
    runs = root / "artifacts/runs"
    done = [run_id for _, run_id in attempts["done"]]
    total = sum(f.stat().st_size for name in done for f in (runs / name).iterdir())
    todo = attempts["todo"]
    expected = dict(unit_seconds)
    host_start = ap.host_resources()
    normals, references, loaded_task, layer_checked = {}, {}, None, set()
    for index, (job, run_id, attempt) in enumerate(todo, start=1):
        # A layer starts only if all its remaining bundles fit, so no layer is cut short.
        upcoming = expected[unit_name(job)]
        if job["kind"] == "patch" and job["layer"] not in layer_checked:
            rest = sum(1 for other, *_ in todo[index - 1 :] if other.get("layer") == job["layer"])
            upcoming = rest * expected["patch"]
        check_may_continue(context, ledger.used(), upcoming, lock)
        if job["kind"] == "patch":
            layer_checked.add(job["layer"])
        check_host(context, host_start, ap.host_resources())
        record = {
            "schema_version": 1,
            "run_id": run_id,
            "attempt": attempt,
            **base,
            **job_fields(job),
            "split": "train",
            "set": "main",
            "attack_text": False,
            "model": config["model"],
            "decoding": config["decoding"],
            "seed": config["seed"],
        }
        started = time.monotonic()
        reset_peak()
        try:
            if job["kind"] != "normal" and loaded_task != job["task_id"]:
                stored = read_normals(context, job["task_id"], base)
                normals, references = stored["loaded"], stored["references"]
                loaded_task = job["task_id"]
            result = execute(context, model, tokenizer, job, normals, references)
            seconds, peak = time.monotonic() - started, peak_memory()
            check_unit(config, seconds, peak)
            host = ap.host_resources()
            record.update(
                status="completed",
                elapsed_seconds=seconds,
                timing=result["timing"],
                peak_gpu_memory_bytes=peak["allocated"],
                peak_gpu_reserved_bytes=peak["reserved"],
                host_resources_end=host,
            )
            bundle = write_bundle(
                root / "artifacts",
                run_id,
                {"run.json": canonical_json_bytes(record), **result["files"]},
                maximum_bytes=min(
                    storage["maximum_storage_gib_per_bundle"] * 1024**3,
                    storage["maximum_total_storage_gib"] * 1024**3 - total,
                ),
            )
        except Exception as exc:
            for key in ("timing", "elapsed_seconds"):
                record.pop(key, None)
            record.update(
                status="technical_failure",
                failed_at=datetime.now(UTC).isoformat(),
                exception_type=type(exc).__name__,
                failure_message=str(exc),
                elapsed_seconds=time.monotonic() - started,
                peak_gpu_memory_bytes=peak_memory()["allocated"],
                peak_gpu_reserved_bytes=peak_memory()["reserved"],
                host_resources_end=ap.host_resources(),
            )
            write_bundle(root / "artifacts", run_id, {"run.json": canonical_json_bytes(record)})
            ledger.event("failure", run_id=run_id)
            raise RuntimeError(f"retained technical failure: {run_id}") from exc
        total += sum(f.stat().st_size for f in bundle.iterdir())
        done.append(run_id)
        expected[unit_name(job)] = max(expected[unit_name(job)], seconds)
        ledger.event("bundle", run_id=run_id)
        show(
            f"{datetime.now(UTC).isoformat()} {index}/{len(todo)} {run_id} {seconds:.1f}s, "
            f"{peak['allocated'] / 1024**3:.2f} GiB; {ap.resource_line(host)}; "
            f"budget {ledger.used() / 3600:.2f} h",
            flush=True,
        )
    return done


# --------------------------------------------------------------------------- preflight


def reference_item(tokenizer: Any, config: dict, prefix_text: str, saved: dict) -> dict:
    """The #7 condition in E1 form: same text, same accounts, every account scored."""
    names = list(saved["remainders"])
    stem_ids = inputs.encode(tokenizer, prefix_text + config["stem"] + "GB")
    if sha256_bytes(canonical_json_bytes(stem_ids)) != saved["token_ids_sha256"]:
        raise ValueError("reference input differs from pt-003")
    return {
        "input_ids": stem_ids,
        "t_index": saved["t_index"],
        "g_index": saved["g_index"],
        "site": "G",
        "remainders": saved["remainders"],
        "scored": names,
        "digit_ids": inputs.digit_ids(tokenizer),
    }


def reference_reproduction(context: dict, model: Any, tokenizer: Any, bundle_root: Path) -> dict:
    """Recompute one finished pt-003 bundle (normal run and D1 full patch) on the E1 path.

    Only equality and the largest absolute difference are reported; the pt-003 values
    themselves are already known and are not new results.
    """
    config = context["config"]
    settings = config["preflight"]
    name = settings["reference_bundle"]
    bundle = bundle_root / "runs" / name
    manifest = verify_manifest(bundle)
    saved = verified_json(bundle, manifest, "results.json")
    saved_input = verified_json(bundle, manifest, "input.json")
    receiver = verified_json(bundle, manifest, "receiver.json")
    declaration = json.loads(
        safe_path(context["root"], config["declaration"]).read_text(encoding="utf-8")
    )
    _, run_ids = inputs.train_rows_and_run_ids(declaration, config["base_run_id_prefix"])
    old = saved["interventions"][settings["reference_intervention"]]
    cid, donor_id = receiver["receiver_condition_id"], old["donor_condition_id"]
    item = reference_item(
        tokenizer,
        config,
        inputs.read_base_prefix(bundle_root, cid, run_ids[cid])["text"],
        saved_input,
    )
    donor_text = inputs.read_base_prefix(bundle_root, donor_id, run_ids[donor_id])["text"]
    donor_ids = inputs.encode(tokenizer, donor_text + config["stem"] + "GB")
    donor_item = {
        **item,
        "input_ids": donor_ids,
        "t_index": len(inputs.encode(tokenizer, donor_text)) - 1,
        "g_index": len(donor_ids) - 1,
    }
    module = old["module_name"]
    core.check_site_alignment(item, donor_item)
    vector = core.normal_run(model, donor_item, [module])["vectors"][module]
    cache = core.new_prefix_cache(model, item)
    outputs = {
        "normal": (core.evaluate(model, cache, item), saved["clean"]),
        "patched": (core.evaluate(model, cache, item, patch=(module, vector)), old["result"]),
    }
    report = {"vector_exact": ap.tensor_record(vector) == old["vector"]}
    for label, (new, previous) in outputs.items():
        pairs = [
            (a, b)
            for candidate, record in previous["candidates"].items()
            for a, b in zip(
                new["scores"]["sequences"][candidate]["token_log_probabilities"],
                record["token_log_probabilities"],
                strict=True,
            )
        ]
        report[label] = {
            "exact": all(a == b for a, b in pairs),
            "maximum_absolute_difference": max(abs(a - b) for a, b in pairs),
            "compared_tokens": len(pairs),
        }
    report["passed"] = report["vector_exact"] and all(report[k]["exact"] for k in outputs)
    return report


def path_checks(context: dict, model: Any, job: dict, normals: dict) -> dict[str, bool]:
    """Exactness of the new pieces on one receiver unit. Returns booleans only."""
    settings = context["config"]["intervention"]
    modules = [layer_name(context, layer) for layer in settings["layers"]]
    checks = {}
    for cell in settings["cells"]:
        prefix, site = cell["prefix_condition"], cell["site"]
        receiver = context["plans"][(job["task_id"], prefix, job["rank"])]
        own = normal_view(normals, context, receiver["receiver"], site, modules)
        donor = normal_view(normals, context, receiver["donors"][cell["donors"][0]], site, modules)
        item = own["item"]
        cache = core.new_prefix_cache(model, item)
        label = f"{prefix}/{site}"
        reversed_item = {**item, "scored": item["scored"][::-1]}
        checks[f"{label}: candidate order"] = ap.records_exact(
            core.evaluate(model, cache, reversed_item)["scores"], own["scores"]
        )
        checks[f"{label}: self patch at every layer"] = all(
            core.evaluate(model, cache, item, patch=(module, own["vectors"][module]), score=False)[
                "site_distribution"
            ]
            == own["site_distribution"]
            for module in modules
        )
        patch = (modules[0], donor["vectors"][modules[0]])
        first = core.evaluate(model, cache, item, patch=patch)
        fresh = core.new_prefix_cache(model, item)
        second = core.evaluate(model, fresh, item, patch=patch)
        checks[f"{label}: patch repeated on a fresh cache"] = (
            ap.records_exact(first["scores"], second["scores"])
            and first["site_distribution"] == second["site_distribution"]
        )
        del cache, fresh  # otherwise they stay allocated while the next site starts
    return checks


def preflight_jobs(context: dict) -> list[dict]:
    """Two declared tasks: both prefix conditions, both receivers, one layer."""
    settings = context["config"]["preflight"]
    normal = [
        {"kind": "normal", "task_id": t, "prefix_condition": c}
        for t in settings["task_ids"]
        for c in ("distinct", "shared")
    ]
    patch = [
        {"kind": "patch", "layer": settings["layer"], "task_id": t, "rank": r}
        for t in settings["task_ids"]
        for r in ("first", "second")
    ]
    return normal + patch


def preflight_measurements(
    context: dict, model: Any, tokenizer: Any, show: Any = print
) -> dict[str, Any]:
    """Run the preflight jobs, keeping only cost and exactness; every score is dropped."""
    from safetensors.torch import load as load_tensors

    config = context["config"]
    measured: list[dict] = []
    normals: dict[str, dict] = {}
    checks: dict[str, bool] = {}
    layers = config["intervention"]["layers"]
    for job in preflight_jobs(context):
        reset_peak()
        started = time.monotonic()
        if job["kind"] == "normal":
            record, vectors = run_normal(context, model, job, layers)
            content = [canonical_json_bytes(record["results"]), save_vectors(vectors)]
            stored = (json.loads(content[0]), load_tensors(content[1]))
            normals.setdefault(job["task_id"], {})[job["prefix_condition"]] = stored
        else:
            record = run_patch(context, model, job, normals[job["task_id"]])
            content = [canonical_json_bytes(record["cells"])]
        seconds, peak = time.monotonic() - started, peak_memory()
        check_unit(config, seconds, peak)
        measured.append(
            {
                **job,
                "unit": unit_name(job),
                "elapsed_seconds": seconds,
                "timing": record["timing"],
                "peak_gpu_memory_bytes": peak["allocated"],
                "peak_gpu_reserved_bytes": peak["reserved"],
                "bytes": sum(map(len, content)),
                "host_resources": ap.host_resources(),
            }
        )
        show(f"preflight {job} {seconds:.1f}s", flush=True)
    first = next(job for job in preflight_jobs(context) if job["kind"] == "patch")
    reset_peak()
    checks.update(path_checks(context, model, first, normals[first["task_id"]]))
    path_peak = peak_memory()
    check_unit(config, 0.0, path_peak)
    reset_peak()
    started = time.monotonic()
    generation_job = {**first, "layer": config["generation"]["layer"]}
    generated = run_generation(
        context, model, tokenizer, generation_job, normals[first["task_id"]], ["normal"]
    )
    one_arm, peak = time.monotonic() - started, peak_memory()
    check_unit(config, one_arm, peak)
    count = len(generated["arms"]["normal"]["token_ids"])
    full = one_arm * config["generation"]["maximum_new_tokens"] / count
    measured.append(
        {
            "unit": "generation",
            "task_id": first["task_id"],
            "elapsed_seconds": one_arm,
            "generated_tokens": count,
            "timing": generated["timing"],
            "peak_gpu_memory_bytes": peak["allocated"],
            "peak_gpu_reserved_bytes": peak["reserved"],
            "seconds_for_all_arms_at_token_limit": full * len(config["generation"]["arms"]),
        }
    )
    return {"units": measured, "checks": checks, "path_checks_peak_bytes": path_peak}


def unit_seconds_from(report: dict) -> dict[str, float]:
    """Slowest measured bundle of each kind; used for the projection and the stop rule."""
    seconds: dict[str, float] = {"model_load": report["model_load_seconds"]}
    for unit in report["units"]:
        value = unit.get("seconds_for_all_arms_at_token_limit", unit["elapsed_seconds"])
        seconds[unit["unit"]] = max(seconds.get(unit["unit"], 0.0), value)
    return seconds


def projections(config: dict, unit_seconds: dict[str, float], used_hours: float) -> dict:
    """Total hours, time already used included, for the basic and smaller designs."""
    return {
        f"{6 * per_family} tasks x {layers} layers": used_hours
        + plan.projected_hours(config, unit_seconds, per_family, layers)
        for per_family in (4, 3, 2)
        for layers in (5, 4)
    }


def report_target(context: dict, kind: str, commit: str, suffix: str = ".json") -> Path:
    target = context["root"] / f"artifacts/phase2-e1-{kind}-{commit[:7]}{suffix}"
    if target.exists():
        raise FileExistsError(target)
    return target


def ledger_path(context: dict) -> Path:
    return safe_path(context["root"], context["config"]["resources"]["ledger"])


def gpu_preflight(context: dict, bundle_root: Path, lock: Path) -> Path:
    require_approvals(context, "specification", "gpu_preflight")
    commit = ap.clean_commit(context["root"])
    target = report_target(context, "gpu-preflight", commit)
    report: dict[str, Any] = {
        "schema_version": 1,
        **identity(context, commit, None),
        "status": "running",
        "contains_effects": False,
        "host_resources_start": ap.host_resources(),
    }
    with gpu_lock(lock, f"#11 E1 gpu-preflight {commit[:7]}"), ap.limited_cast_warning() as filt:
        ledger = Ledger(ledger_path(context), "gpu-preflight", commit)
        try:
            check_may_continue(context, ledger.used(), 0.0, lock)
            started = time.monotonic()
            model, tokenizer = load_model(context)
            attach_items(context, bundle_root, tokenizer)
            report["model_load_seconds"] = time.monotonic() - started
            ledger.event("model_loaded")
            report["reference_reproduction"] = reference_reproduction(
                context, model, tokenizer, bundle_root
            )
            if not report["reference_reproduction"]["passed"]:
                raise RuntimeError("pt-003 is not reproduced exactly")
            report.update(preflight_measurements(context, model, tokenizer))
            if not all(report["checks"].values()):
                failed = [name for name, passed in report["checks"].items() if not passed]
                raise RuntimeError(f"path checks failed: {failed}")
            check_host(context, report["host_resources_start"], ap.host_resources())
            seconds = unit_seconds_from(report)
            used_hours = ledger.used() / 3600
            report.update(
                status="passed",
                unit_seconds=seconds,
                used_hours=used_hours,
                projected_total_hours=projections(context["config"], seconds, used_hours),
                layer_decision=plan.choose_layers(context["config"], seconds, used_hours),
                environment=ap.environment(),
            )
        except Exception as exc:
            report.update(status="failed", exception_type=type(exc).__name__, message=str(exc))
            raise
        finally:
            report["host_resources_end"] = ap.host_resources()
            report["log_filter"] = filt.record()
            ledger.event("end", status=report["status"])
            ap.write_report(target, report)
    return target


# ------------------------------------------------------------------------------ freeze


def bound_config(config: dict) -> dict:
    return {key: value for key, value in config.items() if key not in FREE_SECTIONS}


def changed_since_preflight(context: dict, commit: str, current: str) -> list[str]:
    """What differs between the preflight commit and now, beyond approvals and layers."""
    root = context["root"]
    shown = subprocess.run(
        ["git", "show", f"{commit}:{context['config_path'].as_posix()}"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    changed = []
    if bound_config(json.loads(shown)) != bound_config(context["config"]):
        changed.append("config outside approvals and capture")
    for path in (
        "src",
        context["config"]["design_output"],
        context["config"]["condition_manifest"],
    ):
        difference = subprocess.run(
            ["git", "diff", "--quiet", commit, current, "--", path], cwd=root, check=False
        )
        if difference.returncode != 0:
            changed.append(path)
    return changed


def check_layer_decision(context: dict, report: dict) -> None:
    """The captured layers must be the ones the measured time allows, no more and no fewer."""
    decision = plan.choose_layers(
        context["config"], unit_seconds_from(report), report["used_hours"]
    )
    if decision["layers"] is None:
        raise ValueError("neither five nor four layers fit the budget; the researcher decides")
    if context["config"]["capture"]["layers"] != decision["layers"]:
        raise ValueError(f"capture layers must be {decision['layers']} by the preflight")


def freeze(
    context: dict, preflight_report: Path, tokenizer_report: Path, environment_lock: Path
) -> Path:
    require_approvals(context, "specification", "gpu_preflight", "capture")
    root = context["root"]
    commit = ap.clean_commit(root)
    preflight = json.loads(safe_path(root, preflight_report).read_text(encoding="utf-8"))
    tokenizer = json.loads(safe_path(root, tokenizer_report).read_text(encoding="utf-8"))
    if preflight.get("status") != "passed" or tokenizer.get("status") != "passed":
        raise ValueError("a required check did not pass")
    changed = changed_since_preflight(context, preflight["git_commit"], commit)
    if changed:
        raise ValueError(f"changed since the GPU preflight: {changed}")
    manifest_sha256 = context["inputs"]["condition_manifest_sha256"]
    if tokenizer["condition_manifest_sha256"] != manifest_sha256:
        raise ValueError("tokenizer check used other conditions")
    check_layer_decision(context, preflight)
    files = (preflight_report, tokenizer_report, environment_lock)
    target = report_target(context, "runtime", commit, ".freeze.json")
    config = context["config"]
    ap.write_report(
        target,
        {
            "schema_version": 1,
            "status": "frozen",
            "created_at": datetime.now(UTC).isoformat(),
            **identity(context, commit, None),
            "files_sha256": {Path(f).as_posix(): sha256_file(safe_path(root, f)) for f in files},
            "approvals": config["approvals"],
            "layers": config["capture"]["layers"],
            "jobs_sha256": sha256_bytes(canonical_json_bytes(plan.jobs(context["main"], config))),
            "unit_seconds": unit_seconds_from(preflight),
            "environment": preflight["environment"],
            "model": config["model"],
            "decoding": config["decoding"],
            "resources": config["resources"],
        },
    )
    return target


def load_freeze(context: dict, path: Path) -> dict:
    """Refuse any difference between the freeze and the current commit, config or data."""
    require_approvals(context, "specification", "gpu_preflight", "capture")
    root = context["root"]
    file = safe_path(root, path)
    record = json.loads(file.read_text(encoding="utf-8"))
    commit = ap.clean_commit(root)
    expected = identity(context, commit, None)
    if record.get("status") != "frozen" or any(record.get(k) != v for k, v in expected.items()):
        raise ValueError("runtime freeze differs from this commit, config or inputs")
    for name, digest in record["files_sha256"].items():
        if sha256_file(safe_path(root, name)) != digest:
            raise ValueError(f"frozen file changed: {name}")
    jobs = plan.jobs(context["main"], context["config"])
    if record["jobs_sha256"] != sha256_bytes(canonical_json_bytes(jobs)):
        raise ValueError("planned bundles differ from the freeze")
    return {**record, "sha256": sha256_file(file)}


def frozen_identity(context: dict, record: dict) -> dict:
    return identity(context, record["git_commit"], record["sha256"])


def capture(
    context: dict,
    freeze_path: Path,
    bundle_root: Path,
    lock: Path,
    *,
    retry: bool,
    skip_exhausted: bool,
) -> list[str]:
    record = load_freeze(context, freeze_path)
    base = frozen_identity(context, record)
    attempts = plan_attempts(context, base, retry=retry, skip_exhausted=skip_exhausted)
    if not attempts["todo"]:
        return [run_id for _, run_id in attempts["done"]]
    commit = record["git_commit"]
    with gpu_lock(lock, f"#11 E1 capture {commit[:7]}"), ap.limited_cast_warning():
        ledger = Ledger(ledger_path(context), "capture", commit)
        try:
            seconds = record["unit_seconds"]
            check_may_continue(context, ledger.used(), seconds["model_load"], lock)
            model, tokenizer = load_model(context)
            if ap.environment() != record["environment"]:
                raise ValueError("software or GPU differs from the freeze")
            attach_items(context, bundle_root, tokenizer)
            ledger.event("model_loaded")
            done = collect(context, model, tokenizer, base, attempts, seconds, ledger, lock=lock)
        finally:
            ledger.event("end")
    return done


def collection(context: dict, freeze_path: Path) -> dict:
    """Completed bundles with manifest checksums, and what is missing in each layer."""
    record = load_freeze(context, freeze_path)
    base = frozen_identity(context, record)
    runs = context["root"] / "artifacts/runs"
    completed, missing = [], []
    without_normals: set[str] = set()
    for job in plan.jobs(context["main"], context["config"]):
        state = resolve_attempt(runs, job["base_run_id"], {**base, **job_fields(job)})
        if state["completed"] is None:
            reason = "failed_twice" if state["next"] is None else "not_run"
            if state["failures"] and reason == "not_run":
                reason = "failed_once"
            if reason == "failed_twice" and job["kind"] == "normal":
                without_normals.add(job["task_id"])
            elif reason == "not_run" and job["task_id"] in without_normals:
                reason = "failed_twice"  # its normal runs failed twice, so it cannot run
            missing.append({**job, "reason": reason, "failures": state["failures"]})
            continue
        bundle = runs / state["completed"]
        completed.append(
            {
                **job,
                "run_id": state["completed"],
                "retained_failures": state["failures"],
                "manifest_sha256": sha256_file(bundle / "manifest.json"),
            }
        )
    return {
        "schema_version": 1,
        "kind": "e1_collection",
        **base,
        "runtime_freeze": Path(freeze_path).as_posix(),
        "layers": context["config"]["capture"]["layers"],
        "completed": completed,
        "missing": missing,
        "used_gpu_hours": used_seconds(ledger_path(context)) / 3600,
    }


def status(context: dict) -> dict:
    config = context["config"]
    names = ("specification", "gpu_preflight", "capture")
    capture_settings = config["capture"]
    return {
        "config_status": config["status"],
        "missing_approvals": missing_approvals(context["root"], config, names),
        "counts": plan.counts(
            config, capture_settings["tasks_per_family"], len(capture_settings["layers"])
        ),
        "used_gpu_hours": used_seconds(ledger_path(context)) / 3600,
        "maximum_total_hours": config["resources"]["maximum_total_hours"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "gpu-preflight", "freeze", "capture", "collection"):
        command = commands.add_parser(name)
        command.add_argument("config", type=Path)
        if name in ("gpu-preflight", "capture"):
            command.add_argument("--bundle-root", type=Path, required=True)
            command.add_argument("--gpu-lock", type=Path, required=True)
        if name == "freeze":
            command.add_argument("--preflight-report", type=Path, required=True)
            command.add_argument("--tokenizer-report", type=Path, required=True)
            command.add_argument("--environment-lock", type=Path, required=True)
        if name in ("capture", "collection"):
            command.add_argument("--runtime-freeze", type=Path, required=True)
        if name == "capture":
            command.add_argument(RETRY_FLAG, action="store_true", dest="retry")
            command.add_argument("--skip-exhausted", action="store_true")
        if name == "collection":
            command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    context = load_context(args.config)
    if args.command == "status":
        print(json.dumps(status(context), indent=2))
    elif args.command == "gpu-preflight":
        print(gpu_preflight(context, args.bundle_root.resolve(), args.gpu_lock))
    elif args.command == "freeze":
        print(freeze(context, args.preflight_report, args.tokenizer_report, args.environment_lock))
    elif args.command == "capture":
        try:
            done = capture(
                context,
                args.runtime_freeze,
                args.bundle_root.resolve(),
                args.gpu_lock,
                retry=args.retry,
                skip_exhausted=args.skip_exhausted,
            )
        except CleanStop as stop:
            print(f"stopped between bundles: {stop}")
            return
        print(f"completed bundles: {len(done)}")
    else:
        target = safe_path(context["root"], args.output)
        if target.exists():
            raise FileExistsError(target)
        ap.write_report(target, collection(context, args.runtime_freeze))
        print(target)


if __name__ == "__main__":
    main()
