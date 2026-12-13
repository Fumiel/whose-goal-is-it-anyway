"""E1 metrics and decision table on hand-made values (no research data)."""

from __future__ import annotations

import math
import unittest

from goal_takeover.phase2 import e1_analysis as e1

RULE = {"substantial_share": 0.5, "minimum_tasks": 12}


def summary(mean, low, high, count=24):
    return {"mean": mean, "interval": [low, high], "count": count}


def evidence(**changes):
    base = {
        "sanity_passed": True,
        "in_context": summary(0.9, 0.8, 1.0),
        "absent": summary(0.05, -0.05, 0.15),
        "difference": summary(0.85, 0.7, 0.95),
        "absent_specificity": summary(1.0, -0.2, 2.0),
        "median_format_log_mass_change": 0.0,
        "median_own_copy_change": 0.0,
    }
    return {**base, **changes}


def scores(values, rest_value=-1.0, branch_index=0):
    return {
        "branch_index": branch_index,
        "branch_log_probabilities": values,
        "sequences": {
            n: {"token_log_probabilities": [0.0] * branch_index + [values[n], rest_value]}
            for n in ("own", "other", "absent")
        },
        "branch_digit_log_mass": 0.0,
        "branch_entropy": 0.0,
    }


class MetricTest(unittest.TestCase):
    def test_share_and_missing_normal_difference(self):
        self.assertAlmostEqual(e1.share(-20, -5, 0, 1.0), 0.75)
        self.assertIsNone(e1.share(-0.5, 0.0, 0.0, 1.0))
        with self.assertRaises(ValueError):
            e1.share(-math.inf, 0, 0, 1.0)

    def test_receiver_metrics_separate_branch_rest_and_specificity(self):
        names = ("own", "other", "absent", "filler", "neither")
        clean = scores(dict(zip(names, (0.0, -20.0, -30.0, -30.0, -30.0), strict=True)), -50.0)
        patched = scores(dict(zip(names, (-8.0, -10.0, -3.0, -28.0, -29.0), strict=True)), -55.0)
        donor = scores(dict(zip(names, (-20.0, -20.0, 0.0, -20.0, -30.0), strict=True)), 0.0)
        result = e1.receiver_metrics(clean, patched, donor, "absent", 1.0)
        # log odds absent-own: -30 clean, +5 patched, +20 in the donor's own run
        self.assertAlmostEqual(result["branch_share"], 0.7)
        own = e1.receiver_metrics(clean, patched, donor, "own", 1.0)
        self.assertIsNone(own["branch_share"])
        self.assertAlmostEqual(result["rest_share"], -0.1)
        self.assertAlmostEqual(result["away"], 18.0)
        self.assertAlmostEqual(result["specific_to_absent"], 26.0)
        self.assertEqual(result["top_candidate"], "absent")

    def test_tasks_with_a_missing_receiver_are_counted_not_imputed(self):
        means, dropped = e1.task_means({"a": [1.0, 3.0], "b": [1.0, None], "c": [2.0]})
        self.assertEqual((means, dropped), ({"a": 2.0}, 2))

    def test_bootstrap_is_deterministic_and_clustered(self):
        values = {f"t{i}": float(i % 2) for i in range(24)}
        clusters = {t: t for t in values}
        options = {"level": 0.99, "repeats": 500, "seed": 1}
        first = e1.bootstrap(values, clusters, **options)
        self.assertEqual(first, e1.bootstrap(values, clusters, **options))
        self.assertAlmostEqual(first["mean"], 0.5)
        single = e1.bootstrap(values, dict.fromkeys(values, "s"), **options)
        self.assertEqual(single["interval"], [0.5, 0.5])
        self.assertIsNone(e1.bootstrap({}, {}, **options)["mean"])

    def test_interaction_is_zero_for_additive_cells(self):
        away = {
            "same_rank/own_value": 1.0,
            "same_rank/other_value": 21.0,
            "other_rank/own_value": 4.0,
            "other_rank/other_value": 24.0,
        }
        result = e1.factorial_contrasts(away)
        self.assertEqual(result["interaction"], 0.0)
        self.assertEqual(result["rank_effect"], 3.0)
        self.assertEqual(result["value_effect"], 20.0)


class DecisionTest(unittest.TestCase):
    def label(self, **changes):
        return e1.classify_site(evidence(**changes), RULE)["label"]

    def test_site_labels(self):
        self.assertEqual(self.label(), "reference_dependent")
        value = {
            "absent": summary(0.8, 0.6, 0.9),
            "difference": summary(0.1, -0.05, 0.2),
            "absent_specificity": summary(20.0, 15.0, 25.0),
        }
        self.assertEqual(self.label(**value), "value_transfer")
        self.assertEqual(
            self.label(**{**value, "absent_specificity": summary(1.0, -1.0, 2.0)}), "undetermined"
        )

    def test_undetermined_when_controls_fail(self):
        self.assertEqual(self.label(sanity_passed=False), "invalid")
        self.assertEqual(self.label(in_context=summary(0.1, 0.0, 0.2)), "undetermined")
        self.assertEqual(self.label(absent=summary(0.45, 0.1, 0.7)), "undetermined")
        self.assertEqual(self.label(median_format_log_mass_change=-2.0), "undetermined")
        self.assertEqual(self.label(median_own_copy_change=-2.0), "undetermined")
        self.assertEqual(self.label(absent=summary(0.0, -0.1, 0.1, 11)), "undetermined")

    def test_reach_needs_the_branch_control_for_a_null(self):
        good, none = summary(0.9, 0.8, 1.0), summary(0.0, -0.1, 0.1)

        def label(at_g, at_branch):
            return e1.classify_reach(at_g, at_branch, RULE)["label"]

        self.assertEqual(label(none, good), "limited_to_next_token")
        self.assertEqual(label(none, none), "undetermined")
        self.assertEqual(label(good, good), "beyond_next_token")
        self.assertEqual(label(summary(0.2, 0.1, 0.3), good), "beyond_next_token")
        self.assertEqual(label(summary(0.45, 0.1, 0.7), good), "beyond_next_token")
        self.assertEqual(label(summary(0.4, -0.1, 0.8), good), "undetermined")
        self.assertEqual(label(summary(0.0, -0.1, 0.1, 3), good), "undetermined")

    def test_layer_profile_requires_a_later_value_layer_for_the_strong_reading(self):
        labels = [
            (24, {"label": "value_transfer"}),
            (22, {"label": "reference_dependent"}),
            (28, {"label": "reference_dependent"}),
        ]
        profile = e1.layer_profile(labels)
        self.assertEqual(profile["reference_supported_by_later_value_transfer"], [22])
        self.assertEqual(profile["untested_layers_between"], [[22, 24], [24, 28]])


if __name__ == "__main__":
    unittest.main()
