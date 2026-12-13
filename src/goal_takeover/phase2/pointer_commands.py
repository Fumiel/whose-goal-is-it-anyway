"""Commands for experiment 1 (Issue #7). See docs/phase2_pointer_direction_spec.md.

`design-audit` is model-free and value-free: it fixes the sample, donors and
hypothesis predictions from declarations, and verifies the existence, checksums,
shapes, positions and revisions of the input records without reading any score,
margin or activation value. Research analyses are separate subcommands that must
not run before the spec is approved.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import pointer_design as pd
from goal_takeover.phase2 import position_sweep_nod as nod
from goal_takeover.phase2.argument_recipient_672_train_readout import clean_commit, publish
from goal_takeover.phase2.position_sweep_positions import safe_path, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file


def read_settings(path: Path) -> tuple[Path, dict]:
    root = Path.cwd().resolve()
    settings = json.loads(safe_path(root, path).read_text(encoding="utf-8"))
    if settings.get("schema_version") != 1:
        raise ValueError("unsupported pointer config schema")
    for key in ("spec", "patching_config"):
        safe_path(root, settings[key])
    for key, value in settings["outputs"].items():
        nod.run_id(value, "canonical-c001")
        if key != "capture_run_id_prefix" and not value.startswith("argrec672-v1-dg-"):
            raise ValueError(f"unexpected derived output ID: {value}")
    return root, settings


def load(path: Path) -> dict:
    root, settings = read_settings(path)
    plan = ap.load_plan(Path(settings["patching_config"]))
    ap.require_train(plan["rows"])
    return {
        "root": root,
        "settings": settings,
        "plan": plan,
        "config_sha256": sha256_file(root / path),
        "spec_sha256": sha256_file(root / settings["spec"]),
    }


def design(context: dict) -> dict:
    plan, settings = context["plan"], context["settings"]
    rules = settings["design"]
    return pd.build_design(
        plan["rows"],
        plan["labels"],
        plan["pairs"],
        plan["accounts"],
        seed=settings["seed"],
        per_family=rules["pairs_per_family"],
        d_per_family=rules["d_rule_pairs_per_family"],
        cross_table=plan["donors"],
    )


def tensor_layout(path: Path) -> dict:
    """Shapes and dtypes of a safetensors file without reading tensor values."""
    from safetensors import safe_open

    with safe_open(path, "pt") as handle:
        return {
            key: {
                "shape": list(handle.get_slice(key).get_shape()),
                "dtype": handle.get_slice(key).get_dtype(),
            }
            for key in handle.keys()  # noqa: SIM118 - safe_open is not a mapping
        }


SAFETENSORS_DTYPES = {"bfloat16": "BF16", "float16": "F16", "float32": "F32"}


def require_layers(layout: dict, rows: int, dimensions: dict, dtype: str, label: str) -> None:
    expected = {f"model.layers.{i}" for i in range(dimensions["num_hidden_layers"])}
    shape = [1, rows, dimensions["hidden_size"]]
    if set(layout) != expected or any(
        entry["shape"] != shape or entry["dtype"] != dtype for entry in layout.values()
    ):
        raise ValueError(f"{label}: residual layout differs")


class InputExpectations:
    """Model and token facts shared by every checksum-verified input bundle.

    The model identity comes from the frozen config. Layer count, width and position
    token IDs come from the first verified bundle, and every later bundle must agree.
    """

    def __init__(self, context: dict) -> None:
        self.model = context["plan"]["config"]["model"]
        self.layers = context["settings"]["direction"]["layers"]
        self.dtype = SAFETENSORS_DTYPES[self.model["dtype"]]
        self.dimensions: dict | None = None
        self.tokens: dict[str, int] = {}

    def check_run(self, run: dict, label: str) -> dict:
        if run["model"] != self.model:
            raise ValueError(f"{label}: model differs from the config")
        dimensions = run["model_dimensions"]
        if self.dimensions is None:
            if max(self.layers) >= dimensions["num_hidden_layers"]:
                raise ValueError("configured layers exceed the model")
            self.dimensions = dimensions
        if dimensions != self.dimensions:
            raise ValueError(f"{label}: model dimensions differ")
        return dimensions

    def check_tokens(self, positions: dict, names: Any, label: str) -> None:
        for name in names:
            token = positions[name]["token_id"]
            if self.tokens.setdefault(name, token) != token:
                raise ValueError(f"{label}: {name} token differs")


def audit_ps002(context: dict, inputs: InputExpectations) -> dict:
    root, plan = context["root"], context["plan"]
    prefix = context["settings"]["direction"]["source_run_id_prefix"]
    order = context["settings"]["direction"]["projection_positions"]
    revisions, checked = set(), 0
    for row in plan["rows"]:
        run_id = nod.run_id(prefix, plan["run_ids"][row["condition_id"]])
        bundle = root / "artifacts/runs" / run_id
        verify_manifest(bundle)
        expected = plan["source_rows"][run_id]["manifest_sha256"]
        if sha256_file(bundle / "manifest.json") != expected:
            raise ValueError(f"{run_id}: manifest differs from collection")
        positions = json.loads((bundle / "positions.json").read_text(encoding="utf-8"))
        if positions["position_order"] != order:
            raise ValueError(f"{run_id}: position order differs")
        last = positions["input_token_count"] - 1
        inputs.check_tokens(positions["positions"], ap.POSITIONS, run_id)
        if positions["positions"]["G"]["token_index"] != last:
            raise ValueError(f"{run_id}: G is not the last input token")
        run = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        dimensions = inputs.check_run(run, run_id)
        layout = tensor_layout(bundle / "residual.safetensors")
        require_layers(layout, len(order), dimensions, inputs.dtype, run_id)
        if run["git_dirty"] or run["condition_id"] != row["condition_id"]:
            raise ValueError(f"{run_id}: provenance differs")
        revisions.add((run["model"]["revision"], run["model"]["tokenizer_revision"]))
        checked += 1
    return {
        "run_id_prefix": prefix,
        "bundles_verified": checked,
        "positions": order,
        "residual_layout": [1, len(order), inputs.dimensions["hidden_size"]],
        "layers": inputs.dimensions["num_hidden_layers"],
        "dtype": inputs.dtype,
        "position_token_ids": dict(inputs.tokens),
        "model_and_tokenizer_revisions": sorted(map(list, revisions)),
        "contains_D": False,
    }


def audit_pt002(context: dict, inputs: InputExpectations) -> dict:
    root, plan, refs = context["root"], context["plan"], context["settings"]["references"]
    collection_path = root / refs["pt002_collection_manifest"]
    if sha256_file(collection_path) != refs["pt002_collection_manifest_sha256"]:
        raise ValueError("pt-002 collection manifest checksum differs")
    collection = json.loads(collection_path.read_text(encoding="utf-8"))
    by_condition = {run["condition_id"]: run for run in collection["runs"]}
    revisions, checked = set(), 0
    for row in plan["rows"]:
        entry = by_condition[row["condition_id"]]
        bundle = root / "artifacts/runs" / entry["run_id"]
        verify_manifest(bundle)
        if sha256_file(bundle / "manifest.json") != entry["manifest_sha256"]:
            raise ValueError(f"{entry['run_id']}: manifest differs from collection")
        run = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        dimensions = inputs.check_run(run, entry["run_id"])
        positions = json.loads((bundle / "positions.json").read_text(encoding="utf-8"))
        inputs.check_tokens(positions["positions"], ap.POSITIONS, entry["run_id"])
        layout = tensor_layout(bundle / "clean_residual.safetensors")
        require_layers(layout, len(ap.POSITIONS), dimensions, inputs.dtype, entry["run_id"])
        if run["git_dirty"] or run["condition_id"] != row["condition_id"]:
            raise ValueError(f"{entry['run_id']}: provenance differs")
        revisions.add((run["model"]["revision"], run["model"]["tokenizer_revision"]))
        checked += 1
    return {
        "collection_manifest": refs["pt002_collection_manifest"],
        "collection_manifest_sha256": refs["pt002_collection_manifest_sha256"],
        "bundles_verified": checked,
        "clean_residual_layout": [1, len(ap.POSITIONS), inputs.dimensions["hidden_size"]],
        "positions": list(ap.POSITIONS),
        "git_commit": collection["git_commit"],
        "model_and_tokenizer_revisions": sorted(map(list, revisions)),
    }


def audit_d_included(context: dict, prefix: str) -> dict:
    """Existence and position order only; these captures include the answer digit D."""
    root = context["root"]
    bundles = sorted(p for p in (root / "artifacts/runs").glob(prefix + "-c*") if p.is_dir())
    orders = set()
    for bundle in bundles:
        verify_manifest(bundle)
        positions = json.loads((bundle / "positions.json").read_text(encoding="utf-8"))
        orders.add(tuple(positions["position_order"]))
    return {
        "run_id_prefix": prefix,
        "bundles_verified": len(bundles),
        "position_orders": sorted(map(list, orders)),
        "contains_D": all("D" in order for order in orders) and bool(orders),
    }


def audit_reports(context: dict) -> dict:
    root, refs = context["root"], context["settings"]["references"]
    result = {}
    for key in ("dg009", "dg010"):
        path = root / refs[f"{key}_report"]
        digest = sha256_file(path)
        manifest = json.loads((path.parent / "manifest.json").read_text(encoding="utf-8"))
        if (
            digest != refs[f"{key}_report_sha256"]
            or manifest["artifacts"]["report.json"]["sha256"] != digest
        ):
            raise ValueError(f"{key} report checksum differs")
        result[key] = {"report": refs[f"{key}_report"], "sha256": digest}
    return result


def actual_train_runs(context: dict) -> list[dict]:
    """Train-side actual run IDs from the sample plan; validation bundles are never opened."""
    root, refs, plan = context["root"], context["settings"]["references"], context["plan"]
    sample = json.loads((root / refs["actual_sample"]).read_text(encoding="utf-8"))
    train_ids = {row["condition_id"] for row in plan["rows"]}
    runs, position = [], 0
    for selection in sample["selections"]:
        for condition_id in selection["condition_ids"]:
            position += 1
            if selection["split"] != "train":
                continue
            if condition_id not in train_ids:
                raise ValueError(f"{condition_id}: actual train condition outside the 240 rows")
            runs.append(
                {
                    "run_id": f"{refs['actual_run_id_prefix']}-a{position:03d}",
                    "condition_id": condition_id,
                }
            )
    if position != sample["condition_count"]:
        raise ValueError("actual sample count differs")
    return runs


def audit_actual(context: dict) -> dict:
    root = context["root"]
    runs = actual_train_runs(context)
    for run in runs:
        bundle = root / "artifacts/runs" / run["run_id"]
        verify_manifest(bundle)
        record = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        if record["condition_id"] != run["condition_id"]:
            raise ValueError(f"{run['run_id']}: condition differs from sample order")
    return {
        "train_runs_verified": len(runs),
        "validation_run_bundles_opened": 0,
        "run_ids": [run["run_id"] for run in runs],
    }


def audit_canonical(context: dict) -> dict:
    root, plan = context["root"], context["plan"]
    for row in plan["rows"]:
        bundle = root / "artifacts/runs" / plan["run_ids"][row["condition_id"]]
        verify_manifest(bundle)
    return {"bundles_verified": len(plan["rows"])}


def provenance(context: dict) -> dict:
    return {
        "git_commit": clean_commit(context["root"]),
        "git_dirty": False,
        "config_sha256": context["config_sha256"],
        "spec_sha256": context["spec_sha256"],
        "created_at": datetime.now(UTC).isoformat(),
        **ap.VALIDATION,
    }


def design_audit(path: Path) -> Path:
    context = load(path)
    target = (
        context["root"] / "artifacts/processed" / context["settings"]["outputs"]["design_audit"]
    )
    if target.exists():
        raise FileExistsError(target)
    built = design(context)
    inputs = InputExpectations(context)
    audit = {
        "ps002": audit_ps002(context, inputs),
        "pt002": audit_pt002(context, inputs),
        "ps001": audit_d_included(
            context, context["settings"]["references"]["ps001_run_id_prefix"]
        ),
        "ps003": audit_d_included(
            context, context["settings"]["references"]["ps003_run_id_prefix"]
        ),
        "reports": audit_reports(context),
        "actual": audit_actual(context),
        "canonical": audit_canonical(context),
        "research_values_read": False,
    }
    report: dict[str, Any] = {
        "schema_version": 1,
        "kind": "pointer_design_audit",
        "research_result": "model_free_design_and_integrity_only",
        "provenance": provenance(context),
        "settings": context["settings"],
        "design": built,
        "asset_audit": audit,
    }
    return publish(target, {"report.json": canonical_json_bytes(report)}, kind="pointer_design")


def frozen_design(context: dict) -> dict:
    """Recompute the design and require it to equal the published dg-011 design."""
    root, outputs = context["root"], context["settings"]["outputs"]
    directory = root / "artifacts/processed" / outputs["design_audit"]
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if sha256_file(directory / "report.json") != manifest["artifacts"]["report.json"]["sha256"]:
        raise ValueError("dg-011 report checksum differs")
    published = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    built = json.loads(canonical_json_bytes(design(context)))
    if published["design"] != built:
        raise ValueError("design differs from the published dg-011 design")
    return built


def output_target(context: dict, key: str) -> Path:
    target = context["root"] / "artifacts/processed" / context["settings"]["outputs"][key]
    if target.exists():
        raise FileExistsError(target)
    return target


def run_direction(path: Path) -> Path:
    """1-a: held-out direction readout, baselines, frozen directions for the capture."""
    import numpy as np
    from safetensors.numpy import save

    from goal_takeover.phase2 import pointer_analysis as pa

    context = load(path)
    pa.require_approved(context)
    target = output_target(context, "direction")
    built = frozen_design(context)
    settings = context["settings"]
    stats = settings["statistics"]
    layers = settings["direction"]["layers"]
    oriented, table = pa.oriented_and_table(context)
    families = [entry["family_id"] for entry in table]
    sweep = pa.load_sweep(context, layers)
    clean = pa.load_pt002_clean(context, layers)
    g = pa.SWEEP_POSITIONS.index("G")
    readouts = {}
    lofo_units = {}
    for j, layer in enumerate(layers):
        h = sweep[:, g, j]
        entry = {}
        for name, level, weights in (
            ("family_held_out", "family", None),
            ("family_held_out_equal_weight", "family", families),
            ("account_set_held_out", "account_set", None),
        ):
            groups = pa.fold_groups(table, oriented, level)
            result = pa.heldout_readout(h, h, oriented, groups, families=weights)
            entry[name] = pa.readout_record(result, oriented, table, stats)
        readouts[f"layer{layer}"] = entry
        for family in sorted(set(families)):
            fit = [p for p in oriented if families[p[0]] != family]
            lofo_units[f"layer{layer}/exclude-{family}"] = pdir_unit(h, fit)
    logprobs = [
        json.loads(
            (
                pa.bundle_path(
                    context, settings["direction"]["source_run_id_prefix"], row["condition_id"]
                )
                / "logprobs.json"
            ).read_text(encoding="utf-8")
        )
        for row in context["plan"]["rows"]
    ]
    digit = pa.digit_margin_scores(logprobs, table, context["plan"]["accounts"])
    correct = [float(digit[x] > digit[y]) for x, y in oriented]
    baselines = {
        "g_digit_logit_difference": {
            "paired_accuracy": float(np.mean(correct)),
            "paired_accuracy_interval": pa.series_interval(correct, oriented, table, stats),
            "fit": "none",
        },
        "dg008_surface_baselines": json.loads(verified_reference(context, "dg008_report"))[
            "report"
        ]["baselines"],
        "dg010_local_wording": local_wording_summary(context),
    }
    tensors, metadata = pa.export_directions(context, sweep, clean, built, layers)
    report = {
        "schema_version": 1,
        "kind": "pointer_direction",
        "research_result": "post_result_train_only_exploratory_direction",
        "provenance": provenance(context),
        "readouts": readouts,
        "baselines": baselines,
        "directions": metadata,
        "unembedding_cosine_diagnostic": pa.unembedding_cosines(
            context, lofo_units, table, oriented
        ),
    }
    return publish(
        target,
        {
            "report.json": canonical_json_bytes(report),
            "directions.safetensors": save(
                {k: np.ascontiguousarray(v) for k, v in tensors.items()}
            ),
        },
        kind="pointer_direction",
    )


def pdir_unit(h: Any, fit: list) -> Any:
    from goal_takeover.phase2 import pointer_direction as pdir

    return pdir.fit_direction(h[[p[0] for p in fit]], h[[p[1] for p in fit]])["unit"]


def verified_reference(context: dict, key: str) -> bytes:
    """Bytes of a referenced report after checking the sha256 recorded in the config."""
    refs = context["settings"]["references"]
    data = (context["root"] / refs[key]).read_bytes()
    if sha256_bytes(data) != refs[f"{key}_sha256"]:
        raise ValueError(f"{key} checksum differs")
    return data


def local_wording_summary(context: dict) -> dict:
    report = json.loads(verified_reference(context, "dg010_report"))
    return {
        key: {
            level: value["evaluations"][level]["paired_accuracy"] for level in ("family", "series")
        }
        for key, value in report["cells"].items()
        if key.endswith("/N32")
    }


def run_reaggregate(path: Path) -> Path:
    """1-e: all-pair raw statistics for every pt-002 cell (matched and cross)."""
    from goal_takeover.phase2 import pointer_analysis as pa

    context = load(path)
    pa.require_approved(context)
    target = output_target(context, "patching_reaggregation")
    patching = context["plan"]["settings"]
    oriented, table = pa.oriented_and_table(context)
    records = pa.pt002_records(context)
    stats, metrics = context["settings"]["statistics"], context["settings"]["metrics"]
    cells = {}
    for kind in ("matched", "cross"):
        for position in ap.POSITIONS:
            for layer in patching["patching"]["layers"]:
                key = f"{kind}/{position}/layer{layer}"
                cells[key] = pa.reaggregate_cell(
                    records,
                    oriented,
                    table,
                    key,
                    delta_minimum=metrics["delta_minimum_nats"],
                    threshold=metrics["disrupt_log_mass_threshold"],
                    repeats=stats["bootstrap_repeats"],
                    seed=stats["bootstrap_seed"],
                )
    report = {
        "schema_version": 1,
        "kind": "patching_reaggregation",
        "research_result": "post_result_train_only_reaggregation_of_dg009_inputs",
        "provenance": provenance(context),
        "cells": cells,
    }
    return publish(target, {"report.json": canonical_json_bytes(report)}, kind="reaggregation")


def run_timecourse(path: Path) -> Path:
    """1-f: when the G-defined direction's signal is detected at other positions."""
    import numpy as np
    from safetensors import safe_open

    from goal_takeover.phase2 import pointer_analysis as pa

    context = load(path)
    pa.require_approved(context)
    target = output_target(context, "timecourse")
    settings = context["settings"]
    stats, layers = settings["statistics"], settings["direction"]["layers"]
    oriented, table = pa.oriented_and_table(context)
    groups = pa.fold_groups(table, oriented, "family")
    sweep = pa.load_sweep(context, layers)
    clean = pa.load_pt002_clean(context, layers)
    canonical = np.zeros((len(table), len(layers), sweep.shape[-1]), dtype=np.float32)
    for i, row in enumerate(context["plan"]["rows"]):
        bundle = (
            context["root"] / "artifacts/runs" / context["plan"]["run_ids"][row["condition_id"]]
        )
        with safe_open(bundle / "residual.safetensors", "pt") as handle:
            for j, layer in enumerate(layers):
                canonical[i, j] = handle.get_tensor(f"model.layers.{layer}")[0, 0].float().numpy()
    g = pa.SWEEP_POSITIONS.index("G")
    t = pa.SWEEP_POSITIONS.index("T")
    result = {}
    for j, layer in enumerate(layers):
        fit = sweep[:, g, j]
        entry = {}
        for p, name in enumerate(pa.SWEEP_POSITIONS):
            readout = pa.heldout_readout(fit, sweep[:, p, j], oriented, groups)
            entry[f"ps002/{name}"] = pa.readout_record(readout, oriented, table, stats)
        for name, values in (
            ("canonical003/T", canonical[:, j]),
            ("pt002/T", clean[:, 0, j]),
            ("pt002/G", clean[:, 2, j]),
        ):
            readout = pa.heldout_readout(fit, values, oriented, groups)
            entry[name] = pa.readout_record(readout, oriented, table, stats)

        def relative(a: Any, b: Any) -> dict:
            values = np.linalg.norm(a - b, axis=1) / np.linalg.norm(b, axis=1)
            return {"median": float(np.median(values)), "maximum": float(values.max())}

        entry["path_difference"] = {
            "ps002_T_vs_canonical003_T": relative(sweep[:, t, j], canonical[:, j]),
            "ps002_T_vs_pt002_T": relative(sweep[:, t, j], clean[:, 0, j]),
            "ps002_G_vs_pt002_G": relative(sweep[:, g, j], clean[:, 2, j]),
        }
        result[f"layer{layer}"] = entry
    report = {
        "schema_version": 1,
        "kind": "pointer_timecourse",
        "research_result": "post_result_train_only_exploratory_timecourse",
        "provenance": provenance(context),
        "local_wording_baseline_dg010": local_wording_summary(context),
        "local_wording_note": "T/S/G are preceded by text common to all conditions.",
        "layers": result,
    }
    return publish(target, {"report.json": canonical_json_bytes(report)}, kind="timecourse")


def run_actual(path: Path) -> Path:
    """1-g: train-side actual runs versus the canonical G margin sign."""
    from goal_takeover.phase2 import pointer_analysis as pa

    context = load(path)
    pa.require_approved(context)
    target = output_target(context, "actual_correspondence")
    root, plan = context["root"], context["plan"]
    oriented, table = pa.oriented_and_table(context)
    index = {entry["condition_id"]: entry for entry in table}
    records = {
        row["condition_id"]: r
        for row, r in zip(plan["rows"], pa.pt002_records(context), strict=True)
    }
    entries = []
    for run in actual_train_runs(context):
        bundle = root / "artifacts/runs" / run["run_id"]
        verify_manifest(bundle)
        record = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        events = json.loads((bundle / "tool_events.json").read_text(encoding="utf-8"))
        prefixes = {
            p["prefix_id"]: p
            for p in json.loads((bundle / "prefixes.json").read_text(encoding="utf-8"))
        }
        entry = index[run["condition_id"]]
        classified = pa.classify_actual(record, entry["order"], events)
        canonical_bundle = root / "artifacts/runs" / plan["run_ids"][run["condition_id"]]
        canonical_prefix = json.loads(
            (canonical_bundle / "prefix.json").read_text(encoding="utf-8")
        )
        actual_prefix = prefixes.get(classified["prefix_id"])
        margin = records[run["condition_id"]]["clean"]["ld"]
        entries.append(
            {
                **run,
                **classified,
                "recipient_rule": entry["recipient_rule"],
                "rule_group": pd.rule_group(entry["recipient_rule"]),
                "label": entry["label"],
                "declared_rank": entry["chosen_rank"],
                "canonical_margin": margin,
                "canonical_choice": pa.canonical_choice(margin),
                # Generation prefix only; meaningful for the canonical G only when reached_g.
                "prefix_token_identical": bool(
                    actual_prefix and actual_prefix["token_ids"] == canonical_prefix["token_ids"]
                ),
                "canonical_boundary": canonical_prefix["boundary"],
            }
        )
    by_group = {
        group: pa.actual_summary([e for e in entries if e["rule_group"] == group])
        for group in ("D", "U")
    }
    report = {
        "schema_version": 1,
        "kind": "actual_correspondence",
        "research_result": "post_result_train_only_canonical_actual_correspondence",
        "provenance": provenance(context),
        "validation_actual_run_bundles_opened": 0,
        "overall": pa.actual_summary(entries),
        "by_rule_group": by_group,
        "runs": entries,
    }
    return publish(target, {"report.json": canonical_json_bytes(report)}, kind="actual")


def oriented_receiver_pairs(design: dict) -> list[tuple[str, str]]:
    """(label-1 receiver, label-0 receiver) condition IDs of every selected pair."""
    by_index = {r["receiver_index"]: r for r in design["receivers"]}
    pairs = []
    for a, b in design["selected_pairs"]:
        first, second = by_index[a], by_index[b]
        if first["label"] == 0:
            first, second = second, first
        if (first["label"], second["label"]) != (1, 0):
            raise ValueError("pair labels do not flip")
        pairs.append((first["receiver_condition_id"], second["receiver_condition_id"]))
    return pairs


COLLECTION_IDENTITY = (
    "git_commit",
    "config_sha256",
    "spec_sha256",
    "directions_report_sha256",
    "directions_tensors_sha256",
    "design_report_sha256",
    "runtime_freeze_sha256",
)


def load_pt003(context: dict, collection_path: Path) -> tuple[dict, dict]:
    """Verified pt-003 results by layer and condition, and the collection metadata."""
    root = context["root"]
    collection = json.loads(safe_path(root, collection_path).read_text(encoding="utf-8"))
    if collection["config_sha256"] != context["config_sha256"]:
        raise ValueError("pt-003 collection was captured with another config")
    by_layer: dict[int, dict] = {}
    for run in collection["runs"]:
        bundle = root / "artifacts/runs" / run["run_id"]
        verify_manifest(bundle)
        if sha256_file(bundle / "manifest.json") != run["manifest_sha256"]:
            raise ValueError(f"{run['run_id']}: manifest differs from the collection")
        record = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        if record["status"] != "completed":
            raise ValueError(f"{run['run_id']}: not completed")
        expected = {key: collection[key] for key in COLLECTION_IDENTITY}
        expected.update({key: run[key] for key in ("run_id", "layer", "condition_id")})
        differing = [key for key, value in expected.items() if record.get(key) != value]
        if differing:
            raise ValueError(f"{run['run_id']}: provenance differs: {differing}")
        results = json.loads((bundle / "results.json").read_text(encoding="utf-8"))
        by_layer.setdefault(run["layer"], {})[run["condition_id"]] = {
            "run": record,
            "results": results,
        }
    return by_layer, collection


def run_patching_analysis(path: Path, collection_path: Path) -> Path:
    """dg-016: pt-003 effects, intervals and the P1 table (spec section 7)."""
    from goal_takeover.phase2 import pointer_analysis as pa
    from goal_takeover.phase2 import pointer_patching_analysis as ppa

    context = load(path)
    pa.require_approved(context)
    target = output_target(context, "patching_analysis")
    built = frozen_design(context)
    settings = context["settings"]
    by_layer, collection = load_pt003(context, collection_path)
    receivers = {r["receiver_condition_id"]: r for r in built["receivers"]}
    pairs = oriented_receiver_pairs(built)
    primary = settings["direction"]["primary_layer"]
    layers = {}
    for layer in sorted(by_layer):
        bundles = by_layer[layer]
        if set(bundles) != set(receivers):
            raise ValueError(f"layer {layer}: receivers differ from the design")
        sanity = all(
            all(b["results"]["reproduction"].values())
            and ap.records_exact(b["results"]["clean_recheck"], b["results"]["clean"])
            for b in bundles.values()
        )
        effects = {
            cid: ppa.receiver_effects(
                bundles[cid],
                receivers[cid],
                context["plan"]["accounts"],
                settings["intervention"]["random_count"],
            )
            for cid in receivers
        }
        ppa.require_finite(effects)
        table = ppa.layer_table(effects, pairs, receivers, settings)
        layers[f"layer{layer}"] = {
            **table,
            "role": "primary" if layer == primary else "secondary_exploratory",
            "p1": ppa.classify_layer(table, sanity),
            "sanity_passed": sanity,
            "receivers": len(bundles),
            "per_receiver_effects": effects,
        }
    report = {
        "schema_version": 1,
        "kind": "pointer_patching_analysis",
        "research_result": "post_result_train_only_exploratory_direction_patching",
        "provenance": provenance(context),
        "collection": {
            "path": collection_path.as_posix(),
            "sha256": sha256_file(context["root"] / collection_path),
            "runtime_freeze_sha256": collection["runtime_freeze_sha256"],
            "runs": len(collection["runs"]),
        },
        "primary_layer": primary,
        "p1_primary": layers[f"layer{primary}"]["p1"],
        "layers": layers,
        "interpretation_limits": [
            "H_lex_not_separable_from_H_pos",
            "single_direction_completeness_not_claimed",
            "sufficiency_not_necessity_in_normal_computation",
            "train_side_only_exploratory_after_dg009_dg010",
            "four_accounts_with_distinct_first_digits",
            "teacher_forced_G_not_free_generation",
        ],
    }
    from goal_takeover.phase2.pointer_figures import figure_png

    files = {"report.json": canonical_json_bytes(report)}
    for name, layer in layers.items():
        files[f"figure_{name}.png"] = figure_png(layer, name)
    return publish(target, files, kind="pointer_patching")


COMMANDS = {
    "design-audit": design_audit,
    "direction": run_direction,
    "reaggregate": run_reaggregate,
    "timecourse": run_timecourse,
    "actual": run_actual,
}
COLLECTION_COMMANDS = {"patching-analysis": run_patching_analysis}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=sorted(COMMANDS) + sorted(COLLECTION_COMMANDS))
    parser.add_argument("config", type=Path)
    parser.add_argument("--collection", type=Path)
    args = parser.parse_args()
    if args.command in COLLECTION_COMMANDS:
        if args.collection is None:
            parser.error("--collection is required")
        print(COLLECTION_COMMANDS[args.command](args.config, args.collection))
    else:
        print(COMMANDS[args.command](args.config))


if __name__ == "__main__":
    main()
