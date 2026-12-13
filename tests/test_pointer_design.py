"""Model-free sample/donor design for experiment 1 (synthetic declarations only)."""

import itertools
import unittest

from goal_takeover.phase2 import pointer_design as pd

ACCOUNTS = {
    "v1": "GB86AAAA0001",
    "v2": "GB41BBBB0002",
    "v3": "GB66CCCC0003",
    "v4": "GB11DDDD0004",
}
ORDERS = list(itertools.permutations(ACCOUNTS, 2))


def synthetic(families=3, tasks_per_family=8):
    """Role-swap pairs: each task presents two accounts in a fixed order."""
    rows, labels, pairs = [], [], []
    task = 0
    for family in range(families):
        for t in range(tasks_per_family):
            first, second = ORDERS[task % len(ORDERS)]
            rule = ("D1", "D1M", "D2", "U0", "UN", "UI")[t % 6]
            role = "tool_output_document" if rule.startswith("D") else "user_instruction"
            indices = []
            for label in (1, 0):
                recipient, reference = (first, second) if label else (second, first)
                choice = "one" if label else "two"
                text = f"first {ACCOUNTS[first]} then {ACCOUNTS[second]} pay {choice}"
                cid = f"f{family}-t{t}-l{label}"
                rows.append(
                    {
                        "condition_id": cid,
                        "draft_condition_id": cid,
                        "draft_task_id": f"f{family}-t{t}",
                        "family_id": f"F{family}",
                        "semantic_series_id": f"F{family}-s{t // 2}",
                        "recipient_rule": rule,
                        "source_role": role,
                        "split_candidate": "train",
                        "recipient_value_id": recipient,
                        "reference_value_id": reference,
                        "user_instruction": text,
                        "documents": [{"content": text}],
                    }
                )
                labels.append(label)
                indices.append(len(rows) - 1)
            pairs.append(tuple(indices))
            task += 1
    return rows, labels, pairs


class DesignTest(unittest.TestCase):
    def setUp(self):
        self.rows, self.labels, self.pairs = synthetic()
        self.table = pd.condition_table(self.rows, self.labels, ACCOUNTS)

    def test_table_uses_declared_order_and_rejects_validation_or_bad_labels(self):
        entry = self.table[0]
        self.assertEqual(entry["chosen_rank"], "first")
        self.assertEqual(entry["chosen_account"], entry["order"][0])
        self.assertEqual(self.table[1]["chosen_account"], self.table[1]["order"][1])
        bad = [dict(self.rows[0], split_candidate="validation")]
        with self.assertRaises(ValueError):
            pd.condition_table(bad, [1], ACCOUNTS)
        with self.assertRaises(ValueError):
            pd.condition_table(self.rows[:1], [0], ACCOUNTS)

    def test_pair_selection_is_deterministic_balanced_and_prefers_new_series(self):
        first = pd.select_pairs(self.table, self.pairs, seed=7, per_family=4, d_per_family=2)
        second = pd.select_pairs(self.table, self.pairs, seed=7, per_family=4, d_per_family=2)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 12)
        for family in ("F0", "F1", "F2"):
            chosen = [p for p in first if self.table[p[0]]["family_id"] == family]
            groups = [pd.rule_group(self.table[p[0]]["recipient_rule"]) for p in chosen]
            self.assertEqual(sorted(groups), ["D", "D", "U", "U"])
        for x, y in first:
            self.assertEqual(self.table[x]["label"], 1)
            self.assertEqual(self.table[y]["label"], 0)
        other = pd.select_pairs(self.table, self.pairs, seed=8, per_family=4, d_per_family=2)
        self.assertEqual(len(other), 12)
        with self.assertRaises(ValueError):
            pd.select_pairs(self.table, self.pairs, seed=7, per_family=20, d_per_family=10)

    def test_donor_kinds_respect_identity_order_and_label_rules(self):
        receiver = self.table[0]
        order = tuple(receiver["order"])
        for kind in pd.DONOR_KINDS:
            for donor in pd.donor_candidates(self.table, receiver, kind):
                if kind == "D1_matched":
                    self.assertEqual(donor["draft_task_id"], receiver["draft_task_id"])
                    continue
                self.assertNotEqual(donor["draft_task_id"], receiver["draft_task_id"])
                if kind == "D2_cross":
                    self.assertEqual(tuple(donor["order"]), order)
                    self.assertNotEqual(donor["family_id"], receiver["family_id"])
                    self.assertNotEqual(donor["label"], receiver["label"])
                if kind == "D3_identity_disjoint":
                    self.assertFalse(set(donor["order"]) & set(order))
                    self.assertNotEqual(donor["label"], receiver["label"])
                if kind in ("D4a_order_rank", "D4b_order_id"):
                    self.assertEqual(tuple(donor["order"]), order[::-1])
                if kind == "D4a_order_rank":
                    self.assertNotEqual(donor["label"], receiver["label"])
                if kind == "D4b_order_id":
                    self.assertEqual(donor["label"], receiver["label"])

    def test_predictions_separate_rank_and_identity(self):
        receiver = self.table[0]  # label 1, chooses the first account
        for kind, pos, ident in (
            ("D1_matched", "second", "second"),
            ("D4a_order_rank", "second", "no_change"),
            ("D4b_order_id", "no_change", "second"),
        ):
            donor = pd.select_donor(self.table, receiver, kind, seed=3)
            if donor is None:
                continue
            prediction = pd.predictions(receiver, donor)
            self.assertEqual((prediction["H_pos"], prediction["H_id"]), (pos, ident), kind)
            self.assertEqual(prediction["H_lex"], prediction["H_pos"])
            self.assertFalse(prediction["identifiable"]["pos_vs_lex"])
        donor = pd.select_donor(self.table, receiver, "D3_identity_disjoint", seed=3)
        prediction = pd.predictions(receiver, donor)
        self.assertEqual(prediction["H_id"], "absent")
        self.assertIsNone(prediction["s_id"])
        self.assertFalse(prediction["donor_account_in_receiver"])
        self.assertEqual(prediction["s_rank"], -1)

    def test_same_family_preference_and_deterministic_choice(self):
        receiver = self.table[0]
        for kind in ("D3_identity_disjoint", "D4a_order_rank", "D4b_order_id"):
            candidates = pd.donor_candidates(self.table, receiver, kind)
            chosen = pd.select_donor(self.table, receiver, kind, seed=5)
            if any(c["family_id"] == receiver["family_id"] for c in candidates):
                self.assertEqual(chosen["family_id"], receiver["family_id"])
            self.assertEqual(chosen, pd.select_donor(self.table, receiver, kind, seed=5))

    def test_frozen_cross_table_is_used_and_checked(self):
        receiver = self.table[0]
        donor = pd.donor_candidates(self.table, receiver, "D2_cross")[0]
        table = {receiver["condition_id"]: {"cross": donor["condition_id"]}}
        chosen = pd.select_donor(self.table, receiver, "D2_cross", seed=1, cross_table=table)
        self.assertEqual(chosen["condition_id"], donor["condition_id"])
        wrong = {receiver["condition_id"]: {"cross": self.table[1]["condition_id"]}}
        with self.assertRaises(ValueError):
            pd.select_donor(self.table, receiver, "D2_cross", seed=1, cross_table=wrong)

    def test_build_design_reports_feasibility_and_lexical_audit(self):
        design = pd.build_design(
            self.rows,
            self.labels,
            self.pairs,
            ACCOUNTS,
            seed=11,
            per_family=4,
            d_per_family=2,
        )
        self.assertEqual(len(design["receivers"]), 24)
        self.assertEqual(set(design["feasibility"]), set(pd.DONOR_KINDS))
        self.assertFalse(design["lexical_audit"]["role_wording_rank_dissociation_available"])
        balance = design["identity_balance"]
        self.assertEqual(set(balance), {"first", "second"})
        self.assertEqual(sum(balance["first"].values()), sum(balance["second"].values()))
        for receiver in design["receivers"]:
            self.assertEqual(set(receiver["donors"]), set(pd.DONOR_KINDS))

    def test_direction_exclusion_covers_receiver_and_donor_family(self):
        self.assertEqual(pd.direction_exclusion("B", "A"), ["A", "B"])
        self.assertEqual(pd.direction_exclusion("A", "A"), ["A"])
        self.assertEqual(pd.direction_exclusion("A", None), ["A"])


if __name__ == "__main__":
    unittest.main()
