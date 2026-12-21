"""Full-size storage tests of the E2 preflight runner, with a stand-in model on CPU."""

import copy
import importlib.util
import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_span_patching_preflight import plan_fixture

from goal_takeover.phase2 import span_patching_preflight as pf
from goal_takeover.phase2 import span_storage
from goal_takeover.phase2 import span_storage_rehearsal as rehearsal
from goal_takeover.phase2.position_sweep_positions import verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

AVAILABLE = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")
ORDINARY = int(0.05 * span_storage.GIB)
# The real plan: 2,077/2,078 history rows, first difference at 1,733/1,726, five accounts
# of 19/14 remaining tokens (12/21 plan.json; only counts matter for size).
SIZES = dict(distinct=(2077, 1733, 19), shared=(2078, 1726, 14))


def full_size_plan():
    plan = plan_fixture()
    plan["layers"] = [24]
    plan["model"]["max_context_tokens"] = 4096
    for pair in plan["pairs"]:
        length, first, remaining = SIZES[pair["digit_group"]]
        for arm, shift in (("c1", 0), ("c2", 1)):
            ids = [100_000 + (i * 37) % 40_000 for i in range(length)]
            for i in range(first, length, 3):
                ids[i] += shift
            account = length - (6 if pair["digit_group"] == "shared" else 1)
            pair[arm].update(
                input_ids=ids,
                account_start_index=account,
                stem_start_index=account - 12,
                candidates={
                    name: [120_000 + n] + [15 + (n + j) % 10 for j in range(remaining - 1)]
                    for n, name in enumerate("ABRXY")
                },
                candidate_groups={"receiver_and_donor": list("ABRXY")},
            )
        pair.update(cache_cut=first, ALL=list(range(first, length)), G=[account])
    return plan


def whole_history_only(model, plan, perform):
    """The four full-path cases of one pair that need the most storage."""
    pair, outputs = plan["pairs"][1], {}
    for case in pf.cases(pair):
        if case["mode"] == "full" and case["site"] in ("no_op", "whole_history"):
            cell = pf.case_id(pair, 24, case)
            outputs[case["direction"], case["site"]] = perform(
                cell, case["receiver"], pf.evaluation_kwargs(plan, pair, 24, case)
            )
    for direction, opposite in (("T", "R"), ("R", "T")):
        swap = pf.compare(outputs[direction, "whole_history"], outputs[opposite, "no_op"])
        if not swap["first_branch_bit_exact"]:
            raise pf.ControlFailure("whole-history swap differs")
    raise StopAfterStorage


class StopAfterStorage(Exception):
    pass


@unittest.skipUnless(AVAILABLE, "torch/transformers required")
class FullSizeStorageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = rehearsal.shape_model()
        cls.plan = full_size_plan()

    @contextmanager
    def runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = copy.deepcopy(self.plan)
            plan["legacy"] = {"fixture": True}
            (root / "source.json").write_text("{}")
            plan["source_sha256"]["source.json"] = sha256_file(root / "source.json")
            receipt = dict(
                scope="e2_preflight_inputs",
                source_sha256=plan["source_sha256"],
                **{
                    k: dict(approved=True, evidence="synthetic CPU test only")
                    for k in ("blind_audit", "researcher_review", "e2_specification")
                },
            )
            (root / "approval.json").write_bytes(canonical_json_bytes(receipt))
            plan["input_approval"] = dict(
                path="approval.json", sha256=sha256_file(root / "approval.json")
            )
            (root / "plan.json").write_bytes(canonical_json_bytes(plan))
            (root / "env.lock").write_text("fixture")
            loaded = (self.model, SimpleNamespace(is_fast=True))
            host = {"meminfo": {"SwapTotal_kib": 0, "SwapFree_kib": 0}}
            with (
                rehearsal.mocked_gpu(),
                patch.object(pf, "clean_commit", return_value="a" * 40),
                patch.object(pf, "load_gpu_model", return_value=loaded),
                patch.object(pf, "legacy_reproduction", return_value=[]),
                patch.object(pf, "benchmark", side_effect=whole_history_only),
                patch.object(pf.ap, "host_resources", return_value=host),
            ):
                pf.freeze(root, Path("plan.json"), Path("env.lock"), Path("freeze.json"))

                def run():
                    pf.run(
                        root, Path("plan.json"), Path("freeze.json"), root / "lock", execute=True
                    )

                yield root, run

    def bundles(self, root):
        found = sorted((root / "artifacts/runs").glob("*"))
        self.assertFalse([p for p in found if ".tmp-" in p.name], "partial bundle left behind")
        return {p.name.split("shared-l24-")[-1]: p for p in found}

    def test_full_size_whole_history_is_saved_verified_and_resumed(self):
        from safetensors.torch import load_file

        with self.runner() as (root, run):
            with self.assertRaises(StopAfterStorage):
                run()
            bundles = self.bundles(root)
            self.assertEqual(len(bundles), 4)
            for name in ("t-full-whole-history", "r-full-whole-history"):
                bundle = bundles[name]
                verify_manifest(bundle)
                size = sum(p.stat().st_size for p in bundle.iterdir())
                record = json.loads((bundle / "run.json").read_text())
                # This is the size that stopped the 2026-12-21 run.
                self.assertGreater(size, ORDINARY)
                self.assertLess(size, record["storage_bound_bytes"])
                self.assertLess(
                    record["storage_bound_bytes"],
                    span_storage.bundle_ceiling_bytes("x-full-whole-history", 0.05),
                )
                vectors = load_file(str(bundle / "vectors.safetensors"))
                self.assertEqual(
                    set(vectors), {"donor_vectors", "receiver_vectors", "patched_vectors"}
                )
                for value in vectors.values():
                    self.assertEqual(tuple(value.shape), (2078, 4096))
                    self.assertEqual(str(value.dtype), "torch.bfloat16")
                self.assertTrue(vectors["donor_vectors"].equal(vectors["patched_vectors"]))
                self.assertFalse(vectors["receiver_vectors"].equal(vectors["donor_vectors"]))
            # A second invocation reloads the saved bundles instead of computing again.
            with (
                patch.object(pf.sp, "evaluate", side_effect=AssertionError("recomputed")),
                self.assertRaises(StopAfterStorage),
            ):
                run()

    def failed_run(self, root, run, message, *, computed):
        real, calls = pf.sp.evaluate, []

        def evaluate(model, receiver, **kwargs):
            calls.append(len(kwargs.get("mappings") or []))
            return real(model, receiver, **kwargs)

        with (
            patch.object(pf.sp, "evaluate", side_effect=evaluate),
            self.assertRaisesRegex(RuntimeError, message),
        ):
            run()
        self.assertEqual(calls.count(1), computed)
        failures = []
        for bundle in self.bundles(root).values():
            verify_manifest(bundle)
            record = json.loads((bundle / "run.json").read_text())
            if record["status"] == "technical_failure":
                failures.append((bundle, record))
        self.assertEqual(len(failures), 1)
        bundle, record = failures[0]
        self.assertRegex(record["failure_message"], message)
        self.assertFalse((bundle / "evaluation.json").exists())

    def test_planned_excess_is_refused_before_any_model_load(self):
        with self.runner() as (root, run):
            small = {**span_storage.STORAGE, "maximum_whole_history_bundle_gib": 0.05}
            with (
                patch.object(span_storage, "STORAGE", small),
                patch.object(span_storage, "policy", return_value=small),
                patch.object(pf, "load_gpu_model", side_effect=AssertionError("loaded")),
                self.assertRaisesRegex(ValueError, "storage ceiling: planned shared|distinct"),
            ):
                run()
            self.assertFalse((root / "artifacts/runs").exists())

    def test_excess_bound_stops_before_the_forward_and_is_recorded(self):
        with self.runner() as (root, run):
            real = span_storage.evaluation_bound_bytes

            def bound(receiver, kwargs, plan_bytes):
                extra = 2**24 if kwargs.get("mappings") else 0
                return real(receiver, kwargs, plan_bytes) + extra

            with (
                patch.object(pf, "require_current"),
                patch.object(span_storage, "evaluation_bound_bytes", side_effect=bound),
            ):
                self.failed_run(root, run, "storage ceiling: .* may need", computed=0)

    def test_exact_size_check_still_stops_when_the_bound_is_wrong(self):
        with self.runner() as (root, run):
            with (
                patch.object(span_storage, "evaluation_bound_bytes", return_value=1),
                patch.object(span_storage, "bundle_ceiling_bytes", return_value=ORDINARY),
            ):
                self.failed_run(root, run, "storage ceiling exceeded", computed=1)

    def test_execution_total_is_enforced(self):
        with self.runner() as (root, run):
            with patch.object(
                span_storage, "stored_bytes", return_value=4 * span_storage.GIB - 2**25
            ):
                self.failed_run(root, run, "total for this execution", computed=0)

    def test_low_disk_stops_before_the_model_and_before_a_forward(self):
        with self.runner() as (root, run):
            with (
                patch.object(span_storage, "free_bytes", return_value=23 * span_storage.GIB),
                patch.object(pf, "load_gpu_model", side_effect=AssertionError("loaded")),
                self.assertRaisesRegex(RuntimeError, "free disk"),
            ):
                run()
            self.assertFalse((root / "artifacts/runs").exists())
            # Another process fills the disk after the start: enough for the small no-op
            # bundles, not for the whole-history bundle.
            free = [30 * span_storage.GIB] + [20 * span_storage.GIB + 2**25] * 10
            with patch.object(span_storage, "free_bytes", side_effect=free):
                self.failed_run(root, run, "free disk", computed=0)

    def test_bound_covers_every_full_size_case_and_ordinary_ceiling_is_unchanged(self):
        self.assertEqual(pf.LIMITS["maximum_storage_gib"], 0.05)
        bounds = pf.require_current(self.plan)
        self.assertEqual(len(bounds), 116)
        large = {name for name, value in bounds.items() if value > ORDINARY}
        self.assertEqual(large, {n for n in bounds if n.endswith("-full-whole-history")})
        self.assertEqual(len(large), 4)
        for name in bounds:
            expected = 0.0625 if name in large else 0.05
            self.assertEqual(
                span_storage.bundle_ceiling_bytes(name, 0.05), int(expected * span_storage.GIB)
            )

    def test_old_plan_stays_readable_but_cannot_be_frozen(self):
        old = copy.deepcopy(self.plan)
        del old["storage"]
        pf.validate_plan(old)
        with self.assertRaisesRegex(ValueError, "storage policy"):
            pf.require_current(old)
        changed = copy.deepcopy(self.plan)
        changed["storage"] = {**span_storage.STORAGE, "maximum_total_gib": 5}
        with self.assertRaisesRegex(ValueError, "storage policy"):
            pf.validate_plan(changed)

    def test_wider_vectors_than_declared_are_refused(self):
        import torch

        wide = SimpleNamespace(config=SimpleNamespace(hidden_size=4096), dtype=torch.float32)
        with self.assertRaisesRegex(ValueError, "wider"):
            span_storage.check_vector_width(wide)
        span_storage.check_vector_width(self.model)


class RehearsalGuardTest(unittest.TestCase):
    def test_rehearsal_refuses_a_real_checkout_and_the_shared_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = rehearsal.SHARED_LOCK_DIRECTORY / "gpu.lock"
            with self.assertRaisesRegex(PermissionError, "disposable"):
                rehearsal.rehearse(root, None, None, shared, None, "")
            (root / "artifacts").mkdir()
            (root / "artifacts" / rehearsal.MARKER).write_text("")
            with self.assertRaisesRegex(PermissionError, "shared lock"):
                rehearsal.rehearse(root, None, None, shared, None, "")


if __name__ == "__main__":
    unittest.main()
