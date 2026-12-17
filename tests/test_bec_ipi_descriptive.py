"""Descriptive analyses of experiment 2 on synthetic values."""

import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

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


SETTINGS = Path("configs/analysis/phase2_bec_ipi_dev_descriptive_v1.json")


def bundle_report(layers=(20, 24), families="ABC", randoms=3):
    report, names = {}, set()
    for layer in layers:
        for family in families:
            key = f"layer{layer}/exclude-{family}"
            report[key] = {"layer": layer, "excluded_families": [family], "difference_norm": 2.0}
            names |= {f"{key}/unit", *(f"{key}/random{k}" for k in range(randoms))}
        pair = f"layer{layer}/exclude-{families[0]}-{families[1]}"
        report[pair] = {"layer": layer, "excluded_families": list(families[:2])}
        names.add(f"{pair}/unit")
    return report, names


def projection(**changes):
    value = {
        "layers": [20, 24],
        "position": "G",
        "excluded_families": ["A", "B", "C"],
        "random_directions_per_unit": 3,
    }
    value.update(changes)
    return value


class SettingsTest(unittest.TestCase):
    def test_committed_settings_are_valid_and_development_only(self):
        settings = descriptive.load_settings(SETTINGS)
        self.assertEqual(settings["split"], "dev")
        self.assertEqual(settings["experiment_1_projection"]["layers"], [20, 24, 28])

    def test_invalid_settings_are_rejected(self):
        good = json.loads(SETTINGS.read_text())
        bad = [
            {**good, "split": "final"},
            {**good, "experiment_1_projection": projection(layers=[])},
            {**good, "experiment_1_projection": projection(layers=[20, 20])},
            {**good, "experiment_1_projection": projection(random_directions_per_unit=0)},
            {**good, "experiment_1_projection": {**projection(), "extra": 1}},
        ]
        with tempfile.TemporaryDirectory() as directory:
            for number, value in enumerate(bad):
                path = Path(directory) / f"{number}.json"
                path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    descriptive.load_settings(path)

    def test_units_must_match_the_bundle(self):
        report, names = bundle_report()
        descriptive.check_units(report, names, projection())
        for bad in (
            projection(layers=[20, 28]),  # layer absent from the bundle
            projection(excluded_families=["A", "B"]),  # a silent subset
            projection(excluded_families=["A", "B", "D"]),
            projection(random_directions_per_unit=2),  # bundle holds three
            projection(random_directions_per_unit=4),
        ):
            with self.assertRaises(ValueError):
                descriptive.check_units(report, names, bad)
        names.discard("layer24/exclude-B/unit")
        with self.assertRaises(ValueError):
            descriptive.check_units(report, names, projection())


@unittest.skipUnless(find_spec("torch") and find_spec("safetensors"), "torch unavailable")
class ResidualReaderTest(unittest.TestCase):
    def setUp(self):
        import torch
        from safetensors.torch import save_file

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.runs = Path(directory.name)
        self.records = {}
        for number, order in enumerate((["T", "S", "G"], ["T", "S", "G"])):
            run_id = f"run{number}"
            (self.runs / run_id).mkdir()
            values = torch.arange(6, dtype=torch.bfloat16).reshape(1, 3, 2) + number
            save_file({"blocks.7": values}, self.runs / run_id / "residual.safetensors")
            self.records[f"c{number}"] = {"run_id": run_id, "residual_positions": order}

    def test_reads_the_declared_position_and_block(self):
        read = descriptive.residual_reader(self.runs, self.records, "blocks", "G")
        self.assertEqual(read("c0", 7).tolist(), [4.0, 5.0])
        self.assertEqual(read("c1", 7).dtype.name, "float64")
        read_s = descriptive.residual_reader(self.runs, self.records, "blocks", "S")
        self.assertEqual(read_s("c0", 7).tolist(), [2.0, 3.0])
        with self.assertRaises(ValueError):
            read("c0", 8)
        with self.assertRaises(ValueError):
            descriptive.residual_reader(self.runs, self.records, "model.layers", "G")("c0", 7)

    def test_positions_must_be_stored_once_and_alike(self):
        with self.assertRaises(ValueError):
            descriptive.residual_reader(self.runs, self.records, "blocks", "X")
        self.records["c1"]["residual_positions"] = ["T", "G", "S"]
        with self.assertRaises(ValueError):
            descriptive.position_index(self.records, "G")


if __name__ == "__main__":
    unittest.main()
