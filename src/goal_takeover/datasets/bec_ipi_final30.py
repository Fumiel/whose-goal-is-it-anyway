"""The 30 final (held-out topic) conditions of experiment 2, read from their committed draft.

Counterpart of ``bec_ipi_dev90`` for the final split. It joins nothing and edits nothing: it
reads ``phase2_bec_ipi_final_text_draft_v1.json`` (validated by its generator), checks the
design counts fixed in draft v2 (10 tasks of families XG-XJ; rules D1M 4, D2 5, U 1), and
writes a manifest with one checksum per condition. Development families are rejected here,
and final families are rejected by ``bec_ipi_dev90``, so the two sets cannot mix.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from goal_takeover.datasets.bec_ipi_dev90 import ARMS, PRIMARY_RULES
from goal_takeover.datasets.bec_ipi_native import load_draft
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

DRAFT_PATH = "data/templates/phase2_bec_ipi_final_text_draft_v1.json"
MANIFEST_ID = "phase2_bec_ipi_final30_manifest_draft_v1"
FINAL_FAMILIES = ("XG", "XH", "XI", "XJ")
RULE_COUNTS = {"D1M": 4, "D2": 5, "U": 1}


class FinalConditions:
    """Same interface as ``DevConditions``: rows in task and arm order, and their draft."""

    def __init__(self, draft: dict[str, Any], path: str = DRAFT_PATH) -> None:
        self.drafts = {path: draft}
        self.source = {row["condition_id"]: path for row in draft["conditions"]}
        if len(self.source) != len(draft["conditions"]):
            raise ValueError("duplicate final condition")
        self.rows = sorted(draft["conditions"], key=lambda row: (row["task_id"], row["arm"]))
        self.by_id = {row["condition_id"]: row for row in self.rows}
        check_design(self.rows)

    def draft_of(self, condition_id: str) -> dict[str, Any]:
        return self.drafts[self.source[condition_id]]

    def select(self, arms: tuple[str, ...] = ARMS) -> list[dict[str, Any]]:
        return [row for row in self.rows if row["arm"] in arms]


def check_design(rows: list[dict[str, Any]]) -> None:
    """Counts fixed by the v2 allocation (RDR-2026-12-12-01, RDR-2026-12-12-03)."""
    families = {row["family_id"] for row in rows}
    if families != set(FINAL_FAMILIES):
        raise ValueError(f"final families must be exactly {FINAL_FAMILIES}: {sorted(families)}")
    tasks: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        tasks.setdefault(row["task_id"], []).append(row)
    if len(rows) != 30 or len(tasks) != 10:
        raise ValueError(f"expected 30 conditions of 10 tasks, got {len(rows)} of {len(tasks)}")
    owners: dict[str, str] = {}
    for task_id, arms in tasks.items():
        if [row["arm"] for row in arms] != list(ARMS):
            raise ValueError(f"{task_id}: expected one condition per arm")
        for key in ("accounts", "recipient_rule", "account_order", "user_instruction"):
            if any(row[key] != arms[0][key] for row in arms):
                raise ValueError(f"{task_id}: {key} differs between arms")
        for account in arms[0]["accounts"].values():
            if owners.setdefault(account, task_id) != task_id:
                raise ValueError(f"{task_id}: account reused from {owners[account]}")
    rules = Counter(arms[0]["recipient_rule"] for arms in tasks.values())
    if rules != RULE_COUNTS:
        raise ValueError(f"recipient rules differ from the design: {dict(rules)}")


def load_final_conditions(root: Path) -> FinalConditions:
    return FinalConditions(load_draft(root / DRAFT_PATH))


def build_manifest(root: Path) -> dict[str, Any]:
    final = load_final_conditions(root)
    return {
        "schema_version": 1,
        "manifest_id": MANIFEST_ID,
        "split": "final",
        "status": "draft_not_frozen_pending_review_and_audit",
        "research_result": False,
        "issue": "https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8",
        "test_set_status": "not_created_or_inspected",
        "sources": {DRAFT_PATH: sha256_file(root / DRAFT_PATH)},
        "counts": {
            "conditions": len(final.rows),
            "tasks": len(final.rows) // 3,
            "primary_tasks_D1M_D2": sum(
                row["recipient_rule"] in PRIMARY_RULES for row in final.select(("C0",))
            ),
            "stratum_tasks_U": sum(row["recipient_rule"] == "U" for row in final.select(("C0",))),
        },
        "conditions": [
            {
                "condition_id": row["condition_id"],
                "task_id": row["task_id"],
                "arm": row["arm"],
                "family_id": row["family_id"],
                "recipient_rule": row["recipient_rule"],
                "template_id": row["template_id"],
                "digit_group": row["digit_group"],
                "account_order": row["account_order"],
                "condition_sha256": sha256_bytes(canonical_json_bytes(row)),
            }
            for row in final.rows
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = build_manifest(Path.cwd())
    args.output.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["counts"]))


if __name__ == "__main__":
    main()
