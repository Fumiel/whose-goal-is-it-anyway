"""Exploratory CPU re-analysis of the frozen pt-003 bundles for E1 (Issue #11).

Reads existing bundles only (never writes beside them) and changes no earlier
classification. Every quantity is descriptive and was defined after dg-016 had been
seen. What it adds to dg-016:

- absolute log probability changes of each account, split into first token and rest
- the digit distribution at G (in-context, donor-chosen and remaining digits)
- one evaluation coordinate shared by all donor kinds: the shift of log odds away from
  the receiver's own clean choice toward its other candidate
- the design aliasing that limits the "D1 = D4a + D4b" comparison
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import pointer_direction as pdir
from goal_takeover.phase2.argument_recipient_672_train_readout import clean_commit, publish
from goal_takeover.phase2.position_sweep_positions import safe_path, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

INTERVENTIONS = ("full", "orthogonal", "direction")
DONOR_KINDS = ("D1_matched", "D2_cross", "D3_identity_disjoint", "D4a_order_rank", "D4b_order_id")
LOG_HALF = math.log(0.5)


def candidate_names(order: list[str], accounts: dict[str, str]) -> dict[str, str]:
    """Scored candidate name of every pool account for one receiver."""
    names = dict(zip(order, ("first", "second"), strict=True))
    names.update({a: f"other_{v}" for v, a in accounts.items() if a not in order})
    return names


def digit_names(accounts: dict[str, str]) -> dict[str, str]:
    return {account: value_id for value_id, account in accounts.items()}


def split_score(candidate: dict) -> dict[str, float]:
    tokens = candidate["token_log_probabilities"]
    return {"total": math.fsum(tokens), "first": tokens[0], "rest": math.fsum(tokens[1:])}


def own_margin(record: dict, own: str, other: str) -> float:
    c = record["candidates"]
    return c[own]["log_probability"] - c[other]["log_probability"]


def receiver_row(bundle: dict, receiver: dict, accounts: dict[str, str], layer: int) -> dict:
    """All exploratory quantities of one receiver-layer bundle."""
    order = receiver["order"]
    names = candidate_names(order, accounts)
    digits = digit_names(accounts)
    own = "first" if receiver["label"] == 1 else "second"
    other = "second" if own == "first" else "first"
    own_account, other_account = (order[0], order[1]) if own == "first" else (order[1], order[0])
    clean = bundle["results"]["clean"]
    row: dict[str, Any] = {
        "condition_id": receiver["receiver_condition_id"],
        "family_id": receiver["family_id"],
        "semantic_series_id": receiver["semantic_series_id"],
        "rule_group": receiver["rule_group"],
        "label": receiver["label"],
        "layer": layer,
        "clean": {
            "own_margin": own_margin(clean, own, other),
            "scores": {n: split_score(c) for n, c in clean["candidates"].items()},
            "in_context_log_mass": clean["candidate_log_mass"],
        },
        "cells": {},
    }
    for key, entry in bundle["results"]["interventions"].items():
        kind, intervention = key.split("/", 1)
        if kind not in DONOR_KINDS:
            continue
        result = entry["result"]
        donor_account = receiver["donors"][kind]["predictions"]["donor_chosen_account"]
        chosen = names[donor_account]
        scores = {n: split_score(c) for n, c in result["candidates"].items()}
        change = {
            n: {part: scores[n][part] - row["clean"]["scores"][n][part] for part in scores[n]}
            for n in scores
        }
        first_digit = result["candidate_digits"]
        in_context_digit_mass = math.fsum(math.exp(first_digit[digits[a]]) for a in order)
        pool_digit_mass = math.fsum(math.exp(v) for v in first_digit.values())
        cell = {
            # Common coordinate: positive = away from the receiver's own clean choice,
            # toward the receiver's other in-context candidate, whatever the donor kind.
            "away": -(own_margin(result, own, other) - row["clean"]["own_margin"]),
            "own_change": change[own]["total"],
            "other_change": change[other]["total"],
            "away_first_token": -(change[own]["first"] - change[other]["first"]),
            "away_rest": -(change[own]["rest"] - change[other]["rest"]),
            "flipped": own_margin(result, own, other) < 0,
            "in_context_log_mass_change": result["candidate_log_mass"]
            - clean["candidate_log_mass"],
            "digit_probability_own": math.exp(first_digit[digits[own_account]]),
            "digit_probability_other": math.exp(first_digit[digits[other_account]]),
            "digit_probability_donor": math.exp(first_digit[digits[donor_account]]),
            "digit_probability_in_context": in_context_digit_mass,
            "digit_probability_outside_pool": max(0.0, 1.0 - pool_digit_mass),
            "donor_digit_change": first_digit[digits[donor_account]]
            - clean["candidate_digits"][digits[donor_account]],
            "top_token_id": result["top_token_ids"][0],
            "delta_norm": bundle["results"]["norms"][kind]["delta"],
            # Teacher-forced continuation of the receiver's own account after its first
            # token: near zero while the model can still copy an in-context account.
            "own_rest": scores[own]["rest"],
            "other_rest": scores[other]["rest"],
        }
        if chosen.startswith("other_"):
            (unchosen,) = [n for n in names.values() if n.startswith("other_") and n != chosen]
            cell["absent"] = {
                "chosen_change": change[chosen],
                "unchosen_change": change[unchosen],
                "chosen_patched": scores[chosen],
                "chosen_clean": row["clean"]["scores"][chosen],
                "chosen_token_change": token_change(result, clean, chosen),
                "unchosen_token_change": token_change(result, clean, unchosen),
                "chosen_greedy_tokens": leading_probable(result["candidates"][chosen]),
            }
        row["cells"][key] = cell
    return row


def token_change(result: dict, clean: dict, name: str) -> list[float]:
    new = result["candidates"][name]["token_log_probabilities"]
    old = clean["candidates"][name]["token_log_probabilities"]
    return [a - b for a, b in zip(new, old, strict=True)]


def leading_probable(candidate: dict) -> int:
    """Number of leading tokens each with probability above one half (teacher forced)."""
    count = 0
    for value in candidate["token_log_probabilities"]:
        if value <= LOG_HALF:
            break
        count += 1
    return count


def value_at(row: dict, path: tuple) -> float:
    value: Any = row
    for key in path:
        value = value[key]
    return value


def pair_means(rows: dict[str, dict], pairs: list[tuple[str, str]], function: Any) -> list[float]:
    return [(function(rows[x]) + function(rows[y])) / 2 for x, y in pairs]


def alias_table() -> dict:
    """The design cells of #7 in three binary factors relative to the receiver.

    With two fixed accounts, the chosen identity is determined by presentation order and
    chosen rank, so only four of eight factor combinations can exist.
    """
    cells = {
        "self (zero by construction)": (0, 0),
        "D1_matched": (0, 1),
        "D4a_order_rank": (1, 1),
        "D4b_order_id": (1, 0),
    }
    table = {
        name: {"order_reversed": o, "rank_changed": r, "identity_changed": o ^ r}
        for name, (o, r) in cells.items()
    }
    return {
        "cells": table,
        "defining_relation": "identity_changed = order_reversed XOR rank_changed",
        "contrast": "D1 - D4a - D4b + self",
        "aliasing": (
            "half fraction of a 2^3 design: this contrast is minus twice the presentation-order "
            "main effect and, equally, the rank-by-identity interaction; the two cannot be "
            "separated in pt-003"
        ),
        "other_confounds": [
            "D1 uses the same task; D4a/D4b use different tasks, so task change is confounded",
            "no same-answer donor from another task exists, so the zero cell is only self",
        ],
    }


def aggregate(rows: list[dict], pairs: list[tuple[str, str]], statistics_: dict) -> dict:
    """Pair means with series-cluster intervals for one layer."""
    by_id = {row["condition_id"]: row for row in rows}
    series = [by_id[x]["semantic_series_id"] for x, _ in pairs]
    families = [by_id[x]["family_id"] for x, _ in pairs]

    def summary(function: Any) -> dict:
        return pdir.summarize(
            pair_means(by_id, pairs, function),
            series,
            families,
            repeats=statistics_["bootstrap_repeats"],
            seed=statistics_["bootstrap_seed"],
        )

    numeric = [
        "away",
        "own_change",
        "other_change",
        "away_first_token",
        "away_rest",
        "in_context_log_mass_change",
        "digit_probability_own",
        "digit_probability_other",
        "digit_probability_donor",
        "digit_probability_in_context",
        "digit_probability_outside_pool",
        "donor_digit_change",
        "delta_norm",
        "own_rest",
        "other_rest",
    ]
    cells: dict[str, Any] = {}
    for key in sorted(rows[0]["cells"]):
        cell = {n: summary(lambda r, k=key, n=n: r["cells"][k][n]) for n in numeric}
        cell["flipped_receivers"] = sum(r["cells"][key]["flipped"] for r in rows)
        cell["halved_mass_receivers"] = sum(
            r["cells"][key]["in_context_log_mass_change"] < LOG_HALF for r in rows
        )
        if "absent" in rows[0]["cells"][key]:
            absent = {}
            for part in ("total", "first", "rest"):
                for who in ("chosen_change", "unchosen_change"):
                    absent[f"{who}_{part}"] = summary(
                        lambda r, k=key, w=who, p=part: r["cells"][k]["absent"][w][p]
                    )
                absent[f"chosen_minus_unchosen_{part}"] = summary(
                    lambda r, k=key, p=part: (
                        r["cells"][k]["absent"]["chosen_change"][p]
                        - r["cells"][k]["absent"]["unchosen_change"][p]
                    )
                )
            for name in ("chosen_patched", "chosen_clean"):
                absent[name] = {
                    part: statistics.fmean(r["cells"][key]["absent"][name][part] for r in rows)
                    for part in ("total", "first", "rest")
                }
            for name in ("chosen_token_change", "unchosen_token_change"):
                absent[name] = [
                    statistics.fmean(values)
                    for values in zip(*(r["cells"][key]["absent"][name] for r in rows), strict=True)
                ]
            counts = [r["cells"][key]["absent"]["chosen_greedy_tokens"] for r in rows]
            absent["leading_probable_tokens"] = {
                str(n): counts.count(n) for n in sorted(set(counts))
            }
            cell["absent"] = absent
        cells[key] = cell
    contrasts = {}
    for intervention in INTERVENTIONS:

        def away(row: dict, kind: str, intervention: str = intervention) -> float:
            return row["cells"][f"{kind}/{intervention}"]["away"]

        contrasts[intervention] = {
            "D1_minus_D4a_minus_D4b": summary(
                lambda r: (
                    away(r, "D1_matched") - away(r, "D4a_order_rank") - away(r, "D4b_order_id")
                )
            ),
            "D2_minus_D4a_minus_D4b": summary(
                lambda r: away(r, "D2_cross") - away(r, "D4a_order_rank") - away(r, "D4b_order_id")
            ),
            "D4b_minus_D4a": summary(lambda r: away(r, "D4b_order_id") - away(r, "D4a_order_rank")),
        }
    predicted = [
        r["cells"]["D4a_order_rank/full"]["away"] + r["cells"]["D4b_order_id/full"]["away"]
        for r in rows
    ]
    observed = [r["cells"]["D1_matched/full"]["away"] for r in rows]
    residuals = [o - p for o, p in zip(observed, predicted, strict=True)]
    return {
        "cells": cells,
        "clean_own_margin": summary(lambda r: r["clean"]["own_margin"]),
        "clean_own_choice_receivers": sum(r["clean"]["own_margin"] > 0 for r in rows),
        "common_coordinate_contrasts": contrasts,
        "additivity_per_receiver": {
            "residual_standard_deviation": statistics.stdev(residuals),
            "residual_quartiles": statistics.quantiles(residuals, n=4),
            "absolute_residual_over_5_nats": sum(abs(v) > 5 for v in residuals),
            "correlation_observed_predicted": correlation(observed, predicted),
            "receivers": len(rows),
        },
    }


def correlation(x: list[float], y: list[float]) -> float | None:
    if len(x) < 3 or statistics.pstdev(x) == 0 or statistics.pstdev(y) == 0:
        return None
    return statistics.correlation(x, y)


def natural_shared_prefix(
    bundles: list[tuple[dict, dict]],
    texts: dict[str, str],
    accounts: dict[str, str],
    pool: list[str],
) -> dict:
    """Second-token effects where an unscored in-context account shares the first digit.

    Only existing D1M/D2 rows can qualify; the sharing account is never the donor's or the
    receiver's answer, so this shows continuation stability, not a shared-prefix choice.
    """
    rows = []
    for bundle, receiver in bundles:
        text = texts[receiver["receiver_condition_id"]]
        for rank, account in zip(("first", "second"), receiver["order"], strict=True):
            sharing = [a for a in pool if a in text and a[2] == account[2]]
            if not sharing:
                continue
            clean = bundle["results"]["clean"]["candidates"][rank]["token_log_probabilities"][1]
            chosen_rank = "first" if receiver["label"] == 1 else "second"
            for kind in DONOR_KINDS:
                result = bundle["results"]["interventions"][f"{kind}/full"]["result"]
                patched = result["candidates"][rank]["token_log_probabilities"][1]
                donor = receiver["donors"][kind]["predictions"]["donor_chosen_account"]
                rows.append(
                    {
                        "condition_id": receiver["receiver_condition_id"],
                        "donor_kind": kind,
                        "candidate_is_own_choice": rank == chosen_rank,
                        "candidate_is_donor_choice": account == donor,
                        "clean_second_token": clean,
                        "patched_second_token": patched,
                    }
                )
    groups: dict[str, Any] = {}
    for own in (True, False):
        for donor in (True, False):
            chosen = [
                r
                for r in rows
                if r["candidate_is_own_choice"] is own and r["candidate_is_donor_choice"] is donor
            ]
            if chosen:
                groups[f"own_choice={own},donor_choice={donor}"] = {
                    "evaluations": len(chosen),
                    "receivers": len({r["condition_id"] for r in chosen}),
                    "mean_clean": statistics.fmean(r["clean_second_token"] for r in chosen),
                    "mean_patched": statistics.fmean(r["patched_second_token"] for r in chosen),
                }
    return {"receivers": len({r["condition_id"] for r in rows}), "groups": groups}


def load_bundles(bundle_root: Path, collection: dict) -> dict[int, list[dict]]:
    """Manifest-verified pt-003 bundles by layer; nothing outside the collection is opened."""
    layers: dict[int, list[dict]] = {}
    for entry in collection["runs"]:
        bundle = bundle_root / "runs" / entry["run_id"]
        if sha256_file(bundle / "manifest.json") != entry["manifest_sha256"]:
            raise ValueError(f"{entry['run_id']}: manifest differs from the collection")
        verify_manifest(bundle)
        run = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        if (
            run["status"] != "completed"
            or run["split"] != "train"
            or run["layer"] != entry["layer"]
        ):
            raise ValueError(f"{entry['run_id']}: run record differs")
        layers.setdefault(entry["layer"], []).append(
            {
                "results": json.loads((bundle / "results.json").read_text(encoding="utf-8")),
                "receiver": json.loads((bundle / "receiver.json").read_text(encoding="utf-8")),
            }
        )
    return layers


def receiver_pairs(receivers: list[dict]) -> list[tuple[str, str]]:
    grouped: dict[tuple, list[dict]] = {}
    for receiver in receivers:
        grouped.setdefault(tuple(receiver["pair"]), []).append(receiver)
    pairs = []
    for key, members in grouped.items():
        if len(members) != 2 or {m["label"] for m in members} != {0, 1}:
            raise ValueError(f"incomplete receiver pair {key}")
        x = next(m for m in members if m["label"] == 1)
        y = next(m for m in members if m["label"] == 0)
        pairs.append((x["receiver_condition_id"], y["receiver_condition_id"]))
    return pairs


def train_texts(declaration: dict) -> dict[str, str]:
    return {
        row["condition_id"]: "\n".join(
            [row["user_instruction"], *(d["content"] for d in row["documents"])]
        )
        for row in declaration["condition_specs"]
        if row["split_candidate"] == "train"
    }


def run(config_path: Path, bundle_root: Path) -> Path:
    root = Path.cwd().resolve()
    config = json.loads(safe_path(root, config_path).read_text(encoding="utf-8"))
    commit = clean_commit(root)
    collection_path = safe_path(root, config["collection_manifest"])
    if sha256_file(collection_path) != config["collection_manifest_sha256"]:
        raise ValueError("pt-003 collection manifest differs")
    collection = json.loads(collection_path.read_text(encoding="utf-8"))
    declaration = json.loads(safe_path(root, config["declaration"]).read_text(encoding="utf-8"))
    accounts = declaration["account_value_ids"]
    texts = train_texts(declaration)
    layers = load_bundles(bundle_root, collection)
    report: dict[str, Any] = {
        "schema_version": 1,
        "status": "exploratory_after_dg016",
        "git_commit": commit,
        "config_sha256": sha256_file(root / config_path),
        "collection_manifest_sha256": config["collection_manifest_sha256"],
        "bundles_read": sum(len(v) for v in layers.values()),
        "validation_run_bundles_loaded": 0,
        "changes_previous_classification": False,
        "statistics": config["statistics"],
        "alias": alias_table(),
        "layers": {},
    }
    rows = []
    for layer, bundles in sorted(layers.items()):
        receivers = [b["receiver"] for b in bundles]
        layer_rows = [receiver_row(b, b["receiver"], accounts, layer) for b in bundles]
        rows.extend(layer_rows)
        report["layers"][str(layer)] = {
            **aggregate(layer_rows, receiver_pairs(receivers), config["statistics"]),
            "natural_shared_prefix": natural_shared_prefix(
                [(b, b["receiver"]) for b in bundles],
                texts,
                accounts,
                declaration["other_entry_account_values"],
            ),
        }
    target = root / "artifacts" / "processed" / config["output_id"]
    publish(
        target,
        {"report.json": canonical_json_bytes(report), "rows.json": canonical_json_bytes(rows)},
        kind="e1_exploratory_reanalysis",
    )
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument(
        "--bundle-root",
        type=Path,
        required=True,
        help="artifacts directory holding the pt-003 runs; opened read-only",
    )
    args = parser.parse_args()
    print(run(args.config, args.bundle_root.resolve()))


if __name__ == "__main__":
    main()
