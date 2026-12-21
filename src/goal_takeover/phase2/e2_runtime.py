"""E2 preparation/freeze/CLI. Failed preflight cannot produce a main plan."""

from __future__ import annotations

import argparse
import json
import math
import os
import tempfile
from pathlib import Path

from goal_takeover.config import load_yaml
from goal_takeover.phase2 import e2_plan, e2_preflight_review, e2_report, e2_runner, span_storage
from goal_takeover.phase2 import e2_storage as st
from goal_takeover.phase2 import span_e2_bridge as bridge
from goal_takeover.phase2 import span_patching_preflight as pf
from goal_takeover.phase2.argument_recipient_672_train_readout import clean_commit
from goal_takeover.phase2.pointer_patching import gpu_lock
from goal_takeover.phase2.span_patching_runner import allowed_path
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

SCOPE = "e2_main_acquisition_v1"
LOCK = Path("/home/fumiel/projects/research/.gpu-lock/gpu.lock")


def oversized(row):
    """Compare one preflight bundle with its own ceiling.

    Only the whole-history swap has a larger one. It is a preflight-only control: the main
    acquisition never patches every history row, and its bundles keep ``st.MAX_BYTES``.
    """
    ceiling = span_storage.bundle_ceiling_bytes(
        row.get("cell_id", ""), pf.LIMITS["maximum_storage_gib"]
    )
    return row["bundle_bytes"] > ceiling


def config_reference(config_path, value):
    """Repository-relative path of a reference written relative to the config file.

    allowed_path refuses absolute paths, so the reference is normalized lexically
    instead of resolved; a reference that leaves the repository is refused.
    """
    path = Path(os.path.normpath(Path(config_path).parent / value))
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"config reference leaves the repository: {value}")
    return path


def prepare(config, draft, records, report, ge1, *, run_prefix=None):
    handoff = bridge.plan_from_preflight(config, draft, records, report)
    resolved, plan, requests = (
        st.json_config(handoff["config"]),
        handoff["plan"],
        handoff["requests"],
    )
    times = [r["elapsed_seconds"] for r in report["measurements"]]
    sizes = [r["bundle_bytes"] for r in report["measurements"]]
    if not times or not all(math.isfinite(v) and v > 0 for v in times + sizes):
        raise ValueError("positive measured time and size evidence required")
    overhead = report["elapsed_seconds"] - math.fsum(times)
    if not math.isfinite(overhead) or overhead <= 0:
        raise ValueError("resumed preflight needs measured loading/overhead evidence")
    unit = max(times)
    if 2 * unit > 600 or any(oversized(r) for r in report["measurements"]):
        raise ValueError("evaluation cannot fit inherited bundle ceilings")
    clean_units = sum(
        math.ceil(len(r["receiver"]["candidates"]) / 5) for r in requests["clean"].values()
    )

    def cost(row):
        return unit * (
            2
            if row["comparison"] == "random"
            else math.ceil(
                len(requests["patched"][row["evaluation_id"]]["receiver"]["candidates"]) / 5
            )
        )

    rows, dropped = plan["evaluations"], []

    def seconds(items):
        return overhead + clean_units * unit + math.fsum(cost(r) for r in items)

    full_seconds = seconds(rows)
    for step in e2_plan.DROP_STEPS:
        if seconds(rows) <= 57600:
            break
        rows, dropped = e2_plan.without(rows, step, resolved), [*dropped, step]
    budget = dict(
        fits=seconds(rows) <= 57600,
        limit_seconds=57600,
        full_seconds=full_seconds,
        estimated_seconds=seconds(rows),
        dropped=dropped,
        unit_seconds=unit,
        overhead_seconds=overhead,
        clean_units=clean_units,
        evaluation_seconds={r["evaluation_id"]: cost(r) for r in rows},
        E1_priority_step="E1 completed; no competing E1 acquisition scheduled",
        method="measured maximum; random/ten-candidate requests count twice; overhead retained",
    )
    plan.update(
        evaluations=rows,
        evaluation_count=len(rows),
        budget=budget,
        counts_by_comparison={
            k: sum(r["comparison"] == k for r in rows) for k in {r["comparison"] for r in rows}
        },
    )
    plan["acquisition_jobs"] = e2_runner.jobs(plan)  # one evaluation per immutable sub-bundle
    plan["bundle_count"] = len(plan["acquisition_jobs"])
    cells = e2_plan.cell_layouts(draft, records)
    return dict(
        scope=SCOPE,
        run_prefix=run_prefix,
        schema_version=1,
        config=resolved,
        draft=draft,
        records=records,
        cells=cells,
        plan=plan,
        requests=bridge.materialize(plan, cells, records),
        controls=dict(
            reproduction=True,
            branch_match=True,
            candidate_sensitivity=report["candidate_sensitivity"]["chosen_layer"] is not None,
        ),
        **{"GE-1": ge1},
        research_result=True,
        model=report["model"],
        seed=resolved["seed"],
        gpu_environment=report["gpu_environment"],
        limits=pf.LIMITS,
        decoding=pf.DECODING,
        preflight_sha256=st.digest(report),
    )


def validate(payload):
    e2_runner.base_id(payload["run_prefix"], {"scope": SCOPE})
    if (
        payload["scope"] != SCOPE
        or payload["limits"] != pf.LIMITS
        or payload["decoding"] != pf.DECODING
        or (
            not payload["research_result"]
            or payload["config"]["resources"]["maximum_gpu_hours"] != 16
            or payload["config"]["resources"]["latest_scoring_start"] != "2027-01-02"
        )
    ):
        raise ValueError("main scope/limits/decoding differ")
    if payload["plan"]["preview"] or not payload["plan"]["budget"]["fits"]:
        raise PermissionError("unresolved layer or budget")
    if not all(payload["GE-1"].get(k) is True for k in ("G1", "G3", "dev_complete", "G5_decided")):
        raise PermissionError("GE-1 not met")
    if not all(
        payload["config"]["approvals"].get(k)
        for k in ("blind_audit_and_review", "e2_specification")
    ):
        raise PermissionError("conditions/specification not approved")
    if e2_plan.cell_layouts(payload["draft"], payload["records"]) != payload["cells"]:
        raise ValueError("frozen cell layouts differ")
    requests = bridge.materialize(payload["plan"], payload["cells"], payload["records"])
    if requests != payload["requests"]:
        raise ValueError("frozen requests differ")
    planned = e2_runner.jobs(payload["plan"])
    for kind in ("clean", "patched"):
        ids = [eid for j in planned if j["kind"] == kind for eid in j["ids"]]
        if len(ids) != len(set(ids)) or set(ids) != set(requests[kind]):
            raise ValueError("job coverage differs")
    kinds = [j["kind"] for j in planned]
    if kinds != sorted(kinds, key=lambda k: k != "clean"):
        raise ValueError("baselines must all precede interventions")
    rows = {r["evaluation_id"]: r for r in payload["plan"]["evaluations"]}
    flags = [rows[eid]["primary"] for j in planned if j["kind"] == "patched" for eid in j["ids"]]
    if flags != sorted(flags, reverse=True):
        raise ValueError("primary evaluations must precede secondary")
    pf.validate_model_spec(payload["model"])


def load(root, path):
    payload = json.loads(allowed_path(root, path).read_text())
    validate(payload)
    for ref, checksum in payload["source_sha256"].items():
        if sha256_file(allowed_path(root, ref)) != checksum:
            raise ValueError("source checksum differs")
    checked = e2_preflight_review.inspect(
        allowed_path(root, payload["preflight_root"]), payload["preflight_report"]
    )
    if st.digest(checked["report"]) != payload["preflight_sha256"]:
        raise ValueError("preflight changed after planning")
    return payload


def freeze(root, payload_path, environment_lock, output):
    payload = load(root, payload_path)
    record = dict(
        scope=SCOPE,
        git_commit=clean_commit(root),
        payload_sha256=st.digest(payload),
        environment=st.environment(),
        environment_lock=str(environment_lock),
        environment_lock_sha256=sha256_file(allowed_path(root, environment_lock)),
        research_execution_authorized=False,
    )
    path = allowed_path(root, output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(canonical_json_bytes(record))
    return path


def identity(root, payload_path, frozen_path):
    payload = load(root, payload_path)
    frozen = json.loads(allowed_path(root, frozen_path).read_text())
    if (
        frozen["scope"] != SCOPE
        or frozen["git_commit"] != clean_commit(root)
        or (
            frozen["payload_sha256"] != st.digest(payload)
            or frozen["environment"] != st.environment()
            or frozen["environment_lock_sha256"]
            != sha256_file(allowed_path(root, frozen["environment_lock"]))
        )
    ):
        raise ValueError("runtime commit/payload/environment/lock differs")
    return payload, dict(
        git_commit=frozen["git_commit"],
        payload_sha256=st.digest(payload),
        runtime_freeze_sha256=sha256_file(allowed_path(root, frozen_path)),
    )


def approval(root, path, expected):
    record = json.loads(allowed_path(root, path).read_text())
    if (
        record.get("scope") != SCOPE
        or record.get("approved") is not True
        or any(record.get(k) != v for k, v in expected.items())
    ):
        raise PermissionError("explicit approval of this exact main runtime required")
    proof = record["evidence"]
    if not proof.get("url") or sha256_file(allowed_path(root, proof["path"])) != proof["sha256"]:
        raise PermissionError("approval evidence missing or changed")
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("prepare", "freeze", "status", "capture", "analyze"))
    for name in (
        "config",
        "preflight-root",
        "preflight-report",
        "ge1",
        "payload",
        "environment-lock",
        "freeze",
        "output",
        "approval",
        "retry-diagnoses",
    ):
        p.add_argument("--" + name, type=Path)
    p.add_argument("--run-prefix")
    p.add_argument("--lock", type=Path, default=LOCK)
    p.add_argument("--execute-gpu", action="store_true")
    args, root = p.parse_args(), Path.cwd()
    if args.action == "prepare":
        evidence_root = allowed_path(root, args.preflight_root or Path("."))
        checked = e2_preflight_review.inspect(evidence_root, args.preflight_report)
        config = load_yaml(allowed_path(root, args.config))
        draft, records = e2_plan.load_records(config)
        ge1 = json.loads(allowed_path(root, args.ge1).read_text())
        if not ge1["evidence_sha256"]:
            raise ValueError("GE-1 evidence required")
        sources = {
            str(args.config): sha256_file(root / args.config),
            str(args.ge1): sha256_file(root / args.ge1),
            str((evidence_root / args.preflight_report).relative_to(root)): sha256_file(
                evidence_root / args.preflight_report
            ),
        }
        for ref, checksum in ge1["evidence_sha256"].items():
            if sha256_file(allowed_path(root, ref)) != checksum:
                raise ValueError("GE-1 evidence differs")
            sources[ref] = checksum
        for value in config["references"].values():
            path = allowed_path(root, config_reference(args.config, value))
            sources[str(path.relative_to(root))] = sha256_file(path)
        declared = json.loads(
            allowed_path(
                root, config_reference(args.config, config["references"]["draft"])
            ).read_text()
        )
        if draft != declared:
            raise ValueError("generated draft differs from approved fixed conditions")
        payload = prepare(
            config, draft, records, checked["report"], ge1["checks"], run_prefix=args.run_prefix
        )
        payload.update(
            source_sha256=sources,
            preflight_root=str(evidence_root.relative_to(root)),
            preflight_report=str(args.preflight_report),
        )
        validate(payload)
        out = allowed_path(root, args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("xb") as f:
            f.write(canonical_json_bytes(payload))
        print(json.dumps(payload["plan"]["budget"]))
        return
    if args.action == "freeze":
        print(freeze(root, args.payload, args.environment_lock, args.output))
        return
    if args.action == "capture" and (not args.execute_gpu or args.approval is None):
        raise PermissionError("capture requires explicit approval receipt and --execute-gpu")
    payload, expected = identity(root, args.payload, args.freeze)
    if args.run_prefix is not None and args.run_prefix != payload["run_prefix"]:
        raise ValueError("run prefix differs from the approved frozen payload")
    args.run_prefix = payload["run_prefix"]
    artifacts = root / "artifacts"
    if args.action == "capture":
        approval(root, args.approval, expected)
        if args.lock != LOCK:
            raise ValueError("shared project GPU lock required")
        diagnoses = (
            json.loads(allowed_path(root, args.retry_diagnoses).read_text())
            if args.retry_diagnoses
            else None
        )
        with (
            gpu_lock(LOCK, f"#13 {args.run_prefix}"),
            pf.ap.limited_cast_warning(),
            st.graceful_stop() as stopping,
        ):
            pf.require_zero_swap(pf.ap.host_resources())
            result = e2_runner.collect(
                artifacts,
                args.run_prefix,
                payload,
                lambda: e2_runner.SpanBackend(
                    payload["model"], payload["seed"], payload["gpu_environment"]
                ),
                st.Budget(LOCK.parent / "e2-main-budget-20261214-sessions"),
                identity=expected,
                retry_diagnoses=diagnoses,
                stop_requested=stopping,
                watchdog=st.Watchdog(artifacts, args.run_prefix),
            )
        print(json.dumps(result))
        return
    if args.action == "status":
        states, history = e2_runner.attempts(
            artifacts, args.run_prefix, e2_runner.jobs(payload["plan"]), expected
        )
        clean, patched, _ = e2_runner.saved(states, payload["requests"])
        print(
            json.dumps(
                dict(
                    completed_baselines=len(clean),
                    completed_evaluations=len(patched),
                    retained_attempts=len(history),
                )
            )
        )
        return
    output = root / "artifacts/processed/runs" / (args.run_prefix + "-analysis")
    if output.exists():
        raise FileExistsError("the one immutable analysis already exists")
    with gpu_lock(LOCK, "#13 CPU analysis; refuse concurrent capture"):
        if output.exists():
            raise FileExistsError("the one immutable analysis already exists")
        charged_seconds = st.Budget(LOCK.parent / "e2-main-budget-20261214-sessions").usage()
        report = e2_runner.report(artifacts, args.run_prefix, payload, expected)
        report["provenance"]["charged_gpu_seconds"] = charged_seconds
        files = {
            "analysis.json": canonical_json_bytes(report),
            "tables.md": e2_report.tables_markdown(report).encode(),
            "resolved-payload.json": canonical_json_bytes(payload),
        }
        if any(r["comparison"] == "swap" for r in report["effects"]):
            with tempfile.TemporaryDirectory(prefix="e2-figure-") as tmp:
                figure = Path(tmp) / "overview.png"
                e2_report.overview_figure(report, figure)
                files["overview.png"] = figure.read_bytes()
        from goal_takeover.phase2.position_sweep_capture import write_bundle

        print(write_bundle(root / "artifacts/processed", output.name, files))
