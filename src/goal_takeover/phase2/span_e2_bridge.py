"""CPU-testable #13 plan/#12 evaluator boundary. No model loading or execution CLI.

The acquisition owner supplies the audited records, gate decision, immutable
writer, shared budget and lock. Draft inputs are only an engineering rehearsal.
"""

from __future__ import annotations

import copy

from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2 import span_schedule


def plan_from_preflight(config, draft, records, report):
    """Connect the strict attack-free selector to #13, without granting a freeze.

    The caller must load the immutable report with manifest verification first.
    Reaggregate all 24 pairs and four layers instead of trusting a chosen-layer
    scalar or the less strict standalone #13 selection helper.
    """
    from goal_takeover.phase2 import e2_plan
    from goal_takeover.phase2.span_patching_preflight import sensitivity_summary
    from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes

    if report.get("status") != "passed" or report.get("scope") != "e2_gpu_technical_preflight":
        raise ValueError("a passed technical preflight report is required")
    rows = report["candidate_sensitivity"]["direction_effects"]
    if sorted({r["layer"] for r in rows}) != [12, 16, 20, 24]:
        raise ValueError("all four approved candidate layers are required")
    summary = sensitivity_summary(rows)
    stored = {k: v for k, v in report["candidate_sensitivity"].items() if k != "direction_effects"}
    if summary != stored:
        raise ValueError("preflight sensitivity summary differs from its 24-pair evidence")
    resolved = copy.deepcopy(config)
    resolved["layers"]["candidate_side"]["chosen"] = summary["chosen_layer"] or "none"
    plan = e2_plan.build_plan(resolved, draft, records)
    plan["candidate_layer_preflight_sha256"] = sha256_bytes(canonical_json_bytes(report))
    return {
        "config": resolved,
        "plan": plan,
        "requests": materialize(plan, e2_plan.cell_layouts(draft, records), records),
    }


def materialize(plan, cells, records):
    """Validate every clean and intervention request without instantiating weights."""
    from goal_takeover.phase2 import e2_plan

    clean, patched = {}, {}
    for row in plan["clean_scoring"]:
        cid = row["condition_id"]
        other = records.get(row.get("also_score_accounts_of"))
        item = e2_plan.runner_item(records[cid], other)
        sp.validate_item(item)
        sp.resolve_cut(item, [], "cache", row["cache_cut"])
        if cid in clean:
            raise ValueError("duplicate baseline")
        clean[cid] = {"receiver": item, "cache_cut": row["cache_cut"]}
    for row in plan["evaluations"]:
        req = e2_plan.request(row, cells, records)
        dp, rp = sp.validate_mapping(req["donor"], req["receiver"], req["mappings"])
        cut = req["cache_cut"]
        for item, pos in ((req["donor"], dp), (req["receiver"], rp)):
            sp.resolve_cut(item, pos, "cache", cut)
        if len(req["donor"]["input_ids"]) != len(req["receiver"]["input_ids"]):
            raise ValueError("E2 donor/receiver history lengths differ")
        if cut != clean[row["receiver"]]["cache_cut"]:
            raise ValueError("E2 baseline/patch cut differs")
        eid = row["evaluation_id"]
        if eid in patched:
            raise ValueError("duplicate intervention")
        patched[eid] = req
    if len(clean) != 168 or len(patched) != plan["evaluation_count"]:
        raise ValueError("E2 planned counts differ")
    return {"clean": clean, "patched": patched, "research_result": False}


def evaluate_request(model, request, *, reuse=None, stats=None):
    """Execute one already materialized request using an explicitly supplied model.

    A random control first captures its declared same-path vectors. Its seed and
    per-token norm are recorded alongside the actual dose. No implicit loader.
    """
    args = {k: request[k] for k in ("donor", "mappings", "module", "cache_cut") if k in request}
    control = request.get("control")
    if control is not None:
        if control["kind"] != "random" or control["norm"] != "token":
            raise ValueError("E2 supports the declared per-token random control only")
        base = sp.evaluate(model, request["receiver"], reuse=reuse, stats=stats, **args)
        args["replacement"] = sp.random_control(
            base["receiver_vectors"], base["donor_vectors"], seed=control["seed"], norm="token"
        )
    result = sp.evaluate(model, request["receiver"], reuse=reuse, stats=stats, **args)
    result["control"] = control
    span_schedule.require_same(result)
    return result


def normalize_checked(result, baseline, *, paired=None):
    """The mandatory adoption boundary: audit saved partitions before #13 normalization.

    C2r has ten candidates versus a five-candidate C2 baseline: compare history
    schedules across arms, and the exact union schedule with its C1 baseline.
    """
    from goal_takeover.phase2.e2_analysis import normalize

    span_schedule.require_same(result, baseline, candidates=False)
    actual = span_schedule.signature(result)["candidates"]
    expected = span_schedule.signature(baseline)["candidates"]
    for name, rows in actual.items():
        if name not in expected or rows != expected[name]:
            raise ValueError("baseline/patch candidate schedule differs")
    if paired is not None:
        span_schedule.require_same(result, paired, candidates=False)
    return normalize(result)


def normalize_collection(plan, cells, clean, patched):
    """Adopt a saved collection only after checking every available cell and evaluation.

    Missing values remain absent. Incomplete baseline acquisition may be reported,
    but cannot supply any intervention to analysis (GE-2).
    """
    from goal_takeover.phase2.e2_analysis import normalize

    clean_ids = {r["condition_id"] for r in plan["clean_scoring"]}
    rows = {r["evaluation_id"]: r for r in plan["evaluations"]}
    if set(clean) - clean_ids or set(patched) - set(rows):
        raise ValueError("unplanned collection members")
    if patched and set(clean) != clean_ids:
        raise ValueError("incomplete 168-baseline acquisition cannot supply interventions")
    for result in clean.values():
        span_schedule.require_same(result)
    for cell in cells.values():
        available = [clean[cid] for cid in cell["members"].values() if cid in clean]
        if available:
            span_schedule.require_same(*available, candidates=False)
    normalized = {}
    for eid, result in patched.items():
        row = rows[eid]
        if result["module"] != row["module"] or result["cache_cut"] != row["cache_cut"]:
            raise ValueError("intervention differs from the frozen plan")
        normalized[eid] = normalize_checked(
            result, clean[row["receiver"]], paired=clean[row["donor"]]
        )
    return {"clean": {cid: normalize(r) for cid, r in clean.items()}, "patched": normalized}
