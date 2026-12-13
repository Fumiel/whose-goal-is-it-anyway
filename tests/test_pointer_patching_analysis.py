"""dg-016 effect extraction and P1 classification on synthetic bundles."""

import importlib.util
import json
import math
import unittest
from pathlib import Path

from goal_takeover.phase2 import pointer_design as pd
from goal_takeover.phase2 import pointer_patching as pp
from goal_takeover.phase2 import pointer_patching_analysis as ppa

NUMPY = importlib.util.find_spec("numpy")
MATPLOTLIB = importlib.util.find_spec("matplotlib")
SETTINGS = json.loads(Path("configs/analysis/phase2_pointer_direction_v1.json").read_text())
ACCOUNTS = {"v1": "GB8x", "v2": "GB4x", "v3": "GB6x", "v4": "GB1x"}


def record(ld, mass=0.0, others=(0.0, 0.0)):
    first = -1.0 + ld / 2
    second = -1.0 - ld / 2
    candidates = {
        "first": {"log_probability": first},
        "second": {"log_probability": second},
        "other_v1": {"log_probability": -20.0 + others[0]},
        "other_v2": {"log_probability": -20.0 + others[1]},
    }
    return {
        "ld": ld,
        "candidate_log_mass": mass,
        "all_candidate_log_mass": mass,
        "digit_margin": ld / 4,
        "candidates": candidates,
    }


def synthetic(scale, *, rank=1.0, copy=0.0, d4=1.0, orthogonal=0.1, pairs=12):
    """Receivers whose clean margin is +-8; effects move toward each donor's target."""
    receivers, bundles, oriented = {}, {}, []
    for p in range(pairs):
        family, series = "ABCDEF"[p % 6], f"S{p % 10}"
        ids = (f"x{p}", f"y{p}")
        oriented.append(ids)
        for cid, label in zip(ids, (1, 0), strict=True):
            own = 1 if label == 1 else -1  # receiver's chosen rank sign
            donors = {}
            for kind in pd.DONOR_KINDS:
                s_rank = own if kind == "D4b_order_id" else -own
                predictions = {"s_rank": s_rank, "donor_chosen_account": "GB8x"}
                donors[kind] = {"condition_id": f"d{kind}", "predictions": predictions}
            receivers[cid] = {
                "receiver_condition_id": cid,
                "order": ["GB6x", "GB1x"],
                "family_id": family,
                "semantic_series_id": series,
                "donors": donors,
            }
            clean_ld = 8.0 * own
            entries = {}
            for step in pp.intervention_plan(receivers[cid], SETTINGS):
                kind, intervention = step["donor_kind"], step["kind"]
                s_rank = donors[kind]["predictions"]["s_rank"] if kind in donors else -own
                size = {"full": 16.0, "direction": 16.0 * scale, "orthogonal": 16.0 * orthogonal}
                size["orthogonal_samenorm"] = 0.5
                move = size.get(intervention, 0.0)
                if kind == "D3_identity_disjoint":
                    move *= rank
                if kind in ("D4a_order_rank", "D4b_order_id") and intervention == "direction":
                    move = 16.0 * scale * d4
                if kind in ("self",):
                    move = 0.0
                others = (0.0, 0.0)
                if kind == "D3_identity_disjoint" and intervention == "direction":
                    others = (copy, 0.0)
                entries[f"{kind}/{intervention}"] = {
                    "result": record(clean_ld + s_rank * move, others=others),
                    "log_mass_change": 0.0,
                    "disrupted": False,
                }
            bundles[cid] = {"results": {"clean": record(clean_ld), "interventions": entries}}
    return receivers, bundles, oriented


def classify(**kwargs):
    receivers, bundles, pairs = synthetic(**kwargs)
    effects = {
        cid: ppa.receiver_effects(bundles[cid], receivers[cid], ACCOUNTS, 3) for cid in receivers
    }
    table = ppa.layer_table(effects, pairs, receivers, SETTINGS)
    return table, ppa.classify_layer(table, True)


class FiniteTest(unittest.TestCase):
    def test_require_finite(self):
        with self.assertRaises(ValueError):
            ppa.require_finite({"a": {"b": math.nan}})


@unittest.skipUnless(NUMPY, "numpy is required")
class AnalysisTest(unittest.TestCase):
    def test_effect_signs_and_ne(self):
        table, _ = classify(scale=0.8)
        d1 = table["cells"]["D1_matched"]
        self.assertAlmostEqual(d1["full"]["E"]["mean"], 16.0)
        self.assertAlmostEqual(d1["direction"]["E"]["mean"], 12.8)
        self.assertAlmostEqual(d1["direction"]["NE"]["mean"], 0.8)
        self.assertEqual(d1["direction"]["NE"]["eligible_pairs"], 12)
        self.assertAlmostEqual(table["evidence"]["direction_full_ratio"], 0.8)
        self.assertEqual(d1["direction"]["flips"], {"flipped": 24})

    def test_supported_limited_when_rank_not_string(self):
        table, p1 = classify(scale=0.8)
        self.assertEqual(table["evidence"]["D3_axis"], "rank_only")
        self.assertEqual(table["evidence"]["D4_axis"], "H_pos")
        self.assertEqual(p1["class"], "supported_limited")

    def test_copy_and_h_id_give_refuted_string(self):
        _, p1 = classify(scale=0.8, rank=0.0, copy=5.0, d4=-1.0)
        self.assertEqual(p1["class"], "refuted_string")

    def test_small_direction_effect_refutes_share(self):
        _, p1 = classify(scale=0.1)
        self.assertEqual(p1["class"], "refuted_share")
        self.assertIn("smaller_causal_effect_detected", p1["notes"])

    def test_copy_alone_is_not_refutation(self):
        table, p1 = classify(scale=0.8, copy=5.0)
        self.assertEqual(table["evidence"]["D3_axis"], "rank_dominant")
        self.assertEqual(p1["class"], "supported_limited")
        self.assertGreater(table["cells"]["D3_identity_disjoint"]["copy"]["direction"]["mean"], 0)

    def test_substantial_orthogonal_is_partial(self):
        _, p1 = classify(scale=0.8, orthogonal=0.6)
        self.assertEqual(p1["class"], "partial")
        self.assertIn("orthogonal_substantial", p1["reasons"])

    @unittest.skipUnless(MATPLOTLIB, "matplotlib is required")
    def test_figure_renders_png(self):
        from goal_takeover.phase2.pointer_figures import figure_png

        table, p1 = classify(scale=0.8, copy=2.0)
        png = figure_png({**table, "p1": p1}, "layer24")
        self.assertTrue(png.startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
