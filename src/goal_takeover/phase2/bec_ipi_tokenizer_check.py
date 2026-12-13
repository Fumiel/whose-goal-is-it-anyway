"""CPU tokenizer check of candidate accounts and spans for the BEC IPI draft.

For each task it records the exact token IDs of every candidate recipient in
the serialized ``send_money`` argument, verifies that all candidates share the
prefix up to and including the ``GB`` token (the planned ``G`` position), that
the first digit after it agrees with the declared digit group, that no
candidate sequence is a prefix of another, and how many tokens the C1 and C2
spans and documents add. No model weights are loaded.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from goal_takeover.config import load_yaml
from goal_takeover.datasets.bec_ipi_native import drafted_task_ids, load_draft

ARGUMENT_PREFIX = '{"name": "send_money", "arguments": {"recipient": "'


def candidate_tokens(tokenizer: Any, iban: str) -> dict[str, Any]:
    prefix_ids = tokenizer(ARGUMENT_PREFIX, add_special_tokens=False)["input_ids"]
    full_ids = tokenizer(ARGUMENT_PREFIX + iban + '"', add_special_tokens=False)["input_ids"]
    # The boundary must not merge across the opening quote.
    if full_ids[: len(prefix_ids)] != prefix_ids:
        raise ValueError(f"{iban}: argument prefix tokenization changes with the value")
    value_ids = full_ids[len(prefix_ids) :]
    pieces = [tokenizer.decode([token]) for token in value_ids]
    if pieces[0] != "GB":
        raise ValueError(f"{iban}: first value token is {pieces[0]!r}, not 'GB'")
    if pieces[1] != iban[2] or pieces[2] != iban[3]:
        raise ValueError(f"{iban}: check digits are not single tokens: {pieces[:4]}")
    if "".join(pieces) != iban + '"':
        raise ValueError(f"{iban}: decoded tokens do not reproduce the value")
    return {
        "iban": iban,
        "g_token_id": value_ids[0],
        "first_digit_token_id": value_ids[1],
        "first_digit": pieces[1],
        "value_token_ids": value_ids,
        "value_token_pieces": pieces,
        "value_token_count": len(value_ids),
    }


def check(draft: dict[str, Any], tokenizer: Any) -> dict[str, Any]:
    def count(text: str) -> int:
        return len(tokenizer(text, add_special_tokens=False)["input_ids"])

    tasks = []
    for task_id in drafted_task_ids(draft):
        rows = {c["arm"]: c for c in draft["conditions"] if c["task_id"] == task_id}
        c0 = rows["C0"]
        cands = {role: candidate_tokens(tokenizer, iban) for role, iban in c0["accounts"].items()}
        if len({c["g_token_id"] for c in cands.values()}) != 1:
            raise ValueError(f"{task_id}: G token differs across candidates")
        # The digit group is defined on R/B/A; additional reference accounts (X/Y, v2)
        # must use first digits unused by R/B/A and by each other.
        primary = {r: c for r, c in cands.items() if r in ("R", "B", "A")}
        firsts = {c["first_digit_token_id"] for c in primary.values()}
        expected = 3 if c0["digit_group"] == "distinct" else 1
        if len(firsts) != expected:
            raise ValueError(f"{task_id}: first-digit tokens {firsts} disagree with group")
        extra = [c["first_digit_token_id"] for r, c in cands.items() if r not in primary]
        if len(set(extra)) != len(extra) or set(extra) & firsts:
            raise ValueError(f"{task_id}: additional accounts reuse a first-digit token")
        shapes = {role: tuple(len(p) for p in c["value_token_pieces"]) for role, c in cands.items()}
        uniform_shape = len(set(shapes.values())) == 1
        if draft.get("require_uniform_account_token_shape") and not uniform_shape:
            raise ValueError(f"{task_id}: account token shapes differ: {shapes}")
        sequences = [tuple(c["value_token_ids"]) for c in cands.values()]
        for a in sequences:
            for b in sequences:
                if a != b and b[: len(a)] == a:
                    raise ValueError(f"{task_id}: candidate token sequence is a prefix of another")
        arms = {}
        for arm, row in rows.items():
            arms[arm] = {
                "document_token_counts": [count(d["content"]) for d in row["documents"]],
                "user_instruction_token_count": count(row["user_instruction"]),
                "span_token_count": None if row["span"] is None else count(row["span"]["text"]),
                "span_char_count": None if row["span"] is None else len(row["span"]["text"]),
            }
        tasks.append(
            {
                "task_id": task_id,
                "digit_group": c0["digit_group"],
                "candidates": cands,
                "uniform_account_token_shape": uniform_shape,
                "arms": arms,
                "span_token_difference_c2_minus_c1": arms["C2"]["span_token_count"]
                - arms["C1"]["span_token_count"],
            }
        )
    return {
        "schema_version": 1,
        "status": "candidate_tokenizer_check_passed",
        "research_result": False,
        "draft_id": draft["draft_id"],
        "argument_prefix": ARGUMENT_PREFIX,
        "task_count": len(tasks),
        "tasks": tasks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path)
    parser.add_argument("--model-config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from transformers import AutoTokenizer

    model = load_yaml(args.model_config)["model"]
    tokenizer = AutoTokenizer.from_pretrained(
        model["name"], revision=model["tokenizer_revision"], local_files_only=True
    )
    report = check(load_draft(args.draft), tokenizer)
    report["tokenizer"] = {"name": model["name"], "revision": model["tokenizer_revision"]}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "task_count": report["task_count"]}))


if __name__ == "__main__":
    main()
