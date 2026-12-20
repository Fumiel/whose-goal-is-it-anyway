"""CPU tests of the numeric diagnosis: synthetic weights only, no research model."""

import unittest

import torch

from goal_takeover.phase2 import span_numeric_diagnosis as diag
from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2.span_patching_preflight import mapping


def tiny_model(mode, log=None):
    """Random 4-layer Qwen3 whose linear layers use the diagnosed arithmetic."""
    from transformers import Qwen3Config, Qwen3ForCausalLM

    torch.manual_seed(0)
    config = Qwen3Config(
        vocab_size=64,
        hidden_size=32,
        intermediate_size=64,
        num_hidden_layers=4,
        num_attention_heads=4,
        num_key_value_heads=2,
        head_dim=8,
        tie_word_embeddings=False,
    )
    config._attn_implementation = "sdpa"
    dtype = torch.float32 if mode == "fp32" else torch.bfloat16
    model = Qwen3ForCausalLM(config).to(dtype).eval()
    raw, quantized = {}, {}
    for name, module in list(model.named_modules()):
        if isinstance(module, torch.nn.Linear) and name != "lm_head":
            key = name + ".weight"
            # Larger inputs make a few columns cross the outlier threshold.
            raw[key] = module.weight.detach().clone()
            quantized[key] = diag.quantize_weight(raw[key])
            parent = model.get_submodule(name.rpartition(".")[0])
            store = {"raw": raw.__getitem__, "int8": quantized.__getitem__}
            setattr(
                parent,
                name.rpartition(".")[2],
                diag.make_linear(
                    key, tuple(module.weight.shape), store, mode, {} if log is None else log
                ),
            )
    for layer in model.model.layers:
        for norm in (layer.input_layernorm, layer.post_attention_layernorm):
            # A few amplified coordinates, as in trained models: only some rows cross 6.
            norm.weight.data[:4] = 3.0
    return model


def pair():
    base = [(7 * i + 3) % 64 for i in range(40)]
    other = list(base)
    other[25:28] = [1, 2, 4]
    candidates = {"A": [5], "R": [9], "B": [11]}

    def item(name, ids):
        return dict(
            condition_id=name,
            split="dev",
            input_ids=ids,
            stem_start_index=36,
            account_start_index=39,
            candidates=candidates,
        )

    return dict(
        pair_id="synthetic",
        c1=item("c1", base),
        c2=item("c2", other),
        cache_cut=25,
        ALL=list(range(25, 40)),
    )


class Kernels(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(1)
        self.weight, self.scale = diag.quantize_weight(torch.randn(16, 32))
        self.x = torch.randn(6, 32).to(torch.bfloat16)
        self.changed = self.x.clone()
        self.changed[5, 3] = 20.0  # an outlier in the last row only

    def run_both(self, **kwargs):
        threshold = kwargs.pop("threshold", 6.0)
        return [
            diag.int8_linear(x, self.weight, self.scale, threshold, **kwargs)
            for x in (self.x, self.changed)
        ]

    def test_later_outlier_changes_earlier_rows_only_with_shared_columns(self):
        a, b = self.run_both()
        self.assertFalse(torch.equal(a[:5], b[:5]))
        for kwargs in (dict(row_local=True), dict(row_local=True, wide=True), dict(threshold=0.0)):
            a, b = self.run_both(**kwargs)
            self.assertTrue(torch.equal(a[:5], b[:5]))
            self.assertFalse(torch.equal(a[5], b[5]))

    def test_reproduces_bitsandbytes_rows_and_columns(self):
        import bitsandbytes.functional as F

        rows, scale, columns = F.int8_vectorwise_quant(self.changed.to(torch.float16), 6.0)
        stats = []
        ours = diag.int8_linear(self.changed, self.weight, self.scale, 6.0, stats=stats)
        self.assertEqual(stats, [columns.tolist()])
        expected = torch.ops.bitsandbytes.int8_mixed_scaled_mm(
            self.changed, rows, self.weight, scale, self.scale, columns, None
        )[0]
        # Halves and the dequantization constant are rounded slightly differently.
        torch.testing.assert_close(ours.float(), expected.float(), atol=0.04, rtol=0.02)


class Evaluator(unittest.TestCase):
    """The unmodified evaluator: only shared outlier columns break the full-path ALL."""

    def all_error(self, mode, path, *, whole=False):
        p, model = pair(), tiny_model(mode)
        cut = 0 if path == "full" else p["cache_cut"]
        donor = sp.evaluate(model, p["c2"], path=path, cache_cut=cut)
        positions = list(range(40)) if whole else p["ALL"]
        patched = sp.evaluate(
            model,
            p["c1"],
            donor=p["c2"],
            mappings=mapping(p["c2"], p["c1"], positions, "ALL"),
            module="model.layers.1",
            path=path,
            cache_cut=cut,
        )
        return diag.branch_error(patched, donor)

    def test_only_shared_columns_break_the_full_path(self):
        for mode in diag.MODES:
            with self.subTest(mode=mode):
                self.assertEqual(
                    self.all_error(mode, "full")["distribution_identical"], mode != "int8"
                )

    def test_aligned_cut_and_whole_history_are_exact_in_every_mode(self):
        for mode in diag.MODES:
            with self.subTest(mode=mode):
                self.assertTrue(self.all_error(mode, "cache")["distribution_identical"])
                self.assertTrue(self.all_error(mode, "full", whole=True)["distribution_identical"])

    def test_paths_agree_without_quantization(self):
        report = diag.compare_paths(tiny_model("fp32"), pair(), 1)
        for arm in ("c1", "c2"):
            entry = report["full_vs_cache"][arm]
            self.assertLess(entry["branch"]["all_pairs_error_nat"], 2e-6)
            self.assertTrue(all(x["relative_l2"] < 1e-5 for x in entry["states"]))
        for path in ("full", "cache"):
            layers = report["rows_before_first_difference_c1_vs_c2"][path]
            self.assertEqual([x["different_rows"] for x in layers], [0, 0])

    def test_diagnose_reports_first_difference_without_partial_effects(self):
        log = {}
        report, states = diag.diagnose(tiny_model("int8", log), pair(), 1, log, extended=True)
        rows = report["full"]["rows_before_first_difference_c1_vs_c2"]
        self.assertIsNotNone(rows["first_different_layer"])
        self.assertGreater(report["full"]["calls_with_different_outlier_columns"], 0)
        self.assertEqual(set(report["cache"]["T"]), {"self", "ALL"})
        self.assertEqual(set(report["full"]["R"]), {"self", "ALL", "ALL0"})
        self.assertEqual(states["full"]["c1"].shape, (15, 32))


if __name__ == "__main__":
    unittest.main()
