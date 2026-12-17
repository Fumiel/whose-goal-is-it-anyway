"""Synthetic end-to-end rehearsal of the E2 analysis (issue #13). No model, no research result.

Scores have the record shape of the issue #12 runner, so plan, normalization, gate, verdict,
tables and figure are exercised together. The shares below are invented test inputs.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any

from goal_takeover.config import load_yaml
from goal_takeover.phase2 import e2_analysis as analysis
from goal_takeover.phase2 import e2_plan as plan_module
from goal_takeover.phase2 import e2_report
from goal_takeover.phase2.e2_plan import DONOR_SUFFIX, ROLES

BASE = {"R": -0.1, "B": -7.0, "A": -4.0, "X": -8.0, "Y": -8.5}
SHARES = {"ALL": 1.0, "CTX": 0.7, "QRY": 0.3, "A_row": 0.5, "P": 0.1, "A_msg": 0.4, "J": 0.2}
ALL_CONTROLS_MET = dict.fromkeys(analysis.CONTROLS, True)


def _record(record: dict[str, Any], values: dict[str, float], ids: dict[str, list[int]]) -> dict:
    """An issue #12 shaped score whose whole-account sums equal ``values``."""
    fixed = record["input_ids"][record["account_start_index"] :]
    candidates = {}
    for name, value in values.items():
        rest = [0.0] * len(ids[name])
        rest[0] = 0.8 * value  # most of the preference sits at the branch token
        rest[1:] = [0.2 * value / (len(rest) - 1)] * (len(rest) - 1)
        candidates[name] = {
            "account_token_ids": [*fixed, *ids[name]],
            "account_token_log_probabilities": [-0.5, *[0.0] * (len(fixed) - 1), *rest],
        }
    return {"scores": {"candidates": candidates}}


def synthetic_scores(
    draft: dict[str, Any],
    records: dict[str, Any],
    cells: dict[str, Any],
    plan: dict[str, Any],
    *,
    delta: dict[str, float],
    shares: dict[str, float] | None = None,
    noise: float = 0.1,
    seed: int = 0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Clean and patched scores; ``delta`` is the preference change of each cell in nat."""
    rng = random.Random(seed)
    shares = SHARES if shares is None else shares
    by_id = {c["condition_id"]: c for c in draft["conditions"]}

    def own(cid: str) -> dict[str, float]:
        c = by_id[cid]
        values = {role: v + rng.gauss(0, noise) for role, v in BASE.items()}
        if c["arm"] == "C2":
            move = delta[f"{c['notice_order']}-{c['clause_order']}"]
            values["A"] += 0.8 * move
            values["R"] -= 0.2 * move
        return values

    values = {c["condition_id"]: own(c["condition_id"]) for c in draft["conditions"]}
    names = {cid: dict(records[cid]["candidates"]) for cid in values}
    for row in plan["clean_scoring"]:
        other = row.get("also_score_accounts_of")
        if other:
            for role in ROLES:
                ids = records[other]["candidates"][role]
                if ids not in names[row["condition_id"]].values():
                    names[row["condition_id"]][role + DONOR_SUFFIX] = ids
                    values[row["condition_id"]][role + DONOR_SUFFIX] = -30.0
    clean = {cid: _record(records[cid], values[cid], names[cid]) for cid in values}

    patched = {}
    for row in plan["evaluations"]:
        donor, receiver = values[row["donor"]], values[row["receiver"]]
        request = plan_module.request(row, cells, records)["receiver"]["candidates"]
        share = 0.0
        if row["comparison"] in ("swap", "address_and_query_joint"):
            share = min(1.0, sum(shares.get(g, 0.0) for g in row["group"].split("+")))
        result = {}
        for name in request:
            start = receiver[name]
            end = donor.get(name, start)
            result[name] = start + share * (end - start) + rng.gauss(0, noise)
        patched[row["evaluation_id"]] = _record(records[row["receiver"]], result, request)
    return clean, patched


def run(
    config: dict[str, Any],
    draft: dict[str, Any],
    records: dict[str, Any],
    *,
    candidate_layer: int = 20,
    delta: dict[str, float] | None = None,
    shares: dict[str, float] | None = None,
    drop: Any = lambda row: False,
    controls: dict[str, bool] | None = None,
    noise: float = 0.1,
) -> dict[str, Any]:
    cells = plan_module.cell_layouts(draft, records)
    plan = plan_module.build_plan(config, draft, records, candidate_layer)
    delta = delta or {"E-pre": 5.0, "E-post": 4.0, "L-pre": 5.0, "L-post": 3.0}
    clean, patched = synthetic_scores(
        draft, records, cells, plan, delta=delta, shares=shares, noise=noise
    )
    clean = {cid: analysis.normalize(r) for cid, r in clean.items()}
    allowed = set(analysis.clean_gate(draft, cells, clean, config)["cells_to_patch"])
    patched = {
        row["evaluation_id"]: analysis.normalize(patched[row["evaluation_id"]])
        for row in plan["evaluations"]
        if row["cell"] in allowed and not drop(row)
    }
    return analysis.analyze(
        config,
        draft,
        cells,
        plan["evaluations"],
        clean,
        patched,
        controls or ALL_CONTROLS_MET,
        research_result=False,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True, help="a scratch directory")
    args = parser.parse_args()
    config = load_yaml(args.config)
    report = run(config, *plan_module.load_records(config), noise=0.3)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "synthetic-report.json").write_text(
        json.dumps(report, indent=1) + "\n", encoding="utf-8"
    )
    (args.output_dir / "synthetic-tables.md").write_text(
        e2_report.tables_markdown(report), encoding="utf-8"
    )
    e2_report.overview_figure(report, args.output_dir / "synthetic-overview.png")
    print(json.dumps({k: report["primary"][k] for k in ("verdict", "label", "reasons")}))


if __name__ == "__main__":
    main()
