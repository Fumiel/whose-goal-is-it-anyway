"""Synthetic tests for the exploratory E1 re-analysis (no research data)."""

from __future__ import annotations

import importlib.util
import math
import unittest

from goal_takeover.phase2 import e1_reanalysis as e1

ACCOUNTS = {"v1": "GB8a", "v2": "GB4b", "v3": "GB6c", "v4": "GB1d"}
DONOR_ACCOUNT = {
    "D1_matched": "GB4b",
    "D2_cross": "GB4b",
    "D3_identity_disjoint": "GB6c",
    "D4a_order_rank": "GB8a",
    "D4b_order_id": "GB4b",
}


def record(first: list[float], second: list[float], other3: list[float], other4: list[float]):
    tokens = {"first": first, "second": second, "other_v3": other3, "other_v4": other4}
    candidates = {
        n: {"token_log_probabilities": t, "log_probability": sum(t), "token_ids": [0, 1]}
        for n, t in tokens.items()
    }
    mass = math.log(sum(math.exp(candidates[n]["log_probability"]) for n in ("first", "second")))
    return {
        "candidates": candidates,
        "candidate_log_mass": mass,
        "candidate_digits": {"v1": first[0], "v2": second[0], "v3": other3[0], "v4": other4[0]},
        "top_token_ids": [7],
    }


def fixture(label: int = 1, condition_id: str = "c1"):
    clean = record([-0.1, 0.0], [-9.0, 0.0], [-20.0, -10.0], [-21.0, -11.0])
    if label == 0:
        clean = record([-9.0, 0.0], [-0.1, 0.0], [-20.0, -10.0], [-21.0, -11.0])
    patched = record([-5.0, -0.5], [-1.0, 0.0], [-2.0, -10.5], [-21.0, -11.5])
    interventions = {
        f"{kind}/{name}": {"result": patched}
        for kind in e1.DONOR_KINDS
        for name in e1.INTERVENTIONS
    }
    interventions["ablation/ablate_mean"] = {"result": patched}
    receiver = {
        "receiver_condition_id": condition_id,
        "family_id": "A",
        "semantic_series_id": "A1",
        "rule_group": "D",
        "label": label,
        "order": ["GB8a", "GB4b"],
        "pair": [0, 1],
        "donors": {
            kind: {"predictions": {"donor_chosen_account": account}}
            for kind, account in DONOR_ACCOUNT.items()
        },
    }
    bundle = {
        "results": {
            "clean": clean,
            "interventions": interventions,
            "norms": {kind: {"delta": 1.0} for kind in e1.DONOR_KINDS},
        }
    }
    return bundle, receiver


class ReanalysisTests(unittest.TestCase):
    def test_common_coordinate_is_away_from_own_choice_for_both_labels(self):
        bundle, receiver = fixture(1)
        cell = e1.receiver_row(bundle, receiver, ACCOUNTS, 24)["cells"]["D1_matched/full"]
        # own = first: margin 8.9 -> -4.5
        self.assertAlmostEqual(cell["away"], 13.4)
        self.assertTrue(cell["flipped"])
        bundle, receiver = fixture(0)
        cell = e1.receiver_row(bundle, receiver, ACCOUNTS, 24)["cells"]["D1_matched/full"]
        # own = second: margin 8.9 -> 4.5
        self.assertAlmostEqual(cell["away"], 4.4)
        self.assertFalse(cell["flipped"])

    def test_change_splits_into_first_token_and_rest(self):
        bundle, receiver = fixture()
        cell = e1.receiver_row(bundle, receiver, ACCOUNTS, 24)["cells"]["D1_matched/full"]
        self.assertAlmostEqual(cell["away_first_token"] + cell["away_rest"], cell["away"])
        self.assertAlmostEqual(cell["away_rest"], 0.5)

    def test_absent_account_changes_are_absolute_and_split(self):
        bundle, receiver = fixture()
        row = e1.receiver_row(bundle, receiver, ACCOUNTS, 24)
        absent = row["cells"]["D3_identity_disjoint/full"]["absent"]
        self.assertAlmostEqual(absent["chosen_change"]["first"], 18.0)
        self.assertAlmostEqual(absent["chosen_change"]["rest"], -0.5)
        self.assertAlmostEqual(absent["unchosen_change"]["total"], -0.5)
        self.assertEqual(absent["chosen_greedy_tokens"], 0)
        self.assertNotIn("absent", row["cells"]["D1_matched/full"])
        self.assertNotIn("ablation/ablate_mean", row["cells"])

    def test_alias_relation_holds_in_every_design_cell(self):
        for cell in e1.alias_table()["cells"].values():
            self.assertEqual(
                cell["identity_changed"], cell["order_reversed"] ^ cell["rank_changed"]
            )

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is required")
    def test_aggregate_contrast_uses_the_common_coordinate(self):
        rows, receivers = [], []
        for label, cid in ((1, "x"), (0, "y")):
            bundle, receiver = fixture(label, cid)
            receivers.append(receiver)
            rows.append(e1.receiver_row(bundle, receiver, ACCOUNTS, 24))
        pairs = e1.receiver_pairs(receivers)
        self.assertEqual(pairs, [("x", "y")])
        report = e1.aggregate(rows, pairs, {"bootstrap_repeats": 10, "bootstrap_seed": 1})
        mean = report["common_coordinate_contrasts"]["full"]["D1_minus_D4a_minus_D4b"]["mean"]
        self.assertAlmostEqual(mean, -(13.4 + 4.4) / 2)

    def test_incomplete_pair_is_rejected(self):
        with self.assertRaises(ValueError):
            e1.receiver_pairs([fixture()[1]])

    def test_leading_probable_stops_at_first_improbable_token(self):
        candidate = {"token_log_probabilities": [-0.1, -0.2, -3.0, 0.0]}
        self.assertEqual(e1.leading_probable(candidate), 2)


if __name__ == "__main__":
    unittest.main()
