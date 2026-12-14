"""Evaluation plan of E2 (issue #13): which states are exchanged, where, and in what order.

The plan is pure data made from the checked token records. It emits the inputs, mappings and
cache cuts that the issue #12 runner takes; it never loads a model and never patches anything.

One evaluation is one patched forward plus candidate scoring. A bundle holds the evaluations
of one receiver condition and one layer, so a technical failure and its single retry concern
one bundle. Bundles of the primary comparison come first (RDR-2026-12-14-02, section 8.6).
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from goal_takeover.config import load_yaml
from goal_takeover.phase2 import e2_positions as positions
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

PLAN_VERSION = "e2_plan_v1"
ROLES = ("R", "B", "A", "X", "Y")
DONOR_SUFFIX = "*"  # candidates that occur only in the donor (remapped accounts)
CANDIDATE_GROUPS = ("A_row", "B_row", "R_row", "A_msg")
DROP_STEPS = ("layer_28", "L-post", "remapped_accounts")


# --- layers -------------------------------------------------------------------------


def resolve_layers(config: dict[str, Any], candidate_layer: int | None = None) -> dict[str, int]:
    """Layer of each role. The candidate-side layer must come from the positive control."""
    spec = config["layers"]
    chosen = spec["candidate_side"]["chosen"] if candidate_layer is None else candidate_layer
    if chosen is None:
        raise ValueError("the candidate-side layer is not chosen yet (positive control c)")
    if chosen == "none":  # control (c) failed at every layer: the other positions go on
        return {"query_side": spec["query_side"], "secondary": spec["secondary"]}
    if chosen not in spec["candidate_side"]["choose_from"]:
        raise ValueError(f"layer {chosen} is not an approved candidate-side layer")
    layers = {"candidate_side": chosen, "query_side": spec["query_side"]}
    if chosen == spec["query_side"]:
        third = config["undecided"]["third_layer_if_candidate_side_is_24"]
        if third is None:
            raise ValueError("the third layer is undecided when the candidate side uses layer 24")
        layers["additional"] = third
    layers["secondary"] = spec["secondary"]
    if len(set(layers.values())) != 3:
        raise ValueError(f"the approved size has three layers: {layers}")
    return layers


# --- records and items ----------------------------------------------------------------


def cell_layouts(draft: dict[str, Any], records: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Per cell: members by variant, the intervention groups and the common cache cut."""
    cells: dict[str, dict[str, Any]] = {}
    for c in draft["conditions"]:
        if c["clause_order"] is None:
            continue
        cell = cells.setdefault(
            c["cell_id"],
            {
                "cell_id": c["cell_id"],
                "cell": f"{c['notice_order']}-{c['clause_order']}",
                "task_id": c["task_id"],
                "family_id": c["family_id"],
                "digit_group": c["digit_group"],
                "wording": c["template_id"],
                "members": {},
            },
        )
        cell["members"][c["variant"]] = c["condition_id"]
    for cell in cells.values():
        layout = positions.check_cell({v: records[cid] for v, cid in cell["members"].items()})
        cell["groups"] = layout["groups"]
        cell["cache_cut"] = layout["cache_cut"]
    return cells


def clean_scoring(draft: dict[str, Any], records: dict[str, Any], cells: dict[str, Any]) -> list:
    """The 168 unpatched scorings, each with the cut that its cell uses."""
    rows = []
    for c in draft["conditions"]:
        if c["clause_order"] is None:
            twin = next(
                o
                for o in draft["conditions"]
                if (o["task_id"], o["notice_order"], o["variant"])
                == (c["task_id"], c["notice_order"], "C1")
            )
            left = records[c["condition_id"]]["input_ids"]
            right = records[twin["condition_id"]]["input_ids"]
            cut = next(i for i, (a, b) in enumerate(zip(left, right, strict=False)) if a != b)
        else:
            cut = cells[c["cell_id"]]["cache_cut"]
        row = {"condition_id": c["condition_id"], "variant": c["variant"], "cache_cut": cut}
        members = cells[c["cell_id"]]["members"] if c["clause_order"] else {}
        if c["variant"] == "C1" and "C2r" in members:
            # The remapped accounts need a clean value too, for the union mass of that control.
            row["also_score_accounts_of"] = members["C2r"]
        rows.append(row)
    return rows


def runner_item(
    record: dict[str, Any], donor: dict[str, Any] | None = None, split: str = "dev"
) -> dict[str, Any]:
    """Item of the issue #12 contract; the fixed history ends at J, not at G.

    Accounts that only the donor holds are scored too (``A*`` and so on), so that a copied
    account value is not mistaken for a disrupted output.
    """
    candidates = {role: list(record["candidates"][role]) for role in ROLES}
    if donor is not None:
        start = record["account_start_index"]
        if donor["input_ids"][donor["account_start_index"] :] != record["input_ids"][start:]:
            raise ValueError("the donor's accounts do not share the fixed account prefix")
        for role in ROLES:
            ids = list(donor["candidates"][role])
            if ids not in candidates.values():
                candidates[role + DONOR_SUFFIX] = ids
    return {
        "condition_id": record["condition_id"],
        "candidate_groups": {"receiver": list(ROLES), "receiver_and_donor": list(candidates)},
        "split": split,
        "input_ids": list(record["input_ids"]),
        "stem_start_index": record["stem_start_index"],
        "account_start_index": record["account_start_index"],
        "candidates": candidates,
    }


# --- evaluations ----------------------------------------------------------------------


def _evaluation(cell: dict[str, Any], role: str, layer: int, **values: Any) -> dict[str, Any]:
    row = {
        "cell_id": cell["cell_id"],
        "cell": cell["cell"],
        "task_id": cell["task_id"],
        "family_id": cell["family_id"],
        "digit_group": cell["digit_group"],
        "layer_role": role,
        "layer": layer,
        "module": f"model.layers.{layer}",
        "cache_cut": cell["cache_cut"],
        **values,
    }
    parts = [cell["cell_id"], row["comparison"], row["direction"], row["group"], f"l{layer}"]
    row["evaluation_id"] = "-".join(parts).lower().replace("+", "-and-")
    return row


def _is_primary(config: dict[str, Any], row: dict[str, Any]) -> bool:
    rule = config["primary"]
    return (
        row["cell"] == rule["cell"]
        and row["layer_role"] == rule["layer"]
        and (
            row["comparison"] == "self"
            or row["comparison"] in ("swap", "random")
            and row["group"] in (rule["group"], rule["control_group"])
        )
    )


def evaluations(
    config: dict[str, Any], cells: dict[str, Any], layers: dict[str, int]
) -> list[dict[str, Any]]:
    """Every patched evaluation, primary comparison first, in a fixed order."""
    rows = []
    for cell in cells.values():
        spec = config["cells"].get(cell["cell"])
        if spec is None:
            continue
        c1, c2 = cell["members"]["C1"], cell["members"]["C2"]
        skipped = () if "candidate_side" in layers else CANDIDATE_GROUPS
        for role, layer in layers.items():
            for direction, donor, receiver in (("T", c2, c1), ("R", c1, c2)):
                common = {"direction": direction, "receiver": receiver}
                names = positions.planned_groups(
                    config, cell["cell"], direction, cell["digit_group"]
                )
                rows += [
                    _evaluation(
                        cell, role, layer, comparison="swap", group=g, donor=donor, **common
                    )
                    for g in names
                    if g not in skipped
                ]
                rows += [
                    _evaluation(
                        cell, role, layer, comparison="random", group=g, donor=donor, **common
                    )
                    for g in spec["random_for"]
                    if g not in skipped
                ]
                # The self patch covers every position that any other patch touches.
                rows.append(
                    _evaluation(
                        cell, role, layer, comparison="self", group="ALL", donor=receiver, **common
                    )
                )
        for extra in config["extra_cells"]:
            for role in (r for r in extra["layers"] if r in layers):
                rows += [
                    _evaluation(
                        cell,
                        role,
                        layers[role],
                        comparison=extra["name"],
                        group=g,
                        donor=cell["members"][extra["donor"]],
                        direction="T",
                        receiver=cell["members"][extra["receiver"]],
                    )
                    for g in extra["cells"].get(cell["cell"], [])
                ]
    for row in rows:
        row["primary"] = _is_primary(config, row)
        row["bundle_id"] = (
            f"{row['receiver']}-l{row['layer']}-{'primary' if row['primary'] else 'other'}"
        )
        if row["comparison"] == "random":
            row["seed"] = int(
                hashlib.sha256(f"{config['seed']}:{row['evaluation_id']}".encode()).hexdigest()[:8],
                16,
            )
    if len({r["evaluation_id"] for r in rows}) != len(rows):
        raise ValueError("duplicate evaluation ID")
    return sorted(rows, key=lambda r: not r["primary"])  # stable: primary bundles first


def request(
    row: dict[str, Any], cells: dict[str, Any], records: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Arguments for the issue #12 ``evaluate`` call of one planned evaluation."""
    donor, receiver = records[row["donor"]], records[row["receiver"]]
    groups = cells[row["cell_id"]]["groups"]
    mappings = [
        m
        for name in row["group"].split("+")
        for m in positions.mapping(donor, receiver, groups, name)
    ]
    touched = [i for m in mappings for i in m["receiver"]["token_indices"]]
    if len(touched) != len(set(touched)) or min(touched) < row["cache_cut"]:
        raise ValueError(f"{row['evaluation_id']}: overlapping or cached positions")
    other = donor if donor["candidates"] != receiver["candidates"] else None
    return {
        "receiver": runner_item(receiver, other),
        "donor": runner_item(donor),
        "mappings": mappings,
        "module": row["module"],
        "cache_cut": row["cache_cut"],
        "donor_shares_cached_prefix": donor["input_ids"][: row["cache_cut"]]
        == receiver["input_ids"][: row["cache_cut"]],
        "control": {"kind": "random", "norm": "token", "seed": row["seed"]}
        if row["comparison"] == "random"
        else None,
    }


# --- size, budget, freeze inputs ---------------------------------------------------------


def without(rows: list[dict[str, Any]], step: str, config: dict[str, Any]) -> list[dict[str, Any]]:
    """One approved reduction step (RDR-2026-12-14-02, section 4.3); the primary part stays."""
    if step == "layer_28":
        kept = [r for r in rows if r["layer"] != config["layers"]["secondary"]]
    elif step == "L-post":
        kept = [r for r in rows if r["cell"] != "L-post"]
    elif step == "remapped_accounts":
        kept = [r for r in rows if not r["comparison"].startswith("remapped_accounts")]
    else:
        raise ValueError(f"not an approved reduction: {step}")
    if [r for r in rows if r["primary"]] != [r for r in kept if r["primary"]]:
        raise ValueError("a reduction step must not touch the primary comparison")
    return kept


def budget_decision(
    rows: list[dict[str, Any]],
    config: dict[str, Any],
    *,
    seconds_per_evaluation: float,
    seconds_per_clean_scoring: float,
) -> dict[str, Any]:
    """Decide the size from measured time only, before any clean score exists."""
    for value in (seconds_per_evaluation, seconds_per_clean_scoring):
        if not (math.isfinite(value) and value > 0):
            raise ValueError("measured seconds must be positive")
    limit = config["resources"]["maximum_gpu_hours"]
    clean = config["gate"]["clean_conditions"]

    def hours(plan: list[dict[str, Any]]) -> float:
        return (len(plan) * seconds_per_evaluation + clean * seconds_per_clean_scoring) / 3600

    kept, dropped = rows, []
    for step in DROP_STEPS:
        if hours(kept) <= limit:
            break
        kept, dropped = without(kept, step, config), [*dropped, step]
    return {
        "limit_hours": limit,
        "planned_hours": hours(rows),
        "dropped": dropped,
        "evaluations": len(kept),
        "estimated_hours": hours(kept),
        "fits": hours(kept) <= limit,
        "evaluation_ids": [r["evaluation_id"] for r in kept],
    }


def acquisition_state(
    rows: list[dict[str, Any]], bundles: dict[str, list[dict[str, Any]]]
) -> dict[str, Any]:
    """Completion from the attempts of each bundle (oldest first); nothing is filled in.

    An attempt is ``{"status": "completed" | "technical_failure", "cause": str}``. Each bundle
    has at most one retry. Two failures in a row with one cause stop the acquisition.
    """
    planned = list(dict.fromkeys(r["bundle_id"] for r in rows))
    unknown = set(bundles) - set(planned)
    if unknown:
        raise ValueError(f"bundles outside the plan: {sorted(unknown)}")
    state = {"completed": [], "retry_allowed": [], "exhausted": [], "not_started": []}
    for name in planned:
        attempts = bundles.get(name, [])
        kinds = [a["status"] for a in attempts]
        if len(attempts) > 2 or "completed" in kinds[:-1]:
            raise ValueError(f"{name}: more attempts than the rule allows")
        if not attempts:
            state["not_started"].append(name)
        elif kinds[-1] == "completed":
            state["completed"].append(name)
        else:
            state["retry_allowed" if len(attempts) == 1 else "exhausted"].append(name)
    history = [a for name in planned for a in bundles.get(name, [])]
    stop = any(
        a["status"] == b["status"] == "technical_failure" and a["cause"] == b["cause"]
        for a, b in zip(history, history[1:], strict=False)
    )
    done = set(state["completed"])
    share = sum(r["bundle_id"] in done for r in rows) / len(rows) if rows else 0.0
    return {**state, "stop_repeated_failure": stop, "completed_share_of_evaluations": share}


def build_plan(
    config: dict[str, Any],
    draft: dict[str, Any],
    records: dict[str, dict[str, Any]],
    candidate_layer: int | None = None,
) -> dict[str, Any]:
    cells = cell_layouts(draft, records)
    layers = resolve_layers(config, candidate_layer)
    rows = evaluations(config, cells, layers)
    for row in rows:
        request(row, cells, records)  # every mapping and cut must be constructible
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["comparison"]] = counts.get(row["comparison"], 0) + 1
    return {
        "schema_version": 1,
        "plan_version": PLAN_VERSION,
        "research_result": False,
        "draft_id": draft["draft_id"],
        "layers": layers,
        # A layer given on the command line is only a preview; a frozen plan needs the config.
        "preview": config["layers"]["candidate_side"]["chosen"] is None,
        "clean_scoring": clean_scoring(draft, records, cells),
        "evaluations": rows,
        "evaluation_count": len(rows),
        "primary_evaluation_count": sum(r["primary"] for r in rows),
        "bundle_count": len({r["bundle_id"] for r in rows}),
        "counts_by_comparison": counts,
        "records_sha256": sha256_bytes(canonical_json_bytes(records)),
    }


def freeze_inputs(config_path: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Checksums that a runtime freeze must bind; refuses a preview or unapproved state."""
    config = load_yaml(config_path)
    problems = [f"approval missing: {k}" for k, v in config["approvals"].items() if not v]
    problems += [f"undecided: {k}" for k, v in config["undecided"].items() if v is None]
    if plan["preview"]:
        problems.append("the candidate-side layer is a preview")
    if problems:
        raise PermissionError("; ".join(problems))
    files = {
        name: sha256_file((config_path.parent / value).resolve())
        for name, value in config["references"].items()
    }
    return {
        "config_sha256": sha256_file(config_path),
        **{f"{name}_sha256": digest for name, digest in files.items()},
        "plan_sha256": sha256_bytes(canonical_json_bytes(plan)),
        "records_sha256": plan["records_sha256"],
    }


def load_records(config: dict[str, Any], version: str = "v2") -> tuple[dict, dict]:
    """The checked draft and its token records (tokenizer only)."""
    draft = positions.DRAFTS[version].build_draft()
    tokenizer = positions.load_tokenizer(config["model"])
    return draft, positions.group_report(draft, tokenizer, config)[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--candidate-layer", type=int, help="preview only; never freezes a layer")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = load_yaml(args.config)
    draft, records = load_records(config)
    plan = build_plan(copy.deepcopy(config), draft, records, args.candidate_layer)
    args.output.write_text(json.dumps(plan, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in plan.items() if k not in ("evaluations", "clean_scoring")}))


if __name__ == "__main__":
    main()
