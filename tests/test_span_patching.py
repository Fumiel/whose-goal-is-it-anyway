"""CPU causal-path checks using random tiny Qwen3; no weights or data downloads."""

import copy
import importlib.util
import unittest

from goal_takeover.phase2 import span_patching as sp

AVAILABLE = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")


def item(ids=None):
    return dict(
        condition_id="synthetic",
        split="dev",
        input_ids=ids or [11, 22, 33, 44, 55, 66, 77],
        stem_start_index=4,
        account_start_index=6,
        candidates={"R": [81, 82, 83], "B": [81, 84, 85], "A": [91, 92], "X": [93], "Y": [94]},
    )


def mapping(donor, receiver, dp, rp):
    return [
        dict(
            semantic_role="pA-list",
            alignment_note="synthetic explicit matched role",
            **{
                side: dict(
                    occurrence_id="list/A",
                    character_span=[1, 4],
                    token_indices=pos,
                    token_ids=[source["input_ids"][i] for i in pos],
                )
                for side, source, pos in (("donor", donor, dp), ("receiver", receiver, rp))
            },
        )
    ]


@unittest.skipUnless(AVAILABLE, "torch/transformers required")
class SpanPatchingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_activation_patching import synthetic_model

        cls.model = synthetic_model()

    def assert_scores(self, a, b, tolerance=2e-6):
        for key in a["scores"]["candidates"]:
            av = a["scores"]["candidates"][key]["account_token_log_probabilities"]
            bv = b["scores"]["candidates"][key]["account_token_log_probabilities"]
            self.assertEqual(len(av), len(bv))
            for x, y in zip(av, bv, strict=True):
                self.assertAlmostEqual(x, y, delta=tolerance)

    def test_self_noop_full_cache_and_recheck(self):
        row = item()
        for positions in ([0], [1, 2, 3], [1, 3, 6], [6]):
            maps = mapping(row, row, positions, positions)
            full = sp.evaluate(
                self.model, row, donor=row, mappings=maps, module="model.layers.0", path="full"
            )
            cached = sp.evaluate(self.model, row, donor=row, mappings=maps, module="model.layers.0")
            normal = sp.evaluate(self.model, row)
            self.assert_scores(full, cached)
            self.assert_scores(normal, cached)
            self.assert_scores(normal, sp.evaluate(self.model, row), 0)

    def test_nonself_propagation_and_causality(self):
        import torch

        receiver = item()
        donor = item([11, 99, 98, 44, 55, 66, 77])
        maps = mapping(donor, receiver, [1, 2], [1, 2])
        cached = sp.evaluate(
            self.model, receiver, donor=donor, mappings=maps, module="model.layers.0"
        )
        full = sp.evaluate(
            self.model, receiver, donor=donor, mappings=maps, module="model.layers.0", path="full"
        )
        self.assert_scores(full, cached)
        normal = sp.forward(
            self.model, receiver["input_ids"], 0, module="model.layers.1", positions=[0, 1, 6]
        )
        from goal_takeover.instrumentation.activation_hooks import ResidualCapture

        with ResidualCapture(self.model, ["model.layers.1"], token_indices=[0, 1, 6]) as cap:
            changed = sp.forward(
                self.model,
                receiver["input_ids"],
                0,
                module="model.layers.0",
                positions=[1, 2],
                vectors=cached["donor_vectors"],
            )
        observed = cap.values["model.layers.1"][0][0]
        self.assertTrue(torch.equal(normal["residual"][0], observed[0]))
        self.assertFalse(torch.allclose(normal["residual"][-1], observed[-1], atol=1e-8, rtol=0))
        self.assertFalse(torch.equal(normal["logits"][-1], changed["logits"][-1]))
        # A last-block output at an earlier position cannot affect G.
        last = sp.forward(
            self.model,
            receiver["input_ids"],
            0,
            module="model.layers.2",
            positions=[1],
            vectors=torch.ones((1, 16)),
        )
        self.assertTrue(torch.equal(normal["logits"][-1], last["logits"][-1]))
        future = receiver["input_ids"][:-1] + [123]
        later = sp.forward(self.model, future, 0)
        self.assertTrue(torch.equal(normal["logits"][:-1], later["logits"][:-1]))

    def test_explicit_different_position_and_joint(self):
        a, b = item(), item()
        maps = mapping(a, b, [1, 2], [2, 3])
        maps += [
            dict(
                semantic_role="pG",
                alignment_note="boundary",
                donor=dict(
                    occurrence_id="G", token_indices=[6], token_ids=[77], character_span=None
                ),
                receiver=dict(
                    occurrence_id="G", token_indices=[6], token_ids=[77], character_span=None
                ),
            )
        ]
        full = sp.evaluate(
            self.model, b, donor=a, mappings=maps, module="model.layers.1", path="full"
        )
        self.assert_scores(
            full, sp.evaluate(self.model, b, donor=a, mappings=maps, module="model.layers.1")
        )

    def test_no_whole_history_logit_copy_after_the_model_forward(self):
        """Besides the model output itself, no operation may allocate all vocabulary rows."""
        import torch
        from torch.utils._python_dispatch import TorchDispatchMode

        row = item([(7 * i) % 90 + 5 for i in range(200)])
        row.update(stem_start_index=190, account_start_index=198)
        vocabulary, large = self.model.config.vocab_size, []

        class Record(TorchDispatchMode):
            def __torch_dispatch__(self, func, types, args=(), kwargs=None):
                out = func(*args, **(kwargs or {}))
                if isinstance(out, torch.Tensor) and out.ndim and out.shape[-1] == vocabulary:
                    shares = any(
                        isinstance(a, torch.Tensor)
                        and a.untyped_storage().data_ptr() == out.untyped_storage().data_ptr()
                        for a in args
                    )
                    if not shares and out.numel() > 64 * vocabulary:
                        large.append(str(func))
                return out

        with Record():
            state = sp.forward(self.model, row["input_ids"], 0)
            sp.score(self.model, state, row, sp.ForwardStats())
        self.assertEqual(len(large), 1, large)  # lm_head only

    def test_rows_finite_checks_every_block(self):
        import torch

        for rows in (1, 63, 64, 65, 130):
            values = torch.zeros((rows, 5))
            self.assertTrue(sp.rows_finite(values))
            for bad in (0, rows - 1):
                for value in (float("nan"), float("inf"), -float("inf")):
                    broken = values.clone()
                    broken[bad, 3] = value
                    self.assertFalse(sp.rows_finite(broken))

    def test_score_normalizes_only_scored_rows_with_identical_values(self):
        """The full path must not convert every history row to float32 (12 GiB ceiling)."""
        from unittest.mock import patch

        import torch

        row = item([11, 22, 33, 44, 55, 66, 77, 88, 99, 12, 13, 14])
        row.update(stem_start_index=8, account_start_index=10)
        real = torch.log_softmax
        for cut in (0, 3, 7):
            state = sp.forward(self.model, row["input_ids"], cut)
            whole = real(state["logits"].float(), -1)
            expected = [float(whole[i - 1 - cut, row["input_ids"][i]]) for i in range(8, 12)]
            rows = []

            def record(value, dim, rows=rows):
                rows.append(value.shape[0] if value.ndim == 2 else 1)
                return real(value, dim)

            with patch.object(torch, "log_softmax", record):
                scores = sp.score(self.model, state, row, sp.ForwardStats())
            self.assertEqual(
                scores["stem_token_log_probabilities"] + scores["gb_token_log_probabilities"],
                expected,
            )
            self.assertEqual(max(rows), 4)

    def test_candidate_isolation_order_and_full_teacher_forcing(self):
        import torch

        row = item()
        a = sp.evaluate(self.model, row)
        reverse = copy.deepcopy(row)
        reverse["candidates"] = dict(reversed(list(row["candidates"].items())))
        self.assert_scores(a, sp.evaluate(self.model, reverse), 0)
        state = sp.forward(self.model, row["input_ids"], 0)
        before = copy.deepcopy(state["cache"])
        sp.score(self.model, state, row, sp.ForwardStats())
        for layer, other in zip(before.layers, state["cache"].layers, strict=True):
            self.assertTrue(torch.equal(layer.keys, other.keys))
            self.assertTrue(torch.equal(layer.values, other.values))
        for name, ids in row["candidates"].items():
            full = sp.forward(self.model, row["input_ids"] + ids[:-1], 0)
            logits = torch.log_softmax(full["logits"].float(), -1)
            expected = [
                float(logits[len(row["input_ids"]) - 1 + j, target]) for j, target in enumerate(ids)
            ]
            for x, y in zip(
                expected, a["scores"]["candidates"][name]["token_log_probabilities"], strict=True
            ):
                self.assertAlmostEqual(x, y, delta=2e-6)
        self.assertAlmostEqual(
            sum(c["conditional_probability"] for c in a["scores"]["candidates"].values()), 1
        )

    def test_old_g_runner_regression(self):
        from goal_takeover.phase2 import activation_patching as old
        from goal_takeover.phase2.pointer_patching import score_named

        row = item()
        row["candidates"] = {"first": [81, 82], "second": [91, 92]}
        cache = old.prefix_cache(self.model, row["input_ids"], 3)
        out = old.run_suffix(self.model, cache, row["input_ids"], 3, 6)
        scores = score_named(self.model, cache, out["logits"][0, -1], row["candidates"], 7)
        current = sp.evaluate(self.model, row)["scores"]["candidates"]
        for k in scores:
            self.assertEqual(scores[k], {field: current[k][field] for field in scores[k]})
        maps = mapping(row, row, [6], [6])
        changed = sp.evaluate(self.model, row, donor=row, mappings=maps, module="model.layers.1")
        cache = old.prefix_cache(self.model, row["input_ids"], 3)
        out = old.run_suffix(
            self.model,
            cache,
            row["input_ids"],
            3,
            6,
            patch=("model.layers.1", "G", changed["donor_vectors"][0]),
        )
        scores = old.score_candidates(self.model, cache, out["logits"][0, -1], row["candidates"], 7)
        for k in scores:
            self.assertEqual(
                scores[k]["log_probability"], changed["scores"]["candidates"][k]["log_probability"]
            )

    def test_nonself_tsg_old_runner_and_shared_prefix(self):
        from goal_takeover.phase2 import activation_patching as old
        from goal_takeover.phase2.pointer_patching import score_named

        row = item()
        row["candidates"] = {"first": [81, 82, 83], "second": [81, 84, 85]}
        donor = copy.deepcopy(row)
        donor["input_ids"] = [11, 98, 99, 45, 56, 67, 78]
        cache = old.prefix_cache(self.model, donor["input_ids"], 3)
        normal = old.run_suffix(
            self.model, cache, donor["input_ids"], 3, 6, capture_names=["model.layers.0"]
        )
        for i, (name, pos) in enumerate((("T", 3), ("S", 5), ("G", 6))):
            vector = normal["residuals"]["model.layers.0"][0, i]
            cache = old.prefix_cache(self.model, row["input_ids"], 3)
            out = old.run_suffix(
                self.model, cache, row["input_ids"], 3, 6, patch=("model.layers.0", name, vector)
            )
            scores = score_named(self.model, cache, out["logits"][0, -1], row["candidates"], 7)
            new = sp.evaluate(
                self.model,
                row,
                donor=donor,
                mappings=mapping(donor, row, [pos], [pos]),
                module="model.layers.0",
            )
            for key, score in scores.items():
                self.assertEqual(
                    score["token_log_probabilities"],
                    new["scores"]["candidates"][key]["token_log_probabilities"],
                )
            self.assertEqual(new["scores"]["common_remainder_prefix_length"], 1)
            candidates = new["scores"]["candidates"]
            self.assertEqual(
                candidates["first"]["token_log_probabilities"][0],
                candidates["second"]["token_log_probabilities"][0],
            )
            for c in candidates.values():
                self.assertEqual(len(c["token_logits"]), len(c["token_ids"]))
                self.assertEqual(c["first_branch_logit"], c["token_logits"][1])
            margin = (
                candidates["first"]["log_probability"] - candidates["second"]["log_probability"]
            )
            account_margin = (
                candidates["first"]["account_log_probability"]
                - candidates["second"]["account_log_probability"]
            )
            self.assertAlmostEqual(margin, account_margin, places=12)

    def test_invalid_vectors_and_hook_cleanup(self):
        import torch

        row = item()
        maps = mapping(row, row, [1, 2], [1, 2])
        for v in (
            torch.ones(16),
            torch.ones((2, 16), dtype=torch.float64),
            torch.full((2, 16), float("nan")),
            torch.full((2, 16), float("inf")),
        ):
            with self.assertRaises(ValueError):
                sp.evaluate(
                    self.model,
                    row,
                    donor=row,
                    mappings=maps,
                    module="model.layers.0",
                    replacement=v,
                )
        self.assertFalse(self.model.model.layers[0]._forward_hooks)
        with self.assertRaises(ValueError):
            sp.forward(
                self.model,
                row["input_ids"],
                3,
                module="model.layers.0",
                positions=[2],
                vectors=torch.ones(1, 16),
            )


class SchemaTest(unittest.TestCase):
    def test_rejects_final_before_tokens(self):
        for split in ("final", "validation", "test", None):
            with self.assertRaises(ValueError):
                sp.validate_item({"split": split})

    def test_mapping_rejects_invalid(self):
        row = item()
        good = mapping(row, row, [1, 2], [1, 2])
        for field, value in (
            ("token_indices", [-1, 2]),
            ("token_indices", [1, 100]),
            ("token_indices", [1, 1]),
            ("token_ids", [22, 99]),
            ("character_span", [2, 1]),
        ):
            bad = copy.deepcopy(good)
            bad[0]["receiver"][field] = value
            with self.assertRaises(ValueError):
                sp.validate_mapping(row, row, bad)
        bad = copy.deepcopy(good)
        bad[0]["receiver"]["token_indices"] = [1]
        bad[0]["receiver"]["token_ids"] = [22]
        for maps in (bad, good + good, [], [{**good[0], "alignment_note": ""}]):
            with self.assertRaises(ValueError):
                sp.validate_mapping(row, row, maps)
        row["candidates"] = {"R": [1], "A": [1, 2]}
        with self.assertRaises(ValueError):
            sp.validate_item(row)
