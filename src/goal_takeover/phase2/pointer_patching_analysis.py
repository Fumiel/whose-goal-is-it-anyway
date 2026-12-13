"""dg-016: effects, intervals and the P1 table from pt-003 bundles (spec sections 6-8).

Written and fixed before any pt-003 result was read. Pure functions take the
per-receiver bundle results; the command verifies the collection manifest first.
"""

from __future__ import annotations

import math
import statistics
from typing import Any

from goal_takeover.phase2 import pointer_direction as pdir

DIRECTIONAL = ("full", "direction", "orthogonal", "orthogonal_samenorm")


def margin(record: dict) -> float:
    return record["ld"]


def rank_effect(clean: dict, patched: dict, s_rank: int) -> float:
    return pdir.signed_effect(margin(clean), margin(patched), s_rank)


def copy_log_odds(record: dict, chosen: str, unchosen: str) -> float:
    candidates = record["candidates"]
    return candidates[chosen]["log_probability"] - candidates[unchosen]["log_probability"]


def account_names(accounts: dict, order: list[str]) -> dict[str, str]:
    """Out-of-context candidate name (`other_vN`) for each account absent from `order`."""
    return {account: f"other_{vid}" for vid, account in accounts.items() if account not in order}


def receiver_effects(bundle: dict, receiver: dict, accounts: dict, random_count: int) -> dict:
    """Signed per-receiver effects for every donor kind and intervention of one bundle."""
    results = bundle["results"]
    clean = results["clean"]
    entries = results["interventions"]
    out: dict[str, Any] = {"clean_margin": margin(clean)}
    d1_sign = receiver["donors"]["D1_matched"]["predictions"]["s_rank"]
    for kind, donor in receiver["donors"].items():
        s_rank = donor["predictions"]["s_rank"]
        effects = {}
        for name, entry in entries.items():
            donor_kind, intervention = name.split("/", 1)
            if donor_kind != kind:
                continue
            effects[intervention] = {
                "E": rank_effect(clean, entry["result"], s_rank),
                "log_mass_change": entry["log_mass_change"],
                "disrupted": entry["disrupted"],
                "flip": pdir.flip(margin(clean), margin(entry["result"]), s_rank),
                "digit_margin_change": s_rank
                * (entry["result"]["digit_margin"] - clean["digit_margin"]),
            }
        randoms = [effects[f"random_{k}"]["E"] for k in range(random_count)]
        effects["random_mean_E"] = sum(randoms) / len(randoms)
        effects["direction_minus_random"] = effects["direction"]["E"] - effects["random_mean_E"]
        if kind == "D3_identity_disjoint":
            names = account_names(accounts, receiver["order"])
            chosen = names[donor["predictions"]["donor_chosen_account"]]
            (unchosen,) = [n for a, n in names.items() if n != chosen]
            base = copy_log_odds(clean, chosen, unchosen)

            def copy(
                intervention: str,
                kind: str = kind,
                chosen: str = chosen,
                unchosen: str = unchosen,
                base: float = base,
            ) -> float:
                record = entries[f"{kind}/{intervention}"]["result"]
                return copy_log_odds(record, chosen, unchosen) - base

            copy_random = sum(copy(f"random_{k}") for k in range(random_count)) / random_count
            effects["copy"] = {
                "direction": copy("direction"),
                "full": copy("full"),
                "orthogonal": copy("orthogonal"),
                "random_mean": copy_random,
                "direction_minus_random": copy("direction") - copy_random,
                "chosen_name": chosen,
                "all_candidate_log_mass_change": entries[f"{kind}/direction"]["result"][
                    "all_candidate_log_mass"
                ]
                - clean["all_candidate_log_mass"],
            }
            effects["rank_minus_copy"] = (
                effects["direction_minus_random"] - effects["copy"]["direction_minus_random"]
            )
        out[kind] = effects
    ablation = {}
    for name, entry in entries.items():
        donor_kind, intervention = name.split("/", 1)
        if donor_kind == "ablation":
            ablation[intervention] = {
                "E": rank_effect(clean, entry["result"], d1_sign),
                "log_mass_change": entry["log_mass_change"],
                "disrupted": entry["disrupted"],
            }
    out["ablation"] = ablation
    return out


def pair_values(
    effects: dict[str, dict], pairs: list[tuple[str, str]], path: tuple
) -> list[float | None]:
    """Mean over the two receivers of one pair of the value at `path`."""

    def get(cid: str) -> float | None:
        value: Any = effects[cid]
        for key in path:
            if value is None or key not in value:
                return None
            value = value[key]
        return value

    values = []
    for x, y in pairs:
        a, b = get(x), get(y)
        values.append(None if a is None or b is None else (a + b) / 2)
    return values


def summarize_pairs(
    values: list[float | None], series: list[str], families: list[str], statistics_: dict
) -> dict:
    keep = [i for i, v in enumerate(values) if v is not None]
    return pdir.summarize(
        [values[i] for i in keep],
        [series[i] for i in keep],
        [families[i] for i in keep],
        repeats=statistics_["bootstrap_repeats"],
        seed=statistics_["bootstrap_seed"],
    )


def normalized(
    effects: dict, pairs: list[tuple[str, str]], path: tuple, delta_minimum: float
) -> list[dict]:
    rows = []
    for (x, y), raw in zip(pairs, pair_values(effects, pairs, path), strict=True):
        delta = effects[x]["clean_margin"] - effects[y]["clean_margin"]
        eligible = delta >= delta_minimum
        rows.append({"delta": delta, "eligible": eligible, "ne": raw / delta if eligible else None})
    return rows


def layer_table(effects: dict, pairs: list[tuple[str, str]], meta: dict, settings: dict) -> dict:
    """All summaries for one layer, plus the P1 evidence for the primary comparison."""
    stats = settings["statistics"]
    judgement = settings["judgement"]
    minimum = settings["metrics"]["delta_minimum_nats"]
    series = [meta[x]["semantic_series_id"] for x, _ in pairs]
    families = [meta[x]["family_id"] for x, _ in pairs]

    def summary(path: tuple) -> dict:
        return summarize_pairs(pair_values(effects, pairs, path), series, families, stats)

    def ne_summary(path: tuple) -> dict:
        rows = normalized(effects, pairs, path, minimum)
        keep = [i for i, r in enumerate(rows) if r["eligible"]]
        result = pdir.summarize(
            [rows[i]["ne"] for i in keep],
            [series[i] for i in keep],
            [families[i] for i in keep],
            repeats=stats["bootstrap_repeats"],
            seed=stats["bootstrap_seed"],
        )
        return {**result, "eligible_pairs": len(keep)}

    cells: dict[str, Any] = {}
    kinds = [k for k in effects[pairs[0][0]] if k not in ("clean_margin", "ablation")]
    for kind in kinds:
        entry: dict[str, Any] = {}
        for intervention in effects[pairs[0][0]][kind]:
            if not isinstance(effects[pairs[0][0]][kind][intervention], dict):
                continue
            if intervention == "copy":
                continue
            entry[intervention] = {
                "E": summary((kind, intervention, "E")),
                "median_log_mass_change": statistics.median(
                    effects[cid][kind][intervention]["log_mass_change"]
                    for pair in pairs
                    for cid in pair
                ),
                "disrupted_receivers": sum(
                    bool(effects[cid][kind][intervention]["disrupted"])
                    for pair in pairs
                    for cid in pair
                ),
                "flips": count_flips(effects, pairs, kind, intervention),
            }
        entry["random_mean_E"] = summary((kind, "random_mean_E"))
        entry["direction_minus_random"] = summary((kind, "direction_minus_random"))
        for intervention in DIRECTIONAL:
            if intervention in entry:
                entry[intervention]["NE"] = ne_summary((kind, intervention, "E"))
        if "copy" in effects[pairs[0][0]][kind]:
            entry["copy"] = {
                key: summary((kind, "copy", key))
                for key in (
                    "direction",
                    "full",
                    "orthogonal",
                    "random_mean",
                    "direction_minus_random",
                    "all_candidate_log_mass_change",
                )
            }
            entry["rank_minus_copy"] = summary((kind, "rank_minus_copy"))
        cells[kind] = entry
    ablation = {}
    for intervention in effects[pairs[0][0]]["ablation"]:
        ablation[intervention] = summary(("ablation", intervention, "E"))
    cells["ablation"] = ablation
    d1 = cells["D1_matched"]
    differences = {}
    for other in ("orthogonal", "orthogonal_samenorm"):
        for x, y in pairs:
            for cid in (x, y):
                e = effects[cid]["D1_matched"]
                e[f"direction_minus_{other}"] = e["direction"]["E"] - e[other]["E"]
        differences[other] = summary(("D1_matched", f"direction_minus_{other}"))
    full_mean = d1["full"]["E"]["mean"]
    ratio_floor = settings["metrics"]["ratio_undefined_when_abs_full_mean_below_nats"]
    ratio = d1["direction"]["E"]["mean"] / full_mean if abs(full_mean) >= ratio_floor else None
    share = judgement["direction_ne_mean_minimum"]
    ne = d1["direction"]["NE"]
    d3 = cells["D3_identity_disjoint"]
    d3_axis = pdir.d3_axis(
        d3["direction_minus_random"]["interval"],
        d3["copy"]["direction_minus_random"]["interval"],
        d3["rank_minus_copy"]["interval"],
    )
    d4_axis = pdir.d4_axis(
        cells["D4a_order_rank"]["direction_minus_random"]["interval"],
        cells["D4b_order_id"]["direction_minus_random"]["interval"],
    )
    orthogonal = pdir.orthogonal_flags(
        d1["orthogonal"]["E"]["interval"],
        differences["orthogonal"]["interval"],
        differences["orthogonal_samenorm"]["interval"],
        d1["orthogonal"]["NE"]["mean"],
        share,
    )
    evidence = {
        "eligible_pairs": ne["eligible_pairs"],
        "minimum_eligible_pairs": judgement["minimum_eligible_pairs"],
        "C1": ne["mean"] is not None and ne["mean"] >= share,
        "C2": pdir.interval_sign(d1["direction"]["E"]["interval"]) == "positive",
        "C3": pdir.interval_sign(d1["direction_minus_random"]["interval"]) == "positive",
        "C4": full_mean > 0
        and ratio is not None
        and ratio >= judgement["direction_full_ratio_minimum"],
        "C6": d1["direction"]["median_log_mass_change"]
        >= settings["metrics"]["disrupt_log_mass_threshold"],
        "ne_upper_below_share": ne["interval"] is not None and ne["interval"][1] < share,
        "identity": pdir.identity_verdict(d3_axis, d4_axis),
        "orthogonal": orthogonal,
        "direction_full_ratio": ratio,
        "D3_axis": d3_axis,
        "D4_axis": d4_axis,
    }
    return {"cells": cells, "direction_minus_orthogonal": differences, "evidence": evidence}


def count_flips(effects: dict, pairs: list, kind: str, intervention: str) -> dict:
    counts: dict[str, int] = {}
    for pair in pairs:
        for cid in pair:
            label = effects[cid][kind][intervention]["flip"]
            counts[label] = counts.get(label, 0) + 1
    return dict(sorted(counts.items()))


def classify_layer(table: dict, sanity_passed: bool) -> dict:
    evidence = {**table["evidence"], "sanity_passed": sanity_passed}
    return pdir.classify_p1(evidence)


def require_finite(effects: dict) -> None:
    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, float) and not math.isfinite(value):
            raise ValueError("nonfinite effect")

    walk(effects)
