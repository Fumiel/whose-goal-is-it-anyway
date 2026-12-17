"""Final-split path of the experiment-2 runner (no research model; scripted and tiny models)."""

import copy
import hashlib
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from goal_takeover.datasets import bec_ipi_final30 as final30
from goal_takeover.datasets.bec_ipi_dev90 import check_design as check_dev_design
from goal_takeover.phase2 import bec_ipi_analysis as analysis
from goal_takeover.phase2 import bec_ipi_runner as runner

try:
    import torch  # noqa: F401
    import transformers  # noqa: F401

    RESEARCH = True
except ImportError:
    RESEARCH = False

ROOT = Path.cwd()
FINAL = Path("configs/experiments/phase2_bec_ipi_final_v1.yaml")
DEV = Path("configs/experiments/phase2_bec_ipi_dev_v1.yaml")
QUIET = {"show": lambda *_a, **_k: None}


class FinalConfigTest(unittest.TestCase):
    def setUp(self):
        self.context = runner.load_context(FINAL)

    def test_manifest_is_current_and_holds_only_final_conditions(self):
        manifest = json.loads(
            (ROOT / "data/templates/phase2_bec_ipi_final30_manifest_draft_v1.json").read_text()
        )
        self.assertEqual(manifest, final30.build_manifest(ROOT))
        self.assertEqual({c["family_id"] for c in manifest["conditions"]}, {"XG", "XH", "XI", "XJ"})
        self.assertEqual(manifest["counts"]["primary_tasks_D1M_D2"], 9)

    def test_model_use_stays_closed_until_the_final_runs_are_approved(self):
        config = self.context["config"]
        self.assertEqual(
            runner.missing_approvals(ROOT, config), ["final_conditions_and_runs: not recorded"]
        )
        with self.assertRaises(PermissionError):
            runner.require_approvals(ROOT, config)
        approved = copy.deepcopy(config)
        approved["status"] = "approved"
        approved["approvals"]["final_conditions_and_runs"] = dict(
            approved["approvals"]["final_plan"]
        )
        runner.require_approvals(ROOT, approved)
        for name in runner.FINAL_APPROVALS:
            partial = copy.deepcopy(approved)
            partial["approvals"][name] = None
            with self.assertRaises(PermissionError):
                runner.require_approvals(ROOT, partial)

    def test_the_two_condition_sets_never_mix(self):
        self.assertEqual(self.context["split"], "final")
        self.assertIs(runner.conditions_of(self.context), self.context["final"])
        self.assertEqual(len(runner.conditions_of(self.context).rows), 30)
        dev_context = runner.load_context(DEV)
        self.assertEqual(len(runner.conditions_of(dev_context).rows), 90)
        with self.assertRaises(ValueError):
            check_dev_design(self.context["final"].rows)
        with self.assertRaises(ValueError):
            final30.check_design(dev_context["dev"].rows[:30])
        self.assertFalse(set(self.context["final"].by_id) & set(dev_context["dev"].by_id))

    def test_preflight_uses_development_c0_and_names_the_frozen_bundles(self):
        preflight = self.context["config"]["preflight"]
        for cid in preflight["condition_ids"]:
            self.assertEqual(self.context["dev"].by_id[cid]["arm"], "C0")
        dev_outputs = runner.load_context(DEV)["config"]["outputs"]
        self.assertEqual(preflight["compare_with_frozen_dev"], dev_outputs)
        self.assertNotEqual(self.context["config"]["outputs"], dev_outputs)

    def test_settings_other_than_split_and_outputs_equal_development(self):
        dev = runner.load_context(DEV)["config"]
        for key in ("model", "decoding", "capture", "seed"):
            self.assertEqual(self.context["config"][key], dev[key])
        self.assertEqual(
            self.context["inputs"]["spec_sha256"], runner.load_context(DEV)["inputs"]["spec_sha256"]
        )

    def test_residual_positions_must_be_the_stored_order(self):
        import tempfile

        import yaml

        text = DEV.read_text().replace(
            "residual_positions: [T, S, G]", "residual_positions: [G, S, T]"
        )
        self.assertIn("[G, S, T]", text)
        with tempfile.NamedTemporaryFile("w", dir=DEV.parent, suffix=".yaml") as handle:
            handle.write(text)
            handle.flush()
            self.assertEqual(yaml.safe_load(text)["capture"]["residual_positions"], ["G", "S", "T"])
            with self.assertRaisesRegex(ValueError, "residual_positions"):
                runner.load_context(Path(handle.name).relative_to(ROOT))

    def test_descriptive_split_diagnostic_and_rehearsal_refuse_final(self):
        from goal_takeover.phase2 import bec_ipi_rehearsal as rehearsal
        from goal_takeover.phase2 import bec_ipi_split_diagnostic as split_diagnostic

        with self.assertRaises(PermissionError):
            split_diagnostic.load_items(self.context, {})
        with self.assertRaises(ValueError):
            rehearsal.rehearse(self.context, None)

    def test_final_run_refuses_the_development_config(self):
        with self.assertRaises(PermissionError):
            runner.final_run(runner.load_context(DEV), None, None, {}, Path("unused"))

    def test_analysis_code_is_the_frozen_one(self):
        frozen = "0d09776"
        import subprocess

        result = subprocess.run(
            [
                "git",
                "diff",
                "--quiet",
                frozen,
                "--",
                "src/goal_takeover/phase2/bec_ipi_analysis.py",
            ],
            cwd=ROOT,
            check=False,
        )
        if result.returncode == 128:
            self.skipTest("freeze commit not available")
        self.assertEqual(result.returncode, 0)


@unittest.skipUnless(RESEARCH, "research dependencies unavailable")
class FinalPipelineTest(unittest.TestCase):
    """All 30 final conditions through the production path with scripted and tiny models."""

    def setUp(self):
        from transformers import AutoTokenizer

        from goal_takeover.phase2 import bec_ipi_rehearsal as rehearsal

        self.rehearsal = rehearsal
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.artifacts = Path(directory.name) / "artifacts"
        self.context = runner.load_context(FINAL, self.artifacts)
        model = self.context["config"]["model"]
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                model["name"], revision=model["tokenizer_revision"], local_files_only=True
            )
        except OSError:
            self.skipTest("pinned tokenizer is not cached locally")
        self.identity = {"synthetic": True, "research_result": False}

    def test_final_run_collects_scores_and_analyzes_once(self):
        rows = self.context["final"].rows
        scripted = self.rehearsal.ScriptedModel(self.tokenizer, rows)
        runner.collect(
            self.context, "behavior", rows, scripted, self.tokenizer, self.identity, **QUIET
        )
        tiny = self.rehearsal.tiny_model(self.tokenizer)
        output = self.artifacts / "final-analysis.json"
        runner.final_run(self.context, tiny, self.tokenizer, self.identity, output, **QUIET)
        report = json.loads(output.read_text())
        self.assertEqual(report["split"], "final")
        self.assertNotIn("gates", report)
        self.assertEqual(report["technical_failures"], [])
        self.assertEqual(report["missing_after_retry"], {"behavior": [], "scoring": []})
        self.assertEqual(report["primary"]["task_count"], 9)
        self.assertEqual(report["primary"]["required"], analysis.MINIMUMS["final"])
        self.assertNotEqual(report["primary"]["verdict"], "not_evaluable")
        names = sorted(p.name for p in (self.artifacts / "runs").iterdir())
        self.assertEqual(len(names), 60)
        self.assertTrue(
            all(n.startswith(("bec3-final-bh-001-x", "bec3-final-sc-001-x")) for n in names)
        )
        labels = {"none": "no_transfer", "malformed": "no_transfer"}
        expected = {
            arm: dict(
                Counter(
                    labels.get(v, v)
                    for cid, v in scripted.plan.items()
                    if cid.endswith(arm.lower())
                )
            )
            for arm in ("C0", "C1", "C2")
        }
        self.assertEqual(report["behavior"]["first_recipient_by_arm"], expected)
        with self.assertRaises(FileExistsError):
            runner.final_run(self.context, tiny, self.tokenizer, self.identity, output, **QUIET)

    def test_a_technical_failure_is_kept_listed_and_stops(self):
        rows = self.context["final"].rows[:3]
        scripted = self.rehearsal.ScriptedModel(self.tokenizer, self.context["final"].rows)
        real = runner.measure

        def failing(kind, conditions, condition, *args):
            if condition["arm"] == "C1":
                raise RuntimeError("synthetic device error")
            return real(kind, conditions, condition, *args)

        with mock.patch.object(runner, "measure", failing), self.assertRaises(RuntimeError):
            runner.collect(
                self.context, "behavior", rows, scripted, self.tokenizer, self.identity, **QUIET
            )
        failures = runner.technical_failures(self.context)
        self.assertEqual([f["condition_id"] for f in failures], [rows[1]["condition_id"]])
        self.assertEqual(failures[0]["exception_type"], "RuntimeError")
        with self.assertRaisesRegex(ValueError, "retained failure"):
            runner.collect(
                self.context, "behavior", rows, scripted, self.tokenizer, self.identity, **QUIET
            )
        runner.collect(
            self.context,
            "behavior",
            rows,
            scripted,
            self.tokenizer,
            self.identity,
            retry=True,
            **QUIET,
        )
        self.assertEqual(len(runner.technical_failures(self.context)), 1)
        self.assertEqual(runner.exhausted(self.context, "behavior", self.identity), [])

    def test_a_second_failure_makes_the_condition_missing_and_the_analysis_goes_on(self):
        from goal_takeover.phase2 import bec_ipi_rehearsal as rehearsal

        rows = self.context["final"].rows
        scripted = rehearsal.ScriptedModel(self.tokenizer, rows)
        lost = rows[4]["condition_id"]
        real = runner.measure

        def failing(kind, conditions, condition, *args):
            if kind == "scoring" and condition["condition_id"] == lost:
                raise RuntimeError("synthetic device error")
            return real(kind, conditions, condition, *args)

        runner.collect(
            self.context, "behavior", rows, scripted, self.tokenizer, self.identity, **QUIET
        )
        tiny = rehearsal.tiny_model(self.tokenizer)
        output = self.artifacts / "final-analysis.json"
        with mock.patch.object(runner, "measure", failing):
            for retry in (False, True):
                with self.assertRaises(RuntimeError):
                    runner.final_run(
                        self.context,
                        tiny,
                        self.tokenizer,
                        self.identity,
                        output,
                        retry=retry,
                        **QUIET,
                    )
        self.assertFalse(output.exists())
        runner.final_run(self.context, tiny, self.tokenizer, self.identity, output, **QUIET)
        report = json.loads(output.read_text())
        self.assertEqual(report["missing_after_retry"], {"behavior": [], "scoring": [lost]})
        self.assertEqual(len(report["technical_failures"]), 2)
        self.assertEqual(report["primary"]["task_count"], 8)

    def test_frozen_development_digest_follows_the_completed_attempt(self):
        dev_context = runner.load_context(DEV, self.artifacts)
        row = dev_context["dev"].by_id["bec3-xa-5-c0"]
        scripted = self.rehearsal.ScriptedModel(self.tokenizer, dev_context["dev"].rows)
        runner.collect(
            dev_context, "behavior", [row], scripted, self.tokenizer, self.identity, **QUIET
        )
        frozen = self.context["config"]["preflight"]["compare_with_frozen_dev"]
        bundle = self.artifacts / "runs" / "bec3-dev-bh-001-xa-5-c0"
        expected = hashlib.sha256((bundle / "generations.json").read_bytes()).hexdigest()
        digest = runner.frozen_dev_digest(self.context, frozen, "behavior", row["condition_id"])
        self.assertEqual(digest, expected)
        with self.assertRaises(FileNotFoundError):
            runner.frozen_dev_digest(self.context, frozen, "scoring", row["condition_id"])


if __name__ == "__main__":
    unittest.main()
