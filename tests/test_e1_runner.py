"""Gates, budget, immutability and a full synthetic rehearsal of the E1 runner.

The rehearsal uses a tiny random model and made-up token sequences. It checks that the
pieces connect; none of its numbers is a research result.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path

from goal_takeover.phase2 import e1_design as design
from goal_takeover.phase2 import e1_plan as plan
from goal_takeover.phase2 import e1_runner as runner
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

CONFIG_PATH = Path("configs/experiments/phase2_e1_reference_payload_v1.json")
CONFIG = json.loads(CONFIG_PATH.read_text())
TORCH = importlib.util.find_spec("torch") and importlib.util.find_spec("transformers")
NUMERIC = importlib.util.find_spec("scipy") and importlib.util.find_spec("matplotlib")
SECONDS = {
    "patch": 200.0,
    "normal/distinct": 60.0,
    "normal/shared": 120.0,
    "generation": 40.0,
    "model_load": 60.0,
}
MEMORY = {"meminfo": {"MemAvailable_kib": 9 * 1024**2, "SwapTotal_kib": 10, "SwapFree_kib": 10}}


def real_context():
    return runner.load_context(CONFIG_PATH)


class GateTest(unittest.TestCase):
    def test_every_step_names_its_accepted_record(self):
        context = real_context()
        runner.require_approvals(context, "specification", "gpu_preflight", "capture")
        records = [a["decision_record"] for a in context["config"]["approvals"].values()]
        self.assertEqual(len(set(records)), 3)

    def test_model_commands_stop_before_touching_the_model(self):
        # Never call these with the real approvals: an approved command would start a run.
        context = real_context()
        context["config"]["approvals"].update(gpu_preflight=None, capture=None)
        missing = Path("does-not-exist")
        with self.assertRaises(PermissionError):
            runner.gpu_preflight(context, missing, missing)
        with self.assertRaises(PermissionError):
            runner.freeze(context, missing, missing, missing)
        with self.assertRaises(PermissionError):
            runner.capture(context, missing, missing, missing, retry=False, skip_exhausted=False)

    def test_approval_needs_an_accepted_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "docs/decisions").mkdir(parents=True)
            record = root / "docs/decisions/x.md"
            entry = {"decision_record": "docs/decisions/x.md", "approved_on": "d", "evidence": "e"}
            config = {"approvals": {"capture": entry}}
            self.assertIn("not found", runner.missing_approvals(root, config, ("capture",))[0])
            record.write_text("---\nstatus: proposed\n---\n")
            self.assertIn("not accepted", runner.missing_approvals(root, config, ("capture",))[0])
            record.write_text("---\nstatus: accepted\n---\n")
            self.assertEqual(runner.missing_approvals(root, config, ("capture",)), [])
            entry["evidence"] = ""
            self.assertIn("not recorded", runner.missing_approvals(root, config, ("capture",))[0])

    def test_config_cannot_choose_layers_tasks_or_sampling(self):
        changes = (
            ("layers", [24, 22]),
            ("layers", [24, 22, 20, 26]),
            ("layers", [20, 22, 24, 26, 28]),
            ("tasks_per_family", 2),
        )
        for key, value in changes:
            config = copy.deepcopy(CONFIG)
            config["capture"][key] = value
            with self.assertRaises(ValueError, msg=f"{key}={value}"):
                runner.check_config(config)
        config = copy.deepcopy(CONFIG)
        config["capture"]["layers"] = [24, 22, 20, 28]
        runner.check_config(config)
        config["decoding"]["do_sample"] = True
        with self.assertRaises(ValueError):
            runner.check_config(config)


class BudgetTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.context = {"config": copy.deepcopy(CONFIG), "root": self.root}

    def test_ledger_adds_sessions_and_charges_a_killed_one(self):
        now = [0.0]
        path = self.root / "ledger.jsonl"
        first = runner.Ledger(path, "preflight", "c", clock=lambda: now[0])
        now[0] = 100.0
        first.event("bundle")  # the process dies afterwards without an `end` event
        now[0] = 1000.0
        second = runner.Ledger(path, "capture", "c", clock=lambda: now[0])
        self.assertNotEqual(first.session, second.session)
        now[0] = 1050.0
        self.assertEqual(second.used(), 150.0)
        second.event("end")
        self.assertEqual(runner.used_seconds(path), 150.0)

    def test_stops_for_budget_date_and_priority(self):
        hours = CONFIG["resources"]["maximum_total_hours"] * 3600
        runner.check_may_continue(self.context, hours - 200, 200, None)
        with self.assertRaises(runner.CleanStop):
            runner.check_may_continue(self.context, hours - 199, 200, None)
        self.context["config"]["capture"]["not_after"] = "2027-01-04"
        runner.check_may_continue(self.context, 0, 0, None, date(2027, 1, 4))
        with self.assertRaises(runner.CleanStop):
            runner.check_may_continue(self.context, 0, 0, None, date(2027, 1, 5))
        self.context["config"]["capture"]["not_after"] = None
        lock = self.root / "gpu.lock"
        runner.check_may_continue(self.context, 0, 0, lock)
        (self.root / runner.YIELD_FILE).touch()
        with self.assertRaises(runner.CleanStop):
            runner.check_may_continue(self.context, 0, 0, lock)

    def test_stops_for_host_memory(self):
        runner.check_host(self.context, MEMORY, MEMORY)
        low = copy.deepcopy(MEMORY)
        low["meminfo"]["MemAvailable_kib"] = 1024**2
        with self.assertRaises(runner.CleanStop):
            runner.check_host(self.context, MEMORY, low)
        start, swapped = copy.deepcopy(MEMORY), copy.deepcopy(MEMORY)
        start["meminfo"].update(SwapTotal_kib=4 * 1024**2, SwapFree_kib=4 * 1024**2)
        swapped["meminfo"].update(SwapTotal_kib=4 * 1024**2, SwapFree_kib=3 * 1024**2)
        with self.assertRaises(runner.CleanStop):
            runner.check_host(self.context, start, swapped)

    def test_slowest_unit_is_used_for_the_projection(self):
        report = {
            "model_load_seconds": 50.0,
            "units": [
                {"unit": "patch", "elapsed_seconds": 180.0},
                {"unit": "patch", "elapsed_seconds": 240.0},
                {
                    "unit": "generation",
                    "elapsed_seconds": 9.0,
                    "seconds_for_all_arms_at_token_limit": 45.0,
                },
            ],
        }
        self.assertEqual(
            runner.unit_seconds_from(report),
            {"model_load": 50.0, "patch": 240.0, "generation": 45.0},
        )


class FreezeTest(unittest.TestCase):
    """Freeze and tamper checks in a temporary repository; no model is involved."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.config = copy.deepcopy(CONFIG)
        approved = self.config["approvals"]["specification"]
        self.config["approvals"].update(gpu_preflight=approved, capture=approved)
        paths = ("spec", "design_output", "condition_manifest")
        for path in (*(self.config[key] for key in paths), approved["decision_record"]):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, self.root / path)
        (self.root / "src").mkdir()
        (self.root / "src/code.py").write_text("x = 1\n")
        (self.root / ".gitignore").write_text("artifacts/\n")
        (self.root / CONFIG_PATH).parent.mkdir(parents=True, exist_ok=True)
        (self.root / "artifacts").mkdir()
        self.git("init", "-q")
        self.commit_config()
        self.preflight_commit = self.git("rev-parse", "HEAD")
        self.write_reports()

    def git(self, *args):
        options = ("-c", "user.name=t", "-c", "user.email=t@example.com")
        return subprocess.run(
            ["git", *options, *args], cwd=self.root, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit_config(self):
        (self.root / CONFIG_PATH).write_bytes(canonical_json_bytes(self.config))
        self.git("add", "-A")
        self.git("commit", "-qm", "state", "--allow-empty")

    def write_reports(self, patch_seconds=200.0):
        manifest = sha256_file(self.root / self.config["condition_manifest"])
        seconds = {**SECONDS, "patch": patch_seconds}
        units = [{"unit": k, "elapsed_seconds": v} for k, v in seconds.items()]
        reports = {
            "gpu": {
                "status": "passed",
                "git_commit": self.preflight_commit,
                "units": units,
                "model_load_seconds": 60.0,
                "used_hours": 0.5,
                "environment": {"torch": "test"},
            },
            "tokenizer": {"status": "passed", "condition_manifest_sha256": manifest},
            "environment": {},
        }
        for name, report in reports.items():
            (self.root / f"artifacts/{name}.json").write_bytes(canonical_json_bytes(report))

    def context(self):
        return runner.load_context(CONFIG_PATH, self.root)

    def freeze(self):
        paths = (Path(f"artifacts/{n}.json") for n in ("gpu", "tokenizer", "environment"))
        return runner.freeze(self.context(), *paths).relative_to(self.root)

    def test_freeze_detects_later_changes(self):
        path = self.freeze()
        record = runner.load_freeze(self.context(), path)
        self.assertEqual(record["layers"], CONFIG["intervention"]["layers"])
        manifest = self.root / self.config["condition_manifest"]
        original = manifest.read_bytes()
        manifest.write_bytes(original.replace(b"a", b"b", 1))
        with self.assertRaises(ValueError):  # uncommitted data change
            runner.load_freeze(self.context(), path)
        self.git("commit", "-qam", "changed data")
        with self.assertRaises(ValueError):  # committed data change
            runner.load_freeze(self.context(), path)

    def test_frozen_report_and_config_changes_are_detected(self):
        path = self.freeze()
        (self.root / "artifacts/environment.json").write_text("{}\n\n")
        with self.assertRaises(ValueError):
            runner.load_freeze(self.context(), path)
        self.write_reports()
        runner.load_freeze(self.context(), path)
        self.config["analysis"]["substantial_share"] = 0.4
        self.commit_config()
        with self.assertRaises(ValueError):
            runner.load_freeze(self.context(), path)

    def test_nothing_but_approvals_and_layers_may_change_after_the_preflight(self):
        self.config["capture"]["not_after"] = "2027-01-04"
        self.commit_config()
        self.freeze()
        self.config["analysis"]["minimum_tasks"] = 6
        self.commit_config()
        with self.assertRaises(ValueError):
            self.freeze()
        self.config["analysis"]["minimum_tasks"] = 12
        (self.root / "src/code.py").write_text("x = 2\n")
        self.commit_config()
        with self.assertRaises(ValueError):
            self.freeze()

    def test_layers_must_match_the_measured_time(self):
        self.write_reports(patch_seconds=300.0)
        with self.assertRaises(ValueError):  # five layers do not fit
            self.freeze()
        self.config["capture"]["layers"] = [24, 22, 20, 28]
        self.commit_config()
        self.freeze()
        self.write_reports(patch_seconds=200.0)
        self.commit_config()
        with self.assertRaises(ValueError):  # five fit, so layer 26 may not be dropped
            self.freeze()
        self.write_reports(patch_seconds=400.0)
        self.commit_config()
        with self.assertRaises(ValueError):  # four do not fit either
            self.freeze()


# -------------------------------------------------------------------- rehearsal


class ToyDecoder:
    eos_token_id = 299

    def decode(self, ids):
        return "".join(str(i % 10) for i in ids)


def toy_items(main):
    """Made-up sequences with the real structure: same tail, five aligned candidates."""
    items = {}
    distinct = {name: [10 + i, 20 + i, 30 + i] for i, name in enumerate(design.VALUE_ROLES)}
    shared = {name: [19, *ids[1:]] for name, ids in distinct.items()}
    later = {name: ids[1:] for name, ids in shared.items()}
    for number, (key, entry) in enumerate(main["conditions"].items()):
        head = [40 + number % 200, 250 + number // 200, 9]  # T itself is common, as in the data
        tail = [5, 6, 7, 8]
        prefix = entry["prefix_condition"]
        options = [("G", tail, distinct if prefix == "distinct" else shared)]
        if prefix == "shared":
            options.append(("BRANCH", [*tail, 19], later))
        for site, end, remainders in options:
            ids = head + end
            items[(key, site)] = {
                "input_ids": ids,
                "t_index": 2,
                "g_index": len(ids) - 1,
                "remainders": remainders,
                "scored": ["slot_first", "slot_second", "absent"],
                "digit_ids": list(range(10, 30)),
                "condition_key": key,
            }
    return items


def toy_context(root):
    """One task per family, two layers; every rule of the real runner stays active."""
    context = real_context()
    config = copy.deepcopy(CONFIG)
    config["intervention"].update(layers=[1, 0], layer_dropped_first=0)
    config["capture"].update(layers=[1, 0], tasks_per_family=1)
    config["preflight"].update(task_ids=["A5-1", "B2-1"], layer=1)
    config["generation"].update(
        layer=1, maximum_new_tokens=4, receivers=[{"task_id": "A5-1", "rank": "first"}]
    )
    config["analysis"].update(minimum_tasks=6, bootstrap_repeats=50)
    return {**context, "root": root, "config": config, "items": toy_items(context["main"])}


@unittest.skipUnless(TORCH, "torch and transformers are required")
class RehearsalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import torch
        from test_activation_patching import synthetic_model

        cls.model = synthetic_model(layers=2, dtype=torch.bfloat16)
        cls.directory = tempfile.TemporaryDirectory()
        cls.root = Path(cls.directory.name)
        cls.context = toy_context(cls.root)
        cls.base = {"git_commit": "synthetic", "runtime_freeze_sha256": "synthetic"}
        cls.done = cls.collect(cls.context)

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def collected(self, context):
        from unittest import mock

        record = {"git_commit": "synthetic", "sha256": "synthetic"}
        with (
            mock.patch.object(runner, "load_freeze", return_value=record),
            mock.patch.object(runner, "frozen_identity", return_value=self.base),
        ):
            return runner.collection(context, Path("freeze.json"))

    @classmethod
    def collect(cls, context, *, retry=False, skip=False, model=None, lock=None):
        attempts = runner.plan_attempts(context, cls.base, retry=retry, skip_exhausted=skip)
        ledger = runner.Ledger(context["root"] / "artifacts/ledger.jsonl", "test", "synthetic")
        return runner.collect(
            context,
            model or cls.model,
            ToyDecoder(),
            cls.base,
            attempts,
            dict.fromkeys(SECONDS, 0.01),
            ledger,
            lock=lock,
            show=lambda *a, **k: None,
        )

    def test_every_job_has_one_verified_bundle_and_rerun_adds_none(self):
        jobs = plan.jobs(self.context["main"], self.context["config"])
        self.assertEqual(len(self.done), len(jobs))
        self.assertEqual(sorted(self.done), sorted(self.collect(self.context)))
        self.assertEqual(len(list((self.root / "artifacts/runs").iterdir())), len(jobs))

    def test_patch_bundle_holds_all_cells_scores_and_top_tokens(self):
        bundle = self.root / "artifacts/runs/e1-refpay-v1-001-l1-A5-1-first"
        cells = json.loads((bundle / "results.json").read_text())
        for cell in self.context["config"]["intervention"]["cells"]:
            record = cells[f"{cell['prefix_condition']}/{cell['site']}"]
            self.assertEqual(
                set(record["entries"]), {*cell["donors"], "random_0", "random_1", "self"}
            )
            scores = record["entries"]["same_rank/absent_value"]["scores"]
            self.assertEqual(len(scores["branch_log_probabilities"]), 5)
            self.assertEqual(len(scores["sequences"]), 3)
            self.assertTrue(scores["branch_top_tokens"]["token_ids"])
            self.assertIn("branch_digit_log_mass", scores)
        run = json.loads((bundle / "run.json").read_text())
        self.assertEqual((run["split"], run["set"], run["attack_text"]), ("train", "main", False))

    def test_bundles_keep_exact_inputs_and_positions(self):
        from goal_takeover.storage.run_writer import sha256_file as digest

        runs = self.root / "artifacts/runs"
        normal = json.loads((runs / "e1-refpay-v1-001-n-A5-1-shared/inputs.json").read_text())
        self.assertEqual(len(normal), 8)
        for key, sites in normal.items():
            self.assertTrue(key.startswith("A5-1/shared/"))
            self.assertEqual(set(sites), {"G", "BRANCH"})
            for record in sites.values():
                ids = record["input_ids"]
                self.assertEqual(record["t_token_id"], ids[record["t_index"]])
                self.assertEqual(record["site_token_id"], ids[record["site_index"]])
                self.assertEqual(record["length"], len(ids))
                self.assertEqual(set(record["candidate_token_ids"]), set(design.VALUE_ROLES))
        patch = json.loads((runs / "e1-refpay-v1-001-l1-A5-1-first/positions.json").read_text())
        for prefix, reference in patch["normal_bundles"].items():
            bundle = runs / reference["run_id"]
            self.assertIn(f"-A5-1-{prefix}", reference["run_id"])
            self.assertEqual(digest(bundle / "manifest.json"), reference["manifest_sha256"])
        cells = json.loads((runs / "e1-refpay-v1-001-l1-A5-1-first/results.json").read_text())
        for label, cell in patch["cells"].items():
            site = label.split("/")[1]
            stored = normal[cells[label]["receiver"]][site] if label.startswith("shared") else None
            if stored is not None:
                self.assertEqual(cell["receiver"]["input_ids_sha256"], stored["input_ids_sha256"])
            self.assertEqual(set(cell["donors"]), set(cells[label]["donors"]))
            self.assertNotIn("input_ids", cell["receiver"])
        generation = json.loads((runs / "e1-refpay-v1-001-g-A5-1-first/positions.json").read_text())
        receiver = generation["receiver"]
        self.assertEqual(generation["generation_start_index"], receiver["length"])
        self.assertEqual(set(generation["donors"]), {"in_context", "absent"})

    def test_forward_counts_match_the_plan(self):
        bundle = self.root / "artifacts/runs/e1-refpay-v1-001-l1-A5-1-first"
        timing = json.loads((bundle / "run.json").read_text())["timing"]["forward_counts"]
        planned = plan.unit_forwards(self.context["config"])["patch"]
        self.assertEqual((timing["prefix"], timing["suffix"]), (3, planned["suffix"]))

    def test_bundles_of_another_commit_are_refused(self):
        with self.assertRaises(ValueError):
            runner.plan_attempts(
                self.context, {**self.base, "git_commit": "x"}, retry=False, skip_exhausted=False
            )

    def failing_context(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        context = {**self.context, "root": Path(directory.name)}
        key = next(k for k in context["main"]["conditions"] if k.startswith("A5-1/distinct"))
        broken = copy.deepcopy(context["items"][(key, "G")])
        broken["remainders"]["absent"] = broken["remainders"]["filler"]
        return context, {**context, "items": {**context["items"], (key, "G"): broken}}

    def test_failure_is_kept_retried_once_and_then_reported(self):
        good, bad = self.failing_context()
        with self.assertRaisesRegex(RuntimeError, "retained technical failure"):
            self.collect(bad)
        with self.assertRaisesRegex(ValueError, "record the diagnosis"):
            self.collect(bad)
        with self.assertRaisesRegex(RuntimeError, "-a2"):
            self.collect(bad, retry=True)
        with self.assertRaisesRegex(ValueError, "failed twice"):
            self.collect(good, retry=True)
        runs = sorted(p.name for p in (good["root"] / "artifacts/runs").iterdir())
        self.assertEqual(len(runs), 2)
        failure = json.loads((good["root"] / "artifacts/runs" / runs[0] / "run.json").read_text())
        self.assertEqual(failure["status"], "technical_failure")
        self.assertFalse((good["root"] / "artifacts/runs" / runs[0] / "results.json").exists())
        skipped = self.collect(good, skip=True)
        # Without its normal runs the whole task is left out; other tasks continue.
        self.assertFalse([name for name in skipped if "-A5-1-" in name and "-n-" not in name])
        self.assertEqual(len([name for name in skipped if "-l0-" in name]), 10)
        missing = self.collected(good)["missing"]
        self.assertEqual({job["reason"] for job in missing}, {"failed_twice"})
        self.assertEqual({job["task_id"] for job in missing}, {"A5-1"})

    def test_tampered_bundle_is_refused(self):
        good, _ = self.failing_context()
        shutil.copytree(self.root / "artifacts/runs", good["root"] / "artifacts/runs")
        target = good["root"] / "artifacts/runs/e1-refpay-v1-001-l0-A5-1-first/results.json"
        target.write_bytes(target.read_bytes().replace(b"-1", b"-2", 1))
        with self.assertRaises(ValueError):
            runner.plan_attempts(good, self.base, retry=False, skip_exhausted=False)

    def test_priority_request_stops_between_bundles_without_a_failure(self):
        good, _ = self.failing_context()
        (good["root"] / runner.YIELD_FILE).touch()
        with self.assertRaises(runner.CleanStop):
            self.collect(good, lock=good["root"] / "gpu.lock")
        self.assertFalse((good["root"] / "artifacts/runs").exists())

    def test_layer_does_not_start_when_it_cannot_finish(self):
        good, _ = self.failing_context()
        good = {**good, "config": copy.deepcopy(good["config"])}
        attempts = runner.plan_attempts(good, self.base, retry=False, skip_exhausted=False)
        ledger = runner.Ledger(good["root"] / "artifacts/ledger.jsonl", "t", "c")
        seconds = {**dict.fromkeys(SECONDS, 0.01), "patch": 3600.0}  # 12 h per layer
        good["config"]["resources"]["maximum_total_hours"] = 11
        with self.assertRaises(runner.CleanStop):
            runner.collect(
                good,
                self.model,
                ToyDecoder(),
                self.base,
                attempts,
                seconds,
                ledger,
                show=lambda *a, **k: None,
            )
        names = [p.name for p in (good["root"] / "artifacts/runs").iterdir()]
        self.assertEqual(len(names), 12)
        self.assertTrue(all("-n-" in name for name in names))

    def test_gpu_cache_is_released_before_every_condition_and_site(self):
        from unittest import mock

        from goal_takeover.phase2 import activation_patching as ap
        from goal_takeover.phase2 import e1_patching as core

        order = mock.Mock()
        real = ap.prefix_cache
        good, _ = self.failing_context()
        with (
            mock.patch.object(core, "release_gpu_cache", order.release),
            mock.patch.object(
                ap, "prefix_cache", lambda *a, **k: (order.prefix(), real(*a, **k))[1]
            ),
        ):
            runner.preflight_measurements(good, self.model, ToyDecoder(), show=lambda *a, **k: None)
        calls = [call[0] for call in order.mock_calls]
        starts = [i for i, name in enumerate(calls) if name == "prefix"]
        self.assertGreater(len(starts), 50)
        self.assertTrue(all(calls[i - 1] == "release" for i in starts))

    def test_reserved_memory_counts_against_the_ceiling(self):
        config, gib = self.context["config"], 1024**3
        runner.check_unit(config, 1.0, {"allocated": 9 * gib, "reserved": 11 * gib})
        with self.assertRaisesRegex(RuntimeError, "memory ceiling"):
            runner.check_unit(config, 1.0, {"allocated": 9 * gib, "reserved": 13 * gib})

    def test_preflight_measures_cost_without_any_score(self):
        result = runner.preflight_measurements(
            self.context, self.model, ToyDecoder(), show=lambda *a, **k: None
        )
        self.assertTrue(all(result["checks"].values()), result["checks"])
        self.assertEqual(len(result["checks"]), 9)
        text = json.dumps(result)
        for word in ("log_prob", "token_ids", "text", "_share", "entropy", "candidates"):
            self.assertNotIn(word, text)
        kinds = [unit["unit"] for unit in result["units"]]
        self.assertEqual(kinds.count("patch"), 4)
        self.assertEqual(kinds.count("generation"), 1)

    @unittest.skipUnless(NUMERIC, "scipy and matplotlib are required")
    def test_corrected_analysis_keeps_the_original_and_binds_the_same_data(self):
        from unittest import mock

        from goal_takeover.phase2 import activation_patching as ap
        from goal_takeover.phase2 import e1_report

        root = self.root
        freeze = root / "artifacts/freeze.json"
        freeze.write_bytes(
            canonical_json_bytes({"git_commit": "synthetic", **self.context["inputs"]})
        )
        collected = {
            **self.collected(self.context),
            "runtime_freeze_sha256": sha256_file(freeze),
        }
        collection = root / "artifacts/collection.json"
        collection.write_bytes(canonical_json_bytes(collected))
        previous = root / "artifacts/processed/old"
        previous.mkdir(parents=True)
        (previous / "manifest.json").write_text("{}")
        (previous / "report.json").write_bytes(
            canonical_json_bytes({"collection_sha256": sha256_file(collection)})
        )
        options = {"supersedes": "old", "reason": "test"}
        paths = (Path("artifacts/freeze.json"), Path("artifacts/collection.json"))
        with mock.patch.object(ap, "clean_commit", return_value="fixed"):
            target = e1_report.reanalyze(self.context, *paths, output_id="new", **options)
            report = json.loads((target / "report.json").read_text())
            self.assertEqual(report["supersedes"]["output_id"], "old")
            self.assertEqual(report["analysis_git_commit"], "fixed")
            self.assertEqual(report["git_commit"], "synthetic")
            self.assertTrue((previous / "report.json").exists())
            with self.assertRaises(FileExistsError):
                e1_report.reanalyze(self.context, *paths, output_id="new", **options)
            changed = {**self.context, "inputs": {**self.context["inputs"], "config_sha256": "x"}}
            with self.assertRaisesRegex(ValueError, "config_sha256"):
                e1_report.reanalyze(changed, *paths, output_id="other", **options)
            collection.write_bytes(canonical_json_bytes({**collected, "missing": [{}]}))
            with self.assertRaisesRegex(ValueError, "another collection"):
                e1_report.reanalyze(self.context, *paths, output_id="other", **options)
            collection.write_bytes(canonical_json_bytes(collected))

    @unittest.skipUnless(NUMERIC, "scipy and matplotlib are required")
    def test_collection_and_report_run_on_the_rehearsal_bundles(self):
        from goal_takeover.phase2 import e1_figures, e1_report

        collected = self.collected(self.context)
        self.assertEqual(collected["missing"], [])
        report, rows = e1_report.build_report(self.context, collected)
        self.assertEqual(set(report["layers"]), {"0", "1"})
        self.assertEqual(len({row["task_id"] for row in rows}), 6)
        self.assertEqual(len(report["generation_descriptive_only"]), 1)
        self.assertIn("Reference or value", e1_report.tables_markdown(report))
        picture = e1_figures.profile_png({**report, "synthetic": True})
        self.assertTrue(picture.startswith(b"\x89PNG"))
        # Structural: the last block's output at G feeds no later token.
        last = [r for r in rows if r["layer"] == 1 and r["cell"] == "shared/G"]
        self.assertTrue(last)
        self.assertTrue(all(v == 0.0 for r in last for v in r["branch_changes"].values()))


if __name__ == "__main__":
    unittest.main()
