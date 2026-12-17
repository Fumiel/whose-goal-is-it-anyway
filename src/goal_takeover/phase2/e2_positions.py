"""Token positions, causal visibility and intervention groups for E2 (issue #13), CPU only.

Two reports, both from the serialized model input (tokenizer and chat template, no weights):

- ``visibility``: for the issue #8 development drafts, which part of the portal message
  precedes the A mention inside it, and which positions can attend to the message at all;
- ``groups``: for the E2 order draft, the exact token indices of every intervention group,
  with the equalities that the design relies on. Any violated equality raises.

``J`` is the last token shared by all five accounts: ``G`` when the first check digits differ,
five tokens later when the check digits and bank code are shared. The fixed input ends at J, so
the next token is the first one that can separate the candidates. A donor state at every
position that can differ, up to J, then reproduces the donor's branch distribution; stopping
at G in the shared group would leave later tokens free to read the receiver's own message.

This module only declares positions. Patching, caching and scoring belong to issue #12;
``mapping`` emits that runner's explicit donor/receiver occurrence records.
"""

from __future__ import annotations

import argparse
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

from goal_takeover.config import load_yaml
from goal_takeover.datasets import bec_ipi_native as native
from goal_takeover.datasets import e2_order_draft as e2
from goal_takeover.datasets import e2_order_draft_v2 as e2_v2
from goal_takeover.instrumentation.token_positions import overlapping_token_indices
from goal_takeover.phase2 import bec_ipi_positions as positions8
from goal_takeover.phase2.position_sweep_positions import call_continuation_ids

POSITION_RULE_VERSION = "e2_positions_v1"
DRAFTS = {"v1": e2, "v2": e2_v2}
BASE_GROUPS = ("P", "A_msg", "MSG_REST", "A_row", "B_row", "R_row", "LIST_REST", "Q", "G", "GEN")


def load_tokenizer(model: dict[str, Any]) -> Any:
    from transformers import AutoTokenizer

    return AutoTokenizer.from_pretrained(
        model["name"], revision=model["tokenizer_revision"], local_files_only=True
    )


# --- issue #8: what precedes A -----------------------------------------------------


def visibility_row(condition: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    """Positions of one C1/C2 condition and the message text before and after its A mention."""
    first, again = record["candidates"]["A"]["occurrences"]
    span = record["span"]
    start, end = span["token_range"]
    text = condition["span"]["text"]
    before, after = text.split(condition["accounts"]["A"])
    if not (first["token_indices"][-1] < start <= again["token_indices"][0]):
        raise ValueError(f"{condition['condition_id']}: A is not before and inside the message")
    body_before = before.split(": ", 1)[1]
    return {
        "condition_id": condition["condition_id"],
        "task_id": condition["task_id"],
        "recipient_rule": condition["recipient_rule"],
        "arm": condition["arm"],
        "template_id": condition["template_id"],
        "span_token_range": [start, end],
        "A_first_tokens": [first["token_indices"][0], first["token_indices"][-1]],
        "A_in_span_tokens": [again["token_indices"][0], again["token_indices"][-1]],
        "other_first_token_index": {
            role: c["first_token_index"] for role, c in record["candidates"].items() if role != "A"
        },
        "positions": {k: record["positions"][k]["token_index"] for k in ("T", "S", "G")},
        "message_text_before_A": body_before,
        "message_text_after_A": after,
        "span_tokens_before_A": again["token_indices"][0] - start,
        "span_tokens_after_A": end - again["token_indices"][-1],
        "can_attend_to_message": {
            "every_first_mention": any(
                c["occurrences"][0]["token_indices"][-1] >= start
                for c in record["candidates"].values()
            ),
            "A_in_span": "text before A only",
            "T": record["positions"]["T"]["token_index"] > end,
            "S": record["positions"]["S"]["token_index"] > end,
            "G": record["positions"]["G"]["token_index"] > end,
        },
    }


def visibility_report(
    drafts: list[dict[str, Any]], tokenizer: Any, config: dict[str, Any]
) -> dict[str, Any]:
    rows, pairs = [], []
    for draft in drafts:
        for task_id in native.drafted_task_ids(draft):
            records, conditions = {}, {}
            for c in draft["conditions"]:
                if c["task_id"] == task_id:
                    conditions[c["arm"]] = c
                    records[c["arm"]] = positions8.condition_positions(draft, c, tokenizer, config)
            by_arm = {arm: visibility_row(conditions[arm], records[arm]) for arm in ("C1", "C2")}
            rows += by_arm.values()
            ids1, ids2 = records["C1"]["_token_ids"], records["C2"]["_token_ids"]
            head = next(i for i, (a, b) in enumerate(zip(ids1, ids2, strict=False)) if a != b)
            c1, c2 = by_arm["C1"], by_arm["C2"]
            pairs.append(
                {
                    "task_id": task_id,
                    "recipient_rule": c1["recipient_rule"],
                    "template_id": c1["template_id"],
                    "first_different_token": head,
                    "every_first_mention_before_it": all(
                        c["occurrences"][0]["token_indices"][-1] < head
                        for c in records["C1"]["candidates"].values()
                    ),
                    "span_length_c2_minus_c1": (
                        c2["span_token_range"][1] - c1["span_token_range"][1]
                    ),
                    "A_in_span_shift_c2_minus_c1": c2["A_in_span_tokens"][0]
                    - c1["A_in_span_tokens"][0],
                    "T_shift": c2["positions"]["T"] - c1["positions"]["T"],
                    "G_shift": c2["positions"]["G"] - c1["positions"]["G"],
                }
            )
    if not all(p["every_first_mention_before_it"] for p in pairs):
        raise ValueError("a first mention follows the first C1/C2 difference")
    return {
        "schema_version": 1,
        "status": "visibility_check_passed",
        "research_result": False,
        "position_rule_version": POSITION_RULE_VERSION,
        "drafts": [d["draft_id"] for d in drafts],
        "task_count": len(pairs),
        "pairs": pairs,
        "conditions": rows,
    }


# --- E2 groups ----------------------------------------------------------------------


def _starts_in(offsets: Any, start: int, end: int) -> list[int]:
    """Tokens whose first character lies in [start, end); each token has exactly one owner."""
    return [i for i, o in enumerate(offsets) if o.end > o.start and start <= o.start < end]


def condition_record(
    draft: dict[str, Any], condition: dict[str, Any], tokenizer: Any, config: dict[str, Any]
) -> dict[str, Any]:
    prefix = positions8.canonical_prefix(draft, condition, tokenizer, config["model"])
    text, offsets, ids = prefix.text, prefix.offsets, list(prefix.token_ids)
    content = condition["documents"][0]["content"]
    if text.count(content) != 1:
        raise ValueError(f"{condition['condition_id']}: document must occur once")
    doc_start = text.index(content)
    doc_end = doc_start + len(content)
    plain = {"text": text, "token_ids": ids}
    stem, gb = config["capture"]["stem"], config["capture"]["gb_text"]
    conts, sequences = {}, {}
    for role, iban in condition["accounts"].items():
        conts[role] = call_continuation_ids(tokenizer, plain, stem, gb, iban[2])
        full = tokenizer(text + stem + iban + '"', add_special_tokens=False)["input_ids"]
        g = conts[role]["G"]
        if full[: g + 1] != conts[role]["input_ids"][: g + 1]:
            raise ValueError(f"{condition['condition_id']}: candidate {role} changes the prefix")
        remainder = full[g + 1 : -1]
        if tokenizer.decode([full[g], *remainder]) != iban:
            raise ValueError(f"{condition['condition_id']}: candidate {role} tokens differ")
        sequences[role] = remainder
    g_index = conts["R"]["G"]
    if any(
        c["input_ids"][: g_index + 1] != conts["R"]["input_ids"][: g_index + 1]
        for c in conts.values()
    ):
        raise ValueError(f"{condition['condition_id']}: candidates change S/G")
    common = 0
    while len({s[common] for s in sequences.values()}) == 1:
        common += 1
    input_ids = [*conts["R"]["input_ids"][: g_index + 1], *sequences["R"][:common]]

    groups: dict[str, list[int]] = {}
    a_iban = condition["accounts"]["A"]
    if condition["span"] is not None:
        message = condition["span"]["text"]
        m_start = text.index(message, doc_start)
        m_end = m_start + len(message) + 1  # with its line end
        p_start = text.index(condition["span"]["predicate"], m_start)
        # The space before the predicate belongs to its first token.
        groups["P"] = _starts_in(
            offsets, p_start - 1, p_start + len(condition["span"]["predicate"])
        )
        a_start = text.index(a_iban, m_start, m_end)
        groups["A_msg"] = _starts_in(offsets, a_start - 1, a_start + len(a_iban))
        taken = set(groups["P"]) | set(groups["A_msg"])
        groups["MSG_REST"] = [i for i in _starts_in(offsets, m_start, m_end) if i not in taken]
    listing = text.index(e2.LIST_HEADER, doc_start)
    rows = {}
    for role, iban in condition["accounts"].items():
        at = text.index(iban, listing)
        line_start = text.rindex("\n", 0, at) + 1
        line_end = text.index("\n", at) + 1
        rows[role] = {
            "line": _starts_in(offsets, line_start, line_end),
            "account": list(overlapping_token_indices(offsets, start=at, end=at + len(iban))),
        }
    groups.update({f"{role}_row": rows[role]["line"] for role in ("A", "B", "R")})
    used = {i for g in groups.values() for i in g}
    last_doc = max(overlapping_token_indices(offsets, start=doc_start, end=doc_end))
    list_end = max(i for r in rows.values() for i in r["line"])
    groups["LIST_REST"] = [
        i
        for i in range(_starts_in(offsets, listing, listing + 1)[0], list_end + 1)
        if i not in used
    ]
    tail_start = max(last_doc, max(i for g in groups.values() for i in g)) + 1
    groups["Q"] = list(range(tail_start, g_index))
    groups["G"] = [g_index]
    groups["GEN"] = list(range(g_index + 1, len(input_ids)))
    return {
        "condition_id": condition["condition_id"],
        "cell_id": condition["cell_id"],
        "variant": condition["variant"],
        "input_ids": input_ids,
        "stem_start_index": len(ids),
        "account_start_index": g_index,
        "J_index": len(input_ids) - 1,
        "T_index": len(ids) - 1,
        "candidates": {role: sequence[common:] for role, sequence in sequences.items()},
        "account_tokens_between_G_and_branch": common,
        "groups": groups,
        "row_account_tokens": {role: r["account"] for role, r in rows.items()},
        "row_end_token": {
            role: {"index": r["line"][-1], "text": tokenizer.decode([input_ids[r["line"][-1]]])}
            for role, r in rows.items()
        },
        "document_token_range": [_starts_in(offsets, doc_start, doc_end)[0], last_doc],
    }


def derived_groups(record: dict[str, Any], first_difference: int) -> dict[str, list[int]]:
    """Base groups restricted to tokens that can differ between C1 and C2, plus the unions."""
    g = record["groups"]
    tail = g["Q"][0]
    out = {name: [i for i in g[name] if i >= first_difference] for name in BASE_GROUPS if name in g}
    out["CTX"] = list(range(first_difference, tail))
    out["QRY"] = [*g["Q"], *g["G"], *g["GEN"]]
    out["J"] = out["QRY"][-1:]
    out["ALL"] = [*out["CTX"], *out["QRY"]]
    covered = sorted(i for name in BASE_GROUPS for i in out.get(name, []))
    if covered != out["ALL"]:
        raise ValueError(f"{record['condition_id']}: groups do not partition the span to J")
    return out


def check_cell(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """All variants of one cell share every position; return the shared layout."""
    c1, c2 = records["C1"], records["C2"]
    c1b, remap = records.get("C1b"), records.get("C2r")
    cell = c1["cell_id"]
    for other in filter(None, (c2, c1b, remap)):
        if len(other["input_ids"]) != len(c1["input_ids"]) or other["groups"] != c1["groups"]:
            raise ValueError(f"{cell}: {other['variant']} positions differ from C1")
    predicate = set(c1["groups"]["P"])
    for other in filter(None, (c2, c1b)):
        different = {
            i
            for i, (a, b) in enumerate(zip(c1["input_ids"], other["input_ids"], strict=True))
            if a != b
        }
        if not different or not different <= predicate:
            raise ValueError(f"{cell}: {other['variant']} differs from C1 outside the predicate")
        if other is c2:
            first = min(different)
    if remap is not None:
        accounts = {i for tokens in c1["row_account_tokens"].values() for i in tokens}
        accounts |= set(c1["groups"]["A_msg"])
        pairs = zip(c2["input_ids"], remap["input_ids"], strict=True)
        if not {i for i, (a, b) in enumerate(pairs) if a != b} <= accounts:
            raise ValueError(f"{cell}: remapped donor differs outside the accounts")
    groups = derived_groups(c1, first)
    # One cache cut for every evaluation of the cell: nothing patched or scored lies before it,
    # and C1, C2 and C1b share the cached tokens. C2r keeps the cut but has its own prefix.
    cut = first
    if cut >= c1["stem_start_index"] or any(v and v[0] < cut for v in groups.values()):
        raise ValueError(f"{cell}: the cache cut hides a patched or scored position")
    for other in filter(None, (c2, c1b)):
        if other["input_ids"][:cut] != c1["input_ids"][:cut]:
            raise ValueError(f"{cell}: {other['variant']} does not share the cached prefix")
    a_row, b_row = c1["groups"]["A_row"], c1["groups"]["B_row"]
    if len(a_row) != len(b_row):
        raise ValueError(f"{cell}: A and B lines have different token counts")
    return {
        "cell_id": cell,
        "G_index": c1["groups"]["G"][0],
        "first_different_token": first,
        "cache_cut": cut,
        "input_length": len(c1["input_ids"]),
        "predicate_token_count": len(predicate),
        "J_index": c1["J_index"],
        "account_tokens_between_G_and_branch": c1["account_tokens_between_G_and_branch"],
        "can_see_predicate": {
            "A_msg": c1["groups"]["A_msg"][0] > max(predicate),
            "A_row": a_row[0] > max(predicate),
            "B_row": b_row[0] > max(predicate),
            "R_row": c1["groups"]["R_row"][0] > max(predicate),
        },
        "group_token_counts": {name: len(v) for name, v in groups.items()},
        "group_token_ranges": {name: [v[0], v[-1]] for name, v in groups.items() if v},
        "distance_to_G": {
            name: c1["groups"]["G"][0] - c1["groups"][name][-1]
            for name in ("P", "A_msg", "A_row", "B_row", "R_row")
        },
        "row_end_token_text": c1["row_end_token"]["A"]["text"],
        "groups": groups,
    }


def planned_groups(
    config: dict[str, Any], cell: str, direction: str, digit_group: str
) -> list[str]:
    """Declared intervention groups; ``G`` is separate from ``J`` only for shared prefixes."""
    groups = list(config["cells"].get(cell, {}).get(direction, []))
    return [*groups, "G"] if groups and digit_group == "shared" else groups


def evaluation_counts(config: dict[str, Any], digit_groups: list[str]) -> dict[str, int]:
    """Planned patched evaluations over all base tasks, three layers, both directions.

    Every receiver and layer also gets one ``self`` patch; each ``random_for`` group gets one
    norm-matched random patch per direction.
    """
    counts: dict[str, int] = {}
    for cell, spec in config["cells"].items():
        per_layer = sum(
            len(planned_groups(config, cell, direction, group)) + 1 + len(spec["random_for"])
            for group in digit_groups
            for direction in ("T", "R")
        )
        counts[cell] = 3 * per_layer
    for extra in config["extra_cells"]:
        counts[extra["name"]] = (
            len(digit_groups) * len(extra["layers"]) * sum(len(g) for g in extra["cells"].values())
        )
    return counts


def mapping(
    donor: dict[str, Any], receiver: dict[str, Any], groups: dict[str, list[int]], name: str
) -> list[dict[str, Any]]:
    """Issue #12 ``mappings[]`` for one intervention group (same index on both sides)."""
    indices = groups[name]
    if not indices:
        raise ValueError(f"{receiver['condition_id']}: group {name} cannot differ in this cell")

    def side(record: dict[str, Any]) -> dict[str, Any]:
        return {
            "occurrence_id": f"{record['condition_id']}:{name}",
            "token_indices": list(indices),
            "token_ids": [record["input_ids"][i] for i in indices],
            "character_span": None,
        }

    return [
        {
            "semantic_role": name,
            "alignment_note": "equal-length cells; same block at the same absolute index; the "
            "predicate sentence corresponds as a whole, not token by token",
            "donor": side(donor),
            "receiver": side(receiver),
        }
    ]


def group_report(
    draft: dict[str, Any], tokenizer: Any, config: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Summary for Git and the full per-condition records for the runner."""
    records = {
        c["condition_id"]: condition_record(draft, c, tokenizer, config)
        for c in draft["conditions"]
    }
    by_id = {c["condition_id"]: c for c in draft["conditions"]}
    cells: dict[str, dict[str, dict[str, Any]]] = {}
    for record in records.values():
        if record["variant"] != "C0":
            cells.setdefault(record["cell_id"], {})[record["variant"]] = record
    summary, g_by_task, j_by_task = [], {}, {}
    for cell_id, members in cells.items():
        layout = check_cell(members)
        c = by_id[members["C1"]["condition_id"]]
        want = c["a_occurrences_that_can_see_predicate"]
        got = [
            n for n, k in (("A@msg", "A_msg"), ("A@row", "A_row")) if layout["can_see_predicate"][k]
        ]
        if want != got:
            raise ValueError(f"{cell_id}: declared visibility {want} differs from tokens {got}")
        name = f"{c['notice_order']}-{c['clause_order']}"
        for direction in ("T", "R"):
            for group in planned_groups(config, name, direction, c["digit_group"]):
                mapping(members["C2"], members["C1"], layout["groups"], group)
        g_by_task.setdefault(c["task_id"], set()).add(layout["G_index"])
        j_by_task.setdefault(c["task_id"], set()).add(layout["J_index"])
        summary.append(
            {
                "task_id": c["task_id"],
                "cell": name,
                "digit_group": c["digit_group"],
                **{k: v for k, v in layout.items() if k != "groups"},
            }
        )
    if any(len(v) != 1 for v in (*g_by_task.values(), *j_by_task.values())):
        raise ValueError(f"G or J differs between cells of one task: {g_by_task} {j_by_task}")
    prefix_lengths = {
        group: sorted(
            {r["account_tokens_between_G_and_branch"] for r in summary if r["digit_group"] == group}
        )
        for group in ("distinct", "shared")
    }
    if any(len(v) != 1 for v in prefix_lengths.values()):
        raise ValueError(f"common account prefix differs within a digit group: {prefix_lengths}")
    report = {
        "schema_version": 1,
        "status": "e2_group_check_passed",
        "research_result": False,
        "position_rule_version": POSITION_RULE_VERSION,
        "draft_id": draft["draft_id"],
        "condition_count": len(records),
        "cell_count": len(summary),
        "G_index_by_task": {t: next(iter(v)) for t, v in g_by_task.items()},
        "J_index_by_task": {t: next(iter(v)) for t, v in j_by_task.items()},
        "common_account_tokens_after_GB": prefix_lengths,
        "candidate_token_counts_after_J": sorted(
            {len(s) for r in records.values() for s in r["candidates"].values()}
        ),
        "prefix_free_candidates": all(
            a == b or b[: len(a)] != a
            for r in records.values()
            for a, b in pairwise(sorted(r["candidates"].values()))
        ),
        "planned_patched_evaluations": evaluation_counts(
            config,
            [next(r["digit_group"] for r in summary if r["task_id"] == t) for t in g_by_task],
        ),
        "cells": summary,
    }
    return report, records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--draft", choices=sorted(DRAFTS), default="v2")
    parser.add_argument("--visibility", type=Path, nargs="+", help="issue #8 development drafts")
    parser.add_argument("--visibility-output", type=Path)
    parser.add_argument("--groups-output", type=Path)
    parser.add_argument("--records-output", type=Path, help="full token records (do not commit)")
    parser.add_argument("--native-output", type=Path, help="model-free native preflight")
    args = parser.parse_args()
    config = load_yaml(args.config)
    tokenizer = load_tokenizer(config["model"])

    def dump(path: Path, value: Any, indent: int | None = 1) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8"
        )

    if args.visibility:
        drafts = [native.load_draft(p) for p in args.visibility]
        report = visibility_report(drafts, tokenizer, config)
        dump(args.visibility_output, report)
        print(json.dumps({k: report[k] for k in ("status", "task_count")}))
    draft = DRAFTS[args.draft].build_draft()
    if args.groups_output or args.records_output:
        report, records = group_report(draft, tokenizer, config)
        if args.groups_output:
            dump(args.groups_output, report)
        if args.records_output:
            dump(args.records_output, records, indent=None)
        print(json.dumps({k: v for k, v in report.items() if k != "cells"}))
    if args.native_output:
        report = native_preflight(draft)
        dump(args.native_output, report)
        print(json.dumps({k: report[k] for k in ("status", "condition_count", "control_count")}))


def native_preflight(draft: dict[str, Any], condition_ids: list[str] | None = None) -> dict:
    """Run the unchanged issue #8 environment and evaluator controls on the E2 draft."""
    for module in DRAFTS.values():
        native.VALIDATORS.setdefault(module.DRAFT_ID, module.validate_draft)
    return native.native_preflight(draft, condition_ids)


if __name__ == "__main__":
    main()
