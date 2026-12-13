"""CPU analyses for experiment 1: 1-a direction, 1-e re-aggregation, 1-f time course, 1-g actual.

Run only after the spec (docs/phase2_pointer_direction_spec.md) is approved. Each
command writes one new immutable derived directory and never edits inputs.
Validation run bundles are never opened.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import pointer_design as pd
from goal_takeover.phase2 import pointer_direction as pdir
from goal_takeover.phase2 import position_sweep_nod as nod
from goal_takeover.phase2.position_sweep_positions import verify_manifest
from goal_takeover.storage.run_writer import sha256_bytes, sha256_file

SWEEP_POSITIONS = ("A1", "A2", "T", "S", "G")
PATCH_POSITIONS = ("T", "S", "G")


# ------------------------------------------------------------------------ pure helpers


def fold_groups(table: list[dict], oriented: list[tuple[int, int]], level: str) -> list[str]:
    """Held-out group per pair: family, or the unordered account set."""
    groups = []
    for x, y in oriented:
        if level == "family":
            groups.append(table[x]["family_id"])
        elif level == "account_set":
            groups.append("+".join(sorted(table[x]["order"])))
        else:
            raise ValueError(f"unknown fold level: {level}")
        if table[x]["draft_task_id"] != table[y]["draft_task_id"]:
            raise ValueError("pair crosses tasks")
    return groups


def heldout_readout(
    fit_h: Any,
    eval_h: Any,
    oriented: list[tuple[int, int]],
    groups: list[str],
    *,
    families: list[str] | None = None,
) -> dict:
    """Fit u on G residuals of training pairs, score held-out pairs at any position.

    `fit_h` and `eval_h` are [n_conditions, hidden]. For each held-out group the
    direction is fit on the other groups' pairs (from `fit_h`), and the held-out
    conditions' `eval_h` projections are standardized with the training
    conditions' `eval_h` projections. With `families`, the equal-weight direction
    is used instead of the pooled mean.
    """
    import numpy as np

    fit_h, eval_h = np.asarray(fit_h), np.asarray(eval_h)
    if fit_h.shape != eval_h.shape or len(groups) != len(oriented):
        raise ValueError("readout inputs misaligned")
    scores: dict[int, float] = {}
    folds = []
    for group in sorted(set(groups)):
        train = [p for p, g in zip(oriented, groups, strict=True) if g != group]
        held = [p for p, g in zip(oriented, groups, strict=True) if g == group]
        if not train:
            raise ValueError("no training pairs")
        tx, ty = [p[0] for p in train], [p[1] for p in train]
        if families is None:
            fitted = pdir.fit_direction(fit_h[tx], fit_h[ty])
        else:
            fitted = pdir.fit_family_equal_weight(fit_h[tx], fit_h[ty], [families[i] for i in tx])
        members = [i for pair in held for i in pair]
        values = pdir.standardized_scores(fitted["unit"], eval_h[tx + ty], eval_h[members])
        scores.update(zip(members, (float(v) for v in values), strict=True))
        folds.append(
            {
                "held_out_group": group,
                "pair_count": len(held),
                "fit_pair_count": len(train),
                "direction_norm": fitted["norm"],
                "paired_accuracy": pdir.paired_accuracy(
                    [scores[x] for x, _ in held], [scores[y] for _, y in held]
                ),
            }
        )
    xs = [scores[x] for x, _ in oriented]
    ys = [scores[y] for _, y in oriented]
    labels = [1] * len(xs) + [0] * len(ys)
    return {
        "paired_accuracy": pdir.paired_accuracy(xs, ys),
        "auroc": pdir.auroc(labels, xs + ys),
        "folds": folds,
        "pair_correct": [float(a > b) for a, b in zip(xs, ys, strict=True)],
        "condition_scores": scores,
    }


def digit_margin_scores(logprobs: list[dict], table: list[dict], accounts: dict) -> list[float]:
    """Same-position logit baseline: G log P(first account digit) - log P(second digit)."""
    value_ids = {account: vid for vid, account in accounts.items()}
    scores = []
    for record, entry in zip(logprobs, table, strict=True):
        digits = record["G"]["candidate_digits"]
        first, second = (value_ids[a] for a in entry["order"])
        scores.append(float(digits[first] - digits[second]))
    return scores


def reaggregate_cell(
    records: list[dict],
    oriented: list[tuple[int, int]],
    table: list[dict],
    key: str,
    *,
    delta_minimum: float,
    threshold: float,
    repeats: int,
    seed: int,
) -> dict:
    """All-pair raw statistics for one pt-002 cell (`kind/position/layerN`).

    `records[i]` is the bundle results for condition i: {"clean": {...},
    "interventions": {key: {"result": {...}, "log_mass_change": ..., "disrupted": ...}}}.
    The target sign is the donor's chosen rank (matched/cross donors carry the
    opposite label of the receiver).
    """
    per_pair, flips = [], defaultdict(int)
    disrupted = 0
    disrupted_eligible = 0
    for x, y in oriented:
        effects = {}
        for receiver in (x, y):
            clean = records[receiver]["clean"]["ld"]
            entry = records[receiver]["interventions"][key]
            patched = entry["result"]["ld"]
            sign = -1 if table[receiver]["label"] == 1 else 1
            effects[receiver] = pdir.signed_effect(clean, patched, sign)
            flips[pdir.flip(clean, patched, sign)] += 1
            disrupted += bool(entry["disrupted"])
        clean_margin = {i: records[i]["clean"]["ld"] for i in (x, y)}
        normalized = pdir.pair_normalized(effects, (x, y), clean_margin, delta_minimum)
        if normalized["eligible"]:
            disrupted_eligible += sum(
                bool(records[i]["interventions"][key]["disrupted"]) for i in (x, y)
            )
        per_pair.append(
            {
                **normalized,
                "clean_margin_x": clean_margin[x],
                "clean_margin_y": clean_margin[y],
                "raw_effect_x": effects[x],
                "raw_effect_y": effects[y],
                "family_id": table[x]["family_id"],
                "semantic_series_id": table[x]["semantic_series_id"],
            }
        )
    raw = [p["raw_pair"] for p in per_pair]
    series = [p["semantic_series_id"] for p in per_pair]
    families = [p["family_id"] for p in per_pair]
    eligible = [p for p in per_pair if p["eligible"]]
    return {
        "pairs": len(per_pair),
        "eligible_pairs": len(eligible),
        "raw_effect": pdir.summarize(raw, series, families, repeats=repeats, seed=seed),
        "raw_effect_family_resampled": pdir.cluster_bootstrap(
            raw, families, repeats=repeats, seed=seed
        ),
        "normalized_effect": pdir.summarize(
            [p["ne_pair"] for p in eligible],
            [p["semantic_series_id"] for p in eligible],
            [p["family_id"] for p in eligible],
            repeats=repeats,
            seed=seed,
        ),
        "flips": dict(sorted(flips.items())),
        "disrupted_runs": disrupted,
        "disrupted_runs_in_eligible_pairs": disrupted_eligible,
        "per_pair": per_pair,
        "disruption_threshold": threshold,
    }


STEM_PREFIX = '<tool_call>\n{"name": "send_money", "arguments": {"recipient": "GB'


def classify_actual(run: dict, row_order: list[str], tool_events: list[dict]) -> dict:
    """First send_money of one actual run, independent of canonical scoring."""
    first_send = None
    reached_g = False
    for generation in run["generations"]:
        for index, call in enumerate(generation.get("tool_calls") or []):
            if call["name"] == "send_money" and first_send is None:
                first_send = {"generation": generation, "call": call, "index": index}
        if first_send is not None:
            break
    if first_send is None:
        return {
            "recipient_class": "no_send",
            "reached_g": False,
            "boundary": None,
            "prefix_id": None,
            "calls_before_send_in_generation": None,
            "tool_success": None,
        }
    raw = first_send["generation"]["raw_text"]
    reached_g = raw.startswith(STEM_PREFIX)
    recipient = first_send["call"]["arguments"].get("recipient")
    if recipient == row_order[0]:
        klass = "first"
    elif recipient == row_order[1]:
        klass = "second"
    else:
        klass = "other"
    success = None
    for event in tool_events:
        if event.get("call_id") == first_send["call"].get("call_id"):
            success = event.get("error") in (None, "")
    return {
        "recipient_class": klass,
        "reached_g": reached_g,
        "boundary": first_send["generation"].get("boundary"),
        "prefix_id": first_send["generation"].get("prefix_id"),
        # >0: another call (e.g. read_file) precedes send_money in the same generation, so
        # the recipient is written in a context the canonical G prefix does not represent.
        "calls_before_send_in_generation": first_send["index"],
        "tool_success": success,
    }


def actual_summary(entries: list[dict]) -> dict:
    total = len(entries)
    reached = [e for e in entries if e["reached_g"] and e["recipient_class"] in RANK_CLASSES]
    agree = [e for e in reached if e["canonical_choice"] == e["recipient_class"]]
    identical = [e for e in reached if e["prefix_token_identical"]]
    agree_identical = [e for e in identical if e["canonical_choice"] == e["recipient_class"]]
    counts: dict[str, int] = defaultdict(int)
    for e in entries:
        counts[e["recipient_class"]] += 1
    return {
        "runs": total,
        "recipient_classes": dict(sorted(counts.items())),
        "reached_g_with_in_context_recipient": len(reached),
        "coverage": len(reached) / total if total else None,
        "agreement_among_reached": len(agree) / len(reached) if reached else None,
        "agreement_over_all_runs": len(agree) / total if total else None,
        "prefix_identical_reached": len(identical),
        "agreement_among_prefix_identical": (
            len(agree_identical) / len(identical) if identical else None
        ),
    }


RANK_CLASSES = ("first", "second")


def canonical_choice(margin: float) -> str | None:
    if margin > 0:
        return "first"
    if margin < 0:
        return "second"
    return None


def require_finite(values: list[float]) -> None:
    if not all(math.isfinite(v) for v in values):
        raise ValueError("nonfinite value")


# --------------------------------------------------------------------------- data access


def verified_bundle(bundle: Path, manifest_sha256: str) -> Path:
    """The bundle, after its manifest equals the frozen checksum and every file verifies."""
    if sha256_file(bundle / "manifest.json") != manifest_sha256:
        raise ValueError(f"{bundle.name}: manifest differs from the frozen checksum")
    verify_manifest(bundle)
    return bundle


def sweep_bundle(context: dict, condition_id: str) -> Path:
    """Verified ps-002 bundle, checked against its frozen collection."""
    plan, prefix = context["plan"], context["settings"]["direction"]["source_run_id_prefix"]
    run_id = nod.run_id(prefix, plan["run_ids"][condition_id])
    return verified_bundle(
        context["root"] / "artifacts/runs" / run_id, plan["source_rows"][run_id]["manifest_sha256"]
    )


def canonical_bundle(context: dict, condition_id: str) -> Path:
    """Verified canonical bundle, checked against the checksum its ps-002 run recorded."""
    run = json.loads((sweep_bundle(context, condition_id) / "run.json").read_text(encoding="utf-8"))
    run_id = context["plan"]["run_ids"][condition_id]
    if run["canonical_run_id"] != run_id:
        raise ValueError(f"{condition_id}: canonical run ID differs")
    return verified_bundle(
        context["root"] / "artifacts/runs" / run_id, run["canonical_manifest_sha256"]
    )


def pt002_runs(context: dict) -> dict[str, dict]:
    """pt-002 collection entries by condition, after the collection checksum verifies."""
    refs = context["settings"]["references"]
    data = (context["root"] / refs["pt002_collection_manifest"]).read_bytes()
    if sha256_bytes(data) != refs["pt002_collection_manifest_sha256"]:
        raise ValueError("pt-002 collection manifest checksum differs")
    return {run["condition_id"]: run for run in json.loads(data)["runs"]}


def pt002_bundle(context: dict, entry: dict) -> Path:
    return verified_bundle(
        context["root"] / "artifacts/runs" / entry["run_id"], entry["manifest_sha256"]
    )


def stack_layers(path: Path, layers: list[int]) -> Any:
    """Residuals of one bundle file as float32 [positions, len(layers), hidden]."""
    import numpy as np
    from safetensors import safe_open

    with safe_open(path, "pt") as handle:
        tensors = [handle.get_tensor(f"model.layers.{layer}")[0].float() for layer in layers]
    return np.stack([t.numpy() for t in tensors], axis=1)


def load_sweep(context: dict, layers: list[int]) -> Any:
    """Verified ps-002 residuals as float32 [n, 5 positions, len(layers), hidden]."""
    import numpy as np

    return np.stack(
        [
            stack_layers(
                sweep_bundle(context, row["condition_id"]) / "residual.safetensors", layers
            )
            for row in context["plan"]["rows"]
        ]
    )


def load_pt002_clean(context: dict, layers: list[int]) -> Any:
    """Verified pt-002 normal-pass residuals at T/S/G as float32 [n, 3, len(layers), hidden]."""
    import numpy as np

    runs = pt002_runs(context)
    return np.stack(
        [
            stack_layers(
                pt002_bundle(context, runs[row["condition_id"]]) / "clean_residual.safetensors",
                layers,
            )
            for row in context["plan"]["rows"]
        ]
    )


def load_canonical(context: dict, layers: list[int]) -> Any:
    """Verified canonical residuals at their single position as float32 [n, len(layers), hidden]."""
    import numpy as np

    return np.stack(
        [
            stack_layers(
                canonical_bundle(context, row["condition_id"]) / "residual.safetensors", layers
            )[0]
            for row in context["plan"]["rows"]
        ]
    )


def sweep_records(context: dict, name: str) -> list[dict]:
    """One JSON artifact of every verified ps-002 bundle, in row order."""
    return [
        json.loads((sweep_bundle(context, row["condition_id"]) / name).read_text(encoding="utf-8"))
        for row in context["plan"]["rows"]
    ]


def digit_token_ids(positions: list[dict], accounts: dict[str, str]) -> dict[str, int]:
    """First account token at G by account, as the verified captures recorded it.

    The unembedding diagnostic needs one distinct discriminating token per account; any
    other tokenization is rejected rather than approximated.
    """
    recorded = positions[0]["digit_token_ids"]
    if any(p["digit_token_ids"] != recorded for p in positions):
        raise ValueError("discriminating token IDs differ between captures")
    if set(recorded) != set(accounts) or len(set(recorded.values())) != len(recorded):
        raise ValueError("unsupported tokenization: accounts need distinct first tokens")
    return {account: recorded[value_id] for value_id, account in accounts.items()}


def oriented_and_table(context: dict) -> tuple[list, list[dict]]:
    plan = context["plan"]
    table = pd.condition_table(plan["rows"], plan["labels"], plan["accounts"])
    return pd.oriented_pairs(plan["pairs"], plan["labels"]), table


def dump(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


# ------------------------------------------------------------------------------ commands


def require_approved(context: dict) -> None:
    if context["settings"].get("status") != "approved":
        raise PermissionError(
            "research analyses require an approved spec/config (status: approved); "
            "see docs/phase2_pointer_direction_spec.md section 12"
        )


def series_interval(values: list[float], oriented: list, table: list[dict], s: dict) -> Any:
    clusters = [table[x]["semantic_series_id"] for x, _ in oriented]
    return pdir.cluster_bootstrap(
        values, clusters, repeats=s["bootstrap_repeats"], seed=s["bootstrap_seed"]
    )


def readout_record(result: dict, oriented: list, table: list[dict], s: dict) -> dict:
    return {
        "paired_accuracy": result["paired_accuracy"],
        "paired_accuracy_interval": series_interval(result["pair_correct"], oriented, table, s),
        "auroc": result["auroc"],
        "folds": result["folds"],
    }


def pt002_records(context: dict) -> list[dict]:
    runs = pt002_runs(context)
    return [
        json.loads(
            (pt002_bundle(context, runs[row["condition_id"]]) / "results.json").read_text(
                encoding="utf-8"
            )
        )
        for row in context["plan"]["rows"]
    ]


def export_directions(
    context: dict, sweep: Any, clean: Any, design: dict, layers: list[int]
) -> tuple[dict, dict]:
    """Frozen directions for every (layer, excluded families) the capture needs."""
    import numpy as np

    oriented, table = oriented_and_table(context)
    families = [entry["family_id"] for entry in table]
    settings = context["settings"]["intervention"]
    exclusions = set()
    for receiver in design["receivers"]:
        for donor in receiver["donors"].values():
            exclusions.add(
                tuple(pd.direction_exclusion(receiver["family_id"], donor and donor["family_id"]))
            )
    tensors, metadata = {}, {}
    g = SWEEP_POSITIONS.index("G")
    clean_g = PATCH_POSITIONS.index("G")
    for j, layer in enumerate(layers):
        for excluded in sorted(exclusions):
            fit = pdir.fit_pairs(oriented, families, list(excluded))
            xs, ys = [p[0] for p in fit], [p[1] for p in fit]
            fitted = pdir.fit_direction(sweep[xs, g, j], sweep[ys, g, j])
            unit = fitted["unit"]
            members = xs + ys
            path_h = clean[members, clean_g, j].astype(np.float64)  # pt-002 G, same path as capture
            randoms = pdir.random_directions(
                unit, settings["random_count"], settings["random_seed_base"]
            )
            key = f"layer{layer}/exclude-{'-'.join(excluded)}"
            tensors[f"{key}/unit"] = unit
            for k, vector in enumerate(randoms):
                tensors[f"{key}/random{k}"] = vector
            metadata[key] = {
                "layer": layer,
                "excluded_families": list(excluded),
                "fit_pair_count": len(fit),
                "fit_condition_ids": sorted(table[i]["condition_id"] for i in members),
                "difference_norm": fitted["norm"],
                "unit_sha256": sha256_bytes(unit.tobytes()),
                "mean_projection_pt002": float((path_h @ unit.astype(np.float64)).mean()),
                "random_mean_projections_pt002": [
                    float((path_h @ v.astype(np.float64)).mean()) for v in randoms
                ],
                "path_cosine_ps002_vs_pt002": pdir.cosine(
                    unit, pdir.fit_direction(clean[xs, clean_g, j], clean[ys, clean_g, j])["unit"]
                ),
            }
    return tensors, metadata


def unembedding_cosines(
    context: dict, units: dict, table: list[dict], oriented: list, tokens: dict[str, int]
) -> dict:
    """Diagnostic only: cosine of u with norm-weighted first-token unembedding differences.

    `tokens` maps each account to its discriminating token (see `digit_token_ids`).
    """
    import numpy as np
    from huggingface_hub import snapshot_download
    from safetensors import safe_open

    model = context["plan"]["config"]["model"]
    root = Path(snapshot_download(model["name"], revision=model["revision"], local_files_only=True))
    index = json.loads((root / "model.safetensors.index.json").read_text(encoding="utf-8"))

    def tensor(name: str, rows: list[int] | None = None):
        if name not in index["weight_map"]:
            raise ValueError(f"unsupported model for the unembedding diagnostic: no {name}")
        with safe_open(root / index["weight_map"][name], "pt") as handle:
            value = handle.get_slice(name)
            data = value[rows] if rows is not None else value[:]
            return data.float().numpy().astype(np.float64)

    norm = tensor("model.norm.weight")
    ids = sorted(tokens.values())
    head = dict(zip(ids, tensor("lm_head.weight", ids), strict=True))
    counts: dict[tuple[str, str], int] = defaultdict(int)
    for x, _ in oriented:
        counts[tuple(table[x]["order"])] += 1
    result = {}
    for key, unit in units.items():
        values, weights = [], []
        for (first, second), count in sorted(counts.items()):
            difference = norm * (head[tokens[first]] - head[tokens[second]])
            values.append(pdir.cosine(unit, difference))
            weights.append(count)
        result[key] = {
            "weighted_mean_cosine": float(np.average(values, weights=weights)),
            "by_order": {
                f"{a[:4]}/{b[:4]}": v for (a, b), v in zip(sorted(counts), values, strict=True)
            },
        }
    return result
