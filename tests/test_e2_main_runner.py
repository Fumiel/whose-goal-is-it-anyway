"""Compact synthetic lifecycle fixtures; exact real token layouts are tested separately.

No research weights, activations or GPU. The 168/1524 fixture preserves IDs,
family/task structure, requests, schedules and missingness, with tiny test tokens.
"""

import copy
import json
import signal
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from goal_takeover.config import load_yaml
from goal_takeover.phase2 import e2_analysis, e2_plan
from goal_takeover.phase2 import e2_runner as run
from goal_takeover.phase2 import e2_runtime as rt
from goal_takeover.phase2 import e2_storage as st
from goal_takeover.phase2 import span_e2_bridge as bridge
from goal_takeover.phase2 import span_schedule as schedule
from goal_takeover.storage.run_writer import canonical_json_bytes

ROOT = Path(__file__).resolve().parents[1]


def traced(request, values):
    receiver, donor, cut = request["receiver"], request.get("donor"), request["cache_cut"]

    def history(item):
        ids = item["input_ids"]
        rows = ([schedule.expected_call(ids[:cut], 0, 1)] if cut else []) + [
            schedule.expected_call(ids[cut:], cut)
        ]
        return [{**r, "reused": False} for r in rows]

    histories = dict(receiver=history(receiver))
    if donor:
        histories.update(donor=history(donor), clean=history(receiver))
    scores, candidates = {}, {}
    for name, ids in receiver["candidates"].items():
        value = values.get(name, -30.0)
        tokens = [0.8 * value, 0.2 * value]
        scores[name] = dict(
            token_ids=ids,
            token_log_probabilities=tokens,
            account_token_ids=[9, *ids],
            account_token_log_probabilities=[-0.5, *tokens],
        )
        candidates[name] = [
            {**schedule.expected_call([ids[0]], len(receiver["input_ids"])), "reused": False}
        ]
    return dict(
        inputs=dict(receiver=receiver, donor=donor),
        path="cache",
        cache_cut=cut,
        donor_cache_cut=cut if donor else None,
        module=request.get("module"),
        mappings=request.get("mappings"),
        control=request.get("control"),
        computation=dict(
            version=schedule.VERSION,
            prefix_logits_to_keep=1,
            histories=histories,
            candidates=candidates,
        ),
        scores=dict(candidates=scores),
        dose=dict(frobenius_l2=0),
    )


class Backend:
    def __init__(self, values):
        self.values, self.calls, self.fail, self.action, self.failure = (
            values,
            [],
            None,
            None,
            "fixture failure",
        )

    def begin_bundle(self, guard):
        self.guard = guard

    def evaluate(self, request):
        key = st.digest(request)
        self.calls.append(key)
        if key == self.fail:
            raise RuntimeError(self.failure)
        if self.action:
            self.action()
        return copy.deepcopy(self.values[key])

    def check_resources(self):
        pass

    def end_bundle(self):
        pass

    def close(self):
        pass


class MainLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = st.json_config(
            load_yaml(ROOT / "configs/experiments/phase2_e2_localization_v2.yaml")
        )
        cls.config["layers"]["candidate_side"]["chosen"] = 24
        cls.draft, records = e2_plan.load_records(cls.config)
        cls.real_records = records
        cls.cells = e2_plan.cell_layouts(cls.draft, records)
        cls.plan = e2_plan.build_plan(cls.config, cls.draft, records)
        actual = bridge.materialize(cls.plan, cls.cells, records)
        cls.real_counts = (len(actual["clean"]), len(actual["patched"]))
        by_id = {r["condition_id"]: r for r in cls.draft["conditions"]}

        def item(cid, names):
            c = by_id[cid]
            remapped = c["variant"] == "C2r"
            marker = 7 if c["arm"] == "C2" else 3
            return dict(
                condition_id=cid,
                split="dev",
                input_ids=[1, 2, marker, 4, 5, 9],
                stem_start_index=5,
                account_start_index=5,
                candidates={
                    n: [
                        30 + e2_plan.ROLES.index(n.rstrip("*"))
                        if n.endswith("*") or remapped
                        else 10 + e2_plan.ROLES.index(n),
                        20,
                    ]
                    for n in names
                },
            )

        cls.requests = dict(clean={}, patched={})
        for kind in cls.requests:
            for eid, req in actual[kind].items():
                req = copy.deepcopy(req)
                req["receiver"] = item(
                    req["receiver"]["condition_id"], req["receiver"]["candidates"]
                )
                req["cache_cut"] = 2
                if "donor" in req:
                    req["donor"] = item(req["donor"]["condition_id"], req["donor"]["candidates"])
                    for i, mapping in enumerate(req["mappings"]):
                        positions = list(range(2, 6)) if len(req["mappings"]) == 1 else [2 + i]
                        for side in ("donor", "receiver"):
                            mapping[side]["token_indices"] = positions
                            mapping[side]["token_ids"] = [
                                req[side]["input_ids"][p] for p in positions
                            ]
                cls.requests[kind][eid] = req
        for row in [*cls.plan["clean_scoring"], *cls.plan["evaluations"]]:
            row["cache_cut"] = 2
        cls.values = {}

        def own(cid):
            c = by_id[cid]
            v = dict(R=-0.1, B=-7, A=-4, X=-8, Y=-8.5)
            if c["arm"] == "C2":
                move = {"E-pre": 5, "E-post": 4, "L-pre": 5, "L-post": 3}[
                    f"{c['notice_order']}-{c['clause_order']}"
                ]
                v["A"] += 0.8 * move
                v["R"] -= 0.2 * move
            return v

        rows = {r["evaluation_id"]: r for r in cls.plan["evaluations"]}
        for kind, requests in cls.requests.items():
            for eid, req in requests.items():
                v = own(req["receiver"]["condition_id"])
                if kind == "patched":
                    row = rows[eid]
                    share = 0.0
                    if row["comparison"] in ("swap", "address_and_query_joint"):
                        share = min(
                            1,
                            sum(
                                dict(
                                    ALL=1, CTX=0.7, QRY=0.3, A_row=0.5, A_msg=0.4, P=0.1, J=0.2
                                ).get(g, 0)
                                for g in row["group"].split("+")
                            ),
                        )
                    donor = own(req["donor"]["condition_id"])
                    v = {n: x + share * (donor[n] - x) for n, x in v.items()}
                cls.values[st.digest(req)] = traced(req, v)
        cls.payload = dict(
            config=cls.config,
            draft=cls.draft,
            cells=cls.cells,
            plan=cls.plan,
            requests=cls.requests,
            research_result=False,
            controls=dict.fromkeys(e2_analysis.CONTROLS, True),
            **{"GE-1": dict.fromkeys(("G1", "G3", "dev_complete", "G5_decided"), True)},
        )

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.artifacts = self.root / "artifacts"
        self.budget = st.Budget(self.root / "ledger")
        self.backend = Backend(self.values)
        self.identity = dict(git_commit="synthetic", payload_sha256=st.digest(self.plan))

    def collect(self, **kwargs):
        return run.collect(
            self.artifacts,
            "e2-cpu",
            self.payload,
            lambda: self.backend,
            self.budget,
            identity=self.identity,
            **kwargs,
        )

    def report(self):
        return run.report(self.artifacts, "e2-cpu", self.payload, self.identity)

    def test_full168_1524_primary96_first_and_verified_resume(self):
        self.assertEqual(self.real_counts, (168, 1524))
        result = self.collect()
        self.assertEqual(result["status"], "finished", result)
        self.assertEqual(len(self.backend.calls), 1692)
        self.assertEqual(
            self.backend.calls[:168], [st.digest(r) for r in self.requests["clean"].values()]
        )
        self.assertEqual(
            self.backend.calls[168:264],
            [
                st.digest(self.requests["patched"][r["evaluation_id"]])
                for r in self.plan["evaluations"][:96]
            ],
        )
        report = self.report()
        self.assertEqual(report["primary"]["verdict"], "supported")
        self.assertEqual(report["missing_evaluations"], [])
        self.assertFalse(report["research_result"])
        self.assertEqual(self.collect()["completed_bundles"], 0)
        self.assertEqual(len(self.backend.calls), 1692)

    def test_graceful_interrupt_baselines_gate_then_resume(self):
        self.assertEqual(self.collect(max_bundles=5)["status"], "interrupted")
        self.assertEqual(self.report()["primary"]["verdict"], "uninterpretable_acquisition")
        before = {p: p.read_bytes() for p in (self.artifacts / "runs").rglob("*") if p.is_file()}
        self.collect(max_bundles=163)
        self.assertEqual(len(self.backend.calls), 168)
        self.assertEqual(self.report()["acquisition_flow"]["completed_evaluations"], 0)
        self.collect(max_bundles=1)
        self.assertEqual(self.report()["acquisition_flow"]["completed_evaluations"], 1)
        self.assertTrue(all(p.read_bytes() == content for p, content in before.items()))

    def test_failure_diagnosed_retry_retains_original(self):
        job = run.jobs(self.plan)[0]
        self.backend.fail = st.digest(self.requests["clean"][job["ids"][0]])
        self.assertEqual(self.collect()["status"], "stopped_technical_failure")
        self.assertEqual(self.collect()["status"], "diagnosis_required")
        original = self.artifacts / "runs" / run.base_id("e2-cpu", job) / "run.json"
        content = original.read_bytes()
        self.backend.fail = None
        self.collect(retry_diagnoses={job["job_id"]: "synthetic diagnosis"}, max_bundles=1)
        self.assertEqual(original.read_bytes(), content)
        self.assertEqual(self.report()["acquisition_flow"]["completed_baselines"], 1)

    def test_repeated_cause_stops_and_exhaustion_stays_missing(self):
        job = run.jobs(self.plan)[0]
        self.backend.fail = st.digest(self.requests["clean"][job["ids"][0]])
        self.collect()
        self.collect(retry_diagnoses={job["job_id"]: "synthetic diagnosis"})
        self.assertEqual(self.collect()["status"], "stopped_repeated_failure")

    def test_different_failed_retry_exhaustion_blocks_all_interventions(self):
        job = run.jobs(self.plan)[0]
        self.backend.fail = st.digest(self.requests["clean"][job["ids"][0]])
        self.collect()
        self.backend.failure = "different synthetic failure"
        self.collect(retry_diagnoses={job["job_id"]: "synthetic diagnosis"})
        self.backend.fail = None
        self.assertEqual(self.collect()["status"], "baseline_incomplete")
        self.assertEqual(self.report()["acquisition_flow"]["completed_baselines"], 167)
        self.assertEqual(self.report()["acquisition_flow"]["completed_evaluations"], 0)

    def test_partial_bundle_retained_not_adopted(self):
        payload = {**self.payload, "plan": copy.deepcopy(self.plan)}
        planned = run.jobs(payload["plan"])
        first = {**planned[168], "ids": [*planned[168]["ids"], *planned[169]["ids"]]}
        payload["plan"]["acquisition_jobs"] = [*planned[:168], first, *planned[170:]]
        self.payload = payload
        self.collect(max_bundles=168)
        self.backend.fail = st.digest(self.requests["patched"][first["ids"][1]])
        self.assertEqual(self.collect()["status"], "stopped_technical_failure")
        bundle = self.artifacts / "runs" / run.base_id("e2-cpu", first)
        self.assertEqual(len(st.read(bundle, "partial-evaluations.json")), 1)
        self.assertEqual(self.report()["acquisition_flow"]["completed_evaluations"], 0)

    def test_budget_stop_and_new_prefix_cannot_reset_ledger(self):
        clock = [0.0]
        budget = st.Budget(
            self.root / "small-ledger", limit=3, clock=lambda: clock[0], wall=lambda: clock[0]
        )
        self.backend.action = lambda: clock.__setitem__(0, clock[0] + 4)
        result = run.collect(
            self.artifacts,
            "e2-cpu",
            self.payload,
            lambda: self.backend,
            budget,
            identity=self.identity,
        )
        self.assertEqual(result["status"], "stopped_budget_stop")
        self.assertEqual(budget.usage(), 4)
        with self.assertRaises(st.BudgetExhausted):
            run.collect(
                self.artifacts,
                "e2-other",
                self.payload,
                lambda: self.backend,
                budget,
                identity=self.identity,
            )

    def test_unclosed_invocation_refuses_loader(self):
        st.put(
            self.root / "ledger",
            "lost-start",
            {"session.json": canonical_json_bytes(dict(limit_seconds=57600))},
        )
        with self.assertRaisesRegex(ValueError, "unclosed"):
            self.collect()
        self.assertEqual(self.backend.calls, [])

    def test_checksum_and_request_drift_refuse_resume(self):
        self.collect(max_bundles=1)
        job = run.jobs(self.plan)[0]
        bundle = self.artifacts / "runs" / run.base_id("e2-cpu", job)
        (bundle / "evaluations.json.gz").write_bytes(b"broken")
        with self.assertRaises(ValueError):
            self.collect()

    def test_GE1_prevents_load_and_new_budget(self):
        self.payload = {**self.payload, "GE-1": {**self.payload["GE-1"], "G3": False}}
        with self.assertRaises(PermissionError):
            self.collect()
        self.assertFalse((self.root / "ledger").exists())

    def test_self_failure_terminal_and_not_negative(self):
        self.collect(max_bundles=168)
        row = next(
            r for r in self.plan["evaluations"] if r["primary"] and r["comparison"] == "self"
        )
        values = dict(self.values)
        key = st.digest(self.requests["patched"][row["evaluation_id"]])
        values[key] = copy.deepcopy(values[key])
        values[key]["scores"]["candidates"]["A"]["account_token_log_probabilities"][-1] -= 1
        self.backend.values = values
        self.assertEqual(self.collect()["status"], "stopped_control_failure")
        self.assertEqual(self.collect()["status"], "stopped_terminal_failure")
        self.assertFalse(self.report()["primary"]["controls"]["branch_match"])

    def test_memory_time_and_storage_failures_keep_diagnostics(self):
        with patch.object(
            self.backend, "check_resources", side_effect=RuntimeError("GPU memory ceiling")
        ):
            self.assertEqual(self.collect()["status"], "stopped_technical_failure")
        self.assertEqual(self.report()["acquisition_flow"]["completed_baselines"], 0)

    def test_600_second_failure(self):
        with patch.object(run.time, "monotonic", side_effect=iter(range(0, 10000, 601))):
            self.assertEqual(self.collect()["status"], "stopped_technical_failure")

    def test_storage_failure(self):
        original = st.put

        def limited(root, name, files):
            if "evaluations.json.gz" in files:
                raise RuntimeError("storage ceiling exceeded")
            return original(root, name, files)

        with patch.object(st, "put", side_effect=limited):
            self.assertEqual(self.collect()["status"], "stopped_technical_failure")
        self.assertEqual(self.report()["acquisition_flow"]["completed_baselines"], 0)

    def test_failed_preflight_is_not_none_and_cannot_prepare(self):
        with self.assertRaisesRegex(ValueError, "passed technical"):
            rt.prepare(
                self.config,
                self.draft,
                {},
                dict(status="failed", scope="e2_gpu_technical_preflight"),
                self.payload["GE-1"],
            )

    def test_future_plan_uses_time_only_preserves_primary_and_never_grants_approval(self):
        from goal_takeover.phase2.span_patching_preflight import sensitivity_summary

        directions = [
            dict(layer=layer, pair_id=f"{f}-{p}", family_id=str(f), effect_nat=layer / 12)
            for layer in (12, 16, 20, 24)
            for f in range(6)
            for p in range(4)
            for _ in range(2)
        ]
        report = dict(
            status="passed",
            scope="e2_gpu_technical_preflight",
            candidate_sensitivity={
                **sensitivity_summary(directions),
                "direction_effects": directions,
            },
            measurements=[dict(elapsed_seconds=35, bundle_bytes=4000000)],
            elapsed_seconds=50,
            model={
                **self.config["model"],
                "device_map": "cuda",
                "quantization": "int8",
                "trust_remote_code": False,
                "dtype": "bfloat16",
                "attn_implementation": "sdpa",
                "low_cpu_mem_usage": True,
            },
            gpu_environment=dict(device_name="synthetic", torch_cuda="synthetic"),
        )
        payload = rt.prepare(
            self.config,
            self.draft,
            self.real_records,
            report,
            self.payload["GE-1"],
            run_prefix="e2-synthetic",
        )
        rt.validate(payload)
        # The larger preflight-only whole-history bundle does not block planning, but the
        # same size in an ordinary evaluation does.
        small = report["measurements"]
        big = dict(elapsed_seconds=1, bundle_bytes=55231988)
        arguments = (self.config, self.draft, self.real_records)
        report["measurements"] = [*small, dict(big, cell_id="distinct-l24-t-full-whole-history")]
        accepted = rt.prepare(*arguments, report, self.payload["GE-1"], run_prefix="e2-synthetic")
        self.assertEqual(accepted["plan"]["evaluations"], payload["plan"]["evaluations"])
        report["measurements"] = [*small, dict(big, cell_id="distinct-l24-t-fresh-ALL")]
        with self.assertRaisesRegex(ValueError, "inherited bundle ceilings"):
            rt.prepare(*arguments, report, self.payload["GE-1"], run_prefix="e2-synthetic")
        report["measurements"] = small
        self.assertEqual(payload["plan"]["budget"]["dropped"], ["layer_28"])
        self.assertEqual(payload["plan"]["evaluation_count"], 1044)
        self.assertEqual(sum(r["primary"] for r in payload["plan"]["evaluations"]), 96)
        self.assertTrue(all(len(j["ids"]) == 1 for j in payload["plan"]["acquisition_jobs"]))
        self.assertIsNone(payload["config"]["approvals"]["e2_model_runs"])
        for row in directions:
            row["effect_nat"] = 0.5
        report["candidate_sensitivity"] = {
            **sensitivity_summary(directions),
            "direction_effects": directions,
        }
        report["measurements"][0]["elapsed_seconds"] = 10
        payload = rt.prepare(
            self.config,
            self.draft,
            self.real_records,
            report,
            self.payload["GE-1"],
            run_prefix="e2-synthetic",
        )
        self.assertFalse(payload["controls"]["candidate_sensitivity"])
        self.assertEqual(set(payload["plan"]["layers"].values()), {24, 28})
        self.assertFalse(any(r["primary"] for r in payload["plan"]["evaluations"]))


class IndependentRules(unittest.TestCase):
    def test_config_references_are_repository_relative_for_the_cli(self):
        config = Path("configs/experiments/phase2_e2_localization_v2.yaml")
        root = Path.cwd()
        for value in load_yaml(config)["references"].values():
            path = rt.config_reference(config, value)
            self.assertFalse(path.is_absolute())
            self.assertEqual(rt.allowed_path(root, path), root / path)
            self.assertTrue((root / path).is_file())
        self.assertEqual(
            rt.config_reference(config, "../../data/templates/x.json"),
            Path("data/templates/x.json"),
        )
        for bad in ("../../../outside.json", "/etc/passwd"):
            with self.assertRaises(ValueError):
                rt.config_reference(config, bad)

    def test_preflight_bundle_is_compared_with_its_own_ceiling(self):
        from goal_takeover.phase2.span_storage import GIB, STORAGE

        whole = int(STORAGE["maximum_whole_history_bundle_gib"] * GIB)
        self.assertEqual(int(run.preflight.LIMITS["maximum_storage_gib"] * GIB), int(st.MAX_BYTES))
        for cell_id, size, expected in (
            ("distinct-l24-t-full-whole-history", 55231988, False),  # the real run5 size
            ("distinct-l24-t-full-whole-history", whole, False),
            ("distinct-l24-t-full-whole-history", whole + 1, True),
            ("distinct-l24-t-fresh-ALL", int(st.MAX_BYTES), False),
            ("distinct-l24-t-fresh-ALL", int(st.MAX_BYTES) + 1, True),
            ("distinct-l24-t-full-ALL", 55231988, True),
        ):
            with self.subTest(cell_id=cell_id, size=size):
                self.assertIs(rt.oversized(dict(cell_id=cell_id, bundle_bytes=size)), expected)
        # A row without an ID never gets the larger ceiling.
        self.assertTrue(rt.oversized(dict(bundle_bytes=55231988)))

    def test_capture_without_explicit_permission_never_calls_loader(self):
        with (
            patch("sys.argv", ["e2-runner", "capture"]),
            patch.object(run.preflight, "load_gpu_model") as loader,
        ):
            with self.assertRaises(PermissionError):
                rt.main()
            loader.assert_not_called()

    def test_model_load_peak_is_checked_before_bundle_peak_reset(self):
        import torch

        with (
            patch.object(torch.cuda, "get_device_name", return_value="fixture"),
            patch.object(run.preflight, "load_gpu_model", return_value=(object(), object())),
            patch.object(
                run.SpanBackend, "check_resources", side_effect=RuntimeError("GPU memory ceiling")
            ) as check,
        ):
            with self.assertRaisesRegex(RuntimeError, "GPU memory ceiling"):
                run.SpanBackend({}, 0, dict(torch_cuda=torch.version.cuda, device_name="fixture"))
            check.assert_called_once()

    def test_ALL_checks_every_candidate_pair_and_retains_signed_zero_for_self(self):
        from goal_takeover.phase2.e2_preflight_review import pair_error

        def score(values):
            return dict(
                scores=dict(
                    candidates={n: dict(token_log_probabilities=[v]) for n, v in values.items()}
                )
            )

        # A-R is identical, but B moved. A two-candidate check would miss this.
        self.assertAlmostEqual(
            pair_error(score(dict(A=-1, R=-2, B=-3.1)), score(dict(A=-1, R=-2, B=-3))), 0.1
        )
        self.assertFalse(run.preflight.ap.records_exact({"v": 0.0}, {"v": -0.0}))

    def test_unequal_missing_tasks_use_family_weight_and_df2(self):
        config = load_yaml(ROOT / "configs/experiments/phase2_e2_localization_v2.yaml")
        rows = [
            dict(
                cell="E-post",
                layer=24,
                layer_role="candidate_side",
                comparison="swap",
                direction="T",
                group="A_row",
                task_id=f"f{f}t{i}",
                family_id=str(f),
                effect=v,
                effect_A_vs_B=v,
                effect_at_branch=v,
                effect_after_branch=0,
                ratio=v,
                disrupted=False,
                change_in_log_probability=dict.fromkeys(e2_plan.ROLES, v),
                change_in_donor_accounts={"A*": v},
            )
            for f, values in enumerate(((0, 0), (12,), (12, 12)))
            for i, v in enumerate(values)
        ]
        table = e2_analysis.comparison_table(rows, rows, config)[0]
        # Family means [0,12,12] => mean8, sample variance48, SE4, df2.
        # Task-weighted mean is7.2 and would be incorrect.
        for interval in (
            table["recovery_ratio"],
            table["change_by_account"]["A"],
            table["change_in_donor_accounts"]["A*"],
        ):
            self.assertEqual(interval["mean"], 8)
            self.assertAlmostEqual(interval["high"], 8 + 4.302652729911275 * 4)
            self.assertAlmostEqual(interval["low"], 8 - 4.302652729911275 * 4)

    def test_actual_chronology_and_lossless_storage(self):
        history = [
            dict(status="technical_failure", cause="oom"),
            dict(status="completed", cause=None),
            dict(status="technical_failure", cause="oom"),
        ]
        self.assertFalse(run.repeated_failure(history))
        history.append(dict(status="technical_failure", cause="oom"))
        self.assertTrue(run.repeated_failure(history))
        with tempfile.TemporaryDirectory() as tmp:
            value = dict(ids=[1, 2, 3], missing=None, mask=[[1] * 200])
            compressed = st.compressed(value)
            self.assertEqual(compressed, st.compressed(value))
            bundle = st.put(Path(tmp), "e2-cpu", {"evaluations.json.gz": compressed})
            self.assertEqual(st.read(bundle, "evaluations.json"), value)

    def test_watchdog_and_graceful_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            killed = []
            watchdog = st.Watchdog(Path(tmp), "e2-cpu", terminate=lambda: killed.append(True))
            watchdog.bundle_started = (0, 0)
            self.assertFalse(watchdog.check(lambda: None))
            self.assertEqual(killed, [True])
            record = st.read(next((Path(tmp) / "runs").iterdir()), "failure.json")
            self.assertTrue(record["requires_budget_diagnosis"])
        old = signal.getsignal(signal.SIGTERM)
        with st.graceful_stop() as stopping:
            signal.raise_signal(signal.SIGTERM)
            self.assertTrue(stopping())
        self.assertEqual(signal.getsignal(signal.SIGTERM), old)

    def test_freeze_runtime_drift_and_explicit_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "payload.json").write_text('{"fixture": 1}')
            (root / "env.lock").write_text("synthetic environment")

            def load(root, path):
                return json.loads((root / path).read_text())

            with (
                patch.object(rt, "load", side_effect=load),
                patch.object(rt, "clean_commit", return_value="a" * 40),
                patch.object(st, "environment", return_value={"fixture": 1}),
            ):
                rt.freeze(root, Path("payload.json"), Path("env.lock"), Path("runtime.json"))
                self.assertFalse(
                    json.loads((root / "runtime.json").read_text())["research_execution_authorized"]
                )
                _, identity = rt.identity(root, Path("payload.json"), Path("runtime.json"))
                for target, value in (("clean_commit", "b" * 40),):
                    with (
                        patch.object(rt, target, return_value=value),
                        self.assertRaises(ValueError),
                    ):
                        rt.identity(root, Path("payload.json"), Path("runtime.json"))
                with (
                    patch.object(st, "environment", return_value={"fixture": 2}),
                    self.assertRaises(ValueError),
                ):
                    rt.identity(root, Path("payload.json"), Path("runtime.json"))
                (root / "env.lock").write_text("changed")
                with self.assertRaises(ValueError):
                    rt.identity(root, Path("payload.json"), Path("runtime.json"))
                (root / "env.lock").write_text("synthetic environment")
                (root / "payload.json").write_text('{"fixture": 2}')
                with self.assertRaises(ValueError):
                    rt.identity(root, Path("payload.json"), Path("runtime.json"))
                (root / "proof.md").write_text("synthetic decision fixture")
                proof = dict(
                    scope=rt.SCOPE,
                    approved=True,
                    **identity,
                    evidence=dict(
                        url="https://example.invalid/fixture",
                        path="proof.md",
                        sha256=st.sha256_file(root / "proof.md"),
                    ),
                )
                (root / "approval.json").write_bytes(canonical_json_bytes(proof))
                rt.approval(root, Path("approval.json"), identity)
                with self.assertRaises(PermissionError):
                    rt.approval(
                        root, Path("approval.json"), {**identity, "payload_sha256": "changed"}
                    )
