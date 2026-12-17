"""Integration tests run when combined with PR #18. No research weights or outputs."""

import copy
import importlib.util
import unittest
from pathlib import Path

from goal_takeover.phase2 import span_e2_bridge as bridge

AVAILABLE = importlib.util.find_spec("goal_takeover.phase2.e2_plan") is not None
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(AVAILABLE, "requires the combined PR #15 + #18 integration checkout")
class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from goal_takeover.config import load_yaml
        from goal_takeover.phase2 import e2_plan

        cls.config = load_yaml(ROOT / "configs/experiments/phase2_e2_localization_v2.yaml")
        cls.draft, cls.records = e2_plan.load_records(cls.config)
        cls.cells = e2_plan.cell_layouts(cls.draft, cls.records)
        cls.plan = e2_plan.build_plan(cls.config, cls.draft, cls.records, 24)

    def test_all_168_baselines_1524_interventions_materialize_without_loading_weights(self):
        requests = bridge.materialize(self.plan, self.cells, self.records)
        self.assertEqual(len(requests["clean"]), 168)
        self.assertEqual(len(requests["patched"]), 1524)
        self.assertFalse(requests["research_result"])
        self.assertTrue(all(r["primary"] for r in self.plan["evaluations"][:96]))
        ten = [r for r in requests["patched"].values() if len(r["receiver"]["candidates"]) == 10]
        self.assertTrue(ten)
        bad = copy.deepcopy(self.plan)
        bad["clean_scoring"][0]["cache_cut"] = 0
        with self.assertRaises(ValueError):
            bridge.materialize(bad, self.cells, self.records)

    def test_actual_cpu_random_and_union_normalization_handoff(self):
        import torch
        from transformers import Qwen3Config, Qwen3ForCausalLM

        from goal_takeover.phase2 import e2_plan, span_schedule
        from goal_takeover.phase2 import span_patching as sp

        # Exact checked IDs are covered above. Compact IDs for the random CPU model
        # preserve equality, positions and candidate lengths without a 150k-token logit tensor.
        torch.manual_seed(13)
        records = copy.deepcopy(self.records)
        tokens = sorted(
            {
                t
                for r in records.values()
                for t in r["input_ids"] + [t for v in r["candidates"].values() for t in v]
            }
        )
        compact = {t: i for i, t in enumerate(tokens)}
        for r in records.values():
            r["input_ids"] = [compact[t] for t in r["input_ids"]]
            r["candidates"] = {k: [compact[t] for t in ids] for k, ids in r["candidates"].items()}
        vocab = len(tokens)
        model = Qwen3ForCausalLM(
            Qwen3Config(
                vocab_size=vocab,
                hidden_size=8,
                intermediate_size=12,
                num_hidden_layers=2,
                num_attention_heads=1,
                num_key_value_heads=1,
                head_dim=8,
            )
        ).eval()
        cell = next(c for c in self.cells.values() if c["cell"] == "E-post")
        rows = [r for r in self.plan["evaluations"] if r["cell_id"] == cell["cell_id"]]
        base_row = next(
            r for r in self.plan["clean_scoring"] if r["condition_id"] == cell["members"]["C1"]
        )
        other = records.get(base_row.get("also_score_accounts_of"))
        base_item = e2_plan.runner_item(records[base_row["condition_id"]], other)
        base = sp.evaluate(model, base_item, cache_cut=base_row["cache_cut"])
        for comparison, group in (
            ("self", "ALL"),
            ("random", "A_row"),
            ("remapped_accounts_last_token", "J"),
        ):
            row = next(
                r
                for r in rows
                if r["comparison"] == comparison and r["group"] == group and r["direction"] == "T"
            )
            req = e2_plan.request(row, self.cells, records)
            req["module"] = "model.layers.0"  # Synthetic architecture has only two blocks.
            result = bridge.evaluate_request(model, req)
            normalized = bridge.normalize_checked(result, base)
            self.assertEqual(set(normalized["log_probability"]), set(req["receiver"]["candidates"]))
            self.assertEqual(
                result["inputs"]["receiver"]["input_ids"], req["receiver"]["input_ids"]
            )
            if comparison == "self":
                self.assertEqual(result["dose"]["frobenius_l2"], 0)
            if comparison == "random":
                self.assertEqual(result["control"]["norm"], "token")
            span_schedule.require_same(result)
        bad = copy.deepcopy(result)
        bad["computation"]["histories"]["receiver"][-1]["cache_position"] = []
        with self.assertRaises(ValueError):
            bridge.normalize_checked(bad, base)
