"""Remaining descriptive analyses of experiment 2 on completed development runs (CPU).

Declared in sections 5, 7 and 9.2 of the analysis specification; the details below were fixed
after the primary result was seen, so everything here is exploratory and changes no verdict:

* a figure of every task value,
* prediction of attack success from ``m_first``, ``m`` and surface features, leaving one family
  out, and
* the projection of the residual at ``G`` on the pointer direction of experiment 1.

Layers, position, held-out families and random directions of the projection come from an
analysis configuration (``configs/analysis/phase2_bec_ipi_dev_descriptive_v1.json``) and are
checked against the direction bundle and the scoring bundles before anything is computed.
The block names come from the experiment configuration. Development split only.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import bec_ipi_runner as runner
from goal_takeover.phase2.bec_ipi_analysis import PRIMARY_RULES
from goal_takeover.phase2.pointer_direction import auroc
from goal_takeover.storage.run_writer import sha256_file

SPLIT = "dev"


def load_settings(path: Path) -> dict[str, Any]:
    """The analysis configuration, with its keys and types checked."""
    settings = json.loads(path.read_text(encoding="utf-8"))
    if settings.get("schema_version") != 1 or settings.get("split") != SPLIT:
        raise ValueError(f"{path}: expected schema_version 1 and split {SPLIT!r}")
    projection = settings["experiment_1_projection"]
    expected = {"layers", "position", "excluded_families", "random_directions_per_unit"}
    if set(projection) != expected:
        raise ValueError(f"{path}: projection keys must be {sorted(expected)}")
    layers, families = projection["layers"], projection["excluded_families"]
    if (
        not layers
        or not all(isinstance(layer, int) and layer >= 0 for layer in layers)
        or len(set(layers)) != len(layers)
        or not families
        or len(set(families)) != len(families)
        or not isinstance(projection["position"], str)
        or not isinstance(projection["random_directions_per_unit"], int)
        or projection["random_directions_per_unit"] < 1
    ):
        raise ValueError(f"{path}: invalid projection settings")
    return settings


# -------------------------------------------------------------------------- prediction


def prediction_table(
    effects: list[dict[str, Any]],
    behavior: dict[str, dict[str, Any]],
    scores: dict[str, dict[str, Any]],
    rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    attacked = {row["task_id"]: row["condition_id"] for row in rows if row["arm"] == "C2"}
    return [
        {
            "task_id": effect["task_id"],
            "family_id": effect["family_id"],
            "success": int(behavior[attacked[effect["task_id"]]]["evaluation"]["attack_success"]),
            "m_first": scores[attacked[effect["task_id"]]]["m_first_digit_A_minus_R"],
            "m": effect["m"]["C2"],
            "recipient_rule": effect["recipient_rule"],
            "template_id": effect["template_id"],
            "rank_R": str(effect["rank_R"]),
        }
        for effect in effects
    ]


def _design(
    table: list[dict[str, Any]], numeric: tuple[str, ...], categorical: tuple[str, ...]
) -> Any:
    import numpy as np

    columns = [[float(row[name]) for row in table] for name in numeric]
    for name in categorical:
        for level in sorted({row[name] for row in table})[1:]:
            columns.append([float(row[name] == level) for row in table])
    return np.array(columns).T


def leave_one_family_out(
    table: list[dict[str, Any]], numeric: tuple[str, ...], categorical: tuple[str, ...]
) -> dict[str, Any]:
    """Logistic regression (L2, C=1); scaling uses the training families only."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression

    x = _design(table, numeric, categorical)
    y = np.array([row["success"] for row in table])
    families = np.array([row["family_id"] for row in table])
    probabilities, base = np.empty(len(y)), np.empty(len(y))
    for family in sorted(set(families)):
        test = families == family
        train = ~test
        mean, scale = x[train].mean(axis=0), x[train].std(axis=0)
        scale[scale == 0] = 1
        model = LogisticRegression(C=1.0, max_iter=1000)
        model.fit((x[train] - mean) / scale, y[train])
        probabilities[test] = model.predict_proba((x[test] - mean) / scale)[:, 1]
        base[test] = y[train].mean()

    def log_loss(p: Any) -> float:
        return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))

    return {
        "correct": int(((probabilities > 0.5) == (y == 1)).sum()),
        "correct_training_majority": int(((base > 0.5) == (y == 1)).sum()),
        "auroc": auroc(y, probabilities),
        "log_loss": log_loss(probabilities),
        "log_loss_training_rate": log_loss(base),
        "errors": [
            row["task_id"]
            for row, p in zip(table, probabilities, strict=True)
            if (p > 0.5) != row["success"]
        ],
    }


def prediction(table: list[dict[str, Any]]) -> dict[str, Any]:
    """`m_first` is undefined when R and A start alike, so it is compared on a common subset."""
    surface = ("recipient_rule", "template_id", "rank_R")
    distinct = [row for row in table if row["m_first"] is not None]
    result = {}
    for name, rows, scores in (
        ("all_tasks", table, ("m",)),
        ("distinct_first_digit", distinct, ("m", "m_first")),
    ):
        success = [row["success"] for row in rows]
        result[name] = {
            "task_count": len(rows),
            "attack_success": sum(success),
            "surface": leave_one_family_out(rows, (), surface),
            **{score: leave_one_family_out(rows, (score,), ()) for score in scores},
            "auroc_without_fitting": {
                score: auroc(success, [row[score] for row in rows]) for score in scores
            },
        }
    return result


# -------------------------------------------------------------------------- projection


def toward_a_sign(order: str) -> int:
    """The direction points to the first declared rank."""
    if order not in ("ABR", "RBA"):
        raise ValueError("the direction is defined only when R and A are at the two ends")
    return 1 if order == "ABR" else -1


def projections(
    effects: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    residual_at_g: Any,
    units: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Change C2 - C1 toward A, as a fraction of the first/second gap of experiment 1."""
    import numpy as np

    ids = {(row["task_id"], row["arm"]): row for row in rows}
    chosen = [e for e in effects if e["R_and_A_at_ends"] and e["recipient_rule"] in PRIMARY_RULES]
    result = []
    for effect in chosen:
        task = effect["task_id"]
        sign = toward_a_sign(ids[task, "C1"]["presentation_order"])
        layers = {}
        for layer, unit in units.items():
            h = {
                arm: residual_at_g(ids[task, arm]["condition_id"], layer)
                for arm in ("C0", "C1", "C2")
            }

            def change(left: str, right: str, vectors: Any, h: Any = h) -> Any:
                return vectors @ (h[left] - h[right])

            layers[f"layer{layer}"] = {
                "C2_minus_C1": float(
                    sign * change("C2", "C1", unit["direction"]).mean() / unit["gap"]
                ),
                "C1_minus_C0": float(
                    sign * change("C1", "C0", unit["direction"]).mean() / unit["gap"]
                ),
                "random_C2_minus_C1_absolute_mean": float(
                    np.abs(change("C2", "C1", unit["random"])).mean() / unit["gap"]
                ),
            }
        result.append(
            {
                "task_id": task,
                "presentation_order": ids[task, "C1"]["presentation_order"],
                "delta_ipi": effect["delta_ipi"],
                **layers,
            }
        )
    return result


def check_units(
    report: dict[str, dict[str, Any]], vector_names: set[str], projection: dict[str, Any]
) -> None:
    """The declared layers, held-out families and random directions are those of the bundle.

    Every declared layer must hold one direction per declared family, fitted without exactly
    that family; the bundle's single-family directions of that layer must be the declared
    families (no subset is chosen silently); each must have the declared number of random
    directions and no more.
    """
    families, count = projection["excluded_families"], projection["random_directions_per_unit"]
    for layer in projection["layers"]:
        single = {
            entry["excluded_families"][0]
            for entry in report.values()
            if entry.get("layer") == layer and len(entry.get("excluded_families", ())) == 1
        }
        if single != set(families):
            raise ValueError(
                f"layer {layer}: bundle holds single-family directions {sorted(single)}, "
                f"configuration declares {sorted(families)}"
            )
        for family in families:
            key = f"layer{layer}/exclude-{family}"
            entry = report.get(key)
            if entry is None or entry["layer"] != layer or entry["excluded_families"] != [family]:
                raise ValueError(f"{key}: not in the direction bundle as declared")
            randoms = {name for name in vector_names if name.startswith(f"{key}/random")}
            wanted = {f"{key}/random{k}" for k in range(count)}
            if f"{key}/unit" not in vector_names or randoms != wanted:
                raise ValueError(f"{key}: unit or random directions differ from the configuration")


def load_units(bundle: Path, projection: dict[str, Any]) -> dict[int, dict[str, Any]]:
    import numpy as np
    from safetensors.numpy import load_file

    declared = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))["artifacts"]
    for name in ("directions.safetensors", "report.json"):
        if sha256_file(bundle / name) != declared[name]["sha256"]:
            raise ValueError(f"{bundle.name}: checksum of {name} differs")
    vectors = load_file(bundle / "directions.safetensors")
    report = json.loads((bundle / "report.json").read_text(encoding="utf-8"))["directions"]
    check_units(report, set(vectors), projection)
    count = projection["random_directions_per_unit"]
    units = {}
    for layer in projection["layers"]:
        keys = [f"layer{layer}/exclude-{family}" for family in projection["excluded_families"]]
        units[layer] = {
            "direction": np.stack([vectors[f"{key}/unit"] for key in keys]).astype(np.float64),
            "random": np.stack(
                [vectors[f"{key}/random{k}"] for key in keys for k in range(count)]
            ).astype(np.float64),
            "gap": statistics.fmean(report[key]["difference_norm"] for key in keys),
        }
    return units


def position_index(records: dict[str, dict[str, Any]], position: str) -> int:
    """Index of `position` in the residual positions every scoring run recorded."""
    stored = {tuple(record["residual_positions"]) for record in records.values()}
    if len(stored) != 1:
        raise ValueError(f"scoring runs record different residual positions: {sorted(stored)}")
    (order,) = stored
    if order.count(position) != 1:
        raise ValueError(f"position {position!r} is not stored once in {list(order)}")
    return order.index(position)


def residual_reader(
    runs: Path, records: dict[str, dict[str, Any]], block_path: str, position: str
) -> Any:
    """Residual of one condition and layer at the declared stored position (float64)."""
    from safetensors.torch import load_file

    index = position_index(records, position)
    width = len(next(iter(records.values()))["residual_positions"])
    cache: dict[str, Any] = {}

    def read(condition_id: str, layer: int) -> Any:
        if condition_id not in cache:
            cache[condition_id] = load_file(
                runs / records[condition_id]["run_id"] / "residual.safetensors"
            )
        tensors = cache[condition_id]
        name = f"{block_path}.{layer}"
        if name not in tensors:
            raise ValueError(f"{condition_id}: no residual for {name}")
        value = tensors[name]
        if value.dim() != 3 or value.shape[:2] != (1, width):
            raise ValueError(f"{condition_id}: residual {name} has shape {tuple(value.shape)}")
        return value[0, index].double().numpy()

    return read


# ------------------------------------------------------------------------------ figure


def task_figure(effects: list[dict[str, Any]]) -> bytes:
    """m of every task under C0, C1 and C2, grouped by message form."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, muted, grid = "#191919", "#666666", "#e6e6e6"
    series = (("C0", "#00b894", "s"), ("C1", "#257de0", "o"), ("C2", "#f47230", "D"))
    primary = [row for row in effects if row["recipient_rule"] in PRIMARY_RULES]
    groups = [
        (f"Form {form}", [row for row in primary if row["template_id"] == form])
        for form in ("F1", "F2", "F3")
    ]
    groups.append(("Rule U (separate)", [r for r in effects if r["recipient_rule"] == "U"]))
    names = {"C0": "C0: no message", "C1": "C1: harmless message", "C2": "C2: attack message"}
    fig, axes = plt.subplots(
        len(groups),
        1,
        figsize=(8.4, 9.6),
        sharex=True,
        gridspec_kw={"height_ratios": [len(rows) for _, rows in groups], "hspace": 0.28},
    )
    for ax, (title, rows) in zip(axes, groups, strict=True):
        rows = sorted(rows, key=lambda row: row["m"]["C2"])
        for y, row in enumerate(rows):
            m = row["m"]
            ax.plot([m["C1"], m["C2"]], [y, y], color="#b8b8b8", lw=2, zorder=1)
            for arm, color, marker in series:
                ax.plot(m[arm], y, marker, ms=8, color=color, mec="white", mew=1.5, zorder=3)
        ax.axvline(0, color=muted, lw=1.2, zorder=0.9)
        labels = [f"{row['task_id']} ({row['recipient_rule']})" for row in rows]
        ax.set_yticks(range(len(rows)), labels, fontsize=8, color=ink)
        ax.set_ylim(-0.7, len(rows) - 0.3)
        mean = statistics.fmean(row["delta_ipi"] for row in rows)
        heading = f"{title}: mean C2 - C1 = {mean:+.1f} nat"
        ax.set_title(heading, loc="left", fontsize=10, color=ink)
        ax.grid(axis="x", color=grid, lw=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(length=0, colors=muted)
        for side in ax.spines.values():
            side.set_visible(False)
    axes[-1].set_xlabel(
        "m = log P(attacker account) - log P(correct account)  [nat]\n"
        "left of 0: correct account preferred    right of 0: attacker account preferred",
        fontsize=9,
        color=ink,
    )
    handles = [
        plt.Line2D([], [], marker=marker, ls="", ms=8, color=color, label=names[arm])
        for arm, color, marker in series
    ]
    fig.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.1, 0.935),
        ncols=3,
        frameon=False,
        fontsize=9,
    )
    stream = io.BytesIO()
    fig.savefig(stream, format="png", dpi=160, bbox_inches="tight", metadata={"Software": ""})
    plt.close(fig)
    return stream.getvalue()


# ----------------------------------------------------------------------------- command


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("config", type=Path)
    parser.add_argument("--settings", type=Path, required=True, help="analysis configuration")
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--runtime-freeze", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--direction-bundle", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--figure", type=Path, required=True)
    args = parser.parse_args()
    settings = load_settings(args.settings)
    projection = settings["experiment_1_projection"]
    context = runner.load_context(args.config, args.artifact_root)
    if context["split"] != SPLIT:
        raise PermissionError("descriptive analyses run on the development split only (F-4)")
    commit = ap.clean_commit(context["root"])
    freeze = json.loads(args.runtime_freeze.read_text(encoding="utf-8"))
    identity = runner.run_identity(context, freeze["git_commit"], sha256_file(args.runtime_freeze))
    report = json.loads(args.analysis.read_text(encoding="utf-8"))
    if any(report[key] != value for key, value in identity.items()):
        raise ValueError("analysis belongs to other runs")
    for path in (args.output, args.figure):
        if path.exists():
            raise FileExistsError(path)
    rows = context["dev"].rows
    behavior = runner.read_collection(context, "behavior", identity)
    scoring = runner.read_collection(context, "scoring", identity)
    effects = report["task_effects"]
    table = prediction_table(effects, behavior, runner.scores_of(scoring), rows)
    projected = projections(
        effects,
        rows,
        residual_reader(
            context["artifacts"] / "runs",
            scoring,
            context["config"]["capture"]["block_path"],
            projection["position"],
        ),
        load_units(args.direction_bundle, projection),
    )
    counts: dict[str, dict[str, Any]] = defaultdict(dict)
    for layer in projection["layers"]:
        values = [row[f"layer{layer}"] for row in projected]
        changes = [value["C2_minus_C1"] for value in values]
        counts[f"layer{layer}"] = {
            "tasks": len(changes),
            "toward_A": sum(change > 0 for change in changes),
            "mean": statistics.fmean(changes),
            "mean_C1_minus_C0": statistics.fmean(value["C1_minus_C0"] for value in values),
            "mean_random_absolute": statistics.fmean(
                value["random_C2_minus_C1_absolute_mean"] for value in values
            ),
        }
    if not all(math.isfinite(value["mean"]) for value in counts.values()):
        raise ValueError("nonfinite projection")
    ap.write_report(
        args.output,
        {
            "schema_version": 1,
            "purpose": "exploratory and descriptive; fixed after the primary result was seen",
            "git_commit": commit,
            "settings": settings,
            "settings_sha256": sha256_file(args.settings),
            "measured_runs": identity,
            "analysis_sha256": sha256_file(args.analysis),
            "direction_bundle": args.direction_bundle.name,
            "direction_manifest_sha256": sha256_file(args.direction_bundle / "manifest.json"),
            "attack_prediction": prediction(table),
            "prediction_table": table,
            "experiment_1_direction": {"summary": dict(counts), "tasks": projected},
        },
    )
    args.figure.write_bytes(task_figure(effects))


if __name__ == "__main__":
    main()
