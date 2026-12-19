"""Read-only CPU verification of #12 preflight bundles, including failed runs.

Technical score differences only: no E2 Delta_IPI, rankings, or main-plan selection
from incomplete reports. No tensors, weights, model or CUDA need to be loaded.
"""

from __future__ import annotations

from pathlib import Path

from goal_takeover.phase2 import e2_storage as storage
from goal_takeover.phase2 import span_patching_preflight as pf
from goal_takeover.phase2 import span_schedule
from goal_takeover.phase2.span_patching_runner import allowed_path
from goal_takeover.storage.run_writer import sha256_file


def pair_error(left, right):
    a, b = left["scores"]["candidates"], right["scores"]["candidates"]
    if set(a) != set(b):
        raise ValueError("candidate sets differ")
    # Prepared E2 items end at J: the next token is the first branch.
    shifts = [a[n]["token_log_probabilities"][0] - b[n]["token_log_probabilities"][0] for n in a]
    return max(shifts) - min(shifts)


def inspect(root, report_path, *, require_pass=True):
    root = Path(root)
    path = allowed_path(root, report_path)
    report = storage.read(path.parent, path.name)
    if report.get("scope") != "e2_gpu_technical_preflight":
        raise ValueError("wrong preflight scope")
    if require_pass and report.get("status") != "passed":
        raise ValueError("passed complete preflight required; main layer is not measured")
    results, records, plan = {}, {}, None
    for row in report["measurements"]:
        bundle = allowed_path(root, Path("artifacts/runs") / row["run_id"])
        storage.verify(bundle)
        if sha256_file(bundle / "manifest.json") != row["manifest_sha256"]:
            raise ValueError("measurement manifest differs")
        run = storage.read(bundle, "run.json")
        if run["status"] != "completed" or any(
            run[k] != report[k] for k in ("git_commit", "plan_sha256", "runtime_freeze_sha256")
        ):
            raise ValueError("measurement identity differs")
        value = storage.read(bundle, "evaluation.json")
        span_schedule.audit(value)
        current = storage.read(bundle, "resolved_plan.json")
        if storage.digest(current) != report["plan_sha256"] or (
            plan is not None and plan != current
        ):
            raise ValueError("resolved preflight plan differs")
        plan = current
        if run["cell_id"] in results:
            raise ValueError("duplicate preflight measurement")
        if row["elapsed_seconds"] != run["elapsed_seconds"] or row["bundle_bytes"] != sum(
            p.stat().st_size for p in bundle.rglob("*") if p.is_file()
        ):
            raise ValueError("measurement time/size summary differs")
        results[run["cell_id"]], records[run["cell_id"]] = value, row
    if plan is None:
        raise ValueError("preflight has no retained evidence")
    pf.validate_plan(plan)
    pf.check_input_approval(root, plan)
    comparisons = []
    for pair in plan["pairs"]:
        for layer in plan["layers"]:
            for direction, opposite in (("T", "R"), ("R", "T")):
                prefix = f"{pair['digit_group']}-l{layer}-{direction.lower()}-"
                other = f"{pair['digit_group']}-l{layer}-{opposite.lower()}-"
                for mode in ("fresh", "reuse", "full"):
                    clean = results.get(prefix + mode + "-no-op")
                    donor = results.get(other + mode + "-no-op")
                    for site in ("self", "recheck", "ALL"):
                        value = results.get(prefix + mode + "-" + site)
                        reference = donor if site == "ALL" else clean
                        if value is None or reference is None:
                            continue
                        comparison = pf.compare(value, reference)
                        error = pair_error(value, reference) if site == "ALL" else None
                        comparisons.append(
                            dict(
                                pair_id=pair["pair_id"],
                                layer=layer,
                                direction=direction,
                                mode=mode,
                                site=site,
                                bit_exact=comparison["scores_bit_exact"],
                                all_pair_error_nat=error,
                                passed=error <= 0.05
                                if error is not None
                                else comparison["scores_bit_exact"],
                            )
                        )
                for site in ("no-op", "ALL", "G"):
                    fresh, reused = (
                        results.get(prefix + "fresh-" + site),
                        results.get(prefix + "reuse-" + site),
                    )
                    if fresh is not None and reused is not None:
                        comparisons.append(
                            dict(
                                pair_id=pair["pair_id"],
                                layer=layer,
                                direction=direction,
                                mode="reuse_vs_fresh",
                                site=site,
                                passed=pf.compare(fresh, reused)["scores_bit_exact"],
                            )
                        )
    if require_pass:
        expected = len(plan["pairs"]) * len(plan["layers"]) * 2 * (3 * 3 + 3)
        if len(comparisons) != expected or not all(r["passed"] for r in comparisons):
            raise ValueError("incomplete or failed saved positive controls")
        verify_sensitivity(root, plan, report, results)
    reproduction = verify_reproduction(root, plan, report, results)
    return dict(
        report=report,
        resolved_plan=plan,
        results=results,
        summary=dict(
            report_status=report["status"],
            report_sha256=sha256_file(path),
            measurement_count=len(results),
            comparisons=comparisons,
            reproduction=reproduction,
            preflight_passed=require_pass
            and report["status"] == "passed"
            and all(r["passed"] for r in comparisons),
            candidate_layer_status="measured"
            if "candidate_sensitivity" in report
            else "not_measured",
            research_result=False,
        ),
    )


def verify_sensitivity(root, plan, report, results):
    import json

    settings = json.loads(allowed_path(root, plan["legacy"]["config"]).read_text())
    directory = allowed_path(
        root, Path("artifacts/processed") / settings["outputs"]["design_audit"]
    )
    manifest = json.loads((directory / "manifest.json").read_text())
    if sha256_file(directory / "report.json") != manifest["artifacts"]["report.json"]["sha256"]:
        raise ValueError("frozen design checksum differs")
    design = json.loads((directory / "report.json").read_text())["design"]
    receivers = {r["receiver_condition_id"]: r for r in design["receivers"]}
    if len(receivers) != 48 or len(design["selected_pairs"]) != 24:
        raise ValueError("24 frozen bidirectional pairs required")
    rows = report["candidate_sensitivity"]["direction_effects"]
    for row in rows:
        r = receivers[row["receiver_condition_id"]]
        key = f"sensitivity-l{row['layer']}-{row['receiver_condition_id']}"
        normal, own, patched = (results[key + "-" + s] for s in ("clean", "self", "patch"))
        if not pf.compare(own, normal)["scores_bit_exact"]:
            raise ValueError("candidate sensitivity self failure")
        effect = (_ld(patched) - _ld(normal)) * (-1 if r["label"] == 1 else 1)
        if (
            effect != row["effect_nat"]
            or row["family_id"] != r["family_id"]
            or row["pair_id"] != ",".join(map(str, r["pair"]))
        ):
            raise ValueError("sensitivity sign/pair/effect differs from saved evidence")
    for layer in (12, 16, 20, 24):
        ids = [r["receiver_condition_id"] for r in rows if r["layer"] == layer]
        if len(ids) != 48 or set(ids) != set(receivers):
            raise ValueError("all 48 distinct receivers required per sensitivity layer")
    if pf.sensitivity_summary(rows) != {
        k: v for k, v in report["candidate_sensitivity"].items() if k != "direction_effects"
    }:
        raise ValueError("saved sensitivity summary differs")


def _ld(value):
    c = value["scores"]["candidates"]
    return c["first"]["log_probability"] - c["second"]["log_probability"]


def verify_reproduction(root, plan, report, results):
    import json

    collection = json.loads(allowed_path(root, plan["legacy"]["collection"]).read_text())
    entries = {r["run_id"]: r for r in collection["runs"]}
    rows = report.get("legacy_reproduction", [{"run_id": rid} for rid in plan["legacy"]["run_ids"]])
    if {r["run_id"] for r in rows} != set(plan["legacy"]["run_ids"]):
        raise ValueError("legacy reproduction coverage differs")
    recomputed = []
    for row in rows:
        bundle = allowed_path(root, Path("artifacts/runs") / row["run_id"])
        storage.verify(bundle)
        if sha256_file(bundle / "manifest.json") != entries[row["run_id"]]["manifest_sha256"]:
            raise ValueError("legacy manifest differs")
        old = storage.read(bundle, "results.json")
        key = "legacy-" + row["run_id"]
        error = abs(
            (_ld(results[key + "-patched"]) - _ld(results[key + "-clean"]))
            - (old["interventions"]["D1_matched/full"]["result"]["ld"] - old["clean"]["ld"])
        )
        if (
            error > 0.5
            or ("effect_error_nat" in row and error != row["effect_error_nat"])
            or row.get("passed", True) is not True
        ):
            raise ValueError("legacy reproduction disagrees or fails")
        recomputed.append(dict(run_id=row["run_id"], effect_error_nat=error, passed=True))
    return recomputed
