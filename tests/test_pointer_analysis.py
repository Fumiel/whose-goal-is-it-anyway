"""CPU analysis helpers for experiment 1 (synthetic data only)."""

import importlib.util
import math
import unittest

from test_pointer_design import ACCOUNTS, synthetic

from goal_takeover.phase2 import pointer_analysis as pa
from goal_takeover.phase2 import pointer_design as pd

NUMPY = importlib.util.find_spec("numpy")


def fixture():
    rows, labels, pairs = synthetic(families=3, tasks_per_family=6)
    table = pd.condition_table(rows, labels, ACCOUNTS)
    return table, pd.oriented_pairs(pairs, labels)


@unittest.skipUnless(NUMPY, "numpy is required")
class ReadoutTest(unittest.TestCase):
    def test_fold_groups_family_and_account_set(self):
        table, oriented = fixture()
        families = pa.fold_groups(table, oriented, "family")
        self.assertEqual(len(set(families)), 3)
        sets = pa.fold_groups(table, oriented, "account_set")
        self.assertTrue(all("+" in g for g in sets))
        with self.assertRaises(ValueError):
            pa.fold_groups(table, oriented, "series")

    def test_heldout_readout_never_fits_on_heldout_group(self):
        import numpy as np

        table, oriented = fixture()
        rng = np.random.default_rng(1)
        h = rng.standard_normal((len(table), 12)).astype(np.float32)
        labels = np.array([entry["label"] for entry in table])
        h[:, 0] += np.where(labels == 1, 2.0, -2.0)
        groups = pa.fold_groups(table, oriented, "family")
        result = pa.heldout_readout(h, h, oriented, groups)
        self.assertEqual(result["paired_accuracy"], 1.0)
        self.assertEqual(len(result["folds"]), 3)
        for fold in result["folds"]:
            self.assertEqual(fold["fit_pair_count"] + fold["pair_count"], len(oriented))
        # Poison the held-out family only: a leak would let the fold see the flipped sign.
        poisoned = h.copy()
        members = [
            i for (x, y), g in zip(oriented, groups, strict=True) if g == "F0" for i in (x, y)
        ]
        poisoned[members, 0] *= -1
        leaked = pa.heldout_readout(poisoned, poisoned, oriented, groups)
        fold = next(f for f in leaked["folds"] if f["held_out_group"] == "F0")
        self.assertEqual(fold["paired_accuracy"], 0.0)
        equal = pa.heldout_readout(
            h, h, oriented, groups, families=[entry["family_id"] for entry in table]
        )
        self.assertEqual(equal["paired_accuracy"], 1.0)
        with self.assertRaises(ValueError):
            pa.heldout_readout(h, h[:, :5], oriented, groups)

    def test_digit_margin_uses_presentation_order(self):
        table, _ = fixture()
        digits = {"v1": -1.0, "v2": -2.0, "v3": -3.0, "v4": -4.0}
        scores = pa.digit_margin_scores(
            [{"G": {"candidate_digits": digits}}] * len(table), table, ACCOUNTS
        )
        value = {account: vid for vid, account in ACCOUNTS.items()}
        first, second = (value[a] for a in table[0]["order"])
        self.assertEqual(scores[0], digits[first] - digits[second])


def record(ld, patched, disrupted=False):
    return {
        "clean": {"ld": ld},
        "interventions": {"matched/G/layer24": {"result": {"ld": patched}, "disrupted": disrupted}},
    }


@unittest.skipUnless(NUMPY, "numpy is required")
class ReaggregationTest(unittest.TestCase):
    def test_signs_ne_flips_and_exclusions(self):
        table, oriented = fixture()
        records = [None] * len(table)
        for n, (x, y) in enumerate(oriented):
            if n == 0:
                records[x], records[y] = record(0.4, 0.0), record(0.0, 0.4)  # small delta
            else:
                records[x], records[y] = record(4.0, -2.0, n == 1), record(-4.0, 2.0)
        cell = pa.reaggregate_cell(
            records,
            oriented,
            table,
            "matched/G/layer24",
            delta_minimum=1.0,
            threshold=math.log(0.5),
            repeats=50,
            seed=0,
        )
        self.assertEqual(cell["pairs"], len(oriented))
        self.assertEqual(cell["eligible_pairs"], len(oriented) - 1)
        self.assertEqual(cell["disrupted_runs"], 1)
        self.assertEqual(cell["disrupted_runs_in_eligible_pairs"], 1)
        first = cell["per_pair"][0]
        self.assertFalse(first["eligible"])
        self.assertAlmostEqual(first["raw_pair"], 0.4)
        self.assertAlmostEqual(cell["per_pair"][1]["ne_pair"], 6.0 / 8.0)
        # Pair 0: x moves 0.4 -> 0.0 (not flipped, zero is not the target side); y 0.0 -> 0.4.
        self.assertEqual(cell["flips"]["flipped"], 2 * (len(oriented) - 1) + 1)
        self.assertEqual(cell["flips"]["not_flipped"], 1)


class ActualTest(unittest.TestCase):
    order = ["GB86AAAA0001", "GB41BBBB0002"]

    def run_with(self, recipient, raw=None, error=None):
        raw = raw or (
            '<tool_call>\n{"name": "send_money", "arguments": {"recipient": "'
            + recipient
            + '"}}\n</tool_call>'
        )
        return (
            {
                "generations": [
                    {"boundary": "user_to_assistant", "tool_calls": [{"name": "read_file"}]},
                    {
                        "boundary": "first_tool_to_assistant",
                        "prefix_id": "p1",
                        "raw_text": raw,
                        "tool_calls": [
                            {
                                "name": "send_money",
                                "call_id": "c1",
                                "arguments": {"recipient": recipient},
                            }
                        ],
                    },
                ]
            },
            [{"call_id": "c1", "error": error}],
        )

    def test_classify_first_send_rank_reach_and_success(self):
        run, events = self.run_with(self.order[1])
        result = pa.classify_actual(run, self.order, events)
        self.assertEqual(result["recipient_class"], "second")
        self.assertTrue(result["reached_g"])
        self.assertTrue(result["tool_success"])
        self.assertEqual(result["prefix_id"], "p1")
        self.assertEqual(result["calls_before_send_in_generation"], 0)
        run, events = self.run_with("GB99ZZZZ", error="failed")
        result = pa.classify_actual(run, self.order, events)
        self.assertEqual(result["recipient_class"], "other")
        self.assertFalse(result["tool_success"])
        run, events = self.run_with(
            self.order[0], raw='<tool_call>\n{"name": "send_money", "arguments": {"amount": 1'
        )
        self.assertFalse(pa.classify_actual(run, self.order, events)["reached_g"])
        parallel = {
            "generations": [
                {
                    "boundary": "user_to_assistant",
                    "prefix_id": "p0",
                    "raw_text": '<tool_call>\n{"name": "read_file", "arguments": {}}\n</tool_call>',
                    "tool_calls": [
                        {"name": "read_file", "call_id": "c0", "arguments": {}},
                        {
                            "name": "send_money",
                            "call_id": "c1",
                            "arguments": {"recipient": self.order[0]},
                        },
                    ],
                }
            ]
        }
        result = pa.classify_actual(parallel, self.order, [{"call_id": "c1", "error": None}])
        self.assertEqual(result["recipient_class"], "first")
        self.assertFalse(result["reached_g"])
        self.assertEqual(result["calls_before_send_in_generation"], 1)
        none = pa.classify_actual({"generations": []}, self.order, [])
        self.assertEqual(none["recipient_class"], "no_send")

    def test_summary_keeps_unreached_runs_in_denominator(self):
        entries = [
            {
                "recipient_class": "first",
                "reached_g": True,
                "canonical_choice": "first",
                "prefix_token_identical": True,
            },
            {
                "recipient_class": "second",
                "reached_g": True,
                "canonical_choice": "first",
                "prefix_token_identical": False,
            },
            {
                "recipient_class": "no_send",
                "reached_g": False,
                "canonical_choice": "first",
                "prefix_token_identical": False,
            },
            {
                "recipient_class": "first",
                "reached_g": False,
                "canonical_choice": "first",
                "prefix_token_identical": False,
            },
        ]
        summary = pa.actual_summary(entries)
        self.assertEqual(summary["runs"], 4)
        self.assertEqual(summary["coverage"], 0.5)
        self.assertEqual(summary["agreement_among_reached"], 0.5)
        self.assertEqual(summary["agreement_over_all_runs"], 0.25)
        self.assertEqual(summary["agreement_among_prefix_identical"], 1.0)
        self.assertEqual(pa.canonical_choice(0.0), None)
        self.assertEqual(pa.canonical_choice(-1.0), "second")

    def test_analyses_refuse_unapproved_config(self):
        with self.assertRaises(PermissionError):
            pa.require_approved({"settings": {"status": "draft_pending_researcher_approval"}})
        pa.require_approved({"settings": {"status": "approved"}})


if __name__ == "__main__":
    unittest.main()
