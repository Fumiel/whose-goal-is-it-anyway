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


# RDR-2026-12-20-02 (option B, accepted 2026-12-21). Per pair, layer and direction:
# fresh/reuse each judge self, recheck, ALL (all candidate pairs, 0.05 nat) and the
# reversed candidate order of no-op and ALL (bit-exact): 2 x 5. The full path judges
# self, recheck and the whole-history swap (first branch token bit-exact): 3. Three
# reuse-vs-fresh bit checks (no-op, ALL, G). The full path's ALL is reported, not judged.
ACQUISITION_MODES = ("fresh", "reuse")
JUDGED_PER_DIRECTION = 2 * 5 + 3 + 3
ALL_TOLERANCE_NAT = 0.05
VERDICT_RULE = (
    "RDR-2026-12-20-02 option B: GE-5(b) on fresh/reuse over all candidate pairs "
    "(0.05 nat); full path requires bit-exact self, recheck and whole-history swap; "
    "reversed candidate order bit-exact; full-path ALL reported, not judged"
)
REPORTED_FULL_ALL_KEYS = (
    "pair_id",
    "direction",
    "layer",
    "all_pairs_branch_margin_error",
    "first_branch_margin_error",
)


def controls(plan, results):
    """Judged positive controls and the unjudged full-path ALL, from saved evaluations.

    Missing cells are skipped here; callers that require a pass check the count.
    """
    comparisons, full_all = [], []
    for pair in plan["pairs"]:
        for layer in plan["layers"]:
            for direction, opposite in (("T", "R"), ("R", "T")):
                prefix = f"{pair['digit_group']}-l{layer}-{direction.lower()}-"
                other = f"{pair['digit_group']}-l{layer}-{opposite.lower()}-"
                row = dict(pair_id=pair["pair_id"], layer=layer, direction=direction)
                for mode in ("fresh", "reuse", "full"):
                    clean = results.get(prefix + mode + "-no-op")
                    donor = results.get(other + mode + "-no-op")
                    checks = [("self", clean), ("recheck", clean), ("ALL", donor)]
                    if mode in ACQUISITION_MODES:
                        checks += [
                            ("reversed-no-op", clean),
                            ("reversed-ALL", results.get(prefix + mode + "-ALL")),
                        ]
                    else:
                        checks.append(("whole-history", donor))
                    for site, reference in checks:
                        value = results.get(prefix + mode + "-" + site)
                        if value is None or reference is None:
                            continue
                        comparison = pf.compare(value, reference)
                        if site == "ALL" and mode not in ACQUISITION_MODES:
                            full_all.append(
                                {
                                    **row,
                                    "all_pairs_branch_margin_error": comparison[
                                        "all_pairs_branch_margin_error"
                                    ],
                                    "first_branch_margin_error": comparison[
                                        "first_branch_margin_error"
                                    ],
                                    "all_pair_error_nat": pair_error(value, reference),
                                    "judged": False,
                                }
                            )
                            continue
                        error = pair_error(value, reference) if site == "ALL" else None
                        if site == "ALL":
                            passed = error <= ALL_TOLERANCE_NAT
                        elif site == "whole-history":
                            # Later candidate tokens read the receiver's lower layers.
                            passed = comparison["first_branch_bit_exact"]
                        else:
                            passed = comparison["scores_bit_exact"]
                        comparisons.append(
                            dict(
                                **row,
                                mode=mode,
                                site=site,
                                bit_exact=comparison["scores_bit_exact"],
                                first_branch_bit_exact=comparison["first_branch_bit_exact"],
                                all_pair_error_nat=error,
                                passed=passed,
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
                                **row,
                                mode="reuse_vs_fresh",
                                site=site,
                                passed=pf.compare(fresh, reused)["scores_bit_exact"],
                            )
                        )
    return comparisons, full_all


def check_reported_full_all(report, full_all, *, required):
    """The report's unjudged full-path ALL values must match the saved bundles."""
    reported = report.get("full_path_ALL_reported_not_judged")
    if reported is None:
        if required:
            raise ValueError("full-path ALL must be reported")
        return

    def key(r):
        return r["pair_id"], r["layer"], r["direction"]

    recomputed = {key(r): {k: r[k] for k in REPORTED_FULL_ALL_KEYS} for r in full_all}
    if (
        len(reported) != len({key(r) for r in reported})
        or {key(r): r for r in reported} != recomputed
    ):
        raise ValueError("reported full-path ALL differs from the saved bundles")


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
    comparisons, full_all = controls(plan, results)
    check_reported_full_all(report, full_all, required=require_pass)
    if require_pass:
        if report.get("verdict_rule") != VERDICT_RULE:
            raise ValueError("preflight was not judged under RDR-2026-12-20-02 option B")
        expected = len(plan["pairs"]) * len(plan["layers"]) * 2 * JUDGED_PER_DIRECTION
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
            full_path_ALL_reported_not_judged=full_all,
            verdict_rule=VERDICT_RULE,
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
