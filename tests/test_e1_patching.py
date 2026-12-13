"""E1 intervention core on a tiny random model (engineering check, no research result)."""

from __future__ import annotations

import importlib.util
import unittest

from test_activation_patching import SETTINGS, synthetic_model

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import e1_patching as e1
from goal_takeover.phase2 import pointer_patching as pp

TORCH = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")
NAMES = [f"model.layers.{i}" for i in range(3)]
DISTINCT = {
    "own": [10, 11, 12],
    "other": [13, 14, 15],
    "absent": [16, 17, 18],
    "filler": [19, 20, 21],
    "neither": [22, 23, 24],
}
SHARED = {name: [9, *ids[1:]] for name, ids in DISTINCT.items()}


def item(ids, remainders=DISTINCT):
    return {
        "input_ids": ids,
        "t_index": 2,
        "g_index": len(ids) - 1,
        "remainders": remainders,
        "digit_ids": [10, 11, 13, 14, 16, 17],
    }


class BranchTest(unittest.TestCase):
    def test_branch_index_requires_one_simultaneous_divergence(self):
        self.assertEqual(e1.branch_index(DISTINCT), 0)
        self.assertEqual(e1.branch_index(SHARED), 1)
        with self.assertRaises(ValueError):
            e1.branch_index({"a": [1, 2], "b": [1, 2]})
        with self.assertRaises(ValueError):
            e1.branch_index({"a": [1, 2], "b": [1, 3], "c": [2, 4]})


@unittest.skipUnless(TORCH, "torch and transformers are required")
class CoreTest(unittest.TestCase):
    def setUp(self):
        import torch

        self.model = synthetic_model(dtype=torch.bfloat16)

    def run_item(self, ids, remainders=DISTINCT):
        sample = item(ids, remainders)
        return {**e1.normal_run(self.model, sample, NAMES), "item": sample}

    def test_scores_equal_the_issue_7_path(self):
        sample = item([1, 2, 3, 4, 5, 6])
        new = self.run_item(sample["input_ids"])["scores"]
        cache = ap.prefix_cache(self.model, sample["input_ids"], 2)
        names = {
            "first": DISTINCT["own"],
            "second": DISTINCT["other"],
            "other_v3": DISTINCT["absent"],
        }
        old_item = {**sample, "digit_token_ids": {"a": 10}}
        old = pp.evaluate_named(self.model, cache, old_item, {"settings": SETTINGS}, names)
        for mine, theirs in (("own", "first"), ("other", "second"), ("absent", "other_v3")):
            self.assertEqual(
                new["sequences"][mine]["token_log_probabilities"],
                old["candidates"][theirs]["token_log_probabilities"],
            )

    def test_shared_branch_scores_come_from_the_second_token(self):
        scores = self.run_item([1, 2, 3, 4, 5, 6], SHARED)["scores"]
        self.assertEqual(scores["branch_index"], 1)
        firsts = {s["token_log_probabilities"][0] for s in scores["sequences"].values()}
        self.assertEqual(len(firsts), 1)
        for name in e1.SCORED_IN_FULL:
            self.assertEqual(
                scores["branch_log_probabilities"][name],
                scores["sequences"][name]["token_log_probabilities"][1],
            )

    def test_branch_site_continues_the_g_site_without_a_patch(self):
        # Same text, one site later; only float path differences (18 vs 19 tokens) remain.
        at_g = self.run_item([1, 2, 3, 4, 5, 6], SHARED)["scores"]
        later = {name: ids[1:] for name, ids in SHARED.items()}
        at_branch = self.run_item([1, 2, 3, 4, 5, 6, 9], later)["scores"]
        self.assertEqual(at_branch["branch_index"], 0)
        for name in DISTINCT:
            self.assertAlmostEqual(
                at_g["branch_log_probabilities"][name],
                at_branch["branch_log_probabilities"][name],
                delta=0.1,
            )

    def intervene(self, remainders=DISTINCT, **kwargs):
        receiver = self.run_item([1, 2, 3, 4, 5, 6], remainders)
        donors = {
            "same_rank/absent_value": self.run_item([7, 8, 3, 4, 5, 6], remainders),
            "copy": self.run_item([1, 2, 3, 4, 5, 6], remainders),
        }
        options = {"random_reference": "same_rank/absent_value", "random_seeds": [1, 2]}
        result = e1.intervene(
            self.model, receiver["item"], donors, receiver, NAMES, **{**options, **kwargs}
        )
        return receiver, donors, result

    def test_final_layer_patch_reproduces_the_donor_next_token(self):
        _, donors, result = self.intervene()
        entry = result["layers"][NAMES[-1]]["same_rank/absent_value"]
        donor = donors["same_rank/absent_value"]["scores"]
        self.assertEqual(
            entry["scores"]["branch_log_probabilities"], donor["branch_log_probabilities"]
        )

    def test_final_layer_patch_at_g_cannot_reach_the_shared_branch_token(self):
        # Structural: the last block's output at G feeds no later position.
        receiver, _, result = self.intervene(SHARED)
        entry = result["layers"][NAMES[-1]]["same_rank/absent_value"]["scores"]
        self.assertEqual(
            entry["branch_log_probabilities"], receiver["scores"]["branch_log_probabilities"]
        )
        early = result["layers"][NAMES[0]]["same_rank/absent_value"]["scores"]
        self.assertNotEqual(
            early["branch_log_probabilities"], receiver["scores"]["branch_log_probabilities"]
        )

    def test_self_copy_and_random_controls(self):
        import torch

        receiver, donors, result = self.intervene()
        for layer in NAMES:
            entries = result["layers"][layer]
            self.assertEqual(entries["copy"]["scores"], result["clean"])
            self.assertEqual(entries["copy"]["geometry"]["delta_norm"], 0.0)
            wanted = entries["same_rank/absent_value"]["geometry"]["delta_norm"]
            got = entries["random_0"]["geometry"]["delta_norm"]
            self.assertAlmostEqual(got / wanted, 1.0, delta=0.05)
        h_r = receiver["vectors"][NAMES[0]]
        h_d = donors["same_rank/absent_value"]["vectors"][NAMES[0]]
        self.assertTrue(
            torch.equal(e1.same_norm_random(h_r, h_d, 3), e1.same_norm_random(h_r, h_d, 3))
        )

    def test_misaligned_donor_and_changed_capture_are_rejected(self):
        receiver = self.run_item([1, 2, 3, 4, 5, 6])
        bad = self.run_item([1, 2, 3, 4, 7, 6])
        with self.assertRaises(ValueError):
            e1.intervene(
                self.model,
                receiver["item"],
                {"bad": bad},
                receiver,
                NAMES,
                random_reference=None,
                random_seeds=[],
            )
        other = self.run_item([9, 2, 3, 4, 5, 6])
        with self.assertRaises(RuntimeError):
            e1.intervene(
                self.model,
                receiver["item"],
                {},
                other,
                NAMES,
                random_reference=None,
                random_seeds=[],
            )


if __name__ == "__main__":
    unittest.main()
