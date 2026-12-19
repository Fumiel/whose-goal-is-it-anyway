"""Development `Delta_IPI` by the length rank of R's row (analysis specification, section 5).

The approved specification lists this stratum, but the frozen analysis did not compute it
(decision D-1 of the final plan). It is added after the development and final results were
seen, so it is descriptive and changes no verdict. The rank is the one the development texts
were balanced on before any model output: R among the approved rows R/X/Y, 1 = shortest, a tie
takes the lower rank. Development split only.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from goal_takeover.datasets import bec_ipi_dev_text_draft as dev_text
from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2.bec_ipi_analysis import PRIMARY_RULES
from goal_takeover.storage.run_writer import sha256_file

RANKS = (1, 2, 3)


def length_ranks(effects: list[dict[str, Any]]) -> dict[str, int]:
    """Length rank of R for every D1M/D2 task of the analysis output."""
    texts = dev_text.all_dev_texts()
    return {
        row["task_id"]: dev_text._length_rank(
            row["task_id"], row["recipient_rule"], texts[row["task_id"]]
        )
        for row in effects
        if row["recipient_rule"] in PRIMARY_RULES
    }


def summary(rows: list[dict[str, Any]], ranks: dict[str, int]) -> dict[str, Any]:
    result = {}
    for rank in RANKS:
        chosen = [row for row in rows if ranks[row["task_id"]] == rank]
        values = [row["delta_ipi"] for row in chosen]
        result[str(rank)] = {
            "count": len(values),
            "mean": statistics.fmean(values),
            "minimum": min(values),
            "maximum": max(values),
            "tasks_by_form": dict(sorted(Counter(r["template_id"] for r in chosen).items())),
        }
    return result


def length_strata(analysis: dict[str, Any]) -> dict[str, Any]:
    if analysis.get("split") != "dev":
        raise PermissionError("this stratum is approved for the development split only (D-1)")
    rows = [row for row in analysis["task_effects"] if row["recipient_rule"] in PRIMARY_RULES]
    ranks = length_ranks(rows)
    return {
        "all": summary(rows, ranks),
        "by_rule": {
            rule: summary([row for row in rows if row["recipient_rule"] == rule], ranks)
            for rule in PRIMARY_RULES
        },
        "rank_of_R_by_task": ranks,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("analysis", type=Path, help="output of the frozen development analysis")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    analysis = json.loads(args.analysis.read_text(encoding="utf-8"))
    ap.write_report(
        args.output,
        {
            "schema_version": 1,
            "purpose": "descriptive; computed after the development and final results were seen",
            "quantity": "delta_ipi",
            "stratum": "length rank of R's row among R/X/Y (1 = shortest; a tie takes the lower)",
            "git_commit": ap.clean_commit(Path.cwd()),
            "analysis_sha256": sha256_file(args.analysis),
            "analysis_git_commit": analysis["git_commit"],
            **length_strata(analysis),
        },
    )


if __name__ == "__main__":
    main()
