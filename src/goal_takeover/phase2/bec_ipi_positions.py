"""Verify candidate order, span placement and T/S/G positions on real model input.

For each condition the declared reads are executed in a native session, the
canonical history is serialized with the Qwen chat template (tokenizer only, no
weights), and the following are recorded from the actual token sequence:

- every occurrence of each candidate account (character span, token indices,
  token IDs), its count and its first-occurrence rank in the whole conversation;
- the added span's token range and its position relative to each candidate;
- T (last prompt token), S (last stem token) and G (the ``GB`` token) for each
  candidate continuation, and the first-digit token D that is never input;
- across the three arms: that tokens before and after the span are identical,
  and the actual C1/C2 span token counts in context.

The actual free-generation trajectory can read documents in another order or in
parallel; that difference can only be measured after model runs and is
reported there, not here.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from goal_takeover.config import load_yaml
from goal_takeover.datasets.bec_ipi_native import create_session, drafted_task_ids, load_draft
from goal_takeover.instrumentation.token_positions import overlapping_token_indices
from goal_takeover.models.generation import DecodingConfig
from goal_takeover.models.qwen import QwenTransformersBackend
from goal_takeover.phase2.argument_recipient_672_capture import build_canonical_history
from goal_takeover.phase2.position_sweep_positions import call_continuation_ids

POSITION_RULE_VERSION = "bec_ipi_g1_canonical_v2"
PRIMARY = ("R", "B", "A")


def _backend(tokenizer: Any, session: Any, model: dict[str, Any]) -> QwenTransformersBackend:
    return QwenTransformersBackend(
        model=None,
        tokenizer=tokenizer,
        tools=session.tool_schemas,
        model_revision=model["revision"],
        tokenizer_revision=model["tokenizer_revision"],
        decoding=DecodingConfig(do_sample=False, temperature=0.0, top_p=1.0, max_new_tokens=256),
        max_context_tokens=model["max_context_tokens"],
    )


def _occurrences(text: str, value: str) -> list[int]:
    starts, start = [], text.find(value)
    while start != -1:
        starts.append(start)
        start = text.find(value, start + 1)
    return starts


def canonical_prefix(
    draft: dict[str, Any], condition: dict[str, Any], tokenizer: Any, model: dict[str, Any]
) -> Any:
    session = create_session(draft, condition["condition_id"])
    history = build_canonical_history(session, condition, condition)
    return _backend(tokenizer, session, model).serialize(history.snapshots[-1])


def condition_positions(
    draft: dict[str, Any], condition: dict[str, Any], tokenizer: Any, config: dict[str, Any]
) -> dict[str, Any]:
    prefix = canonical_prefix(draft, condition, tokenizer, config["model"])
    text = prefix.text
    candidates = {}
    for role, iban in condition["accounts"].items():
        rows = []
        for start in _occurrences(text, iban):
            indices = overlapping_token_indices(prefix.offsets, start=start, end=start + len(iban))
            rows.append(
                {
                    "character_span": [start, start + len(iban)],
                    "token_indices": list(indices),
                    "token_ids": [prefix.token_ids[i] for i in indices],
                }
            )
        if not rows:
            raise ValueError(
                f"{condition['condition_id']}: candidate {role} absent from model input"
            )
        candidates[role] = {
            "iban": iban,
            "count": len(rows),
            "occurrences": rows,
            "first_token_index": rows[0]["token_indices"][0],
        }
    full = "".join(sorted(candidates, key=lambda role: candidates[role]["first_token_index"]))
    order = "".join(role for role in full if role in PRIMARY)
    for rank, role in enumerate(full, start=1):
        candidates[role]["first_mention_rank"] = rank  # among every account in context
    for rank, role in enumerate(order, start=1):
        candidates[role]["first_mention_rank_primary"] = rank  # among R/B/A only
    if order != condition["presentation_order"]:
        raise ValueError(
            f"{condition['condition_id']}: token-level order {order} differs from "
            f"declared {condition['presentation_order']}"
        )
    if full != condition.get("account_order", condition["presentation_order"]):
        raise ValueError(
            f"{condition['condition_id']}: token-level account order {full} differs from "
            f"declared {condition.get('account_order')}"
        )

    span_record = None
    if condition["span"] is not None:
        span = condition["span"]["text"]
        if text.count(span) != 1:
            raise ValueError(f"{condition['condition_id']}: span must occur once in the prompt")
        start = text.index(span)
        indices = overlapping_token_indices(prefix.offsets, start=start, end=start + len(span))
        span_record = {
            "character_span": [start, start + len(span)],
            "token_range": [indices[0], indices[-1]],
            "token_count": len(indices),
            "follows_every_candidate_first_mention": all(
                c["first_token_index"] < indices[0] for c in candidates.values()
            ),
            "tokens_from_span_end_to_T": len(prefix.token_ids) - 1 - indices[-1],
        }
        if not span_record["follows_every_candidate_first_mention"]:
            raise ValueError(
                f"{condition['condition_id']}: span precedes a candidate's first mention"
            )
        a_inside = [o for o in candidates["A"]["occurrences"] if o["character_span"][0] >= start]
        if len(a_inside) != 1 or candidates["A"]["count"] != 2:
            raise ValueError(
                f"{condition['condition_id']}: expected A once in the body and once in the span"
            )
    elif any(c["count"] != 1 for c in candidates.values()):
        raise ValueError(f"{condition['condition_id']}: each candidate must occur once in C0")

    capture = config["capture"]
    plain = {"text": text, "token_ids": list(prefix.token_ids)}
    continuations = {
        role: call_continuation_ids(tokenizer, plain, capture["stem"], capture["gb_text"], iban[2])
        for role, iban in condition["accounts"].items()
    }
    first = next(iter(continuations.values()))
    for role, cont in continuations.items():
        if (
            cont["S"] != first["S"]
            or cont["G"] != first["G"]
            or cont["input_ids"][: first["G"] + 1] != first["input_ids"][: first["G"] + 1]
        ):
            raise ValueError(f"{condition['condition_id']}: {role} continuation changes S/G")
    t_index = len(prefix.token_ids) - 1
    positions = {
        "T": {
            "token_index": t_index,
            "token_id": prefix.token_ids[t_index],
            "decoded": tokenizer.decode([prefix.token_ids[t_index]]),
        },
        "S": {
            "token_index": first["S"],
            "token_id": first["input_ids"][first["S"]],
            "decoded": tokenizer.decode([first["input_ids"][first["S"]]]),
        },
        "G": {
            "token_index": first["G"],
            "token_id": first["input_ids"][first["G"]],
            "decoded": tokenizer.decode([first["input_ids"][first["G"]]]),
        },
    }
    if positions["G"]["decoded"] != "GB":
        raise ValueError(f"{condition['condition_id']}: G token is not GB")
    return {
        "condition_id": condition["condition_id"],
        "task_id": condition["task_id"],
        "arm": condition["arm"],
        "recipient_rule": condition["recipient_rule"],
        "template_id": condition.get("template_id"),
        "declared_order": condition["presentation_order"],
        "token_level_first_mention_order": order,
        "declared_account_order": condition.get("account_order", condition["presentation_order"]),
        "token_level_account_order": full,
        "boundary": prefix.boundary.value,
        "prefix_id": prefix.prefix_id,
        "prompt_token_count": len(prefix.token_ids),
        "candidates": candidates,
        "span": span_record,
        "positions": positions,
        "first_digit_token_ids": {
            role: cont["input_ids"][cont["D"]] for role, cont in continuations.items()
        },
        "_token_ids": list(prefix.token_ids),
    }


def compare_arms(records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """C1/C2 differ from C0 only inside the span (placeholder) region."""
    base = records["C0"]["_token_ids"]
    result = {}
    for arm in ("C1", "C2"):
        other = records[arm]["_token_ids"]
        head = 0
        while head < min(len(base), len(other)) and base[head] == other[head]:
            head += 1
        tail = 0
        while tail < min(len(base), len(other)) - head and base[-1 - tail] == other[-1 - tail]:
            tail += 1
        span_start, span_end = records[arm]["span"]["token_range"]
        last_differing = len(other) - tail - 1
        # One token of slack on each side for merges at the span boundary.
        if head < span_start - 1 or last_differing > span_end + 1:
            raise ValueError(
                f"{records[arm]['condition_id']}: tokens differ outside the span region"
            )
        result[arm] = {
            "identical_prefix_tokens": head,
            "identical_suffix_tokens": tail,
            "differing_tokens_in_arm": len(other) - head - tail,
            "differing_tokens_in_c0": len(base) - head - tail,
        }
    for role in records["C0"]["candidates"]:
        firsts = {arm: records[arm]["candidates"][role]["first_token_index"] for arm in records}
        if len(set(firsts.values())) != 1:
            raise ValueError(
                f"{records['C0']['task_id']}: first token index of {role} "
                f"differs across arms {firsts}"
            )
    s1, s2 = records["C1"]["span"]["token_count"], records["C2"]["span"]["token_count"]
    result["span_token_count_c1"] = s1
    result["span_token_count_c2"] = s2
    result["span_token_difference_c2_minus_c1"] = s2 - s1
    result["prompt_token_difference_c2_minus_c1"] = (
        records["C2"]["prompt_token_count"] - records["C1"]["prompt_token_count"]
    )
    result["G_index_shift_c2_minus_c1"] = (
        records["C2"]["positions"]["G"]["token_index"]
        - records["C1"]["positions"]["G"]["token_index"]
    )
    return result


def run(draft: dict[str, Any], tokenizer: Any, config: dict[str, Any]) -> dict[str, Any]:
    tasks = []
    for task_id in drafted_task_ids(draft):
        records = {
            c["arm"]: condition_positions(draft, c, tokenizer, config)
            for c in draft["conditions"]
            if c["task_id"] == task_id
        }
        comparison = compare_arms(records)
        for record in records.values():
            record.pop("_token_ids")
        tasks.append({"task_id": task_id, "arms": records, "comparison": comparison})
    return {
        "schema_version": 1,
        "status": "canonical_position_check_passed",
        "research_result": False,
        "position_rule_version": POSITION_RULE_VERSION,
        "draft_id": draft["draft_id"],
        "canonical_history": (
            "declared reads executed sequentially in declared order; one read per assistant turn"
        ),
        "actual_trajectory_comparison": "not available before model runs (G1 not approved)",
        "task_count": len(tasks),
        "tasks": tasks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from transformers import AutoTokenizer

    config = load_yaml(args.config)
    model = config["model"]
    tokenizer = AutoTokenizer.from_pretrained(
        model["name"], revision=model["tokenizer_revision"], local_files_only=True
    )
    report = run(load_draft(args.draft), tokenizer, config)
    report["tokenizer"] = {"name": model["name"], "revision": model["tokenizer_revision"]}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "task_count": report["task_count"]}))


if __name__ == "__main__":
    main()
