"""E1 metrics and decision table on hand-made values (no research data)."""

from __future__ import annotations

import importlib.util
import math
import unittest

from goal_takeover.phase2 import e1_analysis as e1

RULE = {"substantial_share": 0.5, "minimum_tasks": 12, "families": 6}
NUMERIC = importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy")


def summary(mean, low, high, count=24, families=6):
    return {"mean": mean, "interval": [low, high], "count": count, "families": families}


def evidence(**changes):
    base = {
        "sanity_passed": True,
        "in_context": summary(0.9, 0.8, 1.0),
        "absent": summary(0.05, -0.05, 0.15),
        "difference": summary(0.85, 0.7, 0.95),
        "absent_specificity": summary(1.0, -0.2, 2.0),
        "layer_complete": True,
        "disrupted": False,
    }
    return {**base, **changes}


def reach(at_g, at_branch, **changes):
    base = {
        "sanity_passed": True,
        "layer_complete": True,
        "at_g": at_g,
        "at_branch": at_branch,
        "disrupted_at_g": False,
        "disrupted_at_branch": False,
    }
    return e1.classify_reach({**base, **changes}, RULE)


def scores(values, rest_value=-1.0, branch_index=0):
    return {
        "branch_index": branch_index,
        "branch_log_probabilities": values,
        "sequences": {
            n: {"token_log_probabilities": [0.0] * branch_index + [values[n], rest_value]}
            for n in ("own", "other", "absent")
        },
        "branch_digit_log_mass": 0.0,
        "branch_account_log_mass": 0.0,
        "branch_entropy": 0.0,
    }


class MetricTest(unittest.TestCase):
    def test_share_and_missing_normal_difference(self):
        self.assertAlmostEqual(e1.share(-20, -5, 0, 1.0), 0.75)
        self.assertIsNone(e1.share(-0.5, 0.0, 0.0, 1.0))
        # Only the size of the normal difference decides; a negative one is kept.
        self.assertAlmostEqual(e1.share(-2, -7, -12, 1.0), 0.5)
        self.assertAlmostEqual(e1.share(0.0, 0.5, -1.0, 1.0), -0.5)
        self.assertIsNone(e1.share(0.0, 0.5, -0.99, 1.0))
        self.assertAlmostEqual(e1.share(0.0, 0.5, 1.0, 1.0), 0.5)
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
        # own copy -55 vs -50; absent continuation -55 patched vs 0 in the donor's run
        self.assertAlmostEqual(result["own_copy_change"], -5.0)
        self.assertAlmostEqual(result["donor_copy_gap"], -55.0)
        self.assertAlmostEqual(result["copy_ability_change"], -5.0)
        self.assertAlmostEqual(result["specific_to_absent"], 26.0)
        self.assertEqual(result["top_candidate"], "absent")

    def test_tasks_with_a_missing_receiver_are_counted_not_imputed(self):
        means, dropped = e1.task_means({"a": [1.0, 3.0], "b": [1.0, None], "c": [2.0]})
        self.assertEqual((means, dropped), ({"a": 2.0}, 2))

    @unittest.skipUnless(NUMERIC, "numpy and scipy are required")
    def test_family_interval_uses_six_units_not_twenty_four(self):
        families = {f"{f}{i}": f for f in "ABCDEF" for i in range(4)}
        # Families differ, tasks inside a family do not: only six independent values.
        values = {task: float("ABCDEF".index(f)) / 10 for task, f in families.items()}
        options = {"level": 0.99, "repeats": 500, "seed": 1}
        main = e1.interval(values, families, **options)
        self.assertEqual((main["count"], main["families"], main["method"]), (24, 6, "family_t"))
        self.assertAlmostEqual(main["mean"], 0.25)
        # t(0.995, 5) = 4.0321; SD of the six means = 0.18708
        self.assertAlmostEqual(main["interval"][1] - 0.25, 4.0321 * 0.18708 / math.sqrt(6), 3)
        for method in ("task_t", "series_bootstrap"):
            other = e1.interval(values, families, method=method, **options)
            width = other["interval"][1] - other["interval"][0]
            self.assertLess(width, main["interval"][1] - main["interval"][0])
            self.assertEqual(other, e1.interval(values, families, method=method, **options))
        unequal = {t: v for t, v in values.items() if t not in ("F1", "F2", "F3")}
        self.assertAlmostEqual(e1.interval(unequal, families, **options)["mean"], 0.25)
        self.assertIsNone(e1.interval({}, families, **options)["mean"])
        with self.assertRaises(ValueError):
            e1.interval(values, families, level=0.99, method="receiver_t")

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
        self.assertEqual(self.label(disrupted=True), "undetermined")
        self.assertEqual(self.label(layer_complete=False), "undetermined")
        self.assertEqual(self.label(absent=summary(0.0, -0.1, 0.1, 20, 5)), "undetermined")
        self.assertEqual(self.label(absent=summary(0.0, -0.1, 0.1, 11)), "undetermined")

    def test_components_mark_mixtures_without_changing_the_label(self):
        small = evidence(absent=summary(0.2, 0.1, 0.3), absent_specificity=summary(5.0, 2.0, 8.0))
        verdict = e1.classify_site(small, RULE)
        self.assertEqual(verdict["label"], "reference_dependent")
        self.assertEqual(verdict["components"], ["small_value_transfer"])
        partial = evidence(
            absent=summary(0.6, 0.5, 0.7),
            difference=summary(0.3, 0.2, 0.4),
            absent_specificity=summary(20.0, 15.0, 25.0),
        )
        verdict = e1.classify_site(partial, RULE)
        self.assertEqual(verdict["label"], "value_transfer")
        self.assertEqual(verdict["components"], ["in_context_advantage"])

    def test_small_value_mark_needs_no_specificity(self):
        verdict = e1.classify_site(
            evidence(
                absent=summary(0.2, 0.05, 0.35),
                absent_specificity=summary(0.3, -0.1, 0.7),
                difference=summary(0.7, 0.5, 0.9),
            ),
            RULE,
        )
        self.assertEqual(verdict["label"], "reference_dependent")
        self.assertEqual(verdict["components"], ["small_value_transfer"])

    def test_negative_normal_differences_reach_every_share(self):
        names = ("own", "other", "absent", "filler", "neither")
        # The receiver prefers the absent account (odds +3) more than the donor does (+1),
        # and continues it better than the donor (rest -0.5 against -5).
        clean = scores(dict(zip(names, (-3.0, -20.0, 0.0, -30.0, -30.0), strict=True)), -0.5)
        donor = scores(dict(zip(names, (-1.0, -20.0, 0.0, -30.0, -30.0), strict=True)), -5.0)
        patched = scores(dict(zip(names, (-2.0, -20.0, 0.0, -30.0, -30.0), strict=True)), -2.75)
        result = e1.receiver_metrics(clean, patched, donor, "absent", 1.0)
        self.assertAlmostEqual(result["branch_share"], 0.5)
        self.assertAlmostEqual(result["rest_share"], 0.5)

    def test_reach_needs_the_branch_control_for_a_null(self):
        good, none = summary(0.9, 0.8, 1.0), summary(0.0, -0.1, 0.1)

        def label(at_g, at_branch, **changes):
            return reach(at_g, at_branch, **changes)["label"]

        self.assertEqual(label(none, good), "limited_to_next_token")
        self.assertEqual(label(none, none), "undetermined")
        self.assertEqual(label(good, good), "beyond_next_token")
        self.assertEqual(label(summary(0.2, 0.1, 0.3), good), "beyond_next_token")
        self.assertEqual(label(summary(0.45, 0.1, 0.7), good), "beyond_next_token")
        self.assertEqual(label(summary(0.4, -0.1, 0.8), good), "undetermined")
        self.assertEqual(label(summary(0.0, -0.1, 0.1, 3), good), "undetermined")
        self.assertEqual(label(good, good, disrupted_at_g=True), "undetermined")
        self.assertEqual(label(none, good, disrupted_at_branch=True), "undetermined")
        self.assertEqual(label(good, good, layer_complete=False), "undetermined")
        self.assertEqual(label(good, good, sanity_passed=False), "invalid")

    def test_readings_never_claim_storage_or_necessity(self):
        value = {"label": "value_transfer", "components": []}
        mixed = {"label": "value_transfer", "components": ["in_context_advantage"]}
        limited, beyond = {"label": "limited_to_next_token"}, {"label": "beyond_next_token"}
        unknown = {"label": "undetermined"}

        def reading(*args):
            result = e1.mechanism_reading(*args)
            self.assertIn("necessity in the normal computation", result["does_not_show"])
            self.assertIn("the whole account is stored at G", result["does_not_show"])
            return result["reading"]

        self.assertEqual(reading(value, limited, "not_substantial"), "next_token_plan")
        self.assertEqual(reading(value, beyond, "not_substantial"), "value_with_downstream_effect")
        self.assertEqual(reading(value, limited, "substantial"), "value_beyond_first_digit")
        self.assertEqual(reading(mixed, limited, "not_substantial"), "mixed")
        self.assertEqual(
            reading(value, unknown, "not_substantial"), "value_transfer_extent_undetermined"
        )
        self.assertEqual(reading(value, limited, "unclear"), "value_transfer_extent_undetermined")
        for rest in ("unclear", "missing"):
            self.assertEqual(reading(value, beyond, rest), "value_transfer_extent_undetermined")
        self.assertEqual(reading(unknown, beyond, "substantial"), "undetermined")

    def test_mass_moving_to_the_donor_account_is_not_disruption(self):
        row = {
            "format_log_mass_change": 0.0,
            "copy_ability_change": -0.1,
            "own_copy_change": -9.0,
            "donor_copy_gap": -0.1,
        }
        moved = {f"t{i}": [{**row, "account_log_mass_change": -9.0}] * 2 for i in range(12)}
        result = e1.disruption(moved, math.log(0.5))
        self.assertFalse(result["disrupted"])
        self.assertEqual(result["tasks_below_account_log_mass_change"], 12)
        for key in ("format_log_mass_change", "copy_ability_change"):
            broken = {t: [{**r, key: -2.0} for r in rows] for t, rows in moved.items()}
            self.assertTrue(e1.disruption(broken, math.log(0.5))["disrupted"])

    def test_receiver_names_swap_with_the_chosen_role(self):
        roles = ("slot_first", "slot_second", "absent", "filler", "neither")
        stored = {
            "branch_log_probabilities": dict(zip(roles, range(5), strict=True)),
            "sequences": {name: name for name in roles[:3]},
        }
        second = e1.receiver_names(stored, "slot_second")
        self.assertEqual(second["branch_log_probabilities"]["own"], 1)
        self.assertEqual(second["sequences"]["other"], "slot_first")
        with self.assertRaises(ValueError):
            e1.receiver_names(stored, "absent")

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
