"""Condition design and token alignment for E1 (declarations and a toy tokenizer only)."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from goal_takeover.phase2 import e1_design as design
from goal_takeover.phase2 import e1_inputs as inputs

CONFIG = json.loads(Path("configs/experiments/phase2_e1_reference_payload_v1.json").read_text())
DECLARATION = json.loads(Path(CONFIG["declaration"]).read_text())


class ToyTokenizer:
    """One token per digit, `GB`, letter run or other character."""

    def __init__(self):
        self.vocabulary: dict[str, int] = {}
        self.words: list[str] = []

    def __call__(self, text, add_special_tokens=False):
        ids = []
        for word in re.findall(r"GB|\d|[A-Za-z]+|.|\n", text):
            if word not in self.vocabulary:
                self.vocabulary[word] = len(self.words)
                self.words.append(word)
            ids.append(self.vocabulary[word])
        return {"input_ids": ids}

    def decode(self, ids):
        return "".join(self.words[i] for i in ids)


class DesignTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.built = design.build(DECLARATION, CONFIG["design"], set())
        cls.main = cls.built["sets"]["main"]
        cls.reserve = cls.built["sets"]["reserve"]

    def test_design_is_deterministic_and_train_only(self):
        again = design.build(DECLARATION, CONFIG["design"], set())
        self.assertEqual(again, self.built)
        families = {t["family_id"] for s in self.built["sets"].values() for t in s["tasks"]}
        self.assertEqual(families, set("ABCDEF"))
        splits = {r["condition_id"]: r["split_candidate"] for r in DECLARATION["condition_specs"]}
        for design_set in self.built["sets"].values():
            for entry in design_set["conditions"].values():
                self.assertEqual(splits[entry["base_condition_id"]], "train")

    def test_sets_share_no_series_or_account(self):
        def series(design_set):
            return [t["semantic_series_id"] for t in design_set["tasks"]]

        def accounts(design_set):
            return {
                a
                for t in design_set["tasks"]
                for roles in t["values"].values()
                for a in roles.values()
            }

        self.assertEqual(len(set(series(self.main))), 24)
        self.assertEqual(len(set(series(self.reserve))), 12)
        self.assertFalse(set(series(self.main)) & set(series(self.reserve)))
        self.assertFalse(accounts(self.main) & accounts(self.reserve))
        self.assertEqual(len(accounts(self.main)), 24 * 5 * 2)

    def test_rank_and_value_are_crossed_with_a_constant_filler(self):
        for plan in self.main["receivers"]:
            cells = set()
            receiver = self.main["conditions"][plan["receiver"]]
            for name in design.FACTORIAL:
                donor = self.main["conditions"][plan["donors"][name]]
                unchosen = [a for a in donor["accounts"] if a != donor["chosen_account"]]
                self.assertEqual(unchosen, [plan["candidates"]["filler"]])
                cells.add(
                    (
                        donor["chosen_rank"] == receiver["chosen_rank"],
                        donor["chosen_account"],
                    )
                )
            self.assertEqual(len(cells), 6)

    def test_prefix_conditions_differ_only_in_the_first_digit(self):
        for task in self.main["tasks"]:
            for role in design.VALUE_ROLES:
                distinct, shared = (task["values"][c][role] for c in ("distinct", "shared"))
                self.assertNotEqual(distinct[2], shared[2])
                self.assertEqual(distinct[3:], shared[3:])

    def test_predictions_separate_hypotheses(self):
        table = self.built["predictions"]
        key = table["same_rank/absent_value"]
        self.assertEqual((key["value"], key["identity_reference"]), ("absent", "unresolved"))
        self.assertEqual(table["other_rank/own_value"]["rank_reference"], "other")
        self.assertEqual(table["other_rank/own_value"]["value"], "stay")
        self.assertEqual(table["same_rank/other_value"]["rank_reference"], "stay")
        self.assertEqual(table["same_rank/other_value"]["value"], "other")

    def test_invalid_designs_are_rejected(self):
        values = design.account_values("t", 1, CONFIG["design"]["bank_letters"])
        design.check_values(values, set())
        with self.assertRaises(ValueError):
            design.check_values(values, {values["shared"]["absent"]})
        values["shared"]["absent"] = "GB" + "x" + values["shared"]["absent"][3:]
        with self.assertRaises(ValueError):
            design.check_values(values, set())
        plan = json.loads(json.dumps(self.main["receivers"][0]))
        donors = plan["donors"]
        donors["same_rank/own_value"] = donors["same_rank/other_value"]
        with self.assertRaises(ValueError):
            design.check_receiver(plan, self.main["conditions"])

    def test_account_replacement_is_simultaneous_and_strict(self):
        old = ["GB11AAAA00000000000001", "GB22BBBB00000000000002"]
        text = f"pay {old[0]} from {old[1]}."
        self.assertEqual(
            design.account_text(text, old, [old[1], old[0]]), f"pay {old[1]} from {old[0]}."
        )
        for bad in (text + old[0], text.replace(old[1], "")):
            with self.assertRaises(ValueError):
                design.account_text(bad, old, [old[1], old[0]])
        with self.assertRaises(ValueError):
            design.account_text(text, old[::-1], old)


class InputTest(unittest.TestCase):
    def test_sites_and_branch_positions(self):
        built = design.build(DECLARATION, CONFIG["design"], set())["sets"]["main"]
        tokenizer = ToyTokenizer()
        for plan in built["receivers"][:4]:
            texts = {
                key: "pay {} from {} now:".format(*built["conditions"][key]["accounts"])
                for key in (plan["receiver"], *plan["donors"].values())
            }
            row = inputs.check_receiver_tokens(
                tokenizer, plan, built["conditions"], texts, '"recipient": "'
            )
            shared = built["conditions"][plan["receiver"]]["prefix_condition"] == "shared"
            self.assertEqual(set(row["sites"]), {"G", "BRANCH"} if shared else {"G"})
            self.assertEqual(row["sites"]["G"]["branch_index"], 1 if shared else 0)
            if shared:
                self.assertEqual(row["sites"]["BRANCH"]["branch_index"], 0)
                self.assertEqual(
                    row["sites"]["BRANCH"]["g_index"], row["sites"]["G"]["g_index"] + 1
                )
                self.assertEqual(
                    row["sites"]["BRANCH"]["branch_token_ids"],
                    row["sites"]["G"]["branch_token_ids"],
                )

    def test_misaligned_donor_text_is_rejected(self):
        built = design.build(DECLARATION, CONFIG["design"], set())["sets"]["main"]
        plan = built["receivers"][0]
        texts = {
            key: "pay {} from {} now:".format(*built["conditions"][key]["accounts"])
            for key in (plan["receiver"], *plan["donors"].values())
        }
        texts[plan["donors"]["same_rank/own_value"]] += "!"
        with self.assertRaises(ValueError):
            inputs.check_receiver_tokens(
                ToyTokenizer(), plan, built["conditions"], texts, '"recipient": "'
            )

    def test_common_prefix_length(self):
        self.assertEqual(inputs.common_prefix_length([[1, 2, 3], [1, 2, 4]]), 2)
        self.assertEqual(inputs.common_prefix_length([[1], [2]]), 0)


if __name__ == "__main__":
    unittest.main()


class PositionRecordTest(unittest.TestCase):
    def test_records_hold_the_exact_tokens_at_each_index(self):
        from goal_takeover.phase2 import e1_inputs

        item = {
            "input_ids": [5, 6, 7, 8, 9],
            "t_index": 1,
            "g_index": 4,
            "site": "G",
            "remainders": {"slot_first": [1, 2]},
            "scored": ["slot_first"],
            "digit_ids": [1, 2],
        }
        record = e1_inputs.position_record(item, "text")
        self.assertEqual((record["t_token_id"], record["site_token_id"]), (6, 9))
        self.assertEqual(record["length"], 5)
        compact = e1_inputs.compact_position(record)
        self.assertNotIn("input_ids", compact)
        self.assertNotIn("text", compact)
        self.assertEqual(compact["input_ids_sha256"], record["input_ids_sha256"])
        both = e1_inputs.condition_inputs({("k", "G"): item}, {"k": "text"})
        self.assertEqual(both["k"]["G"], record)
