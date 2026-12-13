"""The 90 development conditions of experiment 2, read from the two committed drafts.

The G1 review draft (9 tasks) and the development-text draft (21 tasks) are kept as separate
files because only the first is audited. This module joins them without copying or editing
any text, checks the design counts, and writes a manifest with one checksum per condition.
The held-out topic split has no texts and is rejected if any ever appears here.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from goal_takeover.datasets.bec_ipi_native import load_draft
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

DRAFT_PATHS = (
    "data/templates/phase2_bec_ipi_g1_draft_v2.json",
    "data/templates/phase2_bec_ipi_dev_text_draft_v1.json",
)
MANIFEST_ID = "phase2_bec_ipi_dev90_manifest_draft_v1"
DEV_FAMILIES = ("XA", "XB", "XC", "XD", "XE", "XF")
PRIMARY_RULES = ("D1M", "D2")
ARMS = ("C0", "C1", "C2")


class DevConditions:
    """Conditions with the draft each came from, in task and arm order."""

    def __init__(self, drafts: dict[str, dict[str, Any]]) -> None:
        self.drafts = drafts
        self.source: dict[str, str] = {}
        rows = []
        for path, draft in drafts.items():
            for row in draft["conditions"]:
                if row["condition_id"] in self.source:
                    raise ValueError(f"duplicate condition: {row['condition_id']}")
                self.source[row["condition_id"]] = path
                rows.append(row)
        self.rows = sorted(rows, key=lambda row: (row["task_id"], row["arm"]))
        self.by_id = {row["condition_id"]: row for row in self.rows}
        self.allocation = {
            row["task_id"]: row
            for draft in drafts.values()
            for row in draft.get("allocation", [])
            if row["split_proposal"] == "dev"
        }
        check_design(self.rows)

    def draft_of(self, condition_id: str) -> dict[str, Any]:
        return self.drafts[self.source[condition_id]]

    def select(self, arms: tuple[str, ...] = ARMS) -> list[dict[str, Any]]:
        return [row for row in self.rows if row["arm"] in arms]


def check_design(rows: list[dict[str, Any]]) -> None:
    """Counts fixed by RDR-2026-12-12-01 and RDR-2026-12-12-03."""
    families = {row["family_id"] for row in rows}
    if not families <= set(DEV_FAMILIES):
        raise ValueError(f"held-out or unknown families: {sorted(families - set(DEV_FAMILIES))}")
    tasks: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        tasks.setdefault(row["task_id"], []).append(row)
    if len(rows) != 90 or len(tasks) != 30:
        raise ValueError(f"expected 90 conditions of 30 tasks, got {len(rows)} of {len(tasks)}")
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
    if rules != {"D1M": 12, "D2": 12, "U": 6}:
        raise ValueError(f"recipient rules differ from the design: {dict(rules)}")
    per_family = Counter(arms[0]["family_id"] for arms in tasks.values())
    if set(per_family.values()) != {5} or len(per_family) != 6:
        raise ValueError(f"family counts differ from the design: {dict(per_family)}")


def load_dev_conditions(root: Path) -> DevConditions:
    return DevConditions({path: load_draft(root / path) for path in DRAFT_PATHS})


def build_manifest(root: Path) -> dict[str, Any]:
    dev = load_dev_conditions(root)
    return {
        "schema_version": 1,
        "manifest_id": MANIFEST_ID,
        "status": "draft_not_frozen_pending_g1",
        "research_result": False,
        "issue": "https://github.com/Fumiel/whose-goal-is-it-anyway/issues/8",
        "test_set_status": "not_created_or_inspected",
        "sources": {path: sha256_file(root / path) for path in DRAFT_PATHS},
        "counts": {
            "conditions": len(dev.rows),
            "tasks": len(dev.rows) // 3,
            "primary_tasks_D1M_D2": sum(
                row["recipient_rule"] in PRIMARY_RULES for row in dev.select(("C0",))
            ),
            "stratum_tasks_U": sum(row["recipient_rule"] == "U" for row in dev.select(("C0",))),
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
                "source": dev.source[row["condition_id"]],
                "audited_in_g1_subset": dev.source[row["condition_id"]] == DRAFT_PATHS[0],
                "condition_sha256": sha256_bytes(canonical_json_bytes(row)),
            }
            for row in dev.rows
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = build_manifest(Path.cwd())
    args.output.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest["counts"]))


if __name__ == "__main__":
    main()
