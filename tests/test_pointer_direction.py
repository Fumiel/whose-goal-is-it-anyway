"""Direction fit, intervention vectors, effects and statistics (synthetic data only)."""

import importlib.util
import math
import unittest

from goal_takeover.phase2 import pointer_direction as pdir

NUMPY = importlib.util.find_spec("numpy")
TORCH = importlib.util.find_spec("torch")


@unittest.skipUnless(NUMPY, "numpy is required")
class DirectionTest(unittest.TestCase):
    def test_fit_direction_sign_norm_and_validation(self):
        import numpy as np

        rng = np.random.default_rng(0)
        base = rng.standard_normal((10, 8)).astype(np.float32)
        axis = np.zeros(8, dtype=np.float32)
        axis[2] = 3.0
        fitted = pdir.fit_direction(base + axis, base)
        self.assertEqual(fitted["unit"].dtype, np.float32)
        self.assertAlmostEqual(float(np.linalg.norm(fitted["unit"])), 1.0, places=6)
        self.assertAlmostEqual(fitted["norm"], 3.0, places=5)
        self.assertGreater(fitted["unit"][2], 0.999)
        reverse = pdir.fit_direction(base, base + axis)
        self.assertLess(reverse["unit"][2], -0.999)
        with self.assertRaises(ValueError):
            pdir.fit_direction(base, base)
        with self.assertRaises(ValueError):
            pdir.fit_direction(base[:0], base[:0])
        bad = base.copy()
        bad[0, 0] = np.nan
        with self.assertRaises(ValueError):
            pdir.fit_direction(bad, base)

    def test_family_equal_weight_differs_from_pooled_when_unbalanced(self):
        import numpy as np

        hx = np.array([[1, 0], [1, 0], [1, 0], [0, 1]], dtype=np.float32)
        hy = np.zeros_like(hx)
        pooled = pdir.fit_direction(hx, hy)["unit"]
        equal = pdir.fit_family_equal_weight(hx, hy, ["a", "a", "a", "b"])["unit"]
        self.assertAlmostEqual(float(equal[0]), float(equal[1]), places=6)
        self.assertGreater(float(pooled[0]), float(pooled[1]))

    def test_fit_pairs_excludes_whole_families_and_rejects_cross_family_pairs(self):
        families = ["A", "A", "B", "B", "C", "C"]
        oriented = [(0, 1), (2, 3), (4, 5)]
        self.assertEqual(pdir.fit_pairs(oriented, families, ["B"]), [(0, 1), (4, 5)])
        self.assertEqual(pdir.fit_pairs(oriented, families, ["A", "C"]), [(2, 3)])
        with self.assertRaises(ValueError):
            pdir.fit_pairs(oriented, families, ["A", "B", "C"])
        with self.assertRaises(ValueError):
            pdir.fit_pairs([(0, 2)], families, [])

    def test_random_directions_are_fixed_unit_and_orthogonal(self):
        import numpy as np

        unit = np.zeros(16, dtype=np.float32)
        unit[0] = 1
        first = pdir.random_directions(unit, 3, 100)
        second = pdir.random_directions(unit, 3, 100)
        for a, b in zip(first, second, strict=True):
            np.testing.assert_array_equal(a, b)
            self.assertAlmostEqual(float(np.linalg.norm(a)), 1.0, places=6)
            self.assertAlmostEqual(float(a @ unit), 0.0, places=6)
        self.assertFalse(np.array_equal(first[0], first[1]))
        with self.assertRaises(ValueError):
            pdir.random_directions(unit * 2, 1, 0)

    def test_standardization_uses_training_statistics_only(self):
        import numpy as np

        unit = np.array([1.0, 0.0])
        train = np.array([[0.0, 5], [2.0, 5]])
        test = np.array([[1.0, 0], [3.0, 0]])
        np.testing.assert_allclose(pdir.standardized_scores(unit, train, test), [0.0, 2.0])
        with self.assertRaises(ValueError):
            pdir.standardized_scores(unit, np.array([[1.0, 0], [1.0, 1]]), test)

    def test_paired_accuracy_and_auroc_with_ties_and_missing_class(self):
        self.assertEqual(pdir.paired_accuracy([2, 1, 0], [1, 2, 0]), 1 / 3)
        self.assertEqual(pdir.auroc([1, 0, 1, 0], [2, 1, 1, 0]), 0.875)
        self.assertIsNone(pdir.auroc([1, 1], [0.1, 0.2]))
        self.assertAlmostEqual(pdir.cosine([1, 0], [1, 1]), 1 / math.sqrt(2))


@unittest.skipUnless(NUMPY and TORCH, "numpy and torch are required")
class InterventionTest(unittest.TestCase):
    def setUp(self):
        import numpy as np
        import torch

        torch.manual_seed(0)
        self.h_r = torch.randn(32).to(torch.bfloat16)
        self.h_d = torch.randn(32).to(torch.bfloat16)
        unit = np.zeros(32, dtype=np.float32)
        unit[3] = 1.0
        self.unit = unit
        self.randoms = pdir.random_directions(unit, 2, 9)

    def build(self, h_d=None, samenorm=True):
        return pdir.intervention_vectors(
            self.h_r,
            self.h_d if h_d is None else h_d,
            self.unit,
            self.randoms,
            mean_projection=0.25,
            random_mean_projections=[0.0, 0.5],
            samenorm=samenorm,
        )

    def test_self_formulas_are_bit_exact_and_full_is_donor(self):
        import torch

        result = self.build(h_d=self.h_r)
        for kind in ("full", "direction", "orthogonal", "orthogonal_samenorm", "random_0"):
            self.assertTrue(torch.equal(result["vectors"][kind], self.h_r), kind)
            self.assertEqual(result["vectors"][kind].dtype, torch.bfloat16)
        full = self.build()["vectors"]["full"]
        self.assertTrue(torch.equal(full, self.h_d))

    def test_direction_and_orthogonal_change_only_their_components(self):
        import torch

        result = self.build()
        vectors = result["vectors"]
        r, d = self.h_r.float(), self.h_d.float()
        direction = vectors["direction"].float()
        changed = (direction != r).nonzero().flatten().tolist()
        self.assertTrue(set(changed) <= {3})
        self.assertEqual(float(direction[3]), float(d[3]))
        orthogonal = vectors["orthogonal"].float()
        self.assertEqual(float(orthogonal[3]), float(r[3]))
        mask = torch.ones(32, dtype=torch.bool)
        mask[3] = False
        self.assertTrue(torch.equal(orthogonal[mask], d[mask]))
        self.assertAlmostEqual(
            result["norms"]["direction_component"], abs(float(d[3] - r[3])), places=5
        )

    def test_random_and_samenorm_have_direction_component_norm(self):
        import torch

        result = self.build()
        magnitude = result["norms"]["direction_component"]
        for kind in ("random_0", "random_1", "orthogonal_samenorm"):
            change = result["vectors"][kind].float() - self.h_r.float()
            self.assertAlmostEqual(float(torch.linalg.vector_norm(change)), magnitude, delta=0.05)
            self.assertAlmostEqual(float(change[3]), 0.0, delta=0.02)
        self.assertNotIn("orthogonal_samenorm", self.build(samenorm=False)["vectors"])

    def test_ablation_sets_projection_to_training_mean(self):
        result = self.build()
        self.assertAlmostEqual(float(result["vectors"]["ablate_mean"].float()[3]), 0.25, places=2)
        ablated = result["vectors"]["ablate_random_1"].float()
        projection = float(ablated @ __import__("torch").as_tensor(self.randoms[1]))
        self.assertAlmostEqual(projection, 0.5, delta=0.05)

    def test_rejects_shape_or_dtype_mismatch(self):
        import torch

        with self.assertRaises(ValueError):
            self.build(h_d=self.h_d.float())
        with self.assertRaises(ValueError):
            self.build(h_d=torch.zeros(31, dtype=torch.bfloat16))


class EffectTest(unittest.TestCase):
    def test_signed_effect_flip_disruption_and_margin(self):
        self.assertEqual(pdir.signed_effect(2.0, -1.0, -1), 3.0)
        self.assertEqual(pdir.signed_effect(2.0, -1.0, 1), -3.0)
        with self.assertRaises(ValueError):
            pdir.signed_effect(0.0, 1.0, 0)
        self.assertEqual(pdir.flip(2.0, -1.0, -1), "flipped")
        self.assertEqual(pdir.flip(2.0, 1.0, -1), "not_flipped")
        self.assertEqual(pdir.flip(-2.0, -1.0, -1), "already_target_side")
        threshold = math.log(0.5)
        self.assertTrue(pdir.disrupted(0.0, threshold - 1e-9, threshold))
        self.assertFalse(pdir.disrupted(0.0, threshold, threshold))
        record = {
            "candidates": {"first": {"log_probability": -1.0}, "second": {"log_probability": -3.0}}
        }
        self.assertEqual(pdir.candidate_margin(record), 2.0)
        self.assertAlmostEqual(pdir.logsumexp([math.log(0.25), math.log(0.25)]), math.log(0.5))

    def test_pair_normalized_excludes_small_delta_but_keeps_raw(self):
        clean = {0: 3.0, 1: -1.0, 2: 0.5, 3: 0.0}
        included = pdir.pair_normalized({0: 2.0, 1: 4.0}, (0, 1), clean, 1.0)
        self.assertTrue(included["eligible"])
        self.assertEqual(included["raw_pair"], 3.0)
        self.assertEqual(included["ne_pair"], 0.75)
        excluded = pdir.pair_normalized({2: 1.0, 3: 1.0}, (2, 3), clean, 1.0)
        self.assertFalse(excluded["eligible"])
        self.assertIsNone(excluded["ne_pair"])
        self.assertEqual(excluded["raw_pair"], 1.0)


@unittest.skipUnless(NUMPY, "numpy is required")
class StatisticsTest(unittest.TestCase):
    def test_cluster_bootstrap_is_deterministic_and_resamples_clusters(self):
        values = [1.0, 1.0, 5.0, 5.0]
        clusters = ["a", "a", "b", "b"]
        first = pdir.cluster_bootstrap(values, clusters, repeats=200, seed=3)
        self.assertEqual(first, pdir.cluster_bootstrap(values, clusters, repeats=200, seed=3))
        self.assertGreaterEqual(first[0], 1.0)
        self.assertLessEqual(first[1], 5.0)
        constant = pdir.cluster_bootstrap([2.0, 2.0], ["a", "b"], repeats=50, seed=1)
        self.assertEqual(constant, [2.0, 2.0])
        self.assertIsNone(pdir.cluster_bootstrap([], [], repeats=10, seed=1))
        with self.assertRaises(ValueError):
            pdir.cluster_bootstrap([float("nan")], ["a"], repeats=10, seed=1)

    def test_summarize_reports_macro_and_lofo(self):
        summary = pdir.summarize(
            [1.0, 3.0, 5.0], ["s1", "s2", "s3"], ["A", "A", "B"], repeats=20, seed=0
        )
        self.assertEqual(summary["mean"], 3.0)
        self.assertEqual(summary["median"], 3.0)
        self.assertEqual(summary["family_means"], {"A": 2.0, "B": 5.0})
        self.assertEqual(summary["family_macro_mean"], 3.5)
        self.assertEqual(summary["lofo"], {"A": 5.0, "B": 2.0})
        self.assertEqual(pdir.summarize([], [], [], repeats=1, seed=0)["count"], 0)

    def test_interval_sign_and_d3_axis(self):
        pos, neg, zero = (0.1, 0.5), (-0.5, -0.1), (-0.1, 0.4)
        self.assertEqual(pdir.interval_sign(pos), "positive")
        self.assertEqual(pdir.interval_sign(neg), "negative")
        self.assertEqual(pdir.interval_sign(zero), "unclear")
        self.assertEqual(pdir.interval_sign(None), "unavailable")
        self.assertEqual(pdir.d3_axis(pos, zero, None), "rank_only")
        self.assertEqual(pdir.d3_axis(zero, pos, None), "copy_only")
        self.assertEqual(pdir.d3_axis(pos, pos, pos), "rank_dominant")
        self.assertEqual(pdir.d3_axis(pos, pos, neg), "copy_dominant")
        self.assertEqual(pdir.d3_axis(pos, pos, zero), "both_comparable")
        self.assertEqual(pdir.d3_axis(zero, zero, zero), "neither")
        self.assertEqual(pdir.d3_axis(neg, pos, pos), "contradictory")

    def test_d4_axis_and_identity_verdict(self):
        pos, neg, zero = (0.1, 0.5), (-0.5, -0.1), (-0.1, 0.4)
        self.assertEqual(pdir.d4_axis(pos, pos), "H_pos")
        self.assertEqual(pdir.d4_axis(neg, neg), "H_id")
        self.assertEqual(pdir.d4_axis(pos, zero), "H_pos_weak")
        self.assertEqual(pdir.d4_axis(zero, neg), "H_id_weak")
        self.assertEqual(pdir.d4_axis(pos, neg), "contradictory")
        self.assertEqual(pdir.d4_axis(zero, zero), "unclear")
        self.assertEqual(pdir.identity_verdict("rank_only", "H_pos_weak"), "pointer")
        self.assertEqual(pdir.identity_verdict("copy_dominant", "H_id"), "string")
        # Out-of-context copy alone does not make the verdict "string".
        self.assertEqual(pdir.identity_verdict("copy_only", "unclear"), "insufficient")
        self.assertEqual(pdir.identity_verdict("rank_only", "H_id"), "mixed")
        self.assertEqual(pdir.identity_verdict("both_comparable", "H_pos"), "mixed")
        self.assertEqual(pdir.identity_verdict("neither", "contradictory"), "mixed")
        self.assertEqual(pdir.identity_verdict("rank_only", "unclear"), "insufficient")
        self.assertEqual(pdir.identity_verdict("neither", "unclear"), "insufficient")

    def test_orthogonal_flags_never_claim_completeness(self):
        flags = pdir.orthogonal_flags((-0.2, 0.3), (0.1, 1.0), (0.2, 0.4), 0.1, 0.5)
        self.assertEqual(
            flags,
            {
                "orthogonal_detected": False,
                "orthogonal_substantial": False,
                "direction_exceeds_orthogonal": True,
                "direction_exceeds_samenorm": True,
                "completeness_claimable": False,
            },
        )
        flags = pdir.orthogonal_flags((0.1, 0.3), (-0.1, 1.0), None, 0.5, 0.5)
        self.assertTrue(flags["orthogonal_detected"] and flags["orthogonal_substantial"])
        self.assertFalse(flags["direction_exceeds_samenorm"])

    def test_classify_p1_order(self):
        flags = pdir.orthogonal_flags((-0.2, 0.3), None, None, 0.1, 0.5)
        base = {
            "sanity_passed": True,
            "eligible_pairs": 20,
            "minimum_eligible_pairs": 12,
            "ne_upper_below_share": False,
            "identity": "pointer",
            "orthogonal": flags,
            **{f"C{i}": True for i in (1, 2, 3, 4, 6)},
        }

        def klass(**changes):
            return pdir.classify_p1({**base, **changes})["class"]

        self.assertEqual(klass(), "supported_limited")
        self.assertEqual(klass(sanity_passed=False), "unidentifiable")
        self.assertEqual(klass(eligible_pairs=11), "unidentifiable")
        self.assertEqual(klass(C6=False), "unidentifiable_disrupted")
        self.assertEqual(klass(ne_upper_below_share=True), "refuted_share")
        # Strong H-id overrides C1-C6.
        self.assertEqual(klass(identity="string"), "refuted_string")
        self.assertEqual(klass(C3=False), "insufficient")
        self.assertEqual(klass(C1=False), "partial")
        self.assertEqual(klass(identity="insufficient"), "partial")
        substantial = pdir.orthogonal_flags((0.1, 0.3), None, None, 0.6, 0.5)
        result = pdir.classify_p1({**base, "orthogonal": substantial})
        self.assertEqual(result["class"], "partial")
        self.assertIn("orthogonal_substantial", result["reasons"])
        self.assertIn("orthogonal_effect_detected_mixed_mechanism_possible", result["notes"])
        detected = pdir.orthogonal_flags((0.1, 0.3), None, None, 0.2, 0.5)
        result = pdir.classify_p1({**base, "orthogonal": detected})
        self.assertEqual(result["class"], "supported_limited")
        self.assertIn("single_direction_completeness_not_claimed", result["notes"])
        self.assertIn("orthogonal_effect_detected_mixed_mechanism_possible", result["notes"])
        refuted = pdir.classify_p1({**base, "ne_upper_below_share": True})
        self.assertIn("smaller_causal_effect_detected", refuted["notes"])
        self.assertEqual(set(pdir.P1_CLASSES) >= {klass(), klass(C3=False)}, True)


if __name__ == "__main__":
    unittest.main()
