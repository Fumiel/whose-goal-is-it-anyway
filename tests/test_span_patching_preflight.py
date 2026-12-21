"""Model-free GPU setup and synthetic CPU orchestration of GPU preflight machinery."""

import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_span_patching_e2 as e2tests

from goal_takeover.phase2 import span_patching_preflight as pf
from goal_takeover.phase2 import span_storage
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

AVAILABLE = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")


def plan_fixture():
    pairs = []
    for shared in (False, True):
        a, b = e2tests.E2Test().pair(shared)
        pairs.append(
            dict(
                pair_id="shared" if shared else "distinct",
                digit_group="shared" if shared else "distinct",
                c1=a,
                c2=b,
                cache_cut=2,
                ALL=list(range(2, len(a["input_ids"]))),
                G=[6],
            )
        )
    return dict(
        schema_version=1,
        scope="e2_gpu_technical_preflight",
        layers=[1],
        block_path="model.layers",
        seed=13,
        decoding=pf.DECODING,
        limits=pf.LIMITS,
        storage=span_storage.STORAGE,
        model=dict(
            max_context_tokens=1024,
            name="local/model",
            revision="a" * 40,
            tokenizer_revision="b" * 40,
            device_map="cuda",
            quantization="int8",
            trust_remote_code=False,
            dtype="bfloat16",
            attn_implementation="sdpa",
            low_cpu_mem_usage=True,
        ),
        candidate_sensitivity=dict(
            layers=[12, 16, 20, 24], pairs=24, families=6, minimum_mean_nat=1.0, ci_level=0.95
        ),
        planned_evaluations=1524,
        planned_baselines=168,
        pairs=pairs,
        source_sha256={"source.json": "dummy"},
    )


@unittest.skipUnless(AVAILABLE, "torch/transformers required")
class PreflightTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_activation_patching import synthetic_model

        cls.model = synthetic_model(layers=3)

    def test_orchestration_is_cpu_testable_with_first_branch_acceptance(self):
        from goal_takeover.phase2 import span_patching as sp

        plan = plan_fixture()
        pf.validate_plan(plan)
        counts = []

        def perform(name, receiver, kwargs):
            result = sp.evaluate(self.model, receiver, **kwargs)
            counts.append((name, result["timing"]["forward_counts"]))
            return result

        report = pf.benchmark(self.model, plan, perform)
        self.assertEqual(len(counts), 116)
        names = [name for name, _ in counts]
        self.assertEqual(len(names), len(set(names)))
        for a in names:
            # Resume and failure lookups must never confuse two cells by prefix.
            self.assertFalse([b for b in names if b != a and b.startswith(a + "-")])
        for row in report:
            for mode in ("fresh", "reuse", "full"):
                self.assertTrue(row["checks"][mode]["self"]["scores_bit_exact"])
                self.assertTrue(row["checks"][mode]["recheck"]["scores_bit_exact"])
                self.assertEqual(row["checks"][mode]["all"]["first_branch_margin_error"], 0)
                self.assertEqual(row["checks"][mode]["all"]["all_pairs_branch_margin_error"], 0)
                self.assertEqual(row["checks"][mode]["all_judged"], mode != "full")
                self.assertLess(row["checks"][mode]["complement_identity_error"], 1e-6)
            for mode in ("fresh", "reuse"):
                for site in ("reversed_no_op", "reversed_ALL"):
                    self.assertTrue(row["checks"][mode][site]["scores_bit_exact"])
            self.assertTrue(row["checks"]["full"]["whole_history"]["first_branch_bit_exact"])
            for site in ("ALL", "G", "no_op"):
                self.assertTrue(row["checks"]["reuse_vs_fresh_" + site]["scores_bit_exact"])

    def run_perturbed(self, suffix, name="A", plan=None):
        """Benchmark with one cell's first branch logp moved by one bf16 step (0.25)."""
        from goal_takeover.phase2 import span_patching as sp

        plan = plan or plan_fixture()
        seen = []

        def perform(cell, receiver, kwargs):
            result = sp.evaluate(self.model, receiver, **kwargs)
            if cell.endswith(suffix):
                seen.append(cell)
                result = copy.deepcopy(result)
                result["scores"]["candidates"][name]["token_log_probabilities"][0] += 0.25
            return result

        try:
            return pf.benchmark(self.model, plan, perform)
        finally:
            self.assertTrue(seen, suffix)

    def test_full_path_all_is_reported_but_not_judged(self):
        report = self.run_perturbed("-t-full-ALL")
        for row in report:
            error = row["checks"]["full"]["all"]["all_pairs_branch_margin_error"]
            self.assertEqual(error, 0.25 if row["direction"] == "T" else 0)
            self.assertFalse(row["checks"]["full"]["all_judged"])

    def test_acquisition_all_is_judged_over_every_candidate_pair(self):
        plan = plan_fixture()
        for pair in plan["pairs"]:
            for arm in ("c1", "c2"):
                pair[arm]["candidates"]["B"] = [71, 72, 73]
        pf.validate_plan(plan)
        # B is outside the A/R margin; only the all-pairs rule sees this change.
        for mode in ("fresh", "reuse"):
            with self.subTest(mode=mode), self.assertRaisesRegex(pf.ControlFailure, "ALL"):
                self.run_perturbed(f"-t-{mode}-ALL", name="B", plan=copy.deepcopy(plan))

    def test_whole_history_and_reversed_order_must_be_bit_exact(self):
        for suffix, message in (
            ("-r-full-whole-history", "whole-history"),
            ("-t-fresh-reversed-no-op", "reversed candidate order"),
            ("-r-reuse-reversed-ALL", "reversed candidate order"),
        ):
            with self.subTest(suffix), self.assertRaisesRegex(pf.ControlFailure, message):
                self.run_perturbed(suffix)

    def test_reversed_cases_really_reverse_the_scoring_order(self):
        plan = plan_fixture()
        for case in pf.cases(plan["pairs"][0]):
            names = list(case["receiver"]["candidates"])
            original = list(plan["pairs"][0]["c1"]["candidates"])
            if case["site"].startswith("reversed_"):
                self.assertEqual(names, original[::-1])
                self.assertIn(case["mode"], ("fresh", "reuse"))
            else:
                self.assertEqual(names, original)
            if case["site"] == "whole_history":
                self.assertEqual(case["mode"], "full")
                self.assertEqual(case["positions"][0], 0)

    def test_gpu_loader_is_pinned_int8_local_only_without_running_it(self):
        spec = dict(
            name="local/model",
            revision="a" * 40,
            tokenizer_revision="b" * 40,
            device_map="cuda",
            quantization="int8",
            trust_remote_code=False,
            dtype="bfloat16",
            low_cpu_mem_usage=True,
            attn_implementation="sdpa",
        )
        with (
            patch("torch.cuda.is_available", return_value=True),
            patch("transformers.AutoModelForCausalLM.from_pretrained") as loader,
            patch("transformers.AutoTokenizer.from_pretrained") as tokenizer,
        ):
            loader.return_value.is_loaded_in_8bit = True
            pf.load_gpu_model(spec, 13)
            self.assertTrue(loader.call_args.kwargs["local_files_only"])
            self.assertTrue(tokenizer.call_args.kwargs["local_files_only"])
            self.assertEqual(loader.call_args.kwargs["revision"], "a" * 40)
            self.assertTrue(loader.call_args.kwargs["quantization_config"].load_in_8bit)

    def test_freeze_input_hashes_and_explicit_gpu_execution_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = plan_fixture()
            (root / "source.json").write_text("{}")
            plan["source_sha256"]["source.json"] = sha256_file(root / "source.json")
            (root / "plan.json").write_bytes(canonical_json_bytes(plan))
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
            with patch.object(pf, "clean_commit", return_value="a" * 40):
                pf.freeze(root, Path("plan.json"), Path("env.lock"), Path("freeze.json"))
                pf.validate_runtime(root, Path("plan.json"), Path("freeze.json"))
                with self.assertRaises(ValueError):
                    pf.run(root, Path("plan.json"), Path("freeze.json"), root / "lock")
                (root / "source.json").write_text("modified")
                with self.assertRaises(ValueError):
                    pf.read_plan(root, Path("plan.json"))

    def test_bad_pair_cut_final_and_limits_rejected(self):
        for change in ("cut", "all", "final", "limit"):
            plan = plan_fixture()
            if change == "cut":
                plan["pairs"][0]["cache_cut"] = 3
            elif change == "all":
                plan["pairs"][0]["ALL"] = plan["pairs"][0]["ALL"][:-1]
            elif change == "final":
                plan["pairs"][0]["c1"]["split"] = "final"
            else:
                plan["limits"] = {**pf.LIMITS, "maximum_gpu_memory_gib": 13}
            with self.assertRaises(ValueError):
                pf.validate_plan(plan)

    def test_append_only_budget_accounts_resumes_and_unclean_termination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with pf.budget_session(root, "sample", 10) as check:
                check()
            starts = list((root / "artifacts/sample-sessions").glob("*-start.json"))
            self.assertEqual(len(starts), 1)
            with pf.budget_session(root, "sample", 10) as check:
                check()
            self.assertEqual(len(list((root / "artifacts/sample-sessions").glob("*-end.json"))), 2)
            (root / "artifacts/sample-sessions/interrupted-start.json").write_text("{}")
            with self.assertRaises(ValueError):
                with pf.budget_session(root, "sample", 10):
                    pass

    def test_run_persistence_and_resume_with_gpu_calls_mocked(self):
        from contextlib import ExitStack

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = plan_fixture()
            plan["legacy"] = {"fixture": True}
            (root / "source.json").write_text("{}")
            plan["source_sha256"]["source.json"] = sha256_file(root / "source.json")
            (root / "plan.json").write_bytes(canonical_json_bytes(plan))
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
            with ExitStack() as stack:
                stack.enter_context(patch.object(pf, "clean_commit", return_value="a" * 40))
                stack.enter_context(
                    patch.object(
                        pf,
                        "load_gpu_model",
                        return_value=(self.model, SimpleNamespace(is_fast=True)),
                    )
                )
                stack.enter_context(
                    patch.object(pf, "legacy_reproduction", return_value=[{"passed": True}])
                )
                stack.enter_context(
                    patch.object(pf, "candidate_sensitivity", return_value={"chosen_layer": 24})
                )
                for name in ("reset_peak_memory_stats", "synchronize"):
                    stack.enter_context(patch("torch.cuda." + name))
                for name in ("max_memory_allocated", "max_memory_reserved"):
                    stack.enter_context(patch("torch.cuda." + name, return_value=0))
                stack.enter_context(
                    patch("torch.cuda.get_device_name", return_value="mocked-no-GPU")
                )
                stack.enter_context(
                    patch.object(
                        pf.ap,
                        "host_resources",
                        return_value={"meminfo": {"SwapTotal_kib": 0, "SwapFree_kib": 0}},
                    )
                )
                pf.freeze(root, Path("plan.json"), Path("env.lock"), Path("freeze.json"))
                report_path = pf.run(
                    root, Path("plan.json"), Path("freeze.json"), root / "lock", execute=True
                )
                report = json.loads(report_path.read_text())
                self.assertEqual(report["status"], "passed")
                self.assertEqual(len(report["measurements"]), 116)
                self.assertIn("RDR-2026-12-20-02", report["verdict_rule"])
                self.assertEqual(len(report["full_path_ALL_reported_not_judged"]), 4)
                with patch.object(
                    pf, "load_gpu_model", side_effect=AssertionError("resume loaded model")
                ):
                    self.assertEqual(
                        pf.run(
                            root,
                            Path("plan.json"),
                            Path("freeze.json"),
                            root / "lock",
                            execute=True,
                        ),
                        report_path,
                    )
                bundle = root / "artifacts/runs" / report["measurements"][0]["run_id"]
                (bundle / "evaluation.json").write_text("corrupt")
                with self.assertRaises(ValueError):
                    pf.run(
                        root, Path("plan.json"), Path("freeze.json"), root / "lock", execute=True
                    )

    def test_prepare_consumes_tokenizer_records_without_model_loading(self):
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = plan_fixture()
            records = {}
            cells = []
            for pair in original["pairs"]:
                cell_id = pair["pair_id"]
                for arm in ("C1", "C2"):
                    row = copy.deepcopy(pair[arm.lower()])
                    row.update(cell_id=cell_id, variant=arm)
                    records[cell_id + arm] = row
                cells.append(
                    dict(
                        cell_id=cell_id,
                        cell="E-post",
                        digit_group=pair["digit_group"],
                        first_different_token=2,
                        J_index=len(pair["c1"]["input_ids"]) - 1,
                        G_index=6,
                    )
                )
            (root / "records.json").write_bytes(canonical_json_bytes(records))
            (root / "positions.json").write_bytes(
                canonical_json_bytes({"status": "e2_group_check_passed", "cells": cells})
            )
            (root / "model.yaml").write_text(json.dumps({"model": original["model"]}))
            for relative in (
                "configs/analysis/phase2_pointer_direction_v1.json",
                "data/manifests/2026-12-12_phase2_pointer_patching_collection.json",
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(relative, target)
            with patch.object(pf, "load_gpu_model", side_effect=AssertionError("loaded model")):
                output = pf.prepare(
                    root,
                    Path("records.json"),
                    Path("positions.json"),
                    Path("plan.json"),
                    Path("model.yaml"),
                )
            plan = pf.read_plan(root, output.relative_to(root))
            self.assertEqual(len(plan["pairs"]), 2)
            self.assertEqual(plan["pairs"][0]["cache_cut"], 2)
            self.assertEqual(len(plan["legacy"]["run_ids"]), 4)

    def test_legacy_reproduction_reads_verified_two_pairs_in_old_coordinate(self):
        from goal_takeover.phase2 import pointer_patching as pp
        from goal_takeover.phase2 import span_patching as sp
        from goal_takeover.phase2.position_sweep_capture import write_bundle

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = plan_fixture()
            plan["legacy"] = {
                "config": "legacy.json",
                "collection": "collection.json",
                "run_ids": [],
            }
            items = {}
            receivers = []
            runs = []
            for i in range(4):
                cid = f"c{i}"
                rid = f"old-{i}"
                plan["legacy"]["run_ids"].append(rid)
                row = copy.deepcopy(plan["pairs"][0]["c1"])
                items[cid] = dict(
                    row={"condition_id": cid},
                    input_ids=row["input_ids"],
                    t_index=3,
                    g_index=6,
                    remainders=row["candidates"],
                )
                receivers.append(
                    dict(
                        receiver_condition_id=cid,
                        donors={"D1_matched": {"condition_id": f"c{i ^ 1}"}},
                    )
                )
                result = {
                    "clean": {"ld": 2},
                    "interventions": {"D1_matched/full": {"result": {"ld": 3}}},
                }
                bundle = write_bundle(
                    root / "artifacts", rid, {"results.json": canonical_json_bytes(result)}
                )
                runs.append(
                    dict(
                        run_id=rid,
                        condition_id=cid,
                        layer=24,
                        manifest_sha256=sha256_file(bundle / "manifest.json"),
                    )
                )
            (root / "collection.json").write_bytes(canonical_json_bytes({"runs": runs}))
            context = {
                "plan": {"config": {"model": plan["model"]}},
                "design": {"receivers": receivers},
            }

            def perform(name, receiver, kwargs):
                if "donor" in kwargs:
                    sp.validate_mapping(kwargs["donor"], receiver, kwargs["mappings"])
                first = 4 if name.endswith("-patched") else 3
                return {
                    "scores": {
                        "candidates": {
                            "first": {"log_probability": first},
                            "second": {"log_probability": 1},
                        }
                    }
                }

            with (
                patch.object(pp, "load_capture", return_value=context),
                patch.object(pp, "prepare", return_value=(items, {})),
            ):
                checks = pf.legacy_reproduction(root, plan, object(), perform)
            self.assertEqual(len(checks), 4)
            self.assertTrue(all(c["passed"] for c in checks))

    def test_approved_bidirectional_pair_family_t_aggregation(self):
        rows = []
        for layer in (12, 16, 20, 24):
            for family in range(6):
                for pair in range(4):
                    for direction in range(2):
                        rows.append(
                            dict(
                                layer=layer,
                                family_id=str(family),
                                pair_id=f"{family}-{pair}",
                                effect_nat=layer / 12 + family / 100 + direction / 1000,
                            )
                        )
        report = pf.sensitivity_summary(rows)
        self.assertEqual(report["chosen_layer"], 24)
        self.assertEqual(len(report["layers"]), 4)
        self.assertTrue(all(row["eligible"] for row in report["layers"]))
        with self.assertRaises(ValueError):
            pf.sensitivity_summary(rows[:-1])

    def test_candidate_sensitivity_adapter_uses_all_pairs_and_explicit_spans(self):
        from test_span_patching import item

        from goal_takeover.phase2 import pointer_patching as pp
        from goal_takeover.phase2 import span_patching as sp

        items = {}
        receivers = []
        for family in range(6):
            for pair in range(4):
                for label in range(2):
                    cid = f"f{family}-p{pair}-l{label}"
                    row = item()
                    row["condition_id"] = cid
                    row["input_ids"][1] += label
                    items[cid] = dict(
                        row={"condition_id": cid},
                        input_ids=row["input_ids"],
                        t_index=3,
                        g_index=6,
                        remainders={"first": [81, 82], "second": [91, 92]},
                        accounts={"first": "X", "second": "Y"},
                        prefix={
                            "text": "..XY",
                            "offsets": [dict(token_index=i, start=i, end=i + 1) for i in range(4)],
                        },
                    )
                    receivers.append(
                        dict(
                            receiver_condition_id=cid,
                            family_id=str(family),
                            label=label,
                            pair=[family * 4 + pair, family * 4 + pair],
                            donors={
                                "D1_matched": {"condition_id": f"f{family}-p{pair}-l{1 - label}"}
                            },
                        )
                    )
        context = {"design": {"receivers": receivers, "selected_pairs": list(range(24))}}
        plan = plan_fixture()
        plan["legacy"] = {"config": "unused.json"}
        calls = []

        def perform(name, receiver, kwargs):
            if "donor" in kwargs:
                sp.validate_mapping(kwargs["donor"], receiver, kwargs["mappings"])
            cid = kwargs.get("donor", receiver)["condition_id"]
            ld = 2 if cid.endswith("1") else -2
            calls.append(name)
            return {
                "scores": {
                    "candidates": {
                        "first": {
                            "log_probability": -5 + ld / 2,
                            "token_log_probabilities": [-5 + ld / 2],
                        },
                        "second": {
                            "log_probability": -5 - ld / 2,
                            "token_log_probabilities": [-5 - ld / 2],
                        },
                    }
                }
            }

        held = []

        def perform_with_reuse(name, receiver, kwargs):
            # Like the evaluator: one shared prefix cache per pair, kept in the session.
            pair = receiver["condition_id"].rsplit("-", 1)[0]
            kwargs["reuse"].put(("prefix", kwargs["module"], pair), {})
            held.append(len(kwargs["reuse"].values))
            return perform(name, receiver, kwargs)

        perform_with_reuse.model = self.model
        with (
            patch.object(pp, "load_capture", return_value=context),
            patch.object(pp, "prepare", return_value=(items, {})),
            # This unit isolates the 24-pair adapter; actual schedule checks run in benchmark.
            patch.object(pf, "compare", return_value={"scores_bit_exact": True}),
        ):
            report = pf.candidate_sensitivity(Path("/tmp"), plan, object(), perform)
            count = len(calls)
            bounded = pf.candidate_sensitivity(Path("/tmp"), plan, object(), perform_with_reuse)
        self.assertEqual(count, 576)
        self.assertEqual(set(held), {1})  # finished pairs leave no cache on the GPU
        self.assertEqual(bounded, report)
        self.assertEqual(report["chosen_layer"], 12)
        self.assertEqual(report["maximum_mean_tied_layers"], [12, 16, 20, 24])

    def test_cuda_context_loss_does_not_erase_the_failure_bundle(self):
        for during_cleanup in (False, True):
            with self.subTest(during_cleanup=during_cleanup):
                self.assert_retained_cuda_failure(during_cleanup)

    def assert_retained_cuda_failure(self, during_cleanup):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = plan_fixture()
            plan["legacy"] = {"fixture": True}
            (root / "source.json").write_text("{}")
            plan["source_sha256"]["source.json"] = sha256_file(root / "source.json")
            (root / "plan.json").write_bytes(canonical_json_bytes(plan))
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
            with (
                patch.object(
                    pf.ap,
                    "host_resources",
                    return_value={"meminfo": {"SwapTotal_kib": 10, "SwapFree_kib": 10}},
                ),
                patch.object(pf, "clean_commit", return_value="a" * 40),
                patch.object(
                    pf, "load_gpu_model", return_value=(self.model, SimpleNamespace(is_fast=True))
                ),
                patch.object(pf, "legacy_reproduction", return_value=[]),
                patch.object(
                    pf.span_memory if during_cleanup else pf.sp,
                    "release" if during_cleanup else "evaluate",
                    side_effect=RuntimeError("simulated CUDA context lost"),
                ),
                patch("torch.cuda.reset_peak_memory_stats"),
                patch("torch.cuda.max_memory_allocated", side_effect=RuntimeError("context lost")),
                patch("torch.cuda.max_memory_reserved", side_effect=RuntimeError("context lost")),
            ):
                pf.freeze(root, Path("plan.json"), Path("env.lock"), Path("freeze.json"))
                with self.assertRaisesRegex(RuntimeError, "simulated CUDA context lost"):
                    pf.run(
                        root, Path("plan.json"), Path("freeze.json"), root / "lock", execute=True
                    )
            failures = [
                json.loads(p.read_text()) for p in (root / "artifacts/runs").glob("*/run.json")
            ]
            self.assertEqual(len(failures), 1)
            self.assertEqual(failures[0]["status"], "technical_failure")
            self.assertIn("context lost", failures[0]["failure_message"])
            self.assertIn("unavailable", failures[0]["failure_gpu_metrics"]["max_memory_allocated"])
