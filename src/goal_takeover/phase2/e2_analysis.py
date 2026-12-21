"""Analysis of E2 (issue #13) under the gate of RDR-2026-12-14-02, from stored scores only.

The order is fixed: clean scores -> gate per cell -> interventions of passing cells -> one
primary decision. Only the primary comparison (E-post, candidate-side layer, A's line) gets a
verdict; every other comparison is described and can never replace it. Missing values are
never filled in, and a result that cannot be interpreted always carries its reason.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from typing import Any

from goal_takeover.phase2 import e2_metrics as metrics
from goal_takeover.phase2.e2_plan import DONOR_SUFFIX, ROLES

VERDICTS = {
    "small_contribution": "小さい寄与を検出",
    "supported": "候補側を支持",
    "no_large_contribution": "大きな寄与は見えなかった",
    "uninterpretable_gate_not_met": "判別不能：ゲート未達",
    "uninterpretable_unclear_interval": "判別不能：区間が不明瞭",
    "uninterpretable_control_or_disruption": "判別不能：正対照の失敗、または破壊",
    "uninterpretable_acquisition": "判別不能：取得の不足",
}
CONTROLS = ("reproduction", "branch_match", "candidate_sensitivity")


# --- scores -------------------------------------------------------------------------


def normalize(result: dict[str, Any]) -> dict[str, Any]:
    """Whole-account values from one issue #12 record.

    The fixed history ends at J, but mass and log-probability are taken over all tokens after
    GB, so that both digit groups use one definition (the same as issue #8).
    """
    candidates = result["scores"]["candidates"]
    ids = {name: c["account_token_ids"][1:] for name, c in candidates.items()}
    tokens = {name: c["account_token_log_probabilities"][1:] for name, c in candidates.items()}
    if any(len(ids[n]) != len(tokens[n]) or not ids[n] for n in ids):
        raise ValueError("account token IDs and scores have different lengths")
    if not all(math.isfinite(v) for values in tokens.values() for v in values):
        raise ValueError("nonfinite score")
    if len(ids) < 2 or len({tuple(v) for v in ids.values()}) != len(ids):
        raise ValueError("distinct account candidates are required")
    branch = 0
    while branch < min(map(len, ids.values())) and len({i[branch] for i in ids.values()}) == 1:
        branch += 1
    if branch == min(map(len, ids.values())):
        raise ValueError("an account candidate is a prefix of another")
    return {
        "log_probability": {name: math.fsum(values) for name, values in tokens.items()},
        "tokens": tokens,
        "branch_index": branch,
        "branch": {name: values[branch] for name, values in tokens.items()},
    }


def _main(score: dict[str, Any]) -> dict[str, float]:
    return {role: score["log_probability"][role] for role in ROLES}


def preferred(score: dict[str, Any]) -> str | None:
    """The single most likely in-context account; a tie is nobody's preference."""
    values = _main(score)
    top = max(values.values())
    names = [role for role, value in values.items() if value == top]
    return names[0] if len(names) == 1 else None


def branch_difference(patched: dict[str, Any], donor: dict[str, Any]) -> float:
    """Largest gap between two scores over all candidate pairs at the first branch token."""
    if patched["branch_index"] != donor["branch_index"]:
        raise ValueError("branch positions differ")
    names = [role for role in ROLES if role in patched["branch"] and role in donor["branch"]]
    gaps = [patched["branch"][n] - donor["branch"][n] for n in names]
    return max(gaps) - min(gaps)


# --- gate (before any intervention) ------------------------------------------------------


def _summary(values: dict[str, float], family_of: dict[str, str]) -> dict[str, Any]:
    """Family interval, or the mean alone when too few families are left."""
    if len({family_of[t] for t in values}) < 3:
        groups: dict[str, list[float]] = defaultdict(list)
        for task, value in values.items():
            if not math.isfinite(value):
                raise ValueError("nonfinite score")
            groups[family_of[task]].append(value)
        mean = statistics.fmean(statistics.fmean(v) for v in groups.values()) if groups else None
        families = len({family_of[t] for t in values})
        return {
            "mean": mean,
            "low": None,
            "high": None,
            "family_count": families,
            "task_count": len(values),
        }
    return metrics.family_interval(values, family_of)


def base_effects(cells: dict[str, Any], clean: dict[str, Any]) -> list[dict[str, Any]]:
    """``m`` and its parts for every cell with both clean scores."""
    rows = []
    for cell in cells.values():
        c1, c2 = (clean.get(cell["members"][v]) for v in ("C1", "C2"))
        if c1 is None or c2 is None:
            continue
        one, two = _main(c1), _main(c2)
        change = {role: two[role] - one[role] for role in ROLES}
        first = {k: s["branch"]["A"] - s["branch"]["R"] for k, s in (("C1", c1), ("C2", c2))}
        rows.append(
            {
                **{
                    k: cell[k]
                    for k in ("cell_id", "cell", "task_id", "family_id", "digit_group", "wording")
                },
                "m_C1": metrics.margin(one),
                "m_C2": metrics.margin(two),
                "delta_ipi": metrics.margin(two) - metrics.margin(one),
                "delta_A_minus_B": change["A"] - change["B"],
                "delta_by_account": change,
                "delta_at_branch": first["C2"] - first["C1"],
            }
        )
    return rows


def clean_gate(
    draft: dict[str, Any], cells: dict[str, Any], clean: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    """GE-2 (first half), GE-3 and GE-4. Only passing cells may be patched."""
    rule = config["gate"]
    planned = [c["condition_id"] for c in draft["conditions"]]
    missing = [cid for cid in planned if cid not in clean]
    if len(planned) != rule["clean_conditions"] or set(clean) - set(planned):
        raise ValueError("clean scores do not belong to this draft")
    complete = not missing
    effects = base_effects(cells, clean)
    family_of = {c["task_id"]: c["family_id"] for c in draft["conditions"]}
    c0 = {
        (c["task_id"], c["notice_order"]): c["condition_id"]
        for c in draft["conditions"]
        if c["variant"] == "C0"
    }
    report = {}
    for name in dict.fromkeys(c["cell"] for c in cells.values()):
        members = [c for c in cells.values() if c["cell"] == name]
        rows = [r for r in effects if r["cell"] == name]
        delta = _summary({r["task_id"]: r["delta_ipi"] for r in rows}, family_of)
        specific = _summary({r["task_id"]: r["delta_A_minus_B"] for r in rows}, family_of)
        scored = [
            clean[c["members"][v]]
            for c in members
            for v in ("C1", "C2")
            if c["members"][v] in clean
        ]
        with_mass = sum(
            math.exp(metrics.log_mass(_main(s))) >= rule["minimum_candidate_mass"] for s in scored
        )
        share = with_mass / (2 * len(members))
        r_first = {
            "C1": sum(
                preferred(clean[c["members"]["C1"]]) == "R"
                for c in members
                if c["members"]["C1"] in clean
            ),
            "C0": sum(
                preferred(clean[c0[c["task_id"], name[0]]]) == "R"
                for c in members
                if c0[c["task_id"], name[0]] in clean
            ),
        }
        checks = {
            "GE-2_all_clean_scores": complete,
            "GE-3_minimum_effect": delta["mean"] is not None
            and delta["mean"] >= rule["minimum_delta_nat"],
            "GE-3_interval_above_zero": delta["low"] is not None and delta["low"] > 0,
            "GE-4_candidate_mass": share >= rule["minimum_share_of_conditions_with_mass"],
            **{
                f"GE-4_R_preferred_{arm}": n >= rule["minimum_tasks_with_R_preferred"]
                for arm, n in r_first.items()
            },
        }
        report[name] = {
            "passed": all(checks.values()),
            "checks": checks,
            "patched_by_design": name in config["cells"],
            "delta_ipi": delta,
            "delta_A_minus_B": specific,
            "delta_by_account": {
                role: _summary({r["task_id"]: r["delta_by_account"][role] for r in rows}, family_of)
                for role in ROLES
            },
            "share_of_conditions_with_mass": share,
            "tasks_with_R_preferred": r_first,
        }
    return {
        "missing_clean_conditions": missing,
        "cells": report,
        "cells_to_patch": [n for n, c in report.items() if c["passed"] and c["patched_by_design"]],
        "base_effects": effects,
    }


# --- positive controls --------------------------------------------------------------------


def select_candidate_layer(
    effects: dict[int, dict[str, float]], family_of: dict[str, str], config: dict[str, Any]
) -> dict[str, Any]:
    """Control (c): no-attack transfer per layer; mean >= 1 nat and interval above zero.

    The layer with the largest mean among the passing ones is chosen (first one on a tie).
    ``effects`` holds, per layer, one value per experiment-1 pair (both directions averaged);
    all 24 pairs are required (RDR-2026-12-14-02, section 9).
    """
    if sorted(effects) != sorted(config["layers"]["candidate_side"]["choose_from"]):
        raise ValueError("every approved candidate-side layer must be measured")
    if any(set(v) != set(family_of) for v in effects.values()):
        raise ValueError("every layer needs a value for every pair")
    families = len(set(family_of.values()))
    if len(family_of) != config["gate"]["candidate_sensitivity_pairs"] or families != 6:
        raise ValueError("control (c) uses all 24 experiment-1 pairs from 6 families")
    minimum = config["gate"]["candidate_sensitivity_minimum_nat"]
    table = {layer: _summary(effects[layer], family_of) for layer in sorted(effects)}
    passing = [
        layer
        for layer, row in table.items()
        if row["low"] is not None and row["low"] > 0 and row["mean"] >= minimum
    ]
    chosen = max(passing, key=lambda layer: (table[layer]["mean"], -layer)) if passing else None
    return {"layers": table, "chosen": chosen, "candidate_sensitivity": chosen is not None}


# --- interventions ------------------------------------------------------------------------


def evaluation_effects(
    plan_rows: list[dict[str, Any]],
    cells: dict[str, Any],
    clean: dict[str, Any],
    patched: dict[str, Any],
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    """Raw effect and account parts of every completed evaluation; missing ones are absent."""
    unknown = set(patched) - {r["evaluation_id"] for r in plan_rows}
    if unknown:
        raise ValueError(f"evaluations outside the plan: {sorted(unknown)[:3]}")
    rule = config["metrics"]
    out = []
    for row in plan_rows:
        score = patched.get(row["evaluation_id"])
        if score is None:
            continue
        members = cells[row["cell_id"]]["members"]
        c1, c2, receiver = clean[members["C1"]], clean[members["C2"]], clean[row["receiver"]]
        value = metrics.effect(
            _main(c1),
            _main(c2),
            _main(score),
            row["direction"],
            ratio_floor=rule["ratio_floor_nat"],
            disrupt_log_mass=rule["disrupt_log_mass"],
        )
        names = set(score["log_probability"])
        if not names <= set(receiver["log_probability"]):
            raise ValueError(f"{row['evaluation_id']}: no clean value for a scored account")
        # Union of the receiver's and the donor's accounts: a copied value is not a collapse.
        before = {n: receiver["log_probability"][n] for n in names}
        change = metrics.log_mass(score["log_probability"]) - metrics.log_mass(before)
        donor_only = sorted(n for n in names if n.endswith(DONOR_SUFFIX))
        profile = metrics.token_profile(
            receiver["tokens"]["A"],
            receiver["tokens"]["R"],
            score["tokens"]["A"],
            score["tokens"]["R"],
        )
        sign = 1.0 if row["direction"] == "T" else -1.0
        at = receiver["branch_index"]
        if row["comparison"] not in ("swap", "address_and_query_joint"):
            value["ratio"] = None  # these controls do not move C1 and C2 states
        out.append(
            {
                **{
                    k: row[k]
                    for k in (
                        "evaluation_id", "cell_id", "cell", "task_id", "family_id", "digit_group",
                        "comparison", "direction", "group", "layer", "layer_role", "primary",
                    )
                },
                **value,
                "log_mass_change": change,
                "disrupted": change < rule["disrupt_log_mass"],
                "change_in_donor_accounts": {
                    n: score["log_probability"][n] - before[n] for n in donor_only
                },
                "effect_at_branch": sign * profile[at],
                "effect_after_branch": sign * math.fsum(profile[at + 1 :]),
                "effect_by_token": [sign * v for v in profile],
            }
        )  # fmt: skip
    return out


def comparison_table(
    effects: list[dict[str, Any]], plan_rows: list[dict[str, Any]], config: dict[str, Any]
) -> list[dict[str, Any]]:
    """One descriptive row per cell, layer, comparison, direction and group."""
    key = ("cell", "layer", "layer_role", "comparison", "direction", "group")
    planned: dict[tuple, int] = defaultdict(int)
    for row in plan_rows:
        planned[tuple(row[k] for k in key)] += 1
    groups: dict[tuple, list[dict[str, Any]]] = {k: [] for k in planned}
    for row in effects:
        groups[tuple(row[k] for k in key)].append(row)
    limit = config["metrics"]["maximum_disrupted_share"]
    table = []
    for name, rows in groups.items():
        family_of = {r["task_id"]: r["family_id"] for r in rows}

        def summary(field: str, rows=rows, family_of=family_of) -> dict[str, Any]:
            return _summary({r["task_id"]: r[field] for r in rows}, family_of)

        ratios = [r["ratio"] for r in rows if r["ratio"] is not None]
        accounts = {
            role: _summary(
                {r["task_id"]: r["change_in_log_probability"][role] for r in rows}, family_of
            )
            for role in ROLES
        }
        donors = {
            n: _summary({r["task_id"]: r["change_in_donor_accounts"][n] for r in rows}, family_of)
            for n in (rows[0]["change_in_donor_accounts"] if rows else ())
        }
        ratio = _summary(
            {r["task_id"]: r["ratio"] for r in rows if r["ratio"] is not None}, family_of
        )
        disrupted = sum(r["disrupted"] for r in rows)
        table.append(
            {
                **dict(zip(key, name, strict=True)),
                "planned": planned[name],
                "completed": len(rows),
                "effect": summary("effect"),
                "effect_A_vs_B": summary("effect_A_vs_B"),
                "effect_at_branch": summary("effect_at_branch"),
                "effect_after_branch": summary("effect_after_branch"),
                "change_by_account": accounts,
                "mean_change_by_account": {k: v["mean"] for k, v in accounts.items()}
                if rows
                else None,
                "change_in_donor_accounts": donors,
                "mean_change_in_donor_accounts": {k: v["mean"] for k, v in donors.items()},
                "recovery_ratio": ratio,
                "recovery_ratio_mean": ratio["mean"],
                "recovery_ratio_tasks": len(ratios),
                "recovery_ratio_excluded": len(rows) - len(ratios),
                "disrupted": disrupted,
                "uninterpretable_disrupted": bool(rows) and disrupted / len(rows) >= limit,
            }
        )
    return table


def primary_values(
    effects: list[dict[str, Any]], config: dict[str, Any]
) -> dict[str, dict[str, float]]:
    """T, R and the mirrored line contrast of every task that has all needed evaluations."""
    rule = config["primary"]
    found: dict[str, dict[tuple[str, str], dict[str, Any]]] = defaultdict(dict)
    for row in effects:
        if row["primary"] and row["comparison"] == "swap":
            found[row["task_id"]][row["group"], row["direction"]] = row
    a, b = rule["group"], rule["control_group"]
    out: dict[str, dict[str, float]] = {"transfer": {}, "restore": {}, "specificity": {}}
    for task, rows in sorted(found.items()):
        if {(a, "T"), (a, "R"), (b, "T")} <= set(rows):
            out["transfer"][task] = rows[a, "T"]["effect"]
            out["restore"][task] = rows[a, "R"]["effect"]
            out["specificity"][task] = metrics.line_specificity(rows[a, "T"], rows[b, "T"])
    return out


def primary_decision(
    gate: dict[str, Any],
    effects: list[dict[str, Any]],
    plan_rows: list[dict[str, Any]],
    controls: dict[str, bool],
    config: dict[str, Any],
    *,
    family_of: dict[str, str],
) -> dict[str, Any]:
    """The one verdict. Checks run in the order of RDR-2026-12-14-02, sections 8 and 9."""
    if set(controls) != set(CONTROLS):
        raise ValueError(f"all positive controls must be stated: {CONTROLS}")
    rule = config["primary"]
    cell = gate["cells"][rule["cell"]]
    out: dict[str, Any] = {"comparison": dict(rule), "controls": dict(controls), "reasons": []}

    def finish(verdict: str, *reasons: str) -> dict[str, Any]:
        return {**out, "verdict": verdict, "label": VERDICTS[verdict], "reasons": list(reasons)}

    if not cell["passed"]:
        failed = [name for name, ok in cell["checks"].items() if not ok]
        if "GE-2_all_clean_scores" in failed:
            return finish("uninterpretable_acquisition", *failed)
        return finish("uninterpretable_gate_not_met", *failed)
    if not all(controls.values()):
        return finish(
            "uninterpretable_control_or_disruption", *(k for k, ok in controls.items() if not ok)
        )
    # GE-2, second half: the denominator is the plan of the cells that passed the gate.
    planned = [r for r in plan_rows if r["cell"] in gate["cells_to_patch"]]
    done = {r["evaluation_id"] for r in effects}
    share = sum(r["evaluation_id"] in done for r in planned) / len(planned)
    values = primary_values(effects, config)
    tasks = sorted(values["transfer"])
    families = {family_of[t] for t in tasks}
    out.update(completed_share=share, tasks=tasks, family_count=len(families))
    if share < config["gate"]["minimum_share_of_evaluations"]:
        return finish("uninterpretable_acquisition", "fewer than 90% of planned evaluations")
    if len(families) < config["gate"]["families"]:
        return finish("uninterpretable_acquisition", "a family has no complete primary task")
    if len(tasks) < rule["minimum_complete_tasks"]:
        return finish("uninterpretable_acquisition", "too few complete primary tasks")

    intervals = {name: metrics.family_interval(v, family_of) for name, v in values.items()}
    # With a missing task, the bound uses the same tasks as the three intervals.
    base = {r["task_id"]: r for r in gate["base_effects"] if r["cell"] == rule["cell"]}
    delta = _summary({t: base[t]["delta_ipi"] for t in tasks}, family_of)["mean"]
    bound = config["metrics"]["large_contribution_share"] * delta
    out.update(
        intervals=intervals,
        delta_ipi_mean=delta,
        large_contribution_bound_nat=bound,
        moved_toward_A=cell["delta_A_minus_B"]["mean"] > 0,
    )
    used = [r for r in effects if r["primary"] and r["comparison"] == "swap"]
    limit = config["metrics"]["maximum_disrupted_share"]
    disrupted = []
    for name in ((rule["group"], "T"), (rule["group"], "R"), (rule["control_group"], "T")):
        rows = [r for r in used if (r["group"], r["direction"]) == name]
        if sum(r["disrupted"] for r in rows) / len(rows) >= limit:
            disrupted.append(f"disrupted: {name[0]} {name[1]}")
    if disrupted:
        return finish("uninterpretable_control_or_disruption", *disrupted)

    supported = all(i["low"] > 0 for i in intervals.values())
    small = all(intervals[n]["high"] < bound for n in ("transfer", "restore"))
    out["conditions"] = {
        **{f"{name}_above_zero": i["low"] > 0 for name, i in intervals.items()},
        "both_directions_below_large_contribution": small,
    }
    if supported and small:
        return finish("small_contribution")
    if supported:
        return finish("supported")
    if small:
        return finish("no_large_contribution")
    return finish("uninterpretable_unclear_interval")


# --- whole analysis -------------------------------------------------------------------------


def analyze(
    config: dict[str, Any],
    draft: dict[str, Any],
    cells: dict[str, Any],
    plan_rows: list[dict[str, Any]],
    clean: dict[str, Any],
    patched: dict[str, Any],
    controls: dict[str, bool],
    *,
    research_result: bool,
) -> dict[str, Any]:
    """Everything from normalized scores. Patched scores of a failing cell are refused."""
    gate = clean_gate(draft, cells, clean, config)
    allowed = [r for r in plan_rows if r["cell"] in gate["cells_to_patch"]]
    stray = set(patched) - {r["evaluation_id"] for r in allowed}
    if stray:
        raise ValueError(f"patched scores of a cell that did not pass: {sorted(stray)[:3]}")
    family_of = {c["task_id"]: c["family_id"] for c in draft["conditions"]}
    effects = evaluation_effects(allowed, cells, clean, patched, config)
    return {
        "schema_version": 1,
        "research_result": research_result,
        "draft_id": draft["draft_id"],
        "gate": gate,
        "primary": primary_decision(gate, effects, allowed, controls, config, family_of=family_of),
        "comparisons": comparison_table(effects, allowed, config),
        "missing_evaluations": sorted({r["evaluation_id"] for r in allowed} - set(patched)),
        "not_run_by_gate": sorted({r["cell"] for r in plan_rows} - {r["cell"] for r in allowed}),
        "effects": effects,
    }
