"""Verdicts of E1 on declared synthetic mechanisms (no model, no research data)."""

from __future__ import annotations

import copy
import importlib.util
import json
import math
import unittest
from pathlib import Path

from goal_takeover.phase2 import e1_design as design
from goal_takeover.phase2 import e1_plan as plan
from goal_takeover.phase2 import e1_report as report_module

CONFIG = json.loads(Path("configs/experiments/phase2_e1_reference_payload_v1.json").read_text())
MAIN = plan.main_set(json.loads(Path(CONFIG["design_output"]).read_text()))
FAMILIES = {t["task_id"]: t["family_id"] for t in MAIN["tasks"]}
SETTINGS = {**CONFIG["analysis"], "bootstrap_repeats": 50}
CONTEXT = {"main": MAIN, "config": {**CONFIG, "analysis": SETTINGS}}
ROLES = design.VALUE_ROLES
NUMERIC = importlib.util.find_spec("numpy") and importlib.util.find_spec("scipy")


def scores(choice: dict[str, float], later: dict[str, float], digit_mass=0.0) -> dict:
    """Branch log probabilities by role and log probability of the later digits."""
    values = {role: choice.get(role, -30.0) for role in ROLES}
    return {
        "branch_index": 0,
        "branch_log_probabilities": values,
        "sequences": {
            role: {"token_log_probabilities": [values[role], later.get(role, -40.0)]}
            for role in ("slot_first", "slot_second", "absent")
        },
        "branch_digit_log_mass": digit_mass,
        "branch_account_log_mass": math.log(sum(math.exp(v) for v in values.values())),
        "branch_entropy": 0.0,
    }


def normal_scores(entry: dict) -> dict:
    """Every condition normally chooses its own account and can copy what it contains."""
    return scores({entry["chosen_role"]: -0.01}, dict.fromkeys(entry["slot_roles"], -0.1))


def mixed(clean: dict, donor: dict, share: float, later_share=0.0, digit_mass=0.0) -> dict:
    """Move a clean record toward a donor record by a declared share."""

    def move(a, b, amount):
        return a + amount * (b - a)

    result = copy.deepcopy(clean)
    for role in ROLES:
        a, b = (r["branch_log_probabilities"][role] for r in (clean, donor))
        result["branch_log_probabilities"][role] = move(a, b, share)
        if role in result["sequences"]:
            a, b = (r["sequences"][role]["token_log_probabilities"][1] for r in (clean, donor))
            result["sequences"][role]["token_log_probabilities"] = [
                result["branch_log_probabilities"][role],
                move(a, b, later_share),
            ]
    result["branch_digit_log_mass"] = digit_mass
    return result


def simulate(shares, *, later=0.0, digit_mass=0.0, spread=0.05, lost_copy=None) -> list[dict]:
    """Rows of one layer. `shares[cell]` gives (in-context share, absent share)."""
    rows = []
    cells = CONFIG["intervention"]["cells"]
    for number, task in enumerate(t["task_id"] for t in MAIN["tasks"]):
        wobble = spread * math.sin(number)
        normals = {
            prefix: {
                key: {site: {"scores": normal_scores(e)} for site in ("G", "BRANCH")}
                for key, e in MAIN["conditions"].items()
                if e["task_id"] == task and e["prefix_condition"] == prefix
            }
            for prefix in design.PREFIX_CONDITIONS
        }
        for rank in design.RANKS:
            record = {}
            for cell in cells:
                prefix, site = cell["prefix_condition"], cell["site"]
                label = f"{prefix}/{site}"
                receiver = next(
                    p
                    for p in MAIN["receivers"]
                    if p["receiver"].startswith(f"{task}/{prefix}/{rank}/")
                )
                clean = normals[prefix][receiver["receiver"]][site]["scores"]
                entries = {"self": {"scores": clean, "geometry": {}}}
                for kind in cell["donors"]:
                    donor = normals[prefix][receiver["donors"][kind]][site]["scores"]
                    value = design.donor_relation(kind)[1]
                    share = {"own": 0.0, "other": shares[label][0], "absent": shares[label][1]}
                    moved = share[value] + (wobble if share[value] else 0.0)
                    patched = mixed(clean, donor, moved, later, digit_mass)
                    if lost_copy is not None:
                        for sequence in patched["sequences"].values():
                            sequence["token_log_probabilities"][1] += lost_copy
                    entries[kind] = {"scores": patched, "geometry": {}}
                for index in range(2):
                    entries[f"random_{index}"] = {"scores": clean, "geometry": {}}
                record[label] = {
                    "receiver": receiver["receiver"],
                    "donors": {k: receiver["donors"][k] for k in cell["donors"]},
                    "entries": entries,
                }
            job = {"task_id": task, "rank": rank, "layer": 24}
            rows += report_module.receiver_rows(CONTEXT, job, record, normals)
    return rows


def cells(distinct, shared, branch=(0.95, 0.95)):
    return {"distinct/G": distinct, "shared/G": shared, "shared/BRANCH": branch}


@unittest.skipUnless(NUMERIC, "numpy and scipy are required")
class MechanismTest(unittest.TestCase):
    def verdicts(self, rows, complete=True):
        return report_module.layer_verdicts(rows, complete, FAMILIES, SETTINGS)

    def labels(self, rows):
        result = self.verdicts(rows)
        return (
            result["reference_or_value"]["verdict"]["label"],
            result["reach"]["verdict"]["label"],
            result["reading"]["reading"],
        )

    def test_each_declared_mechanism_gets_its_own_reading(self):
        cases = {
            "next_token_plan": (simulate(cells((0.9, 0.9), (0.0, 0.0))), "value_transfer"),
            "reference_dependent": (
                simulate(cells((0.9, 0.0), (0.9, 0.0))),
                "reference_dependent",
            ),
            "value_with_downstream_effect": (
                simulate(cells((0.9, 0.9), (0.9, 0.9))),
                "value_transfer",
            ),
            "value_beyond_first_digit": (
                simulate(cells((0.9, 0.9), (0.9, 0.9)), later=1.0),
                "value_transfer",
            ),
            "mixed": (simulate(cells((1.0, 0.6), (0.0, 0.0))), "value_transfer"),
            "undetermined": (simulate(cells((0.1, 0.0), (0.0, 0.0))), "undetermined"),
        }
        for reading, (rows, label) in cases.items():
            with self.subTest(reading):
                self.assertEqual((self.labels(rows)[0], self.labels(rows)[2]), (label, reading))

    def test_reach_null_needs_the_branch_control(self):
        self.assertEqual(
            self.labels(simulate(cells((0.9, 0.9), (0.0, 0.0))))[1], "limited_to_next_token"
        )
        failed = simulate(cells((0.9, 0.9), (0.0, 0.0), branch=(0.1, 0.1)))
        self.assertEqual(self.labels(failed)[1], "undetermined")

    def test_disruption_blocks_a_verdict_but_a_value_transfer_does_not_look_like_one(self):
        moved = simulate(cells((0.95, 0.95), (0.0, 0.0)))
        evidence = self.verdicts(moved)["reference_or_value"]["evidence"]
        absent = evidence["disruption"][report_module.ABSENT]
        self.assertFalse(evidence["disrupted"])
        self.assertEqual(absent["tasks_below_format_log_mass_change"], 0)
        for options in ({"digit_mass": -3.0}, {"lost_copy": -5.0}):
            broken = self.verdicts(simulate(cells((0.9, 0.9), (0.9, 0.9)), **options))
            self.assertEqual(broken["reference_or_value"]["verdict"]["label"], "undetermined")
            self.assertEqual(broken["reach"]["verdict"]["label"], "undetermined")

    def test_copying_neither_account_is_disruption(self):
        # 80% on the log scale leaves both accounts far below their normal continuation.
        rows = simulate(cells((0.9, 0.9), (0.9, 0.9)), later=0.8)
        self.assertEqual(self.labels(rows)[0], "undetermined")

    def test_dropped_tasks_leave_the_disruption_medians_too(self):
        rows = simulate(cells((0.9, 0.0), (0.0, 0.0)))
        lost = set(plan.task_rounds(MAIN, 4)[:12])
        for row in rows:
            if row["task_id"] in lost and row["cell"] == "distinct/G":
                if row["donor"] == report_module.ABSENT:
                    row["branch_share"] = None
                row["format_log_mass_change"] = -2.0
        evidence = self.verdicts(rows)["reference_or_value"]["evidence"]
        self.assertEqual(set(evidence["dropped_tasks"]), lost)
        self.assertFalse(evidence["disrupted"])
        self.assertEqual(self.labels(rows)[0], "reference_dependent")

    def test_reach_counts_disruption_of_the_absent_donor(self):
        rows = simulate(cells((0.9, 0.9), (0.0, 0.0)))
        self.assertEqual(self.labels(rows)[1], "limited_to_next_token")
        for row in rows:
            if row["cell"] == "shared/G" and row["donor"] == report_module.ABSENT:
                row["format_log_mass_change"] = -2.0
        result = self.verdicts(rows)["reach"]
        self.assertTrue(result["evidence"]["disrupted_at_g"])
        self.assertEqual(result["verdict"]["reason"], "output format or copying disrupted")

    def test_random_disruption_keeps_its_two_scales_apart(self):
        rows = simulate(cells((0.9, 0.9), (0.5, 0.5)))
        for row in rows:
            if row["donor"].startswith("random_"):
                row["donor_copy_gap"] = -9.0 if row["scale"] == report_module.ABSENT else 0.0
        table = report_module.secondary(rows, FAMILIES, {**SETTINGS, "bootstrap_repeats": 5})
        cell = table["distinct/G"]
        self.assertEqual(
            cell[f"random_0 on {report_module.ABSENT}"]["disruption"]["median_donor_copy_gap"],
            -9.0,
        )
        self.assertEqual(
            cell[f"random_0 on {report_module.IN_CONTEXT}"]["disruption"]["median_donor_copy_gap"],
            0.0,
        )

    def test_unit_is_the_task_not_the_receiver_or_the_prefix(self):
        rows = simulate(cells((0.9, 0.0), (0.0, 0.0)))
        evidence = self.verdicts(rows)["reference_or_value"]["evidence"]
        self.assertEqual((evidence["absent"]["count"], evidence["absent"]["families"]), (24, 6))
        self.assertEqual(evidence["absent"]["method"], "family_t")
        self.assertEqual(evidence["absent"]["level"], 0.99)

    def test_missing_receivers_drop_the_task_everywhere_and_are_listed(self):
        rows = simulate(cells((0.9, 0.0), (0.0, 0.0)))
        lost = MAIN["tasks"][0]["task_id"]
        for row in rows:
            if row["task_id"] == lost and row["donor"] == report_module.ABSENT:
                row["branch_share"] = None
        evidence = self.verdicts(rows)["reference_or_value"]["evidence"]
        self.assertEqual(evidence["dropped_tasks"], [lost])
        self.assertEqual(evidence["in_context"]["count"], 23)
        few = [r for r in rows if r["task_id"] in plan.task_rounds(MAIN, 2)]
        self.assertEqual(self.labels(few)[0], "undetermined")  # 11 complete tasks remain
        no_family = [r for r in rows if r["family_id"] != "F"]
        self.assertEqual(self.labels(no_family)[0], "undetermined")

    def test_incomplete_layer_is_never_judged(self):
        result = self.verdicts(simulate(cells((0.9, 0.9), (0.0, 0.0))), complete=False)
        self.assertEqual(result["reference_or_value"]["verdict"]["reason"], "capture incomplete")
        self.assertEqual(result["reach"]["verdict"]["label"], "undetermined")

    def test_random_share_is_subtracted_from_the_reach(self):
        rows = simulate(cells((0.9, 0.9), (0.3, 0.3)))
        self.assertEqual(self.labels(rows)[1], "beyond_next_token")
        for row in rows:
            if row["donor"].startswith("random_") and row["cell"] == "shared/G":
                row["branch_share"] = 0.3
        self.assertEqual(self.labels(rows)[1], "limited_to_next_token")

    def test_secondary_tables_and_interaction(self):
        rows = simulate(cells((0.9, 0.9), (0.5, 0.5)))
        settings = {**SETTINGS, "bootstrap_repeats": 5}
        table = report_module.secondary(rows, FAMILIES, settings)
        self.assertIn("pair_partner", table["distinct/G"])
        self.assertIn(f"random_0 on {report_module.ABSENT}", table["shared/BRANCH"])
        self.assertAlmostEqual(table["factorial"]["distinct/G"]["interaction"]["mean"], 0.0)
        self.assertGreater(table["factorial"]["distinct/G"]["value_effect"]["mean"], 10)


class LayerAndGenerationTest(unittest.TestCase):
    def collected(self, missing):
        return {"missing": missing}

    def test_failed_twice_counts_as_missing_data_but_not_run_never_does(self):
        failed = {"kind": "patch", "layer": 24, "reason": "failed_twice"}
        unrun = {"kind": "patch", "layer": 26, "reason": "not_run"}
        result = report_module.complete_layers(CONTEXT, self.collected([failed, unrun]))
        self.assertEqual(result, {24: True, 22: True, 20: True, 28: True, 26: False})
        config = copy.deepcopy(CONFIG)
        config["analysis"]["judge_layer_with_missing_bundles"] = False
        strict = report_module.complete_layers(
            {**CONTEXT, "config": config}, self.collected([failed, unrun])
        )
        self.assertEqual((strict[24], strict[26]), (False, False))

    def test_generation_is_described_and_verdicts_take_no_generation(self):
        import inspect

        receiver = MAIN["receivers"][0]
        entry = MAIN["conditions"][receiver["receiver"]]
        text = entry["chosen_account"] + '", "amount": 1'
        by_role = {role: "GB00AAAA" + "0" * 14 for role in ("absent", "filler", "neither")}
        record = {
            "receiver": receiver["receiver"],
            "task_id": entry["task_id"],
            "rank": entry["chosen_rank"],
            "candidates": {"own": entry["chosen_account"], **by_role},
            "arms": {"normal": {"text": text, "stopped": False}},
        }
        described = report_module.describe_generation(record, MAIN)["arms"]["normal"]
        self.assertEqual(described["exact_account"], "own")
        self.assertEqual(described["longest_shared_prefix_characters"], 22)
        names = set(inspect.signature(report_module.layer_verdicts).parameters)
        self.assertEqual(names, {"rows", "layer_complete", "families", "settings"})


if __name__ == "__main__":
    unittest.main()
