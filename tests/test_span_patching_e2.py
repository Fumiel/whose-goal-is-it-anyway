"""E2 first-branch causal controls and exact reusable computation, CPU only."""

import copy
import importlib.util
import unittest

from test_span_patching import item, mapping

from goal_takeover.phase2 import span_patching as sp

AVAILABLE = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")


@unittest.skipUnless(AVAILABLE, "torch/transformers required")
class E2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch
        from test_activation_patching import synthetic_model

        cls.model = synthetic_model(layers=4, dtype=torch.float64)

    def pair(self, shared=False):
        a = item()
        a["candidates"] = {"R": [81, 82, 83], "A": [91, 92, 93]}
        b = copy.deepcopy(a)
        b["condition_id"] = "donor"
        b["input_ids"][2] = 123
        if shared:
            for row in (a, b):
                row["input_ids"] += [70, 71, 72, 73, 74]
        return a, b

    def run_patch(self, a, b, positions, **kw):
        return sp.evaluate(
            self.model,
            a,
            donor=b,
            mappings=mapping(b, a, positions, positions),
            module="model.layers.1",
            cache_cut=2,
            **kw,
        )

    def margin(self, r):
        c = r["scores"]["candidates"]
        return c["A"]["token_log_probabilities"][0] - c["R"]["token_log_probabilities"][0]

    def test_all_complement_and_shared_distinct_branch(self):
        for shared in (False, True):
            a, b = self.pair(shared)
            all_pos = list(range(2, len(a["input_ids"])))
            x = [2, 4]
            comp = [i for i in all_pos if i not in x]
            base_a = sp.evaluate(self.model, a, cache_cut=2)
            base_b = sp.evaluate(self.model, b, cache_cut=2)
            all_patch = self.run_patch(a, b, all_pos)
            for name in ("A", "R"):
                self.assertEqual(
                    all_patch["scores"]["candidates"][name]["token_log_probabilities"][0],
                    base_b["scores"]["candidates"][name]["token_log_probabilities"][0],
                )
            t = self.margin(self.run_patch(a, b, x)) - self.margin(base_a)
            r = self.margin(base_b) - self.margin(self.run_patch(b, a, comp))
            delta = self.margin(base_b) - self.margin(base_a)
            self.assertAlmostEqual(t + r - delta, 0, places=12)
            self.assertEqual(len(all_patch["scores"]["branch_top10"]["token_ids"]), 10)
            # Whole-sequence scores remain separate; they are not used in this acceptance check.

    def test_before_difference_and_common_cut_noop_self(self):
        import torch

        a, b = self.pair(True)
        base = sp.evaluate(self.model, a, cache_cut=0)
        for donor in (a, b):
            result = sp.evaluate(
                self.model,
                a,
                donor=donor,
                mappings=mapping(donor, a, [0, 1], [0, 1]),
                module="model.layers.1",
                cache_cut=0,
            )
            self.assertEqual(base["scores"], result["scores"])
        self.assertEqual(
            base["scores"], sp.evaluate(self.model, a, path="full", cache_cut=0)["scores"]
        )
        with self.assertRaises(ValueError):
            sp.evaluate(
                self.model,
                a,
                donor=b,
                mappings=mapping(b, a, [2], [2]),
                module="model.layers.1",
                cache_cut=3,
            )
        for invalid in (-1, True, 2.0, 99):
            with self.assertRaises(ValueError):
                sp.evaluate(self.model, a, cache_cut=invalid)
        with self.assertRaises(ValueError):
            sp.evaluate(self.model, a, path="full", cache_cut=2)
        with self.assertRaises(ValueError):
            sp.forward(
                self.model,
                a["input_ids"],
                3,
                positions=[2],
                module="model.layers.1",
                vectors=torch.ones(1, 16),
            )

    def test_reuse_is_exact_and_does_not_leak_across_order_or_controls(self):
        import torch

        a, b = self.pair(True)
        reuse = sp.ComputationReuse(self.model, maximum_entries=12)
        for positions in ([2, 4], [6], [2, 3, 4, 5, 6], [2, 4]):
            plain = self.run_patch(a, b, positions)
            used = self.run_patch(a, b, positions, reuse=reuse)
            self.assertEqual(plain["scores"], used["scores"])
            self.assertTrue(torch.equal(plain["donor_vectors"], used["donor_vectors"]))
            self.assertTrue(torch.equal(plain["receiver_vectors"], used["receiver_vectors"]))
        self.assertGreater(reuse.hits, 0)
        base = sp.evaluate(self.model, a, cache_cut=2, reuse=reuse)
        again = sp.evaluate(self.model, a, cache_cut=2, reuse=reuse)
        self.assertEqual(base["scores"], again["scores"])
        self.assertEqual(again["timing"]["forward_counts"], {})
        reverse = copy.deepcopy(a)
        reverse["candidates"] = dict(reversed(list(a["candidates"].items())))
        self.assertEqual(
            sp.evaluate(self.model, reverse, cache_cut=2)["scores"]["candidates"],
            sp.evaluate(self.model, reverse, cache_cut=2, reuse=reuse)["scores"]["candidates"],
        )
        # A different cut has a different key, even when its prefix token bytes are a prefix.
        self.assertEqual(
            sp.evaluate(self.model, a, cache_cut=0)["scores"],
            sp.evaluate(self.model, a, cache_cut=0, reuse=reuse)["scores"],
        )
        reuse.clear()
        self.assertFalse(reuse.values)

    def test_377_positions_ten_candidates_and_per_token_norm(self):
        import torch

        a = item([11] + [20 + (i % 100) for i in range(390)])
        a.update(stem_start_index=380, account_start_index=385)
        a["candidates"] = {f"c{i}": [150 + i, 170 + i] for i in range(10)}
        a["candidate_groups"] = {
            "receiver": list(a["candidates"])[:5],
            "donor": list(a["candidates"])[5:],
            "receiver_and_donor": list(a["candidates"]),
        }
        b = copy.deepcopy(a)
        b["input_ids"][2] = 123
        positions = list(range(2, 379))
        maps = mapping(b, a, positions, positions)
        normal = sp.evaluate(self.model, a, cache_cut=2)
        changed = sp.evaluate(
            self.model, a, donor=b, mappings=maps, module="model.layers.1", cache_cut=2
        )
        self.assertEqual(changed["donor_vectors"].shape, (377, 16))
        random = sp.random_control(
            changed["receiver_vectors"], changed["donor_vectors"], seed=7, norm="token"
        )
        torch.testing.assert_close(
            (random - changed["receiver_vectors"]).norm(dim=1),
            (changed["donor_vectors"] - changed["receiver_vectors"]).norm(dim=1),
            atol=1e-12,
            rtol=1e-12,
        )
        self.assertEqual(len(changed["scores"]["candidates"]), 10)
        self.assertFalse(sp.disruption(normal, normal)["disrupted"])
        random_run = sp.evaluate(
            self.model,
            a,
            donor=b,
            mappings=maps,
            module="model.layers.1",
            cache_cut=2,
            replacement=random,
        )
        self.assertEqual(len(random_run["dose"]["per_token_l2"]), 377)
        bad = copy.deepcopy(normal)
        bad["scores"]["candidate_groups"]["receiver_and_donor"]["post_gb_log_mass"] -= 1
        self.assertTrue(sp.disruption(bad, normal)["disrupted"])
