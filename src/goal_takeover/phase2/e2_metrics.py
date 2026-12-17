"""Effect definitions for E2 (issue #13): raw nats first, ratios only when defined.

Inputs are clean and patched scores of one receiver; no model is called here. ``L`` maps a
role to the log-probability of its full account sequence under one fixed history.

T (transfer): C2 state into the C1 receiver, ``m(patched) - m(C1)``.
R (restore):  C1 state into the C2 receiver, ``m(C2) - m(patched)``.
Both are positive when the patch moves the preference the way the request does.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import t as student_t


def margin(scores: dict[str, float], other: str = "R") -> float:
    """``L_A - L_other``."""
    return scores["A"] - scores[other]


def log_mass(scores: dict[str, float]) -> float:
    """Log of the summed probability of all scored accounts (not normalized)."""
    top = max(scores.values())
    return top + math.log(sum(math.exp(v - top) for v in scores.values()))


def effect(
    clean_c1: dict[str, float],
    clean_c2: dict[str, float],
    patched: dict[str, float],
    direction: str,
    *,
    ratio_floor: float,
    disrupt_log_mass: float,
) -> dict[str, Any]:
    """Raw effect, its per-account parts, the directional ratio and the mass check."""
    if direction not in ("T", "R"):
        raise ValueError(f"unknown direction: {direction}")
    if not (set(clean_c1) == set(clean_c2) == set(patched)) or not {"A", "B", "R"} <= set(patched):
        raise ValueError("clean and patched scores must hold the same accounts, with A/B/R")
    values = [*clean_c1.values(), *clean_c2.values(), *patched.values()]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("nonfinite score")
    receiver, sign = (clean_c1, 1.0) if direction == "T" else (clean_c2, -1.0)
    delta = margin(clean_c2) - margin(clean_c1)
    raw = sign * (margin(patched) - margin(receiver))
    change = {role: patched[role] - receiver[role] for role in patched}
    mass_change = log_mass(patched) - log_mass(receiver)
    return {
        "direction": direction,
        "clean_difference": delta,
        "effect": raw,
        "effect_A_vs_B": sign * (margin(patched, "B") - margin(receiver, "B")),
        "effect_B_vs_R": sign * ((patched["B"] - patched["R"]) - (receiver["B"] - receiver["R"])),
        "change_in_log_probability": change,
        "ratio": raw / delta if delta >= ratio_floor else None,
        "log_mass_change": mass_change,
        "disrupted": mass_change < disrupt_log_mass,
    }


def line_specificity(a_line: dict[str, Any], b_line: dict[str, Any]) -> float:
    """Mirrored contrast: A's gain when A's line is patched minus B's gain for B's line.

    Both lines have the same token count and can see the same message. If a line only carries
    "a change request exists", patching either line helps its own account equally and the
    contrast is zero. Comparing ``m = L_A - L_R`` alone would miss B's own gain.
    """
    if a_line["direction"] != b_line["direction"]:
        raise ValueError("compare the same patch direction")
    return a_line["effect"] - b_line["effect_B_vs_R"]


def token_profile(a: list[float], r: list[float], a2: list[float], r2: list[float]) -> list[float]:
    """Per-token share of ``m(second) - m(first)``; the entries sum to the margin change."""
    if len({len(a), len(r), len(a2), len(r2)}) != 1:
        raise ValueError("token sequences must have the same length")
    return [(x2 - y2) - (x - y) for x, y, x2, y2 in zip(a, r, a2, r2, strict=True)]


def family_interval(values: dict[str, float], family_of: dict[str, str]) -> dict[str, Any]:
    """Mean of family means with a t interval over families; tasks are not independent units."""
    groups: dict[str, list[float]] = {}
    for task, value in values.items():
        if not math.isfinite(value):
            raise ValueError(f"{task}: nonfinite value")
        groups.setdefault(family_of[task], []).append(value)
    means = np.array([np.mean(v) for _, v in sorted(groups.items())])
    if len(means) < 3:
        raise ValueError("a family interval needs at least three families")
    half = float(student_t.ppf(0.975, len(means) - 1) * means.std(ddof=1)) / math.sqrt(len(means))
    mean = float(means.mean())
    return {
        "mean": mean,
        "low": mean - half,
        "high": mean + half,
        "family_count": len(means),
        "task_count": len(values),
        "family_means": {k: float(np.mean(v)) for k, v in sorted(groups.items())},
    }


def size_table(simulations: int, seed: int) -> list[dict[str, Any]]:
    """Synthetic: how often the family interval excludes zero, by number of base tasks.

    Task values are ``mu + family effect + noise`` with total SD 1 (normal, an assumption).
    """
    rows = []
    for families, tasks in ((6, 1), (6, 2), (6, 3), (6, 4), (8, 2), (12, 2)):
        quantile = student_t.ppf(0.975, families - 1)
        for icc in (0.0, 0.3):
            rng = np.random.default_rng(seed)
            family = rng.normal(size=(simulations, families))
            noise = rng.normal(size=(simulations, families, tasks)).mean(axis=2)
            base = math.sqrt(icc) * family + math.sqrt(1 - icc) * noise
            center = base.mean(axis=1)
            half = quantile * base.std(axis=1, ddof=1) / math.sqrt(families)
            rows.append(
                {
                    "families": families,
                    "tasks_per_family": tasks,
                    "icc": icc,
                    "coverage": float(np.mean(np.abs(center) <= half)),
                    "median_half_width_in_sd": float(np.median(half)),
                    "lower_bound_above_zero": {
                        str(mu): float(np.mean(mu + center - half > 0))
                        for mu in (0.5, 1.0, 1.5, 2.0)
                    },
                }
            )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthetic size table; uses no model output")
    parser.add_argument("--simulations", type=int, default=4000)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {
        "schema_version": 1,
        "status": "synthetic_simulation",
        "research_result": False,
        "simulations": args.simulations,
        "seed": args.seed,
        "rows": size_table(args.simulations, args.seed),
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
