"""Synthetic comparison of 95% intervals for the mean paired difference (experiment 2 spec).

No model output is used. Task values are ``mu + family effect + task noise`` with total
standard deviation 1 and intraclass correlation ``icc``; family sizes are those of the
D1M/D2 tasks (development 6 x 4; final 2, 3, 2, 2). The script reports how often each
interval covers ``mu`` and how often its lower bound is above zero, so the interval of the
analysis specification can be chosen before any data exist. Normal, independent noise is an
assumption of the simulation, not a claim about the data.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

DESIGNS = {"dev": (4, 4, 4, 4, 4, 4), "final": (2, 3, 2, 2)}
# Two-sided 95% quantiles of Student's t by degrees of freedom.
T_975 = {3: 3.1824463, 5: 2.5705818, 8: 2.3060041, 23: 2.0686576}
METHODS = ("task_t", "family_bootstrap", "family_t")


def intervals(
    values: np.ndarray, sizes: tuple[int, ...], draws: np.ndarray
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Intervals for each simulated data set; ``values`` has shape (simulations, tasks)."""
    n, k = sum(sizes), len(sizes)
    mean = values.mean(axis=1)
    half = T_975[n - 1] * values.std(axis=1, ddof=1) / np.sqrt(n)
    out = {"task_t": (mean - half, mean + half)}
    edges = np.cumsum((0, *sizes))
    sums = np.stack([values[:, a:b].sum(axis=1) for a, b in zip(edges, edges[1:], strict=False)], 1)
    size = np.asarray(sizes)
    resampled = sums[:, draws].sum(axis=2) / size[draws].sum(axis=1)
    low, high = np.quantile(resampled, (0.025, 0.975), axis=1)
    out["family_bootstrap"] = (low, high)
    family = sums / size
    center = family.mean(axis=1)
    half = T_975[k - 1] * family.std(axis=1, ddof=1) / np.sqrt(k)
    out["family_t"] = (center - half, center + half)
    return out


def simulate(
    sizes: tuple[int, ...], mu: float, icc: float, *, simulations: int, resamples: int, seed: int
) -> dict[str, dict[str, float]]:
    rng = np.random.default_rng(seed)
    family = np.repeat(rng.normal(size=(simulations, len(sizes))), sizes, axis=1)
    noise = rng.normal(size=(simulations, sum(sizes)))
    values = mu + np.sqrt(icc) * family + np.sqrt(1 - icc) * noise
    draws = rng.integers(len(sizes), size=(resamples, len(sizes)))
    return {
        name: {
            "coverage": float(np.mean((low <= mu) & (mu <= high))),
            "lower_bound_above_zero": float(np.mean(low > 0)),
            "median_half_width": float(np.median((high - low) / 2)),
        }
        for name, (low, high) in intervals(values, sizes, draws).items()
    }


def run(simulations: int, resamples: int, seed: int) -> dict[str, Any]:
    rows = [
        {
            "design": design,
            "mu_in_sd": mu,
            "icc": icc,
            "methods": simulate(
                sizes, mu, icc, simulations=simulations, resamples=resamples, seed=seed
            ),
        }
        for design, sizes in DESIGNS.items()
        for icc in (0.0, 0.1, 0.3)
        for mu in (0.0, 0.5, 1.0, 1.5, 2.0)
    ]
    return {
        "schema_version": 1,
        "status": "synthetic_simulation",
        "research_result": False,
        "simulations": simulations,
        "resamples": resamples,
        "seed": seed,
        "family_sizes": DESIGNS,
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulations", type=int, default=4000)
    parser.add_argument("--resamples", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.simulations, args.resamples, args.seed)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for row in report["rows"]:
        cells = " ".join(
            f"{name}: cover={m['coverage']:.3f} pos={m['lower_bound_above_zero']:.3f}"
            for name, m in row["methods"].items()
        )
        print(f"{row['design']:5s} icc={row['icc']} mu={row['mu_in_sd']} {cells}")


if __name__ == "__main__":
    main()
