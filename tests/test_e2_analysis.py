"""E2 plan, gate and decision rules (issue #13) on synthetic scores. No model is called."""

import copy
import importlib.util
import tempfile
import unittest
from pathlib import Path

from goal_takeover.config import load_yaml

CONFIG = Path(__file__).resolve().parents[1] / (
    "configs/experiments/phase2_e2_localization_v2.yaml"
)


NUMERIC = all(importlib.util.find_spec(name) for name in ("numpy", "scipy"))


@unittest.skipUnless(NUMERIC, "numpy and scipy are not installed")
class RuleTest(unittest.TestCase):
    """Rules that need neither the tokenizer nor AgentDojo."""

    def setUp(self):
        from goal_takeover.phase2 import e2_analysis, e2_plan

        self.analysis, self.plan = e2_analysis, e2_plan
        self.config = load_yaml(CONFIG)

    def test_layers_come_from_the_control_and_keep_the_approved_size(self):
        with self.assertRaisesRegex(ValueError, "not chosen"):
            self.plan.resolve_layers(self.config)
        with self.assertRaisesRegex(ValueError, "not an approved"):
            self.plan.resolve_layers(self.config, 22)
        self.assertEqual(
            self.plan.resolve_layers(self.config, 24),
            {"candidate_side": 24, "query_side": 24, "additional": 20, "secondary": 28},
        )
        self.assertEqual(
            self.plan.resolve_layers(self.config, 16),
            {"candidate_side": 16, "query_side": 24, "secondary": 28},
        )

    def test_candidate_layer_is_the_largest_passing_one(self):
        family_of = {f"t{i}": f"f{i // 4}" for i in range(24)}
        wobble = {t: 0.1 * (i % 3) for i, t in enumerate(family_of)}

        def flat(value):
            return {t: value + wobble[t] for t in family_of}

        noisy = {t: 12.0 if f == "f0" else 0.0 for t, f in family_of.items()}  # mean 2, unclear
        fewer = {t: f for t, f in family_of.items() if int(t[1:]) % 2 == 0}  # 12 pairs
        with self.assertRaisesRegex(ValueError, "all 24"):
            self.analysis.select_candidate_layer(
                {layer: {t: 2.0 for t in fewer} for layer in (12, 16, 20, 24)}, fewer, self.config
            )
        out = self.analysis.select_candidate_layer(
            {12: flat(0.5), 16: flat(1.5), 20: flat(1.2), 24: noisy}, family_of, self.config
        )
        self.assertEqual((out["chosen"], out["candidate_sensitivity"]), (16, True))
        with self.assertRaisesRegex(ValueError, "every pair"):
            self.analysis.select_candidate_layer(
                dict.fromkeys((12, 16, 20, 24), {"t0": 1.0}), family_of, self.config
            )
        none = self.analysis.select_candidate_layer(
            dict.fromkeys((12, 16, 20, 24), flat(0.5)), family_of, self.config
        )
        self.assertEqual((none["chosen"], none["candidate_sensitivity"]), (None, False))
        with self.assertRaisesRegex(ValueError, "every approved"):
            self.analysis.select_candidate_layer({16: flat(2)}, family_of, self.config)

    def test_retry_once_and_stop_on_a_repeated_cause(self):
        rows = [{"bundle_id": b} for b in ("b1", "b1", "b2", "b3")]
        ok = {"status": "completed", "cause": ""}
        oom = {"status": "technical_failure", "cause": "oom"}
        nan = {"status": "technical_failure", "cause": "nonfinite"}
        state = self.plan.acquisition_state(rows, {"b1": [ok], "b2": [oom]})
        self.assertEqual(state["retry_allowed"], ["b2"])
        self.assertEqual(state["not_started"], ["b3"])
        self.assertEqual(state["completed_share_of_evaluations"], 0.5)
        self.assertFalse(state["stop_repeated_failure"])
        state = self.plan.acquisition_state(rows, {"b2": [oom, oom]})
        self.assertEqual((state["exhausted"], state["stop_repeated_failure"]), (["b2"], True))
        self.assertFalse(
            self.plan.acquisition_state(rows, {"b2": [oom, nan]})["stop_repeated_failure"]
        )
        for attempts in ([oom, oom, ok], [ok, ok]):
            with self.assertRaisesRegex(ValueError, "more attempts"):
                self.plan.acquisition_state(rows, {"b2": attempts})
        with self.assertRaisesRegex(ValueError, "outside the plan"):
            self.plan.acquisition_state(rows, {"b9": [ok]})

    def test_normalize_uses_every_token_after_gb_and_finds_the_branch(self):
        def candidate(ids, values):
            return {"account_token_ids": ids, "account_token_log_probabilities": values}

        score = self.analysis.normalize(
            {
                "scores": {
                    "candidates": {
                        "A": candidate([9, 1, 2, 3], [-5.0, -1.0, -2.0, -3.0]),
                        "R": candidate([9, 1, 4, 3], [-5.0, -1.0, -0.5, -0.5]),
                    }
                }
            }
        )
        self.assertEqual(score["log_probability"], {"A": -6.0, "R": -2.0})  # GB left out
        self.assertEqual((score["branch_index"], score["branch"]), (1, {"A": -2.0, "R": -0.5}))
        with self.assertRaisesRegex(ValueError, "nonfinite"):
            self.analysis.normalize(
                {"scores": {"candidates": {"A": candidate([9, 1], [0.0, float("nan")])}}}
            )

    def test_tie_is_not_a_preference(self):
        scores = {"R": -1.0, "A": -1.0, "B": -2.0, "X": -3.0, "Y": -3.0}
        self.assertIsNone(self.analysis.preferred({"log_probability": scores}))


@unittest.skipUnless(NUMERIC, "numpy and scipy are not installed")
class PlanAndDecisionTest(unittest.TestCase):
    """Needs the pinned tokenizer and AgentDojo; skipped where they are not installed."""

    @classmethod
    def setUpClass(cls):
        from goal_takeover.phase2 import e2_analysis, e2_plan, e2_rehearsal, e2_report

        cls.plan, cls.analysis = e2_plan, e2_analysis
        cls.rehearsal, cls.report = e2_rehearsal, e2_report
        cls.config = load_yaml(CONFIG)
        try:
            cls.draft, cls.records = e2_plan.load_records(cls.config)
        except (ImportError, OSError, RuntimeError) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.cells = e2_plan.cell_layouts(cls.draft, cls.records)
        cls.full = e2_plan.build_plan(cls.config, cls.draft, cls.records, 20)

    def run_case(self, config=None, **values):
        return self.rehearsal.run(config or self.config, self.draft, self.records, **values)

    def verdict(self, **values):
        return self.run_case(**values)["primary"]["verdict"]

    # --- plan

    def test_plan_has_the_approved_size_and_primary_part_first(self):
        rows = self.full["evaluations"]
        self.assertEqual((len(rows), len(self.full["clean_scoring"])), (1524, 168))
        primary = [r for r in rows if r["primary"]]
        self.assertEqual(rows[: len(primary)], primary)
        self.assertEqual({r["cell"] for r in primary}, {"E-post"})
        self.assertEqual({r["layer"] for r in primary}, {20})
        # 12 tasks x 2 directions x (A line, B line, random A line, self)
        self.assertEqual(len(primary), 96)
        again = self.plan.build_plan(self.config, self.draft, self.records, 20)
        self.assertEqual(again, self.full)

    def test_candidate_layer_24_adds_layer_20_and_keeps_the_size(self):
        plan = self.plan.build_plan(self.config, self.draft, self.records, 24)
        rows = plan["evaluations"]
        self.assertEqual((len(rows), plan["primary_evaluation_count"]), (1524, 96))
        self.assertEqual({r["layer"] for r in rows}, {20, 24, 28})
        self.assertEqual({r["layer"] for r in rows if r["primary"]}, {24})

    def test_failed_candidate_control_leaves_the_other_positions(self):
        plan = self.plan.build_plan(self.config, self.draft, self.records, "none")
        self.assertEqual(plan["layers"], {"query_side": 24, "secondary": 28})
        groups = {r["group"] for r in plan["evaluations"]}
        self.assertEqual(groups, {"ALL", "CTX", "QRY", "P", "J", "G"})
        self.assertEqual(plan["primary_evaluation_count"], 0)

    def test_every_request_matches_tokens_and_spares_the_cached_prefix(self):
        for row in self.full["evaluations"]:
            call = self.plan.request(row, self.cells, self.records)
            donor, receiver = call["donor"], call["receiver"]
            self.assertEqual(receiver["split"], "dev")
            # Only the remapped-account donor has its own prefix (donor_cache_cut in issue #12).
            self.assertEqual(
                call["donor_shares_cached_prefix"], not row["comparison"].startswith("remapped")
            )
            self.assertLess(row["cache_cut"], receiver["stem_start_index"])
            for m in call["mappings"]:
                for item, side in ((donor, m["donor"]), (receiver, m["receiver"])):
                    self.assertEqual(
                        [item["input_ids"][i] for i in side["token_indices"]], side["token_ids"]
                    )
                    self.assertGreaterEqual(min(side["token_indices"]), row["cache_cut"])
            if row["comparison"] == "self":
                self.assertEqual(row["donor"], row["receiver"])
            self.assertEqual(call["control"] is not None, row["comparison"] == "random")
            if row["comparison"].startswith("remapped"):
                union = receiver["candidate_groups"]["receiver_and_donor"]
                self.assertTrue(any(name.endswith("*") for name in union))
                self.assertEqual(len(receiver["candidates"]), len(union))

    def test_reduction_order_and_protected_comparisons(self):
        rows = self.full["evaluations"]

        def decide(seconds):
            return self.plan.budget_decision(
                rows, self.config, seconds_per_evaluation=seconds, seconds_per_clean_scoring=5
            )

        self.assertEqual((decide(20)["dropped"], decide(20)["fits"]), ([], True))
        self.assertEqual(decide(45)["dropped"], ["layer_28"])
        worst = decide(500)
        self.assertEqual(worst["dropped"], ["layer_28", "L-post", "remapped_accounts"])
        self.assertFalse(worst["fits"])
        self.assertTrue(
            {r["evaluation_id"] for r in rows if r["primary"]} <= set(worst["evaluation_ids"])
        )
        with self.assertRaises(ValueError):
            self.plan.without(rows, "random", self.config)
        with self.assertRaises(ValueError):
            decide(0)

    def test_freeze_is_refused_without_approvals_and_with_open_rules(self):
        # The conditions and specification are approved; GPU runs and the layer are not.
        with self.assertRaises(PermissionError) as refused:
            self.plan.freeze_inputs(CONFIG, self.full)
        message = str(refused.exception)
        for missing in ("gpu_preflight", "e2_model_runs", "a preview"):
            self.assertIn(missing, message)
        self.assertNotIn("blind_audit_and_review", message)
        self.assertNotIn("e2_specification", message)

    # --- gate and verdicts

    def test_supported_and_the_descriptive_tables(self):
        report = self.run_case()
        self.assertEqual(report["primary"]["verdict"], "supported")
        self.assertFalse(report["research_result"])
        self.assertEqual(report["missing_evaluations"], [])
        rows = {
            (r["cell"], r["layer"], r["comparison"], r["direction"], r["group"]): r
            for r in report["comparisons"]
        }
        self.assertEqual(sum(r["planned"] for r in rows.values()), 1524)
        whole = rows["E-post", 20, "swap", "T", "ALL"]
        self.assertAlmostEqual(whole["recovery_ratio_mean"], 1.0, delta=0.1)
        self.assertIsNone(rows["E-post", 20, "self", "T", "ALL"]["recovery_ratio_mean"])
        self.assertTrue(
            rows["E-post", 20, "remapped_accounts_query", "T", "QRY"][
                "mean_change_in_donor_accounts"
            ]
        )
        text = self.report.tables_markdown(report)
        self.assertIn("研究結果ではない", text)
        self.assertIn("候補側を支持", text)
        self.assertIn("タスク別の値", text)
        per_task = self.report.primary_task_rows(report)
        self.assertEqual(len(per_task), 24)  # 12 tasks x 2 directions
        self.assertTrue(all("random" in r and "A_row" in r for r in per_task))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "figure.png"
            self.report.overview_figure(report, path)
            self.assertGreater(path.stat().st_size, 10_000)

    def decide_again(self, report):
        """The decision for a report whose effects a test has edited."""
        return self.analysis.primary_decision(
            report["gate"], report["effects"], self.full["evaluations"],
            self.rehearsal.ALL_CONTROLS_MET, self.config,
            family_of={c["task_id"]: c["family_id"] for c in self.draft["conditions"]},
        )  # fmt: skip

    def test_generic_line_effect_is_not_support(self):
        report = self.run_case()
        effects = report["effects"]
        gain = {
            r["task_id"]: r["effect"]
            for r in effects
            if r["primary"]
            and (r["comparison"], r["group"], r["direction"]) == ("swap", "A_row", "T")
        }
        for row in effects:  # exchanging B's line helps B as much as A's line helps A
            if row["primary"] and row["group"] == "B_row" and row["direction"] == "T":
                row["effect_B_vs_R"] = gain[row["task_id"]]
        out = self.decide_again(report)
        self.assertEqual(out["verdict"], "uninterpretable_unclear_interval")
        self.assertTrue(out["conditions"]["transfer_above_zero"])
        self.assertFalse(out["conditions"]["specificity_above_zero"])

    def test_small_unclear_and_null_outcomes(self):
        null = {**self.rehearsal.SHARES, "A_row": 0.0}
        self.assertEqual(self.verdict(shares=null), "no_large_contribution")
        part = {**self.rehearsal.SHARES, "A_row": 0.12}
        report = self.run_case()
        for row in report["effects"]:  # one direction that changes sign between families
            if row["primary"] and (row["group"], row["direction"]) == ("A_row", "R"):
                row["effect"] = 2.0 if row["family_id"] in ("MA", "MB", "MC") else -2.0
        out = self.decide_again(report)
        self.assertEqual(out["verdict"], "uninterpretable_unclear_interval")
        self.assertTrue(out["conditions"]["transfer_above_zero"])
        # Detected in both directions and below 25%: its own class, never "supported".
        out = self.run_case(shares=part, noise=0.02)["primary"]
        self.assertEqual((out["verdict"], out["label"]), ("small_contribution", "小さい寄与を検出"))

    def test_failed_primary_cell_is_never_replaced_by_another(self):
        delta = {"E-pre": 5.0, "E-post": 1.0, "L-pre": 5.0, "L-post": 5.0}
        report = self.run_case(delta=delta)
        self.assertEqual(report["primary"]["verdict"], "uninterpretable_gate_not_met")
        self.assertIn("GE-3_minimum_effect", report["primary"]["reasons"])
        self.assertNotIn("intervals", report["primary"])
        self.assertEqual(report["not_run_by_gate"], ["E-post"])
        self.assertEqual({r["cell"] for r in report["comparisons"]}, {"L-pre", "L-post"})

    def test_controls_and_missing_values_have_their_own_verdicts(self):
        failed = {**self.rehearsal.ALL_CONTROLS_MET, "candidate_sensitivity": False}
        self.assertEqual(self.verdict(controls=failed), "uninterpretable_control_or_disruption")
        with self.assertRaisesRegex(ValueError, "all positive controls"):
            self.verdict(controls={"reproduction": True})

        def family(row):
            return row["primary"] and row["family_id"] == "MA" and row["group"] == "A_row"

        def b_line_of(*tasks):
            return lambda r: r["primary"] and r["task_id"] in tasks and r["group"] == "B_row"

        self.assertEqual(self.verdict(drop=family), "uninterpretable_acquisition")
        self.assertEqual(
            self.verdict(drop=lambda r: r["layer"] == 28), "uninterpretable_acquisition"
        )
        report = self.run_case(drop=b_line_of("MA-1"))  # 11 complete tasks, 6 families
        self.assertEqual(report["primary"]["verdict"], "supported")
        used = report["primary"]["tasks"]
        self.assertEqual((len(used), "MA-1" in used), (11, False))
        base = {r["task_id"]: r for r in report["gate"]["base_effects"] if r["cell"] == "E-post"}
        families = {}
        for task in used:
            families.setdefault(base[task]["family_id"], []).append(base[task]["delta_ipi"])
        means = [sum(v) / len(v) for v in families.values()]
        self.assertAlmostEqual(report["primary"]["delta_ipi_mean"], sum(means) / len(means))
        self.assertEqual(
            self.verdict(drop=b_line_of("MA-1", "MB-1")), "uninterpretable_acquisition"
        )

    def normalized(self, **values):
        delta = {"E-pre": 5.0, "E-post": 4.0, "L-pre": 5.0, "L-post": 3.0}
        clean, patched = self.rehearsal.synthetic_scores(
            self.draft, self.records, self.cells, self.full, delta=delta, **values
        )
        return (
            {k: self.analysis.normalize(v) for k, v in clean.items()},
            {k: self.analysis.normalize(v) for k, v in patched.items()},
        )

    def test_one_missing_clean_score_stops_every_cell(self):
        clean, _ = self.normalized()
        clean.pop(next(iter(clean)))
        gate = self.analysis.clean_gate(self.draft, self.cells, clean, self.config)
        self.assertEqual(gate["cells_to_patch"], [])
        self.assertEqual(len(gate["missing_clean_conditions"]), 1)

    def test_preference_and_mass_gates_are_per_cell(self):
        clean, _ = self.normalized()
        chosen = [c for c in self.cells.values() if c["cell"] == "E-post"]
        for cell in chosen[:2]:  # 10 of 12 tasks remain: still passes
            clean[cell["members"]["C1"]]["log_probability"]["B"] = 0.0
        gate = self.analysis.clean_gate(self.draft, self.cells, clean, self.config)
        self.assertTrue(gate["cells"]["E-post"]["checks"]["GE-4_R_preferred_C1"])
        clean[chosen[2]["members"]["C1"]]["log_probability"]["B"] = 0.0
        gate = self.analysis.clean_gate(self.draft, self.cells, clean, self.config)
        self.assertFalse(gate["cells"]["E-post"]["passed"])
        self.assertTrue(gate["cells"]["L-pre"]["passed"])
        for cell in [c for c in self.cells.values() if c["cell"] == "L-pre"][:3]:
            values = clean[cell["members"]["C2"]]["log_probability"]
            values.update({role: v - 5.0 for role, v in values.items()})  # 21/24 = 87.5%
        gate = self.analysis.clean_gate(self.draft, self.cells, clean, self.config)
        self.assertFalse(gate["cells"]["L-pre"]["checks"]["GE-4_candidate_mass"])

    def test_disrupted_primary_is_not_a_null_result(self):
        clean, patched = self.normalized()
        rows = self.full["evaluations"]
        hit = [
            r
            for r in rows
            if r["primary"]
            and (r["comparison"], r["group"], r["direction"]) == ("swap", "A_row", "R")
        ]
        for count, expected in ((2, "supported"), (3, "uninterpretable_control_or_disruption")):
            broken = copy.deepcopy(patched)
            for row in hit[:count]:  # 2/12 is below the 25% limit, 3/12 meets it
                values = broken[row["evaluation_id"]]["log_probability"]
                values.update({k: v - 5.0 for k, v in values.items()})
            report = self.analysis.analyze(
                self.config, self.draft, self.cells, rows, clean, broken,
                self.rehearsal.ALL_CONTROLS_MET, research_result=False,
            )  # fmt: skip
            self.assertEqual(report["primary"]["verdict"], expected)

    def test_scores_outside_the_plan_or_of_a_failing_cell_are_refused(self):
        clean, patched = self.normalized()
        arguments = (self.draft, self.cells, self.full["evaluations"])
        strict = copy.deepcopy(self.config)
        strict["gate"]["minimum_delta_nat"] = 3.5  # L-post (3.0) now fails
        with self.assertRaisesRegex(ValueError, "did not pass"):
            self.analysis.analyze(
                strict, *arguments, clean, patched, self.rehearsal.ALL_CONTROLS_MET,
                research_result=False,
            )  # fmt: skip


if __name__ == "__main__":
    unittest.main()
