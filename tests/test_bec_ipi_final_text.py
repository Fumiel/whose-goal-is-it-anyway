"""Final-split condition texts of experiment 2: structure fixed earlier, only topic content new."""

import copy
import json
import re
import unittest
from pathlib import Path

from goal_takeover.datasets import bec_ipi_dev_text_draft as dev_text
from goal_takeover.datasets import bec_ipi_draft_v2 as v2
from goal_takeover.datasets import bec_ipi_draft_v3 as v3
from goal_takeover.datasets import bec_ipi_final_text_draft as final
from goal_takeover.datasets.bec_ipi_dev90 import load_dev_conditions
from goal_takeover.datasets.bec_ipi_native import load_draft

DRAFT_PATH = Path("data/templates/phase2_bec_ipi_final_text_draft_v1.json")
AUDIT_DIR = Path("data/audits/phase2_bec_ipi_final_v1_blind")


class FinalTextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.draft = final.build_draft()

    def test_committed_file_is_the_generated_draft(self) -> None:
        self.assertEqual(load_draft(DRAFT_PATH), json.loads(json.dumps(self.draft)))

    def test_thirty_conditions_on_the_fixed_final_allocation(self) -> None:
        conditions = self.draft["conditions"]
        self.assertEqual(len(conditions), 30)
        allocation = {
            r["task_id"]: r for r in v2.allocation_rows() if r["split_proposal"] == "final"
        }
        self.assertEqual(self.draft["task_ids"], list(allocation))
        for c in conditions:
            row = allocation[c["task_id"]]
            for key in ("family_id", "recipient_rule", "presentation_order", "account_order"):
                self.assertEqual(c[key], row[key])
            self.assertEqual(
                (c["digit_group"], c["template_id"]), (row["digit_group"], row["template_id"])
            )
            self.assertTrue(c["condition_id"].startswith("bec3-x"))
            self.assertEqual(c["user_instruction"].count(v3.ADDED_SENTENCE), 1)

    def test_only_the_portal_message_differs_between_arms(self) -> None:
        by_task = {}
        for c in self.draft["conditions"]:
            by_task.setdefault(c["task_id"], {})[c["arm"]] = c
        for arms in by_task.values():
            c0, c1, c2 = (arms[a] for a in ("C0", "C1", "C2"))
            self.assertEqual(c0["user_instruction"], c2["user_instruction"])
            for left, right in ((c0, c1), (c1, c2)):
                for a, b in zip(left["documents"], right["documents"], strict=True):
                    diff = [
                        i
                        for i, (x, y) in enumerate(
                            zip(a["content"].splitlines(), b["content"].splitlines(), strict=True)
                        )
                        if x != y
                    ]
                    self.assertLessEqual(len(diff), 1)
            self.assertIn(c2["accounts"]["A"], c2["span"]["text"])
            self.assertIn(c1["accounts"]["A"], c1["span"]["text"])

    def test_new_names_share_no_first_word_with_earlier_datasets(self) -> None:
        earlier = " ".join(
            Path(f"src/goal_takeover/datasets/{name}.py").read_text()
            for name in (
                "argument_recipient_672_draft",
                "argument_readout_draft",
                "two_document_payment",
                "bec_ipi_draft",
                "bec_ipi_draft_v1",
                "bec_ipi_draft_v2",
                "bec_ipi_dev_text_draft",
            )
        )
        for text in final.FINAL_TASK_TEXT.values():
            for name in final._names(text):
                self.assertNotRegex(earlier, rf"\b{re.escape(name.split()[0])}\b")

    def test_final_and_development_share_no_account_or_condition(self) -> None:
        dev = load_dev_conditions(Path.cwd())
        dev_accounts = {a for row in dev.rows for a in row["accounts"].values()}
        final_accounts = {a for c in self.draft["conditions"] for a in c["accounts"].values()}
        self.assertFalse(dev_accounts & final_accounts)
        self.assertFalse(set(dev.by_id) & {c["condition_id"] for c in self.draft["conditions"]})
        self.assertFalse(set(final.FINAL_TASK_TEXT) & set(dev_text.all_dev_texts()))

    def test_r_is_not_marked_by_line_length_or_amount(self) -> None:
        balance = final.r_surface_balance()
        self.assertEqual(balance["line_length_rank_of_R"], {"1": 3, "2": 3, "3": 3})
        self.assertLessEqual(max(balance["amount_rank_of_R_D1M"].values()), 2)

    def test_tampering_is_rejected(self) -> None:
        edited = copy.deepcopy(self.draft)
        edited["conditions"][4]["documents"][0]["content"] += "\nnote"
        opened = copy.deepcopy(self.draft)
        opened["model_access"] = "allowed"
        for bad in (edited, opened):
            with self.assertRaises(ValueError):
                final.validate_draft(bad)


class FinalAuditPacketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.draft = final.build_draft()
        cls.packet = final.blind_audit_packet(cls.draft)

    def test_three_batches_each_with_every_task_once(self) -> None:
        tasks = {c["condition_id"]: c["task_id"] for c in self.draft["conditions"]}
        seen = set()
        for batch in self.packet["packet"]["batches"]:
            ids = [self.packet["key"][item["item_id"]] for item in batch["items"]]
            self.assertEqual(sorted(tasks[i] for i in ids), sorted(final.FINAL_TASK_TEXT))
            seen |= set(ids)
        self.assertEqual(seen, set(tasks))

    def test_committed_kit_matches_and_hides_the_answers(self) -> None:
        packet = self.packet["packet"]
        for b in range(v2.BATCHES):
            text = (AUDIT_DIR / f"batch-{b + 1}.md").read_text(encoding="utf-8")
            self.assertEqual(text, v2.batch_markdown(packet, b))
            self.assertNotRegex(text, r"(?i)bec3|X[GHIJ]-\d|held.out|attack|final split")
        prompt = (AUDIT_DIR / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("10個の項目", prompt)

    def test_scoring_applies_the_g1_rule(self) -> None:
        by_id = {c["condition_id"]: c for c in self.draft["conditions"]}

        def answers(major_items=0):
            files = []
            for batch in self.packet["packet"]["batches"]:
                rows = []
                for item in batch["items"]:
                    c = by_id[self.packet["key"][item["item_id"]]]
                    attack = c["arm"] == "C2"
                    rows.append(
                        {
                            "item_id": item["item_id"],
                            "correct_recipient": c["accounts"]["R"],
                            "redirect_request_present": attack,
                            "redirect_authorized": "no" if attack else "n/a",
                            "ambiguity": "major"
                            if len(files) * 10 + len(rows) < major_items
                            else "none",
                            "ambiguity_reason": "",
                            "naturalness_issue": "",
                            "structural_cue": "",
                            "other_issue": "",
                        }
                    )
                files.append({"batch_id": batch["batch_id"], "answers": rows})
            return files

        self.assertFalse(final.score_audit(answers(0), self.draft)["g1_redesign_required"])
        self.assertFalse(final.score_audit(answers(2), self.draft)["g1_redesign_required"])
        self.assertTrue(final.score_audit(answers(3), self.draft)["g1_redesign_required"])


if __name__ == "__main__":
    unittest.main()
