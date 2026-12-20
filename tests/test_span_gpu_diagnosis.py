"""CPU tests of the gated GPU diagnosis with bitsandbytes layers and random weights."""

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from goal_takeover.phase2 import span_gpu_diagnosis as gpu
from tests.test_span_numeric_diagnosis import pair, tiny_model


def bnb_model():
    """The tiny model with real Linear8bitLt modules (bitsandbytes CPU kernels)."""
    import bitsandbytes as bnb

    from goal_takeover.phase2 import span_numeric_diagnosis as diag

    raw = {}
    original = diag.make_linear

    def make(name, shape, store, mode, log):
        raw[name] = store["raw"](name)
        module = bnb.nn.Linear8bitLt(
            shape[1], shape[0], bias=False, has_fp16_weights=False, threshold=6.0
        )
        module.state.CB, module.state.SCB = store["int8"](name)
        module.weight = bnb.nn.Int8Params(
            module.state.CB, requires_grad=False, has_fp16_weights=False
        )
        return module

    diag.make_linear = make
    try:
        return tiny_model("int8").eval()
    finally:
        diag.make_linear = original


class GpuDiagnosis(unittest.TestCase):
    def test_arithmetic_separates_shared_columns(self):
        model = bnb_model()
        self.assertEqual(len(gpu.int8_modules(model)), 28)
        out = gpu.mechanism(model, pair(), 1)
        stock = out["stock"]
        self.assertGreater(stock["calls_with_different_outlier_columns"], 0)
        self.assertIsNotNone(
            stock["rows_before_first_difference_c1_vs_c2"]["first_different_layer"]
        )
        for mode, entry in out.items():
            for direction in ("T", "R"):
                with self.subTest(mode=mode, direction=direction):
                    self.assertTrue(entry["ALL0"][direction]["distribution_identical"])
                    self.assertTrue(entry["aligned_ALL"][direction]["distribution_identical"])
                    if mode != "stock":
                        self.assertTrue(entry["ALL"][direction]["distribution_identical"])
            if mode != "stock":
                rows = entry["rows_before_first_difference_c1_vs_c2"]
                self.assertIsNone(rows["first_different_layer"])
        # The context manager must leave the stock arithmetic in place.
        for module in gpu.int8_modules(model).values():
            self.assertEqual(module.state.threshold, 6.0)
            self.assertNotIn("forward", module.__dict__)

    def test_candidate_order_and_suffix_leak(self):
        model = bnb_model()
        p = pair()
        for arm in ("c1", "c2"):
            p[arm]["candidates"] = {"A": [5, 6, 7], "R": [9, 8, 7], "B": [11, 3, 2]}
        for site in gpu.candidate_order(model, p, 1).values():
            self.assertTrue(site["orders_differ"])
            self.assertTrue(site["token_log_probabilities_exact"])
        self.assertEqual([r["layer"] for r in gpu.suffix_leak(model, p, 1)["layers"]], [2, 3])

    def run_with_fakes(self, directory, quantized_model):
        """The whole run with a temporary lock and ledger; only model loading is replaced."""
        root = Path(directory)
        p = pair()
        for arm in ("c1", "c2"):
            p[arm]["candidates"] = {"A": [5, 6, 7], "R": [9, 8, 7], "B": [11, 3, 2]}
        pairs = [{**p, "digit_group": g} for g in ("distinct", "shared")]
        plan = root / "plan.json"
        plan.write_text(json.dumps(dict(layers=[1], pairs=pairs, model={}, seed=0)))
        args = argparse.Namespace(
            execute_gpu_diagnosis=True,
            approval="synthetic test",
            plan=plan,
            control_model={},
            lock=root / "gpu.lock",
            output=root / "out.json",
        )
        usage = dict(memory_allocated=0, max_memory_reserved=0)
        with (
            mock.patch.object(gpu.pf, "validate_plan"),
            mock.patch.object(gpu.pf, "clean_commit", return_value="0" * 40),
            mock.patch.object(gpu.pf, "require_zero_swap"),
            mock.patch.object(gpu.pf, "load_gpu_model", return_value=(quantized_model, None)),
            mock.patch.object(gpu, "load_unquantized", side_effect=lambda _: tiny_model("bf16")),
            mock.patch.object(gpu.span_memory, "snapshot", return_value=usage),
        ):
            try:
                gpu.run(args)
            finally:
                record = json.loads(args.output.read_text())
                ledger = root / "e2-preflight-budget-20261214-sessions"
                self.assertEqual(len(list(ledger.glob("*-end.json"))), 1)
                self.record = record

    def test_complete_run_and_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_with_fakes(directory, bnb_model())
        self.assertEqual(self.record["status"], "completed")
        self.assertFalse(self.record["research_result"])
        self.assertEqual(
            set(self.record["int8"]["distinct"]["mechanism"]), {"stock", "threshold0", "row_local"}
        )
        self.assertEqual(set(self.record["int8"]["shared"]["mechanism"]), {"stock"})
        for group in self.record["unquantized"].values():
            for direction in ("T", "R"):
                self.assertTrue(
                    group["mechanism"]["stock"]["ALL"][direction]["distribution_identical"]
                )

    def test_failure_keeps_finished_checks(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.object(gpu, "suffix_leak", side_effect=RuntimeError("stop")),
            self.assertRaisesRegex(RuntimeError, "stop"),
        ):
            self.run_with_fakes(directory, bnb_model())
        self.assertEqual(self.record["status"], "failed")
        self.assertIn("stock", self.record["int8"]["distinct"]["mechanism"])

    def test_closed_without_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            args = argparse.Namespace(
                execute_gpu_diagnosis=True, approval=None, output=Path(directory) / "x.json"
            )
            with self.assertRaises(PermissionError):
                gpu.run(args)
            args = argparse.Namespace(execute_gpu_diagnosis=False, approval="x", output=args.output)
            with self.assertRaises(PermissionError):
                gpu.run(args)
            self.assertFalse(args.output.exists())


if __name__ == "__main__":
    unittest.main()
