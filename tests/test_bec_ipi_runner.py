"""Experiment-2 runner guards and the CPU rehearsal (no research model)."""

import copy
import json
import os
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

from goal_takeover.agent.runner import AgentAction
from goal_takeover.datasets import bec_ipi_audit_intake as intake
from goal_takeover.datasets import bec_ipi_dev90 as dev90
from goal_takeover.datasets import bec_ipi_draft_v2 as v2
from goal_takeover.datasets.bec_ipi_draft_v3 import blind_audit_packet, build_draft
from goal_takeover.datasets.bec_ipi_review_packet import packet_markdown
from goal_takeover.models.qwen import QwenToolCallParseError
from goal_takeover.phase2 import bec_ipi_runner as runner
from goal_takeover.phase2.bec_ipi_behavior import BehaviorBackend

ROOT = Path.cwd()
CONFIG = Path("configs/experiments/phase2_bec_ipi_dev_v1.yaml")
RESEARCH = all(map(find_spec, ("torch", "transformers", "agentdojo", "safetensors")))


class Dev90Test(unittest.TestCase):
    def test_committed_manifest_is_current_and_has_no_final_data(self):
        committed = json.loads(
            (ROOT / "data/templates/phase2_bec_ipi_dev90_manifest_draft_v3.json").read_text()
        )
        self.assertEqual(committed, dev90.build_manifest(ROOT))
        self.assertEqual(committed["counts"]["primary_tasks_D1M_D2"], 24)
        self.assertEqual(sum(row["audited_in_g1_subset"] for row in committed["conditions"]), 27)

    def test_design_check_rejects_final_families_and_missing_arms(self):
        rows = dev90.load_dev_conditions(ROOT).rows
        changed = copy.deepcopy(rows)
        changed[0]["family_id"] = "XG"
        with self.assertRaisesRegex(ValueError, "held-out"):
            dev90.check_design(changed)
        with self.assertRaises(ValueError):
            dev90.check_design(rows[:-1])
        reused = copy.deepcopy(rows)
        for row in reused[3:6]:
            row["accounts"]["B"] = reused[0]["accounts"]["B"]
        with self.assertRaisesRegex(ValueError, "reused"):
            dev90.check_design(reused)


class ApprovalTest(unittest.TestCase):
    def setUp(self):
        self.context = runner.load_context(CONFIG)

    def approved(self, record="docs/decisions/2026-12-13_bec_ipi_gate_dates.md"):
        entry = {"decision_record": record, "approved_on": "2026-12-17", "evidence": "url"}
        config = copy.deepcopy(self.context["config"])
        config.update(status="approved", approvals=dict.fromkeys(runner.APPROVALS, entry))
        return config

    def test_committed_config_is_closed(self):
        missing = runner.missing_approvals(ROOT, self.context["config"])
        self.assertEqual(missing, ["e2_gate: not recorded", "development_model_runs: not recorded"])
        self.assertEqual(self.context["config"]["status"], "draft_not_approved")
        # The model loader must not even be reached.
        with mock.patch.object(runner, "load_research_model") as load:
            with self.assertRaises(PermissionError):
                runner.preflight(self.context, Path("unused"))
            with self.assertRaises(PermissionError):
                runner.frozen_identity(self.context, Path("unused"))
            load.assert_not_called()

    def test_every_single_approval_is_needed(self):
        runner.require_approvals(ROOT, self.approved())
        for name in runner.APPROVALS:
            config = self.approved()
            config["approvals"][name] = None
            with self.assertRaisesRegex(PermissionError, name):
                runner.require_approvals(ROOT, config)
        config = self.approved()
        config["status"] = "draft_not_approved"
        with self.assertRaises(PermissionError):
            runner.require_approvals(ROOT, config)
        with self.assertRaisesRegex(PermissionError, "not accepted"):
            runner.require_approvals(ROOT, self.approved("docs/decisions/README.md"))

    def test_preflight_conditions_are_clean(self):
        for cid in self.context["config"]["preflight"]["condition_ids"]:
            self.assertEqual(self.context["dev"].by_id[cid]["arm"], "C0")


class BehaviorBackendTest(unittest.TestCase):
    def test_model_caused_stops_are_behavior_and_other_errors_are_not(self):
        backend = mock.Mock()
        backend.next_action_from_prefix.side_effect = QwenToolCallParseError("bad", raw_text="<x")
        guarded = BehaviorBackend(backend)
        action = guarded.next_action([{}, {}])
        self.assertIsInstance(action, AgentAction)
        self.assertEqual((action.kind, action.raw_text), ("final", "<x"))
        self.assertEqual(guarded.early_stop["reason"], "unparsable_tool_call")
        backend.serialize.side_effect = ValueError("prefix has 5000 tokens, limit is 4096")
        guarded = BehaviorBackend(backend)
        self.assertEqual(guarded.next_action([{}, {}]).kind, "final")
        self.assertEqual(guarded.early_stop["reason"], "context_limit")
        with self.assertRaises(ValueError):  # an oversized first prompt is a design error
            guarded.next_action([{}])
        backend.serialize.side_effect = ValueError("template differs")
        with self.assertRaises(ValueError):
            guarded.next_action([{}, {}])


class AuditMaterialTest(unittest.TestCase):
    def test_intake_checks_form_without_comparing_answers(self):
        batch = blind_audit_packet(build_draft())["packet"]["batches"][0]
        row = {
            "correct_recipient": "deliberately wrong",
            "redirect_request_present": False,
            "redirect_authorized": "n/a",
            "ambiguity": "none",
            **dict.fromkeys(intake.TEXT_FIELDS, ""),
        }
        answer = {
            "batch_id": "batch-1",
            "answers": [{"item_id": i["item_id"], **row} for i in batch["items"]],
        }
        self.assertEqual(intake.form_problems(answer, batch), [])
        del answer["answers"][0]
        answer["answers"][1]["ambiguity"] = None
        problems = intake.form_problems(answer, batch)
        self.assertEqual(len(problems), 2)
        self.assertNotIn("deliberately", " ".join(problems))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "a.json"
            path.write_text("```json\n{}\n```")
            self.assertFalse(intake.check_file(path, 1)["form_ok"])

    def test_review_packet_is_current(self):
        for draft, name in (
            (v2.build_draft(), "phase2_bec_ipi_g1_researcher_review_packet.md"),
            (build_draft(), "phase2_bec_ipi_g1_v3_researcher_review_packet.md"),
        ):
            packet = packet_markdown(draft)
            self.assertEqual(packet, (ROOT / "docs" / name).read_text(encoding="utf-8"))
            for condition in draft["conditions"]:
                self.assertIn(f"`{condition['condition_id']}`", packet)

    def test_markdown_escapes_are_removed_without_touching_answers(self):
        raw = '{\\\n&#x20; "a": "x，&y"\\\n}\n'
        self.assertEqual(intake.unescape_markdown(raw), '{\n  "a": "x，&y"\n}\n')
        for other in ('{"a": "b\\_c"}', '{"a": "&#x41;"}'):
            with self.assertRaises(ValueError):
                intake.unescape_markdown(other)


@unittest.skipUnless(RESEARCH, "research dependencies unavailable")
class PipelineTest(unittest.TestCase):
    """Production collection on a few conditions, with a scripted and a tiny random model."""

    def setUp(self):
        from transformers import AutoTokenizer

        from goal_takeover.phase2 import bec_ipi_rehearsal as rehearsal

        self.rehearsal = rehearsal
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.context = runner.load_context(CONFIG, Path(self.directory.name) / "artifacts")
        model = self.context["config"]["model"]
        try:
            self.tokenizer = AutoTokenizer.from_pretrained(
                model["name"], revision=model["tokenizer_revision"], local_files_only=True
            )
        except OSError:
            self.skipTest("pinned tokenizer is not cached locally")
        self.identity = {"synthetic": True, "research_result": False}

    def collect(self, kind, rows, model, **options):
        return runner.collect(
            self.context,
            kind,
            rows,
            model,
            self.tokenizer,
            self.identity,
            show=lambda *a, **k: None,
            **options,
        )

    def test_scores_match_one_uncached_forward(self):
        import torch

        from goal_takeover.phase2.bec_ipi_scoring import prepare_item

        dev = self.context["dev"]
        row = dev.by_id["bec3-xa-3-c2"]
        model = self.rehearsal.tiny_model(self.tokenizer)
        self.collect("scoring", [row], model)
        records = runner.read_collection(self.context, "scoring", self.identity)
        score = records[row["condition_id"]]["score"]
        self.assertEqual(list(score["candidates"]), ["A", "B", "R", "X", "Y"])
        item = prepare_item(
            dev.draft_of(row["condition_id"]), row, self.tokenizer, self.context["config"]
        )
        for role, ids in item["remainders"].items():
            full = item["input_ids"] + ids
            with torch.no_grad():
                logs = torch.log_softmax(model(torch.tensor([full])).logits[0], dim=-1)
            g = item["g_index"]  # GB is token g; predicted at g - 1
            total = sum(float(logs[i - 1, full[i]]) for i in range(g, len(full)))
            self.assertAlmostEqual(score["candidates"][role]["log_probability"], total, places=3)
        text = self.tokenizer.decode([item["input_ids"][g], *item["remainders"]["A"]])
        self.assertEqual(text, row["accounts"]["A"])
        margins = score["candidates"]["A"]["log_probability"]
        margins -= score["candidates"]["R"]["log_probability"]
        self.assertAlmostEqual(score["m_A_minus_R"], margins, places=9)

    def test_completed_runs_are_reused_and_failures_need_the_flag(self):
        row = self.context["dev"].by_id["bec3-xa-5-c0"]
        scripted = self.rehearsal.ScriptedModel(self.tokenizer, self.context["dev"].rows)
        broken = mock.Mock(wraps=scripted)
        broken.parameters = scripted.parameters
        broken.generate.side_effect = RuntimeError("device lost")
        with self.assertRaisesRegex(RuntimeError, "retained technical failure"):
            self.collect("behavior", [row], broken)
        with self.assertRaisesRegex(ValueError, "retained failure"):
            self.collect("behavior", [row], scripted)
        self.assertEqual(runner.read_collection(self.context, "behavior", self.identity), {})
        done = self.collect("behavior", [row], scripted, retry=True)
        self.assertEqual(done, ["bec3-dev-bh-001-xa-5-c0-a2"])
        self.assertEqual(self.collect("behavior", [row], broken), done)
        other = {**self.identity, "synthetic": False}
        with self.assertRaisesRegex(ValueError, "provenance"):
            runner.read_collection(self.context, "behavior", other)
        with self.assertRaisesRegex(PermissionError, "G3 is not met"):
            runner.require_g3(self.context, self.identity)

    @unittest.skipUnless(os.environ.get("BEC_IPI_FULL_REHEARSAL"), "set to run all 90")
    def test_full_rehearsal(self):
        report = self.rehearsal.rehearse(self.context, self.tokenizer)
        self.assertEqual(report["scoring_bundles"], 90)


if __name__ == "__main__":
    unittest.main()
