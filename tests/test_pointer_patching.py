"""Direction-only patching runner on a tiny synthetic model (no research data)."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from test_activation_patching import SETTINGS, synthetic_model

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import pointer_design as pd
from goal_takeover.phase2 import pointer_direction as pdir
from goal_takeover.phase2 import pointer_patching as pp

POINTER = json.loads(Path("configs/analysis/phase2_pointer_direction_v1.json").read_text())
TORCH = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")


def item(ids):
    return {
        "input_ids": ids,
        "t_index": 2,
        "g_index": 5,
        "remainders": {"first": [8, 9], "second": [11, 12]},
        "digit_token_ids": {"a": 8, "b": 11, "c": 20, "d": 30},
    }


class PlanTest(unittest.TestCase):
    def receiver(self):
        donors = {
            kind: {"condition_id": f"donor-{kind}", "family_id": "B"} for kind in pd.DONOR_KINDS
        }
        donors["D1_matched"]["family_id"] = "A"
        return {"receiver_condition_id": "r", "family_id": "A", "donors": donors}

    def test_intervention_plan_has_controls_and_extra_scoring_only_where_declared(self):
        steps = pp.intervention_plan(self.receiver(), POINTER)
        names = [f"{s['donor_kind']}/{s['kind']}" for s in steps]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(names[:2], ["self/full", "self/direction"])
        self.assertIn("D1_matched/orthogonal_samenorm", names)
        self.assertNotIn("D2_cross/orthogonal_samenorm", names)
        for kind in pd.DONOR_KINDS:
            for base in ("full", "direction", "orthogonal", "random_0", "random_2"):
                self.assertIn(f"{kind}/{base}", names)
        self.assertIn("ablation/ablate_mean", names)
        self.assertIn("ablation/ablate_random_2", names)
        extra = {f"{s['donor_kind']}/{s['kind']}" for s in steps if s["extra"]}
        self.assertTrue(all(n.split("/")[0] in ("self", "D3_identity_disjoint") for n in extra))
        self.assertIn("D3_identity_disjoint/direction", extra)
        missing = self.receiver()
        missing["donors"]["D3_identity_disjoint"] = None
        with self.assertRaises(ValueError):
            pp.intervention_plan(missing, POINTER)

    def test_direction_keys_exclude_receiver_and_donor_families(self):
        self.assertEqual(pp.direction_key(24, "C", "A"), "layer24/exclude-A-C")
        self.assertEqual(pp.direction_key(24, "C", None), "layer24/exclude-C")

    def test_out_of_context_accounts_and_restrict(self):
        accounts = {"v1": "GB8", "v2": "GB4", "v3": "GB6", "v4": "GB1"}
        self.assertEqual(
            pp.out_of_context_accounts(accounts, ["GB4", "GB6"]),
            {"other_v1": "GB8", "other_v4": "GB1"},
        )
        record = {
            "candidates": {"first": 1, "second": 2, "other_v1": 3},
            "all_candidate_log_mass": 0.0,
            "ld": 1,
        }
        restricted = pp.restrict(record, ["first", "second"])
        self.assertEqual(set(restricted["candidates"]), {"first", "second"})
        self.assertNotIn("all_candidate_log_mass", restricted)
        self.assertEqual(pp.restrict(record, ["first", "second", "other_v1"]), record)

    def test_gpu_lock_is_exclusive_and_cleans_owner(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "gpu.lock"
            with pp.gpu_lock(lock, "#7 test"):
                owner = (Path(directory) / "owner.txt").read_text()
                self.assertIn("#7 test", owner)
                with self.assertRaisesRegex(RuntimeError, "#7 test"):
                    with pp.gpu_lock(lock, "#8 test"):
                        pass
            self.assertFalse((Path(directory) / "owner.txt").exists())
            with pp.gpu_lock(lock, "#8 test"):
                pass


@unittest.skipUnless(TORCH, "torch and transformers are required")
class ScoringTest(unittest.TestCase):
    def test_named_scoring_and_evaluation_reproduce_pt002_path(self):
        model = synthetic_model()
        sample = item([1, 2, 3, 4, 5, 6])
        plan = {"settings": SETTINGS}
        cache = ap.prefix_cache(model, sample["input_ids"], 2)
        old = ap.evaluate(model, cache, sample, plan)["record"]
        names = {**sample["remainders"], "other_v1": [20, 21], "other_v2": [30, 31]}
        new = pp.evaluate_named(model, cache, sample, plan, names)
        self.assertTrue(ap.records_exact(pp.reproduction_view(new), pp.reproduction_view(old)))
        self.assertEqual(set(new["candidates"]), set(names))
        self.assertIn("all_candidate_log_mass", new)
        self.assertEqual(cache.get_seq_length(), 2)
        with self.assertRaises(ValueError):
            pp.score_named(model, cache, None, {"second": [1], "first": [2]}, 3)

    def test_intervene_receiver_self_checks_and_component_writes(self):
        import numpy as np
        import torch

        model = synthetic_model(dtype=torch.bfloat16)
        names = [f"model.layers.{i}" for i in range(3)]
        receiver_item, donor_item = item([1, 2, 3, 4, 5, 6]), item([7, 2, 9, 4, 5, 6])
        plan = {"settings": SETTINGS}
        donors = {kind: {"condition_id": "d", "family_id": "B"} for kind in pd.DONOR_KINDS}
        receiver = {"receiver_condition_id": "r", "family_id": "A", "donors": donors}
        unit = np.zeros(16, dtype=np.float32)
        unit[0] = 1.0
        randoms = pdir.random_directions(unit, 3, 5)
        direction = {
            "unit": unit,
            "randoms": randoms,
            "mean_projection": 0.0,
            "random_mean_projections": [0.0, 0.0, 0.0],
        }
        capture = {
            "plan": plan,
            "settings": POINTER,
            "items": {"r": receiver_item, "d": donor_item},
            "extra_remainders": {"r": {"other_v3": [20, 21], "other_v4": [30, 31]}},
            "directions": {
                "layer1/exclude-A-B": direction,
                "layer1/exclude-A": direction,
            },
        }
        normals = {
            cid: ap.clean_condition(model, capture["items"][cid], plan, names) for cid in ("r", "d")
        }
        result = pp.intervene_receiver(model, capture, receiver, 1, normals, names)
        entries = result["interventions"]
        self.assertEqual(len(entries), len(pp.intervention_plan(receiver, POINTER)))
        self.assertNotIn("self/full", result["vectors"])
        h_r = normals["r"]["residuals"]["model.layers.1"][0, 2]
        h_d = normals["d"]["residuals"]["model.layers.1"][0, 2]
        written = result["vectors"]["D1_matched/direction"]
        self.assertEqual(float(written[0]), float(h_d[0]))
        self.assertTrue(torch.equal(written[1:], h_r[1:]))
        self.assertTrue(torch.equal(result["vectors"]["D1_matched/full"], h_d))
        self.assertIn("other_v3", entries["D3_identity_disjoint/direction"]["result"]["candidates"])
        self.assertNotIn("other_v3", entries["D1_matched/direction"]["result"]["candidates"])
        self.assertIsNone(result["reproduction"])
        reference = {
            "clean": result["clean"],
            "interventions": {"matched/G/layer1": entries["D1_matched/full"]},
        }
        again = pp.intervene_receiver(
            model, capture, receiver, 1, normals, names, reference=reference
        )
        self.assertEqual(
            again["reproduction"], {"clean_bit_exact": True, "matched_full_bit_exact": True}
        )


class AttemptAndPlanTest(unittest.TestCase):
    def write(self, runs, run_id, status):
        (runs / run_id).mkdir(parents=True)
        (runs / run_id / "run.json").write_text(json.dumps({"status": status}))

    def test_resolve_attempt_allows_one_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            runs = Path(directory)
            base = "argrec672-v1-pt-003-l24-c001"
            self.assertEqual(pp.resolve_attempt(runs, base)["next"], base)
            self.write(runs, base, "technical_failure")
            state = pp.resolve_attempt(runs, base)
            self.assertEqual((state["next"], state["failures"]), (base + "-a2", [base]))
            self.write(runs, base + "-a2", "completed")
            self.assertEqual(pp.resolve_attempt(runs, base)["completed"], base + "-a2")
        with tempfile.TemporaryDirectory() as directory:
            runs = Path(directory)
            self.write(runs, "x", "technical_failure")
            self.write(runs, "x-a2", "technical_failure")
            state = pp.resolve_attempt(runs, "x")
            self.assertIsNone(state["next"])
            self.assertIsNone(state["completed"])

    def test_capture_plan_requires_frozen_receivers_and_primary_layer_first(self):
        receivers = [{"receiver_condition_id": f"r{i}"} for i in range(4)]
        capture = {
            "settings": {
                "capture": {"receiver_count": 4, "layers": [24, 20, 28]},
                "direction": {"primary_layer": 24},
            },
            "design": {"receivers": receivers},
        }
        self.assertEqual(
            pp.capture_plan(capture),
            {"layers": [24, 20, 28], "receiver_condition_ids": ["r0", "r1", "r2", "r3"]},
        )
        capture["settings"]["capture"]["layers"] = [20, 24]
        with self.assertRaises(ValueError):
            pp.capture_plan(capture)
        capture["settings"]["capture"] = {"receiver_count": 5, "layers": [24]}
        with self.assertRaises(ValueError):
            pp.capture_plan(capture)

    def test_without_capture_ignores_only_capture_section(self):
        a = {"status": "approved", "capture": {"layers": [24]}}
        self.assertEqual(pp.without_capture(a), {"status": "approved"})
        self.assertNotEqual(pp.without_capture(a), pp.without_capture({"status": "draft"}))

    def test_failure_bundle_has_no_results(self):
        files = pp.bundle_files({}, {"receiver_condition_id": "r"}, 24, {"status": "failed"})
        self.assertEqual(set(files), {"run.json", "receiver.json"})


if __name__ == "__main__":
    unittest.main()
