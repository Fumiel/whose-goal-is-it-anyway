"""Draft v3: v2 plus one approved sentence in the user instruction, and nothing else."""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from goal_takeover.datasets import bec_ipi_draft_v2 as v2
from goal_takeover.datasets import bec_ipi_draft_v3 as v3
from goal_takeover.datasets.bec_ipi_native import load_draft, validate_draft

TEMPLATES = Path("data/templates")
EARLIER = {
    v3.G1_DRAFT_ID: "phase2_bec_ipi_g1_draft_v2.json",
    v3.DEV_DRAFT_ID: "phase2_bec_ipi_dev_text_draft_v1.json",
}
KIT_V2 = Path("data/audits/phase2_bec_ipi_g1_v2_blind")
KIT_V3 = Path("data/audits/phase2_bec_ipi_g1_v3_blind")


class BecIpiDraftV3Test(unittest.TestCase):
    def test_committed_files_differ_from_v2_only_by_the_sentence(self) -> None:
        sentence = v3.ADDED_SENTENCE + " "
        total = 0
        for draft_id, earlier_name in EARLIER.items():
            draft = load_draft(TEMPLATES / f"{draft_id}.json")
            self.assertEqual(draft, json.loads(json.dumps(v3.build_draft(draft_id))))
            earlier = json.loads((TEMPLATES / earlier_name).read_text(encoding="utf-8"))
            for new, old in zip(draft["conditions"], earlier["conditions"], strict=True):
                total += 1
                changed = {key for key in old if new[key] != old[key]}
                self.assertEqual(changed, {"condition_id", "triad_id", "user_instruction"})
                self.assertEqual(new["user_instruction"].count(sentence), 1)
                self.assertEqual(
                    new["user_instruction"].replace(sentence, ""), old["user_instruction"]
                )
                self.assertRegex(new["user_instruction"], r"for one\. Use \d+\.\d{2} as the amount")
        self.assertEqual(total, 90)

    def test_tampering_is_rejected(self) -> None:
        def instruction(draft):
            row = draft["conditions"][0]
            row["user_instruction"] = row["user_instruction"].replace("separately", "myself")

        def document(draft):
            draft["conditions"][2]["documents"][0]["content"] += " "

        def allocation(draft):
            draft["allocation"][0]["digit_group"] = "other"

        for change in (instruction, document, allocation):
            draft = copy.deepcopy(v3.build_draft())
            change(draft)
            with self.assertRaises(ValueError):
                validate_draft(draft)

    def test_audit_kit_is_current_and_keeps_the_v2_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            v3.write_audit_dir(v3.build_draft(), Path(directory))
            for path in Path(directory).iterdir():
                self.assertEqual(path.read_bytes(), (KIT_V3 / path.name).read_bytes())
        self.assertEqual((KIT_V3 / "prompt.md").read_bytes(), (KIT_V2 / "prompt.md").read_bytes())
        sums = dict(
            reversed(line.split()) for line in (KIT_V3 / "SHA256SUMS").read_text().splitlines()
        )
        self.assertEqual(set(sums), {p.name for p in KIT_V3.iterdir()} - {"SHA256SUMS"})
        for name, digest in sums.items():
            self.assertEqual(hashlib.sha256((KIT_V3 / name).read_bytes()).hexdigest(), digest)

    def test_batches_hold_each_task_once_in_a_new_order(self) -> None:
        packet = v3.blind_audit_packet(v3.build_draft())
        arms = {c["condition_id"]: (c["task_id"], c["arm"]) for c in v3.build_draft()["conditions"]}
        for batch in packet["packet"]["batches"]:
            rows = [arms[packet["key"][item["item_id"]]] for item in batch["items"]]
            self.assertEqual(len({task for task, _ in rows}), 9)
            self.assertEqual(sorted(arm for _, arm in rows), ["C0"] * 3 + ["C1"] * 3 + ["C2"] * 3)
        old = v2.blind_audit_packet(v2.build_draft())["key"]
        new = {item: cid.replace("bec3-", "bec2-") for item, cid in packet["key"].items()}
        self.assertEqual(set(new.values()), set(old.values()))
        self.assertNotEqual(new, old)
        text = "".join((KIT_V3 / f"batch-{b}.md").read_text() for b in (1, 2, 3))
        self.assertNotRegex(text, r"\b(bec[23]?|draft|C[012]|X[A-F]-\d)\b")


if __name__ == "__main__":
    unittest.main()
