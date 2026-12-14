"""Counts, order, isolation of the reserve and the budget rule (no model, no results)."""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from goal_takeover.phase2 import e1_plan as plan

CONFIG = json.loads(Path("configs/experiments/phase2_e1_reference_payload_v1.json").read_text())
DOCUMENT = json.loads(Path(CONFIG["design_output"]).read_text())
MAIN = plan.main_set(DOCUMENT)


class CountTest(unittest.TestCase):
    def test_units_of_the_approved_design(self):
        counts = plan.counts(CONFIG, 4, 5)
        expected = {
            "independent_tasks": 24,
            "families": 6,
            "receivers_per_prefix_condition": 48,
            "receiver_conditions": 96,
            "conditions": 384,
            "receiver_layer_units": 240,
            "receiver_site_layer_cells": 720,
            "patched_evaluations": 6240,
            "normal_evaluations": 576,
            "generations": 18,
            "bundles": 294,
        }
        self.assertEqual({k: counts[k] for k in expected}, expected)
        self.assertEqual(
            counts["patched_evaluations"],
            counts["donor_evaluations"] + counts["random_evaluations"] + counts["self_evaluations"],
        )

    def test_counts_agree_with_the_committed_design_and_jobs(self):
        counts = plan.counts(CONFIG, 4, 5)
        jobs = plan.jobs(MAIN, CONFIG)
        kinds = [job["kind"] for job in jobs]
        self.assertEqual(len(jobs), counts["bundles"])
        self.assertEqual(kinds.count("patch"), counts["patch_bundles"])
        self.assertEqual(len(MAIN["conditions"]), counts["conditions"])
        self.assertEqual(len(MAIN["receivers"]), counts["receiver_conditions"])
        self.assertEqual(len({job["base_run_id"] for job in jobs}), len(jobs))

    def test_projection_is_linear_and_uses_every_bundle_kind(self):
        seconds = {
            "patch": 10.0,
            "normal/distinct": 1.0,
            "normal/shared": 2.0,
            "generation": 3.0,
            "model_load": 4.0,
        }
        expected = 240 * 10 + 24 * 3 + 6 * 3 + CONFIG["resources"]["planned_sessions"] * 4
        self.assertAlmostEqual(plan.projected_hours(CONFIG, seconds, 4, 5) * 3600, expected)


class OrderTest(unittest.TestCase):
    def test_layers_then_rounds_over_families(self):
        jobs = [j for j in plan.jobs(MAIN, CONFIG) if j["kind"] == "patch"]
        layers = [j["layer"] for j in jobs]
        self.assertEqual(list(dict.fromkeys(layers)), [24, 22, 20, 28, 26])
        self.assertEqual(layers, sorted(layers, key=[24, 22, 20, 28, 26].index))

    def test_smaller_sets_are_nested_and_balanced_by_rule(self):
        full = plan.task_rounds(MAIN, 4)
        family = {t["task_id"]: t["family_id"] for t in MAIN["tasks"]}
        group = {t["task_id"]: t["group"] for t in MAIN["tasks"]}
        for per_family in (2, 3):
            smaller = plan.task_rounds(MAIN, per_family)
            self.assertEqual(smaller, full[: 6 * per_family])
            for name in "ABCDEF":
                members = [t for t in smaller if family[t] == name]
                self.assertEqual(len(members), per_family)
                self.assertEqual([group[t] for t in members].count("document"), 1)

    def test_generation_receivers_follow_the_declared_rule(self):
        receivers = plan.generation_receivers(MAIN, CONFIG["seed"])
        self.assertEqual(receivers, CONFIG["generation"]["receivers"])
        family = {t["task_id"]: t["family_id"] for t in MAIN["tasks"]}
        self.assertEqual({family[r["task_id"]] for r in receivers}, set("ABCDEF"))
        self.assertEqual([r["rank"] for r in receivers].count("first"), 3)


class IsolationTest(unittest.TestCase):
    def test_reserve_has_no_job_and_no_manifest_entry(self):
        reserve = DOCUMENT["sets"]["reserve"]
        names = {t["task_id"] for t in reserve["tasks"]}
        self.assertEqual(len(names), 12)
        self.assertFalse(names & {job["task_id"] for job in plan.jobs(MAIN, CONFIG)})
        manifest = json.loads(Path(CONFIG["condition_manifest"]).read_text())
        self.assertEqual(set(manifest["conditions"]), set(MAIN["conditions"]))
        self.assertFalse(set(manifest["conditions"]) & set(reserve["conditions"]))

    def test_overlapping_sets_are_rejected(self):
        document = copy.deepcopy(DOCUMENT)
        document["sets"]["reserve"]["tasks"].append(document["sets"]["main"]["tasks"][0])
        with self.assertRaises(ValueError):
            plan.main_set(document)

    def test_distinct_and_shared_differ_in_one_digit_only(self):
        for task in MAIN["tasks"]:
            for role, distinct in task["values"]["distinct"].items():
                shared = task["values"]["shared"][role]
                self.assertEqual((distinct[:2], distinct[3:]), (shared[:2], shared[3:]))
        for key, entry in MAIN["conditions"].items():
            task, prefix, rest = key.split("/", 2)
            twin = MAIN["conditions"][f"{task}/shared/{rest}"]
            for field in ("chosen_rank", "slot_roles", "chosen_role", "base_condition_id"):
                self.assertEqual(entry[field], twin[field])


class LayerChoiceTest(unittest.TestCase):
    def choose(self, patch_seconds, used=0.5):
        seconds = {
            "patch": patch_seconds,
            "normal/distinct": 60.0,
            "normal/shared": 120.0,
            "generation": 40.0,
            "model_load": 60.0,
        }
        return plan.choose_layers(CONFIG, seconds, used)["layers"]

    def test_only_layer_26_can_be_dropped_and_only_by_time(self):
        self.assertEqual(self.choose(200.0), [24, 22, 20, 28, 26])
        self.assertEqual(self.choose(300.0), [24, 22, 20, 28])
        self.assertIsNone(self.choose(400.0))

    def test_time_already_used_counts(self):
        self.assertEqual(len(self.choose(250.0, used=0.5)), 5)
        self.assertEqual(len(self.choose(250.0, used=4.0)), 4)


if __name__ == "__main__":
    unittest.main()
