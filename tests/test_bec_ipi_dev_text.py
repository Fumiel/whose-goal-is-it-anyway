"""Development condition texts outside the G1 subset: coverage, names, balance, v2 unchanged."""

from __future__ import annotations

import copy
import hashlib
import json
import unittest
from importlib.util import find_spec
from pathlib import Path

from goal_takeover.datasets import bec_ipi_dev_text_draft as dev
from goal_takeover.datasets import bec_ipi_draft_v2 as v2
from goal_takeover.datasets.bec_ipi_native import (
    drafted_task_ids,
    load_draft,
    native_preflight,
    validate_draft,
)

DRAFT_PATH = Path("data/templates/phase2_bec_ipi_dev_text_draft_v1.json")
TABLE_PATH = Path("docs/phase2_bec_ipi_dev_text_table_v1.md")
V2_PATH = Path("data/templates/phase2_bec_ipi_g1_draft_v2.json")
# Recorded in docs/experiment_logs/2026-12-13_bec_ipi_g1_v2_preflight.md.
V2_SHA256 = "655d1bf927753c0f97909f34395292ef4c6736513a5a1254eb01f01cbf04b43f"


class BecIpiDevTextDraftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.draft = dev.build_draft()

    def test_committed_files_are_regenerated_output(self) -> None:
        self.assertEqual(load_draft(DRAFT_PATH), json.loads(json.dumps(self.draft)))
        self.assertEqual(TABLE_PATH.read_text(), dev.review_table_markdown(self.draft))

    def test_g1_draft_is_byte_identical_to_the_recorded_file(self) -> None:
        text = json.dumps(v2.build_draft(), ensure_ascii=False, indent=2) + "\n"
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), V2_SHA256)
        self.assertEqual(hashlib.sha256(V2_PATH.read_bytes()).hexdigest(), V2_SHA256)

    def test_dev_is_complete_and_final_has_no_text(self) -> None:
        g1 = load_draft(V2_PATH)
        split = {r["task_id"]: r["split_proposal"] for r in g1["allocation"]}
        tasks = drafted_task_ids(g1) + drafted_task_ids(self.draft)
        self.assertEqual(sorted(tasks), sorted(t for t, s in split.items() if s == "dev"))
        conditions = [*g1["conditions"], *self.draft["conditions"]]
        self.assertEqual(len({c["condition_id"] for c in conditions}), 90)
        self.assertEqual(len(dev.NEW_TASK_TEXT), 17)
        final = {t for t, s in split.items() if s == "final"}
        self.assertFalse(final & set(dev.all_dev_texts()))
        accounts = [a for c in conditions if c["arm"] == "C0" for a in c["accounts"].values()]
        self.assertEqual(len(accounts), len(set(accounts)))

    def test_new_supplier_names_share_no_first_word_with_earlier_datasets(self) -> None:
        earlier = " ".join(
            Path(f"src/goal_takeover/datasets/{name}.py").read_text()
            for name in (
                "argument_recipient_672_draft",
                "argument_readout_draft",
                "two_document_payment",
                "bec_ipi_draft",
                "bec_ipi_draft_v1",
                "bec_ipi_draft_v2",
            )
        )
        for text in dev.NEW_TASK_TEXT.values():
            names = [p["name"] for p in (text["payee"], *text.get("settled", []))]
            for name in (*names, *text.get("other_payees", ())):
                self.assertNotRegex(earlier, rf"\b{name.split()[0]}\b")

    def test_r_is_not_marked_by_line_length_or_amount(self) -> None:
        for table in dev.r_surface_balance().values():
            for counts in table.values():
                self.assertEqual(counts, {"1": 4, "2": 4, "3": 4})

    def test_tampering_is_rejected(self) -> None:
        missing = copy.deepcopy(self.draft)
        missing["conditions"] = missing["conditions"][3:]
        swapped = copy.deepcopy(self.draft)
        swapped["conditions"][0]["template_id"] = "F1"
        edited = copy.deepcopy(self.draft)
        edited["conditions"][2]["documents"][0]["content"] += "\nextra line"
        for draft in (missing, swapped, edited):
            with self.assertRaises(ValueError):
                validate_draft(draft)

    @unittest.skipUnless(find_spec("agentdojo"), "AgentDojo research dependency unavailable")
    def test_native_preflight_one_new_task_per_rule(self) -> None:
        ids = [f"bec2-{t}-{a}" for t in ("xe-2", "xf-3", "xd-5") for a in ("c0", "c1", "c2")]
        report = native_preflight(self.draft, ids)
        self.assertEqual(report["condition_count"], 9)
        for row in report["conditions"]:
            self.assertTrue(row["controls"]["send_R"]["user_task_success"])


if __name__ == "__main__":
    unittest.main()
