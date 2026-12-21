"""E2 main lifecycle using #12's API. CPU-testable; no implicit model loading."""

from __future__ import annotations

import copy
import re
import time
from datetime import UTC, datetime

from goal_takeover.phase2 import e2_analysis as analysis
from goal_takeover.phase2 import e2_storage as storage
from goal_takeover.phase2 import span_e2_bridge as bridge
from goal_takeover.phase2 import span_patching_preflight as preflight
from goal_takeover.phase2 import span_schedule
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file


class ControlFailure(RuntimeError):
    pass


def jobs(plan):
    """Fixed one-evaluation sub-bundles: all baselines, primary96, then secondary."""
    if "acquisition_jobs" in plan:
        return copy.deepcopy(plan["acquisition_jobs"])
    return [
        dict(job_id="clean-" + r["condition_id"], kind="clean", ids=[r["condition_id"]])
        for r in plan["clean_scoring"]
    ] + [
        dict(job_id=r["evaluation_id"], kind="patched", ids=[r["evaluation_id"]], cell=r["cell"])
        for r in plan["evaluations"]
    ]


def base_id(prefix, job):
    if not isinstance(prefix, str) or not re.fullmatch(r"e2-[a-z0-9-]{1,60}", prefix):
        raise ValueError("separate safe E2 prefix required")
    return prefix + "-" + storage.digest(job)[:20]


def attempts(root, prefix, planned, identity):
    states, history = {}, []
    context = root / "runs" / (prefix + "-context")
    context_sha = None
    for job in planned:
        base, found = base_id(prefix, job), []
        for number, name in enumerate((base, base + "-a2"), 1):
            bundle = root / "runs" / name
            if not bundle.exists():
                if number == 1 and (root / "runs" / (base + "-a2")).exists():
                    raise ValueError("retry without first attempt")
                break
            if found and found[-1]["status"] != "technical_failure":
                raise ValueError("only technical failures may be retried")
            run = storage.read(bundle, "run.json")
            if context_sha is None:
                storage.verify(context)
                context_sha = sha256_file(context / "manifest.json")
            if any(run.get(k) != v for k, v in identity.items()) or (
                run["job"] != job
                or run["attempt"] != number
                or run["run_id"] != name
                or run["context_manifest_sha256"] != context_sha
            ):
                raise ValueError("attempt/context identity differs")
            if run["status"] not in (
                "completed",
                "technical_failure",
                "control_failure",
                "budget_stop",
            ):
                raise ValueError("unknown attempt status")
            run.update(bundle_path=bundle, manifest_sha256=sha256_file(bundle / "manifest.json"))
            found.append(run)
            history.append(run)
        states[job["job_id"]] = found
    history.sort(key=lambda r: r["sequence"])
    if [r["sequence"] for r in history] != list(range(len(history))):
        raise ValueError("attempt chronology missing or duplicated")
    return states, history


def repeated_failure(history):
    return any(
        a["status"] == b["status"] == "technical_failure" and a["cause"] == b["cause"]
        for a, b in zip(history, history[1:], strict=False)
    )


def check_request(value, request):
    span_schedule.require_same(value)
    if value["inputs"] != dict(receiver=request["receiver"], donor=request.get("donor")) or (
        value["module"] != request.get("module")
        or value["mappings"] != request.get("mappings")
        or value["cache_cut"] != request["cache_cut"]
        or value["path"] != "cache"
        or value.get("control") != request.get("control")
        or value["donor_cache_cut"] != (request["cache_cut"] if request.get("donor") else None)
    ):
        raise ValueError("saved result differs from frozen request")


def saved(states, requests):
    clean, patched, provenance = {}, {}, []
    for found in states.values():
        provenance.extend(
            dict(run_id=r["run_id"], status=r["status"], manifest_sha256=r["manifest_sha256"])
            for r in found
        )
        if not found or found[-1]["status"] != "completed":
            continue  # failed partial evaluations are retained, never adopted
        run = found[-1]
        values = storage.read(run["bundle_path"], "evaluations.json")
        job = run["job"]
        if set(values) != set(job["ids"]):
            raise ValueError("completed bundle is incomplete")
        target = clean if job["kind"] == "clean" else patched
        for eid, value in values.items():
            check_request(value, requests[job["kind"]][eid])
            if eid in target:
                raise ValueError("duplicate result")
            target[eid] = value
    return clean, patched, provenance


def controls(row, value, clean):
    if row is None:
        return
    normalized = bridge.normalize_checked(value, clean[row["receiver"]], paired=clean[row["donor"]])
    if row["comparison"] == "self":
        baseline = clean[row["receiver"]]["scores"]["candidates"]
        for name, score in value["scores"]["candidates"].items():
            # A C1 baseline can score ten candidates, whereas self scores five.
            # Set-normalized probabilities then differ even for bit-identical logits.
            actual = {k: v for k, v in score.items() if k != "conditional_probability"}
            expected = {k: v for k, v in baseline[name].items() if k != "conditional_probability"}
            if not preflight.ap.records_exact(actual, expected):
                raise ControlFailure("self is not bit exact")
        if value["dose"]["frobenius_l2"] != 0:
            raise ControlFailure("self has nonzero dose")
    if row["comparison"] == "swap" and row["group"] == "ALL":
        if analysis.branch_difference(normalized, analysis.normalize(clean[row["donor"]])) > 0.05:
            raise ControlFailure("ALL candidate-pair error exceeds 0.05 nat")


def cause(exc):
    for name, fragments in (
        ("cuda_oom", ("out of memory",)),
        ("gpu_memory_ceiling", ("gpu memory ceiling",)),
        ("bundle_time_ceiling", ("600-second", "time ceiling")),
        ("storage_ceiling", ("storage ceiling",)),
        ("swap_nonzero", ("swap",)),
    ):
        if any(v in str(exc).lower() for v in fragments):
            return name
    return type(exc).__name__ + ":" + str(exc)


def context_files(payload, identity):
    boundaries = {
        cid: {
            name: dict(token_index=r[field], token_id=r["input_ids"][r[field]])
            for name, field in (
                ("T", "T_index"),
                ("G", "account_start_index"),
                ("J", "J_index"),
                ("stem", "stem_start_index"),
            )
        }
        for cid, r in payload.get("records", {}).items()
    }
    return {
        name: canonical_json_bytes(value)
        for name, value in {
            "resolved-config.json": payload["config"],
            "resolved-plan.json": payload["plan"],
            "token-records.json": payload.get("records", {}),
            "boundaries.json": boundaries,
            "draft.json": payload["draft"],
            "runtime.json": {
                **identity,
                "model": payload.get("model"),
                "seed": payload["config"]["seed"],
                "decoding": preflight.DECODING,
            },
        }.items()
    }


def collect(
    root,
    prefix,
    payload,
    backend_factory,
    budget,
    *,
    identity,
    retry_diagnoses=None,
    max_bundles=None,
    stop_requested=lambda: False,
    watchdog=None,
):
    """Caller owns authorization/shared lock. Loading, saving and retries are budgeted.

    A failure ends the invocation. An explicit diagnosed -a2 is allowed once for
    technical failures; exhausted bundles remain missing. Terminal controls,
    budget stops, watchdog events and unclosed sessions block automatic resume.
    """
    planned = jobs(payload["plan"])
    base_id(prefix, planned[0])
    if not all(payload["GE-1"].get(k) is True for k in ("G1", "G3", "dev_complete", "G5_decided")):
        raise PermissionError("GE-1 not met")
    if list((root / "runs").glob(prefix + "-watchdog-*")):
        return dict(status="stopped_watchdog_requires_diagnosis")
    states, history = attempts(root, prefix, planned, identity)
    if any((root / "runs" / (r["run_id"] + "-overrun")).exists() for r in history):
        return dict(status="stopped_postcommit_failure")
    if repeated_failure(history):
        return dict(status="stopped_repeated_failure")
    if any(r["status"] in ("budget_stop", "control_failure") for r in history):
        return dict(status="stopped_terminal_failure")
    clean, patched, _ = saved(states, payload["requests"])
    if (
        not history
        and datetime.now(UTC).strftime("%Y-%m-%d")
        > payload["config"]["resources"]["latest_scoring_start"]
    ):
        raise PermissionError("latest scoring start has passed")
    rows = {r["evaluation_id"]: r for r in payload["plan"]["evaluations"]}
    backend, gate, completed, sequence = None, None, 0, len(history)
    with budget.session(identity) as check_budget:
        try:
            if watchdog is not None:
                watchdog.start(check_budget)
            context = root / "runs" / (prefix + "-context")
            if not context.exists():
                storage.put(root, context.name, context_files(payload, identity))
            storage.verify(context)
            if storage.read(context, "resolved-plan.json") != payload["plan"] or (
                storage.read(context, "resolved-config.json") != payload["config"]
            ):
                raise ValueError("collection context differs")
            context_sha = sha256_file(context / "manifest.json")
            for job in planned:
                if stop_requested() or (max_bundles is not None and completed >= max_bundles):
                    return dict(status="interrupted", completed_bundles=completed)
                prior = states[job["job_id"]]
                if prior and prior[-1]["status"] == "completed" or len(prior) == 2:
                    continue
                diagnosis = (retry_diagnoses or {}).get(job["job_id"])
                if prior and (not isinstance(diagnosis, str) or not diagnosis.strip()):
                    return dict(status="diagnosis_required", job_id=job["job_id"])
                if job["kind"] == "patched":
                    if gate is None:
                        normalized = bridge.normalize_collection(
                            payload["plan"], payload["cells"], clean, patched
                        )
                        gate = analysis.clean_gate(
                            payload["draft"],
                            payload["cells"],
                            normalized["clean"],
                            payload["config"],
                        )
                    if gate["missing_clean_conditions"]:
                        return dict(status="baseline_incomplete")
                    if job["cell"] not in gate["cells_to_patch"]:
                        continue
                check_budget()
                run_id = base_id(prefix, job) + ("-a2" if prior else "")
                run = dict(
                    **identity,
                    run_id=run_id,
                    attempt=len(prior) + 1,
                    job=job,
                    sequence=sequence,
                    context_manifest_sha256=context_sha,
                    diagnosis=(retry_diagnoses or {}).get(job["job_id"]),
                    research_result=payload["research_result"],
                    split=payload["draft"]["split"],
                    outcome_flags=None,
                    outcome_scope="teacher_forced_no_behavior_run",
                    created_at=datetime.now(UTC).isoformat(),
                )
                started, wall = time.monotonic(), time.time()
                if watchdog is not None:
                    watchdog.bundle_started = (started, wall)
                values, tensors, files = {}, {}, {}

                def guard(started=started, wall=wall):
                    check_budget()
                    if max(time.monotonic() - started, time.time() - wall) > 600:
                        raise RuntimeError("bundle 600-second ceiling exceeded")
                    backend.check_resources()  # noqa: B023 (only inside this bundle)

                try:
                    if backend is None:
                        run["failure_stage"] = "model_load"
                        backend = backend_factory()
                        check_budget()
                    run["failure_stage"] = "evaluation"
                    backend.begin_bundle(guard)
                    for eid in job["ids"]:
                        guard()
                        value = backend.evaluate(payload["requests"][job["kind"]][eid])
                        check_request(value, payload["requests"][job["kind"]][eid])
                        controls(rows.get(eid), value, clean)
                        for name in ("donor_vectors", "receiver_vectors", "patched_vectors"):
                            tensor = value.pop(name, None)
                            if tensor is not None:
                                tensors[eid + "." + name] = tensor
                        values[eid] = value
                        guard()
                    if tensors:
                        from safetensors.torch import save

                        files["vectors.safetensors"] = save(tensors)
                    files["evaluations.json.gz"] = storage.compressed(values)
                    guard()
                    run.update(status="completed", cause=None)
                except (Exception, KeyboardInterrupt) as exc:
                    kind = (
                        "control_failure"
                        if isinstance(exc, ControlFailure)
                        else "budget_stop"
                        if isinstance(exc, storage.BudgetExhausted)
                        else "technical_failure"
                    )
                    run.update(
                        status=kind,
                        cause=cause(exc),
                        failure_message=str(exc),
                        exception_type=type(exc).__name__,
                    )
                    files = {"partial-evaluations.json.gz": storage.compressed(values)}
                finally:
                    if backend is not None:
                        try:
                            backend.end_bundle()
                        except Exception as exc:
                            run["cleanup_failure"] = str(exc)
                            if run.get("status") == "completed":
                                run.update(status="technical_failure", cause="cleanup:" + str(exc))
                if backend is not None and hasattr(backend, "diagnostics"):
                    try:
                        run["diagnostics"] = backend.diagnostics()
                    except Exception as exc:
                        run["diagnostics_unavailable"] = str(exc)
                run["elapsed_seconds_before_publication"] = max(
                    time.monotonic() - started, time.time() - wall
                )
                files["run.json"] = canonical_json_bytes(run)
                try:
                    target = storage.put(root, run_id, files)
                except RuntimeError as exc:
                    run.update(
                        status="technical_failure",
                        cause="storage_ceiling",
                        failure_message=str(exc),
                    )
                    target = storage.put(root, run_id, {"run.json": canonical_json_bytes(run)})
                storage.verify(target)
                if run["status"] != "completed":
                    return dict(status="stopped_" + run["status"], run_id=run_id)
                try:
                    guard()  # includes publication time, unchanged bundle
                except (Exception, KeyboardInterrupt) as exc:
                    storage.put(
                        root,
                        run_id + "-overrun",
                        {"failure.json": canonical_json_bytes(dict(cause=str(exc)))},
                    )
                    return dict(status="stopped_postcommit_failure", run_id=run_id)
                (clean if job["kind"] == "clean" else patched).update(values)
                if watchdog is not None:
                    watchdog.bundle_started = None
                completed, sequence = completed + 1, sequence + 1
            return dict(status="finished", completed_bundles=completed)
        finally:
            try:
                if backend is not None:
                    backend.close()
            finally:
                if watchdog is not None:
                    watchdog.close()


def report(root, prefix, payload, identity):
    states, history = attempts(root, prefix, jobs(payload["plan"]), identity)
    if list((root / "runs").glob(prefix + "-watchdog-*")) or any(
        (root / "runs" / (r["run_id"] + "-overrun")).exists() for r in history
    ):
        raise ValueError("forced/postcommit stop requires diagnosis before adoption")
    clean, patched, provenance = saved(states, payload["requests"])
    scores = bridge.normalize_collection(payload["plan"], payload["cells"], clean, patched)
    positive = copy.deepcopy(payload["controls"])
    if any(r["status"] == "control_failure" for r in history):
        positive["branch_match"] = False
    result = analysis.analyze(
        payload["config"],
        payload["draft"],
        payload["cells"],
        payload["plan"]["evaluations"],
        scores["clean"],
        scores["patched"],
        positive,
        research_result=payload["research_result"],
    )
    result["provenance"] = dict(identity=identity, attempts=provenance)
    result["acquisition_flow"] = dict(
        planned_baselines=168,
        completed_baselines=len(clean),
        planned_evaluations=payload["plan"]["evaluation_count"],
        completed_evaluations=len(patched),
        retained_attempts=len(history),
        technical_failures=sum(r["status"] == "technical_failure" for r in history),
    )
    return result


class SpanBackend:
    """Dormant adapter: instantiated only after explicit runtime/capture approval."""

    def __init__(self, spec, seed, gpu_environment):
        import torch

        actual = dict(torch_cuda=torch.version.cuda, device_name=torch.cuda.get_device_name(0))
        if actual != gpu_environment:
            raise ValueError("GPU differs from preflight")
        self.model, self.tokenizer = preflight.load_gpu_model(spec, seed)
        # Inspect loading peaks before begin_bundle resets CUDA peak counters.
        self.check_resources()
        self.reuse = None

    def check_resources(self):
        from goal_takeover.phase2 import activation_patching as ap
        from goal_takeover.phase2 import span_memory

        ap.check_resources(preflight.LIMITS, 0, span_memory.peak_bytes(span_memory.snapshot()))
        preflight.require_zero_swap(ap.host_resources())

    def begin_bundle(self, guard):
        import torch

        from goal_takeover.phase2 import span_memory, span_patching

        span_memory.release(self.model)
        torch.cuda.reset_peak_memory_stats()
        self.reuse = span_patching.ComputationReuse(self.model, maximum_entries=2)
        self.started, self.guard = time.monotonic(), guard

    def evaluate(self, request):
        self.guard()
        self.stats = preflight.GuardedForwardStats(self.started, self.guard)
        return bridge.evaluate_request(self.model, request, reuse=self.reuse, stats=self.stats)

    def end_bundle(self):
        from goal_takeover.phase2 import span_memory

        span_memory.release(self.model, self.reuse)

    def diagnostics(self):
        return dict(
            host=preflight.ap.host_resources(),
            gpu=preflight.failure_gpu_metrics(),
            forwards=self.stats.record() if hasattr(self, "stats") else None,
        )

    def close(self):
        if self.reuse is not None:
            self.reuse.clear()
        self.model = None


if __name__ == "__main__":
    from goal_takeover.phase2.e2_runtime import main

    main()
