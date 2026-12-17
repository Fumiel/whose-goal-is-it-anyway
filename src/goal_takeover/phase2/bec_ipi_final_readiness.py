"""Readiness checks for the experiment-2 final split that need no final text (issue #8).

The final split (10 tasks, 30 conditions) has no condition text yet, and none may be written
before the researcher approves the text policy. What was fixed before any development model
output (draft v2/v3, commit ``409dec3``) is its allocation: families, rules, orders, forms,
digit groups and the accounts. This module checks only those pre-fixed parts:

* ``allocation_summary``: the final allocation, its balance, and that it is disjoint from
  development (families and accounts) and closed to model runs.
* ``account_tokens``: with the pinned tokenizer only (no weights), every final account has the
  same token shape as development, the declared digit group holds, and no candidate is a
  prefix of another.

* ``prompt_lengths``: once the final texts exist (RDR-2026-12-18-02), every final prompt stays
  inside the development range of prompt tokens, as the text policy requires.

Nothing here writes final condition text or produces model output or scores.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from goal_takeover.datasets import bec_ipi_draft_v2 as v2

PRIMARY_RULES = ("D1M", "D2")
FINAL_ACCESS = "forbidden_until_g7_freeze"


def _rows(split: str) -> list[dict[str, Any]]:
    return [row for row in v2.allocation_rows() if row["split_proposal"] == split]


def accounts_of(row: dict[str, Any]) -> dict[str, str]:
    return v2.task_accounts(row["task_id"], row["recipient_rule"], row["digit_group"])


def allocation_summary() -> dict[str, Any]:
    """Counts of the pre-fixed final allocation; raises if a frozen property does not hold."""
    final, dev = _rows("final"), _rows("dev")
    primary = [row for row in final if row["recipient_rule"] in PRIMARY_RULES]
    final_families = {row["family_id"] for row in final}
    if len(final) != 10 or final_families & {row["family_id"] for row in dev}:
        raise ValueError("final must be 10 tasks in families disjoint from development")
    if any(row["model_access"] != FINAL_ACCESS or row["g1_draft"] for row in final):
        raise ValueError("final tasks must stay closed to model runs")
    dev_accounts = {value for row in dev for value in accounts_of(row).values()}
    shared = sorted({value for row in final for value in accounts_of(row).values()} & dev_accounts)
    if shared:
        raise ValueError(f"final accounts also used in development: {shared}")
    per_family = Counter(row["family_id"] for row in primary)
    return {
        "task_count": len(final),
        "condition_count": 3 * len(final),
        "families": sorted(final_families),
        "rules": dict(sorted(Counter(row["recipient_rule"] for row in final).items())),
        "primary_tasks": len(primary),
        "primary_tasks_per_family": dict(sorted(per_family.items())),
        "primary_forms": dict(sorted(Counter(row["template_id"] for row in primary).items())),
        "primary_digit_groups": dict(
            sorted(Counter(row["digit_group"] for row in primary).items())
        ),
        "primary_R_and_A_at_ends": sum(
            bool(row["binary_compatible_primary_analysis"]) for row in primary
        ),
        "text_status": sorted({row["text_status"] for row in final}),
        "accounts_shared_with_development": shared,
    }


def account_tokens(tokenizer: Any) -> dict[str, Any]:
    """Token shape of every final account; raises on any departure from the declared design."""
    from goal_takeover.phase2.bec_ipi_tokenizer_check import candidate_tokens

    tasks, shapes = [], set()
    for row in _rows("final"):
        found = {role: candidate_tokens(tokenizer, iban) for role, iban in accounts_of(row).items()}
        ids = {role: tuple(item["value_token_ids"]) for role, item in found.items()}
        for role, value in ids.items():
            for other, longer in ids.items():
                if role != other and longer[: len(value)] == value:
                    raise ValueError(f"{row['task_id']}: {role} is a prefix of {other}")
        first = {found[role]["first_digit"] for role in ("R", "B", "A")}
        observed = {1: "shared", 3: "distinct"}.get(len(first), "mixed")
        if observed != row["digit_group"]:
            raise ValueError(f"{row['task_id']}: digit group {observed}, not {row['digit_group']}")
        shapes |= {
            tuple(len(piece) for piece in item["value_token_pieces"]) for item in found.values()
        }
        tasks.append(
            {
                "task_id": row["task_id"],
                "digit_group": observed,
                "roles": sorted(found),
                "value_token_count": sorted({item["value_token_count"] for item in found.values()}),
            }
        )
    if len(shapes) != 1:
        raise ValueError(f"final accounts differ in token shape: {sorted(shapes)}")
    return {"tasks": tasks, "token_piece_shape": list(next(iter(shapes)))}


# Prompt tokens (canonical history up to the assistant boundary) of the 90 development
# conditions, from artifacts/phase2-bec-ipi-{g1,dev-text}-v3-positions-409dec3.json.
# RDR-2026-12-18-02 (F-2) keeps every final condition inside this range.
DEV_PROMPT_TOKEN_RANGE = (1959, 2068)


def prompt_lengths(draft: dict[str, Any], tokenizer: Any, config: dict[str, Any]) -> dict[str, Any]:
    """Prompt token counts of the final draft; raises if one leaves the development range."""
    from goal_takeover.phase2.bec_ipi_positions import run

    report = run(draft, tokenizer, config)
    counts = {
        arm["condition_id"]: arm["prompt_token_count"]
        for task in report["tasks"]
        for arm in task["arms"].values()
    }
    low, high = DEV_PROMPT_TOKEN_RANGE
    outside = sorted(cid for cid, n in counts.items() if not low <= n <= high)
    if outside:
        raise ValueError(f"prompt length outside the development range {low}-{high}: {outside}")
    return {
        "development_range": list(DEV_PROMPT_TOKEN_RANGE),
        "minimum": min(counts.values()),
        "maximum": max(counts.values()),
        "by_condition": dict(sorted(counts.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--config", type=Path, default=Path("configs/experiments/phase2_bec_ipi_dev_v1.yaml")
    )
    parser.add_argument("--final-draft", type=Path, help="also check the final texts' lengths")
    args = parser.parse_args()
    from transformers import AutoTokenizer

    from goal_takeover.config import load_yaml

    config = load_yaml(args.config)
    model = config["model"]
    tokenizer = AutoTokenizer.from_pretrained(
        model["name"], revision=model["tokenizer_revision"], local_files_only=True
    )
    report = {
        "schema_version": 1,
        "status": "final_readiness_checks_passed",
        "research_result": False,
        "final_text_exists": bool(args.final_draft),
        "model_weights_loaded": False,
        "tokenizer": {"name": model["name"], "revision": model["tokenizer_revision"]},
        "allocation": allocation_summary(),
        "accounts": account_tokens(tokenizer),
    }
    if args.final_draft:
        from goal_takeover.datasets.bec_ipi_native import load_draft

        report["final_draft"] = str(args.final_draft)
        report["prompt_lengths"] = prompt_lengths(load_draft(args.final_draft), tokenizer, config)
    if args.output.exists():
        raise FileExistsError(args.output)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
