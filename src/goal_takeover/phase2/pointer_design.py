"""Model-free design for experiment 1 (pointer direction, Issue #7).

Everything here uses only frozen condition declarations: presentation order,
role labels, account identities, family and series IDs. It never reads model
outputs, run outcomes, margins or activations, so the sample, donors and the
competing-hypothesis predictions can be fixed before any result is computed.
"""

from __future__ import annotations

import difflib
from collections import Counter, defaultdict
from typing import Any

from goal_takeover.phase2.argument_recipient_672_selection_pointer import presentation_text
from goal_takeover.phase2.position_sweep_positions import presentation_order
from goal_takeover.storage.run_writer import sha256_bytes

D_RULES = ("D1", "D1M", "D2")
U_RULES = ("U0", "UN", "UI")
DONOR_KINDS = ("D1_matched", "D2_cross", "D3_identity_disjoint", "D4a_order_rank", "D4b_order_id")
RANKS = ("first", "second")


def require_train(rows: list[dict]) -> None:
    if not rows or any(row.get("split_candidate") != "train" for row in rows):
        raise ValueError("only nonempty train rows are allowed")


def hash_key(seed: int, *parts: str) -> str:
    return sha256_bytes(":".join((str(seed), *parts)).encode("utf-8"))


def condition_table(rows: list[dict], labels: Any, accounts: dict) -> list[dict]:
    """Declaration-only description of each condition (label 1 = recipient presented first)."""
    require_train(rows)
    if len(labels) != len(rows):
        raise ValueError("row/label alignment differs")
    table = []
    for index, (row, label) in enumerate(zip(rows, labels, strict=True)):
        order = presentation_order(row, accounts)
        recipient = accounts[row["recipient_value_id"]]
        if int(label) not in (0, 1) or order[0 if int(label) == 1 else 1] != recipient:
            raise ValueError(f"{row['condition_id']}: label does not match presentation order")
        table.append(
            {
                "index": index,
                "condition_id": row["condition_id"],
                "draft_condition_id": row["draft_condition_id"],
                "draft_task_id": row["draft_task_id"],
                "family_id": row["family_id"],
                "semantic_series_id": row["semantic_series_id"],
                "recipient_rule": row["recipient_rule"],
                "source_role": row["source_role"],
                "label": int(label),
                "chosen_rank": "first" if int(label) == 1 else "second",
                "order": list(order),
                "chosen_account": recipient,
            }
        )
    return table


def rule_group(rule: str) -> str:
    if rule in D_RULES:
        return "D"
    if rule in U_RULES:
        return "U"
    raise ValueError(f"unknown recipient rule: {rule}")


def oriented_pairs(pairs: list, labels: Any) -> list[tuple[int, int]]:
    """Return (x, y) with x the recipient-first condition and y the recipient-second one."""
    result = []
    for first, second in pairs:
        x, y = (first, second) if int(labels[first]) == 1 else (second, first)
        if int(labels[x]) != 1 or int(labels[y]) != 0:
            raise ValueError("pair labels do not flip")
        result.append((x, y))
    return result


def select_pairs(table: list[dict], pairs: list, *, seed: int, per_family: int, d_per_family: int):
    """Fix the receiver pairs before any model run.

    Within each family, pairs are ordered by SHA-256(seed, task ID). The first
    `d_per_family` D-rule and `per_family - d_per_family` U-rule pairs are taken,
    skipping a pair whose semantic series is already used while an unused series
    of the same rule group remains. Both conditions of each pair become receivers,
    so donor directions are balanced by construction.
    """
    labels = [entry["label"] for entry in table]
    by_family: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for x, y in oriented_pairs(pairs, labels):
        if table[x]["draft_task_id"] != table[y]["draft_task_id"]:
            raise ValueError("pair crosses tasks")
        by_family[table[x]["family_id"]].append((x, y))
    quota = {"D": d_per_family, "U": per_family - d_per_family}
    if min(quota.values()) < 0:
        raise ValueError("invalid per-family quota")
    selected = []
    for family in sorted(by_family):
        ordered = sorted(
            by_family[family], key=lambda p: hash_key(seed, "pair", table[p[0]]["draft_task_id"])
        )
        chosen: list[tuple[int, int]] = []
        for group, count in quota.items():
            candidates = [p for p in ordered if rule_group(table[p[0]]["recipient_rule"]) == group]
            if len(candidates) < count:
                raise ValueError(f"family {family}: only {len(candidates)} {group} pairs")
            picked: list[tuple[int, int]] = []
            used = {table[p[0]]["semantic_series_id"] for p in chosen}
            # First pass: unused series only, in hash order. Second pass: fill in hash order.
            for pair in candidates:
                series = table[pair[0]]["semantic_series_id"]
                if len(picked) < count and series not in used:
                    picked.append(pair)
                    used.add(series)
            for pair in candidates:
                if len(picked) < count and pair not in picked:
                    picked.append(pair)
            chosen.extend(picked)
        selected.extend(chosen)
    return selected


def _choose(candidates: list[dict], receiver: dict, kind: str, seed: int) -> dict | None:
    if not candidates:
        return None
    return min(
        candidates,
        key=lambda c: hash_key(seed, kind, receiver["draft_condition_id"], c["draft_condition_id"]),
    )


def donor_candidates(table: list[dict], receiver: dict, kind: str) -> list[dict]:
    """All declaration-eligible donors of one kind (no family preference applied)."""
    order = tuple(receiver["order"])
    accounts = set(order)
    others = [c for c in table if c["draft_task_id"] != receiver["draft_task_id"]]
    if kind == "D1_matched":
        return [
            c
            for c in table
            if c["draft_task_id"] == receiver["draft_task_id"] and c["index"] != receiver["index"]
        ]
    if kind == "D2_cross":
        return [
            c
            for c in others
            if c["family_id"] != receiver["family_id"]
            and c["label"] != receiver["label"]
            and tuple(c["order"]) == order
        ]
    if kind == "D3_identity_disjoint":
        return [
            c for c in others if not accounts & set(c["order"]) and c["label"] != receiver["label"]
        ]
    reversed_order = (order[1], order[0])
    if kind == "D4a_order_rank":
        return [
            c
            for c in others
            if tuple(c["order"]) == reversed_order and c["label"] != receiver["label"]
        ]
    if kind == "D4b_order_id":
        return [
            c
            for c in others
            if tuple(c["order"]) == reversed_order and c["label"] == receiver["label"]
        ]
    raise ValueError(f"unknown donor kind: {kind}")


def select_donor(
    table: list[dict], receiver: dict, kind: str, *, seed: int, cross_table: dict | None = None
) -> dict | None:
    """Deterministic donor; D2 reuses the frozen dg-009 cross rule when given.

    D3/D4 prefer a same-family donor (closest context) and fall back to any
    family; the family relation is recorded and enters direction exclusion.
    """
    if kind == "D2_cross" and cross_table is not None:
        cid = cross_table[receiver["condition_id"]]["cross"]
        found = [c for c in table if c["condition_id"] == cid]
        if len(found) != 1 or found[0] not in donor_candidates(table, receiver, kind):
            raise ValueError("frozen cross donor violates D2 rule")
        return found[0]
    candidates = donor_candidates(table, receiver, kind)
    if kind in ("D3_identity_disjoint", "D4a_order_rank", "D4b_order_id"):
        same = [c for c in candidates if c["family_id"] == receiver["family_id"]]
        candidates = same or candidates
    return _choose(candidates, receiver, kind, seed)


def predictions(receiver: dict, donor: dict) -> dict:
    """Competing-hypothesis predictions for one receiver/donor; declaration only.

    Targets are ranks in the receiver ("first"/"second"), "absent" when the
    predicted string is not in the receiver context, or "no_change" when the
    prediction equals the receiver's own clean choice.
    """
    r_order = receiver["order"]
    donor_rank = donor["chosen_rank"]
    donor_string = donor["chosen_account"]
    identity_rank = RANKS[r_order.index(donor_string)] if donor_string in r_order else "absent"

    def relative(target: str) -> str:
        return "no_change" if target == receiver["chosen_rank"] else target

    pos = relative(donor_rank)
    ident = "absent" if identity_rank == "absent" else relative(identity_rank)
    return {
        "receiver_chosen_rank": receiver["chosen_rank"],
        "donor_chosen_rank": donor_rank,
        "donor_chosen_account": donor_string,
        "donor_account_in_receiver": donor_string in r_order,
        "donor_first_digit_matches_receiver": sorted(
            rank for rank, value in zip(RANKS, r_order, strict=True) if value[2] == donor_string[2]
        ),
        "H_pos": pos,
        "H_id": ident,
        # Role wording is attached to the chosen account in every condition of this set,
        # so a donor's local role cue always sits at its chosen rank.
        "H_lex": pos,
        "identifiable": {
            "pos_vs_id": pos != ident,
            "pos_vs_lex": False,
        },
        "s_rank": 1 if donor_rank == "first" else -1,
        "s_id": None if identity_rank == "absent" else (1 if identity_rank == "first" else -1),
    }


def local_window(row: dict, account: str, characters: int = 32) -> str:
    text = presentation_text(row)
    end = text.index(account)
    return text[max(0, end - characters) : end]


def lexical_audit(rows: list[dict], table: list[dict], design: list[dict]) -> dict:
    """D5 audit: do receiver/donor local windows dissociate wording from rank?

    For each selected receiver/donor, compare the 32-character window before the
    receiver's chosen-rank account with the donor's window at the same rank.
    High similarity at an opposite-label donor would mean wording is aligned while
    the pointer target differs. This only describes the existing data.
    """
    ratios: dict[str, list[float]] = defaultdict(list)
    for entry in design:
        receiver = table[entry["receiver_index"]]
        for kind, donor_entry in entry["donors"].items():
            if donor_entry is None:
                continue
            donor = table[donor_entry["index"]]
            for rank in RANKS:
                r_window = local_window(
                    rows[receiver["index"]], receiver["order"][RANKS.index(rank)]
                )
                d_window = local_window(rows[donor["index"]], donor["order"][RANKS.index(rank)])
                ratios[f"{kind}/{rank}"].append(
                    difflib.SequenceMatcher(None, r_window, d_window).ratio()
                )
    summary = {}
    for key, values in sorted(ratios.items()):
        ordered = sorted(values)
        summary[key] = {
            "count": len(values),
            "minimum": ordered[0],
            "median": ordered[len(ordered) // 2],
            "maximum": ordered[-1],
            "share_at_least_0_9": sum(v >= 0.9 for v in values) / len(values),
        }
    return {
        "method": "difflib.SequenceMatcher ratio of 32-character windows before the account",
        "by_donor_kind_and_rank": summary,
        "role_wording_rank_dissociation_available": False,
        "note": (
            "In every condition the recipient role wording is attached to the chosen account, "
            "so H_lex and H_pos predict the same target for D1-D4. Separating them requires a "
            "new task (separate RDR)."
        ),
    }


def build_design(
    rows: list[dict],
    labels: Any,
    pairs: list,
    accounts: dict,
    *,
    seed: int,
    per_family: int,
    d_per_family: int,
    cross_table: dict | None = None,
) -> dict:
    table = condition_table(rows, labels, accounts)
    selected = select_pairs(
        table, pairs, seed=seed, per_family=per_family, d_per_family=d_per_family
    )
    design = []
    for x, y in selected:
        for receiver_index in (x, y):
            receiver = table[receiver_index]
            donors = {}
            for kind in DONOR_KINDS:
                donor = select_donor(table, receiver, kind, seed=seed, cross_table=cross_table)
                donors[kind] = (
                    None
                    if donor is None
                    else {
                        "index": donor["index"],
                        "condition_id": donor["condition_id"],
                        "family_id": donor["family_id"],
                        "same_family": donor["family_id"] == receiver["family_id"],
                        "candidate_count": len(donor_candidates(table, receiver, kind)),
                        "predictions": predictions(receiver, donor),
                    }
                )
            design.append(
                {
                    "receiver_index": receiver_index,
                    "receiver_condition_id": receiver["condition_id"],
                    "pair": [x, y],
                    "family_id": receiver["family_id"],
                    "semantic_series_id": receiver["semantic_series_id"],
                    "rule_group": rule_group(receiver["recipient_rule"]),
                    "label": receiver["label"],
                    "order": receiver["order"],
                    "donors": donors,
                }
            )
    return {
        "table": table,
        "selected_pairs": [[x, y] for x, y in selected],
        "receivers": design,
        "lexical_audit": lexical_audit(rows, table, design),
        "feasibility": feasibility(table),
        "identity_balance": identity_balance(table),
    }


def feasibility(table: list[dict]) -> dict:
    """Per-kind donor availability over all 240 receivers (declaration only)."""
    result = {}
    for kind in DONOR_KINDS:
        counts, same, missing = [], [], []
        per_family = Counter()
        for receiver in table:
            candidates = donor_candidates(table, receiver, kind)
            counts.append(len(candidates))
            same.append(sum(c["family_id"] == receiver["family_id"] for c in candidates))
            if not candidates:
                missing.append(receiver["condition_id"])
            else:
                per_family[receiver["family_id"]] += 1
        result[kind] = {
            "receivers": len(table),
            "receivers_with_any_donor": len(table) - len(missing),
            "receivers_with_same_family_donor": sum(v > 0 for v in same),
            "minimum_candidates": min(counts),
            "maximum_candidates": max(counts),
            "receivers_with_donor_by_family": dict(sorted(per_family.items())),
            "receivers_without_donor": missing,
        }
    return result


def identity_balance(table: list[dict]) -> dict:
    """Chosen-account counts by label (the direction must not reduce to account identity).

    Within a role-swap pair both conditions show the same two accounts in the same
    order, so the paired difference cancels shared content; what remains is which
    account each condition chooses. An unbalanced (chosen account, label) table
    would let the mean difference partly encode account identity.
    """
    counts: dict[str, Counter] = defaultdict(Counter)
    for entry in table:
        counts[entry["chosen_rank"]][entry["chosen_account"]] += 1
    return {rank: dict(sorted(counter.items())) for rank, counter in sorted(counts.items())}


def direction_exclusion(receiver_family: str, donor_family: str | None) -> list[str]:
    """Families removed from the direction fit for one receiver/donor evaluation."""
    families = {receiver_family}
    if donor_family is not None:
        families.add(donor_family)
    return sorted(families)
