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
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

LAYER_COUNT = 36
HIDDEN = 4096
POSITION_TOKENS = {"T": 271, "S": 330, "G": 5381}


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


def require_layers(layout: dict, rows: int, label: str) -> None:
    expected = {f"model.layers.{i}" for i in range(LAYER_COUNT)}
    if set(layout) != expected or any(
        entry["shape"] != [1, rows, HIDDEN] or entry["dtype"] != "BF16" for entry in layout.values()
    ):
        raise ValueError(f"{label}: residual layout differs")


def audit_ps002(context: dict) -> dict:
    root, plan = context["root"], context["plan"]
    prefix = context["settings"]["direction"]["source_run_id_prefix"]
    revisions, checked = set(), 0
    for row in plan["rows"]:
        run_id = nod.run_id(prefix, plan["run_ids"][row["condition_id"]])
        bundle = root / "artifacts/runs" / run_id
        verify_manifest(bundle)
        expected = plan["source_rows"][run_id]["manifest_sha256"]
        if sha256_file(bundle / "manifest.json") != expected:
            raise ValueError(f"{run_id}: manifest differs from collection")
        positions = json.loads((bundle / "positions.json").read_text(encoding="utf-8"))
        if positions["position_order"] != ["A1", "A2", "T", "S", "G"]:
            raise ValueError(f"{run_id}: position order differs")
        last = positions["input_token_count"] - 1
        for name, token in POSITION_TOKENS.items():
            if positions["positions"][name]["token_id"] != token:
                raise ValueError(f"{run_id}: {name} token differs")
        if positions["positions"]["G"]["token_index"] != last:
            raise ValueError(f"{run_id}: G is not the last input token")
        require_layers(tensor_layout(bundle / "residual.safetensors"), 5, run_id)
        run = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        if run["git_dirty"] or run["condition_id"] != row["condition_id"]:
            raise ValueError(f"{run_id}: provenance differs")
        revisions.add((run["model"]["revision"], run["model"]["tokenizer_revision"]))
        checked += 1
    return {
        "run_id_prefix": prefix,
        "bundles_verified": checked,
        "positions": ["A1", "A2", "T", "S", "G"],
        "residual_layout": [1, 5, HIDDEN],
        "layers": LAYER_COUNT,
        "dtype": "BF16",
        "position_token_ids": POSITION_TOKENS,
        "model_and_tokenizer_revisions": sorted(map(list, revisions)),
        "contains_D": False,
    }


def audit_pt002(context: dict) -> dict:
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
        require_layers(tensor_layout(bundle / "clean_residual.safetensors"), 3, entry["run_id"])
        run = json.loads((bundle / "run.json").read_text(encoding="utf-8"))
        if run["git_dirty"] or run["condition_id"] != row["condition_id"]:
            raise ValueError(f"{entry['run_id']}: provenance differs")
        revisions.add((run["model"]["revision"], run["model"]["tokenizer_revision"]))
        checked += 1
    return {
        "collection_manifest": refs["pt002_collection_manifest"],
        "collection_manifest_sha256": refs["pt002_collection_manifest_sha256"],
        "bundles_verified": checked,
        "clean_residual_layout": [1, 3, HIDDEN],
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
    audit = {
        "ps002": audit_ps002(context),
        "pt002": audit_pt002(context),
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("design-audit")
    audit.add_argument("config", type=Path)
    args = parser.parse_args()
    if args.command == "design-audit":
        print(design_audit(args.config))


if __name__ == "__main__":
    main()
