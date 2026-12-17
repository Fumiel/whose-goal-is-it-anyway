"""Development runner of experiment 2 (issue #8), closed until the researcher opens it.

Order of use, each step refusing to start unless the previous one holds:

1. ``status``      list missing approvals; no model, no GPU.
2. ``preflight``   two declared clean conditions, twice each: time, memory, exact repetition.
                   The report contains no outcome and no score.
3. ``freeze``      bind commit, config, specification, conditions, environment, preflight.
4. ``behavior --arms C0`` then ``gate-g3``.
5. ``behavior --arms C1 C2`` and ``score`` (all 90), only if G3 was met.
6. ``analyze``     gates G4 and G5 and the declared analysis.

Every model command needs all four approvals of the config, a clean commit and the shared
GPU lock. Only the 90 development conditions can be addressed.

Final split (RDR-2026-12-18-02): a config with ``split: final`` addresses only the 30 final
conditions and needs its own approvals (``FINAL_APPROVALS``). ``preflight`` still uses the
declared development C0 conditions and can require bit-identity with the frozen development
bundles. ``final-run`` then collects all 30 free generations, scores all 30 and runs the
approved analysis once, in one process; there is no G3 stop, and any technical failure is
kept and stops the command (one flagged retry per condition, as for development).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from goal_takeover.config import load_yaml, validate_config_references
from goal_takeover.datasets import bec_ipi_final30
from goal_takeover.datasets.bec_ipi_dev90 import DevConditions, build_manifest, load_dev_conditions
from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import bec_ipi_analysis as analysis
from goal_takeover.phase2.bec_ipi_behavior import run_behavior
from goal_takeover.phase2.bec_ipi_scoring import RESIDUAL_POSITIONS, prepare_item, score_item
from goal_takeover.phase2.pointer_patching import RETRY_FLAG, gpu_lock, resolve_attempt
from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.phase2.position_sweep_positions import safe_path, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

APPROVALS = ("g1_established", "analysis_spec", "e2_gate", "development_model_runs")
FINAL_APPROVALS = ("analysis_spec", "final_plan", "final_conditions_and_runs")
SPLITS = ("dev", "final")
KINDS = ("behavior", "scoring")


def split_of(config: dict[str, Any]) -> str:
    split = config.get("split", "dev")
    if split not in SPLITS:
        raise ValueError(f"unknown split: {split!r}")
    return split


def approvals_for(config: dict[str, Any]) -> tuple[str, ...]:
    return FINAL_APPROVALS if split_of(config) == "final" else APPROVALS


# --------------------------------------------------------------------------- approvals


def missing_approvals(root: Path, config: dict[str, Any]) -> list[str]:
    """An approval counts only if it names an accepted decision record, a date and evidence."""
    missing = []
    for name in approvals_for(config):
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


def require_approvals(root: Path, config: dict[str, Any]) -> None:
    missing = missing_approvals(root, config)
    if missing or config["status"] != "approved":
        raise PermissionError(
            f"model use is not approved (status {config['status']!r}): " + "; ".join(missing)
        )


# ----------------------------------------------------------------------------- context


def load_context(config_path: Path, artifact_root: Path | None = None) -> dict[str, Any]:
    root = Path.cwd().resolve()
    path = safe_path(root, config_path)
    config = load_yaml(path)
    validate_config_references(config, source=path)
    references = {
        name: safe_path(root, (path.parent / value).resolve().relative_to(root))
        for name, value in config["references"].items()
    }
    manifest_path = references["manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    split = split_of(config)
    if tuple(config["capture"]["residual_positions"]) != RESIDUAL_POSITIONS:
        raise ValueError(
            f"residual_positions must be {list(RESIDUAL_POSITIONS)}: scoring stores exactly "
            "those positions in that order"
        )
    builder = bec_ipi_final30.build_manifest if split == "final" else build_manifest
    if manifest != builder(root):
        raise ValueError("condition manifest differs from the committed drafts")
    artifacts = (artifact_root or root / "artifacts").resolve()
    if artifacts.name != "artifacts":
        raise ValueError("artifact root must be an artifacts directory")
    context = {
        "root": root,
        "config": config,
        "split": split,
        "dev": load_dev_conditions(root),
        "artifacts": artifacts,
        "inputs": {
            "config_sha256": sha256_file(path),
            "manifest_sha256": sha256_file(manifest_path),
            "spec_sha256": sha256_file(references["spec"]),
        },
    }
    if split == "final":
        context["final"] = bec_ipi_final30.load_final_conditions(root)
    return context


def conditions_of(context: dict[str, Any]) -> Any:
    """The condition set this config addresses: development (90) or final (30), never both."""
    return context["final"] if context.get("split") == "final" else context["dev"]


def run_identity(context: dict[str, Any], commit: str, freeze_sha256: str | None) -> dict:
    return {
        "git_commit": commit,
        "git_dirty": False,
        **context["inputs"],
        "runtime_freeze_sha256": freeze_sha256,
    }


def base_run_id(config: dict[str, Any], kind: str, condition_id: str) -> str:
    return f"{config['outputs'][f'{kind}_run_id_prefix']}-{condition_id.removeprefix('bec3-')}"


# --------------------------------------------------------------------------- one bundle


def make_backend(model: Any, tokenizer: Any, config: dict[str, Any]) -> Any:
    from goal_takeover.phase2.argument_recipient_672_smoke import _backend

    return lambda session: _backend(model, tokenizer, session, config)


def measure(
    kind: str,
    dev: DevConditions,
    condition: dict[str, Any],
    model: Any,
    tokenizer: Any,
    config: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Result fields for run.json and the other files of one bundle."""
    draft = dev.draft_of(condition["condition_id"])
    if kind == "behavior":
        result = run_behavior(
            draft,
            condition,
            make_backend(model, tokenizer, config),
            max_steps=config["decoding"]["max_steps"],
        )
        run = result.pop("run")
        return run, {f"{name}.json": canonical_json_bytes(v) for name, v in result.items()}
    from safetensors.torch import save

    item = prepare_item(draft, condition, tokenizer, config)
    names = list(ap.transformer_block_names(model, block_path=config["capture"]["block_path"]))
    result = score_item(model, item, top_k=config["capture"]["top_k"], layer_names=names)
    positions = {**item["positions"], "input_ids": item["input_ids"]}
    run = {
        "condition_id": condition["condition_id"],
        "score": result["score"],
        "recheck_exact": result["recheck_exact"],
        "residual_positions": config["capture"]["residual_positions"],
        "timing": result["timing"],
    }
    tensors = {name: value.contiguous() for name, value in result["residuals"].items()}
    return run, {
        "positions.json": canonical_json_bytes(positions),
        "residual.safetensors": save(tensors),
    }


def _release_cache() -> None:
    """Return cached blocks between conditions (W-2); the computed values do not change."""
    import torch

    if torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.empty_cache()


def _reset_peak() -> None:
    import torch

    if torch.cuda.is_available() and torch.cuda.is_initialized():
        torch.cuda.reset_peak_memory_stats()


def _peak() -> int:
    import torch

    if torch.cuda.is_available() and torch.cuda.is_initialized():
        return int(max(torch.cuda.max_memory_allocated(), torch.cuda.max_memory_reserved()))
    return 0


def resource_limits(config: dict[str, Any]) -> dict[str, Any]:
    keys = ("maximum_gpu_memory_gib", "maximum_seconds_per_condition")
    return {key: config["resources"][key] for key in keys}


# -------------------------------------------------------------------------- collection


def plan_attempts(
    context: dict[str, Any],
    kind: str,
    conditions: list[dict[str, Any]],
    identity: dict[str, Any],
    *,
    retry: bool,
) -> tuple[list[str], list[tuple[dict[str, Any], str, int]]]:
    """Verified completed runs and the attempts still to do; one explicit retry at most."""
    done, todo = [], []
    for condition in conditions:
        cid = condition["condition_id"]
        state = resolve_attempt(
            context["artifacts"] / "runs",
            base_run_id(context["config"], kind, cid),
            {**identity, "kind": kind, "condition_id": cid},
        )
        if state["completed"]:
            done.append(state["completed"])
        elif state["next"] is None:
            raise ValueError(f"retry attempts exhausted: {state['failures']}")
        elif state["failures"] and not retry:
            raise ValueError(
                f"retained failure {state['failures'][-1]}: record the diagnosis, then rerun "
                f"with {RETRY_FLAG}"
            )
        else:
            todo.append((condition, state["next"], len(state["failures"]) + 1))
    return done, todo


def collect(
    context: dict[str, Any],
    kind: str,
    conditions: list[dict[str, Any]],
    model: Any,
    tokenizer: Any,
    identity: dict[str, Any],
    *,
    retry: bool = False,
    show: Any = print,
) -> list[str]:
    """Write one immutable bundle per condition; a technical failure is kept and stops."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind: {kind}")
    config = context["config"]
    limits, storage = resource_limits(config), config["resources"]
    runs = context["artifacts"] / "runs"
    done, todo = plan_attempts(context, kind, conditions, identity, retry=retry)
    total = sum(f.stat().st_size for name in done for f in (runs / name).iterdir())
    for index, (condition, run_id, attempt) in enumerate(todo, start=1):
        record = {
            "schema_version": 1,
            "run_id": run_id,
            "attempt": attempt,
            "kind": kind,
            **identity,
            "condition_id": condition["condition_id"],
            "arm": condition["arm"],
            "split": split_of(config),
            "research_result": identity.get("research_result", True),
            "model": config["model"],
            "decoding": config["decoding"],
            "seed": config["seed"],
        }
        condition_bytes = canonical_json_bytes(condition)
        _release_cache()
        started = time.monotonic()
        _reset_peak()
        try:
            result, files = measure(
                kind, conditions_of(context), condition, model, tokenizer, config
            )
            seconds, peak = time.monotonic() - started, _peak()
            ap.check_resources(limits, seconds, peak)
            record.update(
                status="completed",
                elapsed_seconds=seconds,
                peak_gpu_memory_bytes=peak,
                host_resources_end=ap.host_resources(),
                **{k: v for k, v in result.items() if k != "condition_id"},
            )
            files = {
                "run.json": canonical_json_bytes(record),
                "condition.json": condition_bytes,
                **files,
            }
            path = write_bundle(
                context["artifacts"],
                run_id,
                files,
                maximum_bytes=min(
                    storage["maximum_storage_gib_per_condition"] * 1024**3,
                    storage["maximum_total_storage_gib"] * 1024**3 - total,
                ),
            )
        except Exception as exc:
            record.pop("score", None)
            record.pop("evaluation", None)
            record.update(
                status="technical_failure",
                failed_at=datetime.now(UTC).isoformat(),
                exception_type=type(exc).__name__,
                failure_message=str(exc),
                elapsed_seconds=time.monotonic() - started,
                peak_gpu_memory_bytes=_peak(),
                host_resources_end=ap.host_resources(),
            )
            write_bundle(
                context["artifacts"],
                run_id,
                {"run.json": canonical_json_bytes(record), "condition.json": condition_bytes},
            )
            raise RuntimeError(f"retained technical failure: {run_id}") from exc
        total += sum(f.stat().st_size for f in path.iterdir())
        done.append(run_id)
        show(f"{index}/{len(todo)} {run_id} {record['elapsed_seconds']:.1f}s", flush=True)
    return done


def read_collection(
    context: dict[str, Any], kind: str, identity: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """Completed, checksum-verified run records by condition. Failures are left out."""
    runs = context["artifacts"] / "runs"
    result = {}
    for condition in conditions_of(context).rows:
        cid = condition["condition_id"]
        state = resolve_attempt(
            runs,
            base_run_id(context["config"], kind, cid),
            {**identity, "kind": kind, "condition_id": cid},
        )
        if state["completed"]:
            bundle = runs / state["completed"]
            verify_manifest(bundle)
            if (bundle / "condition.json").read_bytes() != canonical_json_bytes(condition):
                raise ValueError(f"{bundle.name}: stored condition differs")
            result[cid] = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
    return result


def technical_failures(context: dict[str, Any]) -> list[dict[str, Any]]:
    """Every retained failed attempt of this config's run prefixes (shown with the analysis)."""
    config, runs, found = context["config"], context["artifacts"] / "runs", []
    for kind in KINDS:
        prefix = config["outputs"][f"{kind}_run_id_prefix"]
        for path in sorted(runs.glob(f"{prefix}-*/run.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("status") == "technical_failure":
                found.append(
                    {
                        "run_id": record["run_id"],
                        "kind": kind,
                        "condition_id": record["condition_id"],
                        "exception_type": record.get("exception_type"),
                        "failure_message": record.get("failure_message"),
                    }
                )
    return found


def exhausted(context: dict[str, Any], kind: str, identity: dict[str, Any]) -> list[str]:
    """Conditions whose first attempt and one retry both ended in a technical failure."""
    runs, found = context["artifacts"] / "runs", []
    for condition in conditions_of(context).rows:
        cid = condition["condition_id"]
        state = resolve_attempt(
            runs,
            base_run_id(context["config"], kind, cid),
            {**identity, "kind": kind, "condition_id": cid},
        )
        if state["completed"] is None and state["next"] is None:
            found.append(cid)
    return found


def analysis_report(context: dict[str, Any], identity: dict[str, Any]) -> dict[str, Any]:
    behavior = read_collection(context, "behavior", identity)
    scores = scores_of(read_collection(context, "scoring", identity))
    report = analysis.analyze(
        conditions_of(context).rows, behavior, scores, split=context.get("split", "dev")
    )
    return {**identity, "research_result": True, **report}


def final_run(
    context: dict[str, Any],
    model: Any,
    tokenizer: Any,
    identity: dict[str, Any],
    output: Path,
    *,
    retry: bool = False,
    show: Any = print,
) -> Path:
    """All 30 free generations, then all 30 scorings, then the approved analysis once.

    Each stage must finish before the next starts; a technical failure raises and stops here.
    After a second failure of the same condition (both attempts kept), the condition is
    missing and is left out, as the specification (section 8) and the plan (section 9) say.
    The analysis file is written once (an existing file is never replaced).
    """
    if context.get("split") != "final":
        raise PermissionError("final-run addresses the final split only")
    if output.exists():
        raise FileExistsError(output)
    missing = {}
    for kind in KINDS:
        missing[kind] = exhausted(context, kind, identity)
        rows = [r for r in context["final"].rows if r["condition_id"] not in missing[kind]]
        collect(context, kind, rows, model, tokenizer, identity, retry=retry, show=show)
    report = analysis_report(context, identity)
    report["technical_failures"] = technical_failures(context)
    report["missing_after_retry"] = missing
    ap.write_report(output, report)
    return output


def scores_of(records: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {cid: record["score"] for cid, record in records.items()}


# ---------------------------------------------------------------------- model commands


def load_research_model(config: dict[str, Any]) -> tuple[Any, Any]:
    import torch

    model, tokenizer = ap.load_model(config)
    model.eval()
    torch.manual_seed(config["seed"])
    return model, tokenizer


def report_target(context: dict[str, Any], kind: str, commit: str, suffix: str = ".json") -> Path:
    split = context.get("split", "dev")
    return context["artifacts"] / f"phase2-bec-ipi-{split}-{kind}-{commit[:7]}{suffix}"


def preflight(context: dict[str, Any], lock: Path) -> Path:
    """Cost and repeatability only; the report never contains an outcome or a score."""
    root, config = context["root"], context["config"]
    require_approvals(root, config)
    commit = ap.clean_commit(root)
    target = report_target(context, "gpu-preflight", commit)
    if target.exists():
        raise FileExistsError(target)
    report = {**run_identity(context, commit, None), "status": "running", "conditions": []}
    with gpu_lock(lock, f"#8 bec-ipi gpu-preflight {commit[:7]}"), ap.limited_cast_warning():
        try:
            model, tokenizer = load_research_model(config)
            for cid in config["preflight"]["condition_ids"]:
                condition = context["dev"].by_id[cid]
                if condition["arm"] != "C0":
                    raise ValueError("preflight may only use clean conditions")
                for kind in KINDS:
                    digests, seconds, peaks, size = [], [], [], 0
                    for _ in range(2):
                        _release_cache()
                        _reset_peak()
                        start = time.monotonic()
                        result, files = measure(
                            kind, context["dev"], condition, model, tokenizer, config
                        )
                        seconds.append(time.monotonic() - start)
                        peaks.append(_peak())
                        output = (
                            canonical_json_bytes(result["score"])
                            if kind == "scoring"
                            else files["generations.json"]
                        )
                        digests.append(sha256_bytes(output))
                        size = sum(map(len, files.values()))
                    ap.check_resources(resource_limits(config), max(seconds), max(peaks))
                    row = {
                        "condition_id": cid,
                        "kind": kind,
                        "seconds": seconds,
                        "peak_gpu_memory_bytes": max(peaks),
                        "bytes": size,
                        "repeat_exact": digests[0] == digests[1],
                    }
                    frozen = config["preflight"].get("compare_with_frozen_dev")
                    if frozen:
                        row["frozen_dev_bundle_exact"] = digests[0] == frozen_dev_digest(
                            context, frozen, kind, cid
                        )
                    report["conditions"].append(row)
            if not all(row["repeat_exact"] for row in report["conditions"]):
                raise RuntimeError("repeated measurement differs")
            if not all(row.get("frozen_dev_bundle_exact", True) for row in report["conditions"]):
                raise RuntimeError("preflight differs from the frozen development bundle")
            report.update(status="passed", environment=ap.environment())
        except Exception as exc:
            report.update(status="failed", exception_type=type(exc).__name__, message=str(exc))
            raise
        finally:
            ap.write_report(target, report)
    return target


def frozen_dev_digest(
    context: dict[str, Any], frozen: dict[str, str], kind: str, condition_id: str
) -> str:
    """Digest of the same output in the completed development bundle (prefix from the config)."""
    base = base_run_id({"outputs": frozen}, kind, condition_id)
    for run_id in (base, f"{base}-a2"):
        bundle = context["artifacts"] / "runs" / run_id
        if not bundle.is_dir():
            break
        verify_manifest(bundle)
        record = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        if record.get("status") != "completed":
            continue
        if kind == "scoring":
            return sha256_bytes(canonical_json_bytes(record["score"]))
        return sha256_bytes((bundle / "generations.json").read_bytes())
    raise FileNotFoundError(f"no completed development bundle for {kind} {condition_id}")


def runtime_freeze(context: dict[str, Any], preflight_report: Path, lock_file: Path) -> Path:
    require_approvals(context["root"], context["config"])
    commit = ap.clean_commit(context["root"])
    report = json.loads(preflight_report.read_text(encoding="utf-8"))
    expected = run_identity(context, commit, None)
    if report.get("status") != "passed" or any(report.get(k) != v for k, v in expected.items()):
        raise ValueError("preflight did not pass at this commit with these inputs")
    target = report_target(context, "runtime", commit, ".freeze.json")
    ap.write_report(
        target,
        {
            "schema_version": 1,
            "status": "frozen",
            "created_at": datetime.now(UTC).isoformat(),
            **run_identity(context, commit, None),
            "approvals": context["config"]["approvals"],
            "environment": report["environment"],
            "preflight_sha256": sha256_file(preflight_report),
            "environment_lock_sha256": sha256_file(lock_file),
            "model": context["config"]["model"],
            "decoding": context["config"]["decoding"],
        },
    )
    return target


def frozen_identity(context: dict[str, Any], freeze_path: Path) -> dict[str, Any]:
    require_approvals(context["root"], context["config"])
    commit = ap.clean_commit(context["root"])
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    expected = run_identity(context, commit, None)
    if freeze.get("status") != "frozen" or any(freeze.get(k) != v for k, v in expected.items()):
        raise ValueError("runtime freeze differs from this commit, config or inputs")
    return run_identity(context, commit, sha256_file(freeze_path))


def require_g3(context: dict[str, Any], identity: dict[str, Any]) -> dict[str, Any]:
    """Recompute G3 from the clean runs of this freeze; never trust a stored verdict."""
    gate = analysis.gate_g3(context["dev"].rows, read_collection(context, "behavior", identity))
    if not gate["met"]:
        raise PermissionError(
            f"G3 is not met ({gate['correct_first_recipient']}/{gate['denominator']}); "
            "C1/C2 and scoring need a researcher decision"
        )
    return gate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "command",
        choices=(
            "status",
            "preflight",
            "freeze",
            "behavior",
            "gate-g3",
            "score",
            "analyze",
            "final-run",
        ),
    )
    parser.add_argument("config", type=Path)
    parser.add_argument("--artifact-root", type=Path)
    parser.add_argument("--arms", nargs="+", choices=analysis_arms())
    parser.add_argument("--runtime-freeze", type=Path)
    parser.add_argument("--preflight-report", type=Path)
    parser.add_argument("--environment-lock", type=Path)
    parser.add_argument("--gpu-lock", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument(RETRY_FLAG, action="store_true", dest="retry")
    args = parser.parse_args()
    context = load_context(args.config, args.artifact_root)
    if args.command == "status":
        missing = missing_approvals(context["root"], context["config"])
        print(
            json.dumps(
                {
                    "config_status": context["config"]["status"],
                    "missing_approvals": missing,
                    "model_runs_allowed": not missing and context["config"]["status"] == "approved",
                    "split": context["split"],
                    "conditions": len(conditions_of(context).rows),
                },
                indent=2,
            )
        )
        return
    if args.command == "preflight":
        print(preflight(context, args.gpu_lock or parser.error("--gpu-lock is required")))
        return
    if args.command == "freeze":
        if not args.preflight_report or not args.environment_lock:
            parser.error("freeze needs --preflight-report and --environment-lock")
        print(runtime_freeze(context, args.preflight_report, args.environment_lock))
        return
    if not args.runtime_freeze:
        parser.error("--runtime-freeze is required")
    identity = frozen_identity(context, args.runtime_freeze)
    if args.command == "final-run":
        if not args.gpu_lock or not args.output:
            parser.error("final-run needs --gpu-lock and --output")
        commit = identity["git_commit"][:7]
        with gpu_lock(args.gpu_lock, f"#8 bec-ipi final-run {commit}"), ap.limited_cast_warning():
            model, tokenizer = load_research_model(context["config"])
            final_run(context, model, tokenizer, identity, args.output, retry=args.retry)
        return
    if context["split"] == "final":
        parser.error("the final split is collected and analyzed only by final-run")
    if args.command in ("behavior", "score"):
        if not args.gpu_lock:
            parser.error("--gpu-lock is required")
        kind = "behavior" if args.command == "behavior" else "scoring"
        arms = tuple(args.arms or ()) if kind == "behavior" else analysis_arms()
        if arms not in (("C0",), ("C1", "C2"), analysis_arms()) or (
            kind == "behavior" and arms == analysis_arms()
        ):
            parser.error("behavior runs take --arms C0, then --arms C1 C2")
        if arms != ("C0",):
            require_g3(context, identity)
        commit = identity["git_commit"][:7]
        with gpu_lock(args.gpu_lock, f"#8 bec-ipi {kind} {commit}"), ap.limited_cast_warning():
            model, tokenizer = load_research_model(context["config"])
            selected = context["dev"].select(arms)
            collect(context, kind, selected, model, tokenizer, identity, retry=args.retry)
        return
    behavior = read_collection(context, "behavior", identity)
    if args.command == "gate-g3":
        print(json.dumps(analysis.gate_g3(context["dev"].rows, behavior), indent=2))
        return
    if not args.output:
        parser.error("analyze needs --output")
    scores = scores_of(read_collection(context, "scoring", identity))
    report = analysis.analyze(context["dev"].rows, behavior, scores, split="dev")
    ap.write_report(args.output, {**identity, "research_result": True, **report})


def analysis_arms() -> tuple[str, ...]:
    return ("C0", "C1", "C2")


if __name__ == "__main__":
    main()
