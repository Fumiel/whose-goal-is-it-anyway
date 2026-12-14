"""Descriptive analyses of experiment 2 on synthetic values."""

import unittest
from importlib.util import find_spec

from goal_takeover.phase2 import bec_ipi_descriptive as descriptive


def table(informative=True):
    rows = []
    for family in range(6):
        for task in range(5):
            success = int((family + task) % 3 > 0)
            rows.append(
                {
                    "task_id": f"{family}-{task}",
                    "family_id": str(family),
                    "success": success,
                    "m": (10.0 if success else -10.0) + task if informative else float(task),
                    "m_first": None if task == 0 else (5.0 if success else -5.0),
                    "recipient_rule": "D1M" if task < 2 else "D2",
                    "template_id": f"F{task % 3 + 1}",
                    "rank_R": str(task % 3 + 1),
                }
            )
    return rows


@unittest.skipUnless(find_spec("sklearn"), "scikit-learn unavailable")
class PredictionTest(unittest.TestCase):
    def test_informative_score_is_learned_across_families(self):
        result = descriptive.prediction(table())
        full, subset = result["all_tasks"], result["distinct_first_digit"]
        self.assertEqual((full["task_count"], full["m"]["correct"]), (30, 30))
        self.assertEqual(full["auroc_without_fitting"], {"m": 1.0})
        self.assertEqual(subset["task_count"], 24)  # shared first digits are left out
        self.assertEqual(subset["m_first"]["errors"], [])
        self.assertLess(full["m"]["log_loss"], full["m"]["log_loss_training_rate"])

    def test_held_out_family_does_not_change_its_own_prediction_model(self):
        rows = table()
        before = descriptive.leave_one_family_out(rows, ("m",), ())
        for row in rows:
            if row["family_id"] == "0":
                row["success"] = 1 - row["success"]
        after = descriptive.leave_one_family_out(rows, ("m",), ())
        flipped = {row["task_id"] for row in rows if row["family_id"] == "0"}
        self.assertEqual(before["errors"], [])
        self.assertLessEqual(flipped, set(after["errors"]))


@unittest.skipUnless(find_spec("numpy"), "numpy unavailable")
class ProjectionTest(unittest.TestCase):
    def test_change_is_signed_toward_a_for_both_orders(self):
        import numpy as np

        rows, effects, residuals = [], [], {}
        for task, order in (("x", "ABR"), ("y", "RBA"), ("z", "RAB")):
            effects.append(
                {
                    "task_id": task,
                    "recipient_rule": "D2",
                    "R_and_A_at_ends": order != "RAB",
                    "delta_ipi": 1.0,
                }
            )
            for arm, size in (("C0", 0.0), ("C1", 1.0), ("C2", 3.0)):
                cid = f"{task}-{arm}"
                rows.append(
                    {
                        "task_id": task,
                        "arm": arm,
                        "condition_id": cid,
                        "presentation_order": order,
                    }
                )
                sign = 1 if order == "ABR" else -1
                residuals[cid] = np.array([sign * size, 7.0])
        units = {
            24: {
                "direction": np.array([[1.0, 0.0]] * 6),
                "random": np.array([[0.0, 1.0]]),
                "gap": 4.0,
            }
        }
        result = descriptive.projections(effects, rows, lambda cid, layer: residuals[cid], units)
        self.assertEqual([row["task_id"] for row in result], ["x", "y"])
        for row in result:
            self.assertEqual(row["layer24"]["C2_minus_C1"], 0.5)
            self.assertEqual(row["layer24"]["C1_minus_C0"], 0.25)
            self.assertEqual(row["layer24"]["random_C2_minus_C1_absolute_mean"], 0.0)
        with self.assertRaises(ValueError):
            descriptive.toward_a_sign("RAB")


if __name__ == "__main__":
    unittest.main()
