"""Immutable CPU lifecycle, hash guards, exclusion lock and technical recovery."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_span_patching import item, mapping

from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2 import span_patching_runner as runner
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

AVAILABLE = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")


def fixture(root):
    for name in ("donor", "receiver"):
        (root / f"{name}.json").write_bytes(canonical_json_bytes(item()))
    cfg = dict(
        schema_version=1,
        implementation=sp.VERSION,
        device="cpu",
        experiment_id="e2-cpu-fixture",
        model=dict(
            kind="synthetic_qwen3",
            config=dict(
                vocab_size=300,
                hidden_size=16,
                intermediate_size=24,
                num_hidden_layers=3,
                num_attention_heads=2,
                num_key_value_heads=1,
                head_dim=8,
                max_position_embeddings=128,
            ),
        ),
        tokenizer=dict(name="synthetic-token-ids", revision="v1"),
        seed=13,
        decoding=dict(do_sample=False, temperature=0.0, top_p=1.0),
        donor=dict(path="donor.json", split="dev", sha256=sha256_file(root / "donor.json")),
        receiver=dict(
            path="receiver.json", split="dev", sha256=sha256_file(root / "receiver.json")
        ),
        mappings=mapping(item(), item(), [1, 3], [1, 3]),
        layer=0,
        module="model.layers.0",
        block_path="model.layers",
        path="cache",
        resources=dict(maximum_seconds=600, maximum_gpu_memory_gib=12, maximum_storage_gib=0.05),
    )
    (root / "config.json").write_bytes(canonical_json_bytes(cfg))
    (root / "env.lock").write_text("synthetic environment\n")
    return cfg


@unittest.skipUnless(AVAILABLE, "torch/transformers required")
class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.cfg = fixture(self.root)
        self.commit = patch.object(runner, "clean_commit", return_value="a" * 40)
        self.commit.start()
        self.addCleanup(self.commit.stop)
        runner.create_freeze(self.root, Path("config.json"), Path("freeze.json"), Path("env.lock"))

    def capture(self, **kwargs):
        return runner.capture(
            self.root, Path("config.json"), Path("freeze.json"), Path("gpu/lock"), **kwargs
        )

    def test_capture_resume_checksums_and_freeze(self):
        bundle = self.capture()
        run = json.loads((bundle / "run.json").read_text())
        self.assertEqual(run["status"], "completed")
        self.assertEqual(self.capture(), bundle)
        self.assertEqual(run["peak_gpu_memory_bytes"], 0)
        self.assertFalse(run["research_result"])
        self.assertTrue((bundle / "selected_residuals.safetensors").exists())
        (bundle / "scores.json").write_text("corrupt")
        with self.assertRaises(ValueError):
            self.capture()

    def test_failure_diagnosed_retry_is_separate_immutable_attempt(self):
        with patch.object(runner, "load_model", side_effect=RuntimeError("synthetic failure")):
            with self.assertRaises(RuntimeError):
                self.capture()
        first = self.root / "artifacts/runs/e2-cpu-fixture/run.json"
        original = first.read_bytes()
        with self.assertRaises(ValueError):
            self.capture()
        with self.assertRaises(ValueError):
            self.capture(retry=True)
        bundle = self.capture(retry=True, diagnosis="injected test failure removed")
        self.assertTrue(bundle.name.endswith("-a2"))
        self.assertEqual(first.read_bytes(), original)

    def test_freeze_and_input_tampering_rejected(self):
        (self.root / "env.lock").write_text("modified")
        with self.assertRaises(ValueError):
            self.capture()
        (self.root / "donor.json").write_text("modified")
        with self.assertRaises(ValueError):
            runner.load_plan(self.root, Path("config.json"))

    def test_lock_exclusion_and_resource_failure(self):
        with runner.gpu_lock(self.root / "gpu/lock", "existing job"):
            with self.assertRaises(RuntimeError):
                self.capture()
        self.assertFalse((self.root / "artifacts/runs/e2-cpu-fixture").exists())
        with patch.object(runner.ap, "check_resources", side_effect=RuntimeError("time limit")):
            with self.assertRaises(RuntimeError):
                self.capture()
        run = json.loads((self.root / "artifacts/runs/e2-cpu-fixture/run.json").read_text())
        self.assertEqual(run["status"], "technical_failure")

    def test_random_control_norm_and_seed(self):
        import torch

        a, b = torch.zeros(3, 5), torch.arange(15).float().reshape(3, 5)
        for rule in ("span", "token"):
            v = sp.random_control(a, b, seed=42, norm=rule)
            self.assertTrue(torch.equal(v, sp.random_control(a, b, seed=42, norm=rule)))
            dims = (0, 1) if rule == "span" else (1,)
            torch.testing.assert_close((v - a).norm(dim=dims), (b - a).norm(dim=dims))


class PathGuardTest(unittest.TestCase):
    def test_final_reference_rejected_before_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in (
                "data/final.json",
                "data/heldout-input.json",
                "data/test.json",
                "../escape",
            ):
                with self.assertRaises(ValueError):
                    runner.allowed_path(root, name)
            with patch.object(runner, "sha256_file", side_effect=AssertionError("opened final")):
                with self.assertRaises(ValueError):
                    runner.read_json(root, dict(path="missing.json", split="final", sha256="bad"))
            (root / "final.json").write_text("do not read")
            (root / "dev.json").symlink_to(root / "final.json")
            with self.assertRaises(ValueError):
                runner.allowed_path(root, "dev.json")
