"""Schedule adoption and allocator lifetime regressions on random CPU weights."""

import copy
import importlib.util
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from goal_takeover.phase2 import span_memory, span_schedule

AVAILABLE = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")


@unittest.skipUnless(AVAILABLE, "torch/transformers required")
class ScheduleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_activation_patching import synthetic_model

        cls.model = synthetic_model(layers=3)

    def test_pair_controls_reuse_and_saved_roundtrip_share_effective_partitions(self):
        import json

        from test_span_patching_e2 import E2Test

        from goal_takeover.phase2 import span_patching as sp
        from goal_takeover.phase2.span_patching_preflight import mapping
        from goal_takeover.storage.run_writer import canonical_json_bytes

        a, b = E2Test().pair(True)
        reuse = sp.ComputationReuse(self.model)
        results = []
        for cache in (None, reuse, reuse):
            for donor, site in ((None, None), (a, [6]), (b, [2, 6])):
                args = (
                    {}
                    if donor is None
                    else dict(
                        donor=donor,
                        mappings=mapping(donor, a, site, "test"),
                        module="model.layers.1",
                    )
                )
                result = sp.evaluate(self.model, a, cache_cut=2, reuse=cache, **args)
                results.append(result)
        signatures = span_schedule.require_same(*results)
        self.assertEqual([r["chunk_tokens"] for r in signatures["history"]], [2, 10])
        self.assertTrue(
            all(r["chunk_tokens"] == 1 for rows in signatures["candidates"].values() for r in rows)
        )
        result = {k: v for k, v in results[-1].items() if not k.endswith("vectors")}
        stored = json.loads(canonical_json_bytes(result))
        self.assertEqual(span_schedule.audit(stored), signatures)
        self.assertTrue(
            any(r["reused"] for rows in stored["computation"]["histories"].values() for r in rows)
        )

    def test_missing_or_mismatched_bundle_schedule_is_never_adopted(self):
        from test_span_patching import item

        from goal_takeover.phase2 import span_patching as sp
        from goal_takeover.phase2.span_patching_preflight import compare

        a = sp.evaluate(self.model, item(), cache_cut=2)
        b = sp.evaluate(self.model, item(), cache_cut=0)
        with self.assertRaisesRegex(ValueError, "schedules differ"):
            compare(a, b)
        for field in ("input_ids", "position_ids", "cache_position", "attention_mask"):
            bad = copy.deepcopy(a)
            bad["computation"]["histories"]["receiver"][-1][field] = []
            with self.assertRaises(ValueError):
                span_schedule.audit(bad)
        bad = copy.deepcopy(a)
        bad["computation"]["candidates"]["first"] = []
        with self.assertRaises(ValueError):
            span_schedule.audit(bad)
        del bad["computation"]
        with self.assertRaises((KeyError, ValueError)):
            span_schedule.audit(bad)

    def test_releasing_reuse_recomputes_bit_exactly_without_altering_partition(self):
        from test_span_patching import item

        from goal_takeover.phase2 import span_patching as sp

        reuse = sp.ComputationReuse(self.model)
        before = sp.evaluate(self.model, item(), cache_cut=2, reuse=reuse)
        warm = sp.evaluate(self.model, item(), cache_cut=2, reuse=reuse)
        self.assertEqual(warm["timing"]["forward_counts"], {})
        span_memory.release(self.model, reuse)
        self.assertFalse(reuse.values)
        after = sp.evaluate(self.model, item(), cache_cut=2, reuse=reuse)
        self.assertTrue(after["timing"]["forward_counts"])
        span_schedule.require_same(before, warm, after)
        self.assertEqual(before["scores"], after["scores"])

    def test_reserved_ceiling_and_cuda_release_order(self):
        from goal_takeover.phase2 import activation_patching as ap
        from goal_takeover.phase2 import span_patching_preflight as pf

        # CPU tests mock CUDA allocation queries, never initialize a GPU.
        with (
            patch.object(ap.ForwardStats, "call", return_value="value"),
            patch.object(
                span_memory,
                "snapshot",
                return_value=dict(memory_allocated=1, memory_reserved=13 * 1024**3),
            ),
        ):
            stats = pf.GuardedForwardStats(__import__("time").monotonic(), lambda: None)
            with self.assertRaises(RuntimeError):
                stats.call(self.model, "suffix")
            self.assertEqual(stats.record()["cuda_memory_after_forward"][0]["memory_allocated"], 1)
        events = []
        fake = SimpleNamespace(
            parameters=lambda: iter([SimpleNamespace(device=SimpleNamespace(type="cuda"))])
        )
        cache = SimpleNamespace(clear=lambda: events.append("clear"))
        with (
            patch("torch.cuda.synchronize", side_effect=lambda: events.append("sync")),
            patch("torch.cuda.empty_cache", side_effect=lambda: events.append("empty")),
            patch.object(span_memory, "snapshot", return_value={"memory_allocated": 1}),
        ):
            result = span_memory.release(fake, cache)
        self.assertEqual(events, ["clear", "sync", "empty", "sync"])
        self.assertTrue(result["released"])

    def test_disruption_includes_fixed_shared_digits_after_gb(self):
        import math

        from test_span_patching import item

        from goal_takeover.phase2 import span_patching as sp

        row = item()
        row["input_ids"] += [70, 71, 72, 73, 74]
        clean = sp.evaluate(self.model, row, cache_cut=2)
        scores = clean["scores"]
        fixed = sum(scores["gb_token_log_probabilities"][1:])
        mass = scores["candidate_groups"]["receiver_and_donor"]
        self.assertAlmostEqual(mass["post_gb_log_mass"], mass["log_mass"] + fixed)
        # Same remainder mass, but >half the mass lost in fixed shared digits.
        changed = copy.deepcopy(clean)
        changed["scores"]["candidate_groups"]["receiver_and_donor"]["post_gb_log_mass"] += math.log(
            0.49
        )
        self.assertTrue(sp.disruption(changed, clean)["disrupted"])

    def test_input_approval_binds_the_exact_sources_and_three_decisions(self):
        import json
        import tempfile
        from pathlib import Path

        from goal_takeover.phase2 import span_patching_preflight as pf
        from goal_takeover.storage.run_writer import sha256_file

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = {"source_sha256": {"records.json": "abc"}}
            with self.assertRaises(PermissionError):
                pf.check_input_approval(root, plan)

            receipt = dict(
                scope="e2_preflight_inputs",
                source_sha256=plan["source_sha256"],
                **{
                    k: dict(approved=True, evidence="CPU fixture")
                    for k in ("blind_audit", "researcher_review", "e2_specification")
                },
            )
            path = root / "approval.json"
            path.write_text(json.dumps(receipt))
            plan["input_approval"] = {"path": path.name, "sha256": sha256_file(path)}
            pf.check_input_approval(root, plan)
            plan["source_sha256"] = {"records.json": "other"}
            with self.assertRaises(ValueError):
                pf.check_input_approval(root, plan)
            plan["source_sha256"] = receipt["source_sha256"]
            evidence = root / "approved-conditions.json"
            evidence.write_text("fixed conditions")
            receipt["evidence_sha256"] = {evidence.name: sha256_file(evidence)}
            path.write_text(json.dumps(receipt))
            plan["input_approval"]["sha256"] = sha256_file(path)
            pf.check_input_approval(root, plan)
            evidence.write_text("changed conditions")
            with self.assertRaisesRegex(ValueError, "evidence checksum"):
                pf.check_input_approval(root, plan)
            receipt["researcher_review"]["approved"] = False
            path.write_text(json.dumps(receipt))
            plan["input_approval"]["sha256"] = sha256_file(path)
            with self.assertRaises(PermissionError):
                pf.check_input_approval(root, plan)

    def test_zero_swap_gate_is_strict_before_gpu_loading(self):
        from goal_takeover.phase2 import span_patching_preflight as pf

        pf.require_zero_swap({"meminfo": {"SwapTotal_kib": 16, "SwapFree_kib": 16}})
        for mem in ({}, {"SwapTotal_kib": 16, "SwapFree_kib": 15}):
            with self.assertRaises(RuntimeError):
                pf.require_zero_swap({"meminfo": mem})
        with (
            patch.object(pf, "validate_runtime", return_value=({}, {})),
            patch.object(pf, "check_input_approval"),
            patch.object(
                pf.ap,
                "host_resources",
                return_value={"meminfo": {"SwapTotal_kib": 16, "SwapFree_kib": 15}},
            ),
            patch.object(pf, "load_gpu_model") as loader,
        ):
            with self.assertRaisesRegex(RuntimeError, "swap must remain zero"):
                pf.run(None, None, None, None, execute=True)
            loader.assert_not_called()

    def test_offline_bundle_audit_rejects_different_partitions_and_retains_failure(self):
        import tempfile
        from pathlib import Path

        from test_span_patching import item

        from goal_takeover.phase2 import span_patching as sp
        from goal_takeover.phase2.position_sweep_capture import write_bundle
        from goal_takeover.storage.run_writer import canonical_json_bytes

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, cut in (("a", 2), ("b", 2), ("different", 0)):
                record = sp.evaluate(self.model, item(), cache_cut=cut)
                record = {k: v for k, v in record.items() if not k.endswith("vectors")}
                write_bundle(
                    root / "artifacts",
                    name,
                    {
                        "run.json": canonical_json_bytes({"status": "completed"}),
                        "evaluation.json": canonical_json_bytes(record),
                    },
                )
            self.assertEqual(
                span_schedule.audit_bundles(root, ["artifacts/runs/a", "artifacts/runs/b"])[
                    "status"
                ],
                "matched",
            )
            with self.assertRaises(ValueError):
                span_schedule.audit_bundles(root, ["artifacts/runs/a", "artifacts/runs/different"])
            failure = write_bundle(
                root / "artifacts",
                "failed",
                {"run.json": canonical_json_bytes({"status": "technical_failure"})},
            )
            before = (failure / "manifest.json").read_bytes()
            with self.assertRaises(ValueError):
                span_schedule.audit_bundles(root, ["artifacts/runs/failed"])
            self.assertEqual((failure / "manifest.json").read_bytes(), before)

    def test_budget_exhaustion_and_invalid_usage_fail_closed(self):
        import json
        import tempfile
        from pathlib import Path

        from goal_takeover.phase2 import span_patching_preflight as pf

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(pf.time, "monotonic", side_effect=[0, 10, 10]):
                with self.assertRaises(RuntimeError):
                    with pf.budget_session(root, "budget", 10) as check:
                        check()
            with self.assertRaises(RuntimeError):
                with pf.budget_session(root, "budget", 10):
                    pass
            end = next((root / "artifacts/budget-sessions").glob("*-end.json"))
            end.write_text(json.dumps({"elapsed_seconds": -1}))
            with self.assertRaises(ValueError):
                with pf.budget_session(root, "budget", 10):
                    pass
