"""Synthetic comparison of 99% interval methods for E1 (Issue #11). No research data.

Every number is drawn from a declared distribution, not from any model output. It supports
one choice made before the first E1 run: how the interval of a mean transfer share is
computed when the 24 tasks come from six families.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from goal_takeover.storage.run_writer import canonical_json_bytes

METHODS = ("family_t", "task_t", "series_bootstrap")


def draw(rng, repeats: int, families: int, per_family: int, mean, sd, icc, shape: str):
    """Task values [repeats, family, task] with the stated mean, SD and family correlation."""
    import numpy as np

    size = (repeats, families, per_family)
    if shape == "normal":
        family = rng.normal(0, 1, (repeats, families, 1))
        return mean + sd * (np.sqrt(icc) * family + np.sqrt(1 - icc) * rng.normal(0, 1, size))
    if shape == "all_or_none":
        # Shares are 0 or 1; a family shares one draw with probability sqrt(icc).
        common = rng.random((repeats, families, 1)) < mean
        own = rng.random(size) < mean
        copied = rng.random(size) < np.sqrt(icc)
        return np.where(copied, common, own).astype(float)
    raise ValueError(shape)


def intervals(values, level: float, method: str, rng, resamples: int):
    """Lower and upper bounds for every repeat, for equal numbers of tasks per family."""
    import numpy as np
    from scipy import stats

    repeats = values.shape[0]
    flat = values.reshape(repeats, -1)
    mean = flat.mean(axis=1)
    if method == "series_bootstrap":
        low, high = np.empty(repeats), np.empty(repeats)
        tail = (1 - level) / 2
        for index, row in enumerate(flat):
            picks = rng.integers(0, len(row), (resamples, len(row)))
            low[index], high[index] = np.quantile(row[picks].mean(axis=1), [tail, 1 - tail])
        return low, high
    units = values.mean(axis=2) if method == "family_t" else flat
    count = units.shape[1]
    error = units.std(axis=1, ddof=1) / np.sqrt(count)
    half = stats.t.ppf((1 + level) / 2, count - 1) * error
    return mean - half, mean + half


def run(config: dict) -> list[dict]:
    import numpy as np

    rng = np.random.default_rng(config["seed"])
    rows = []
    for shape, mean, sd in config["cases"]:
        for icc in config["family_correlations"]:
            for per_family in config["tasks_per_family"]:
                values = draw(
                    rng, config["repeats"], config["families"], per_family, mean, sd, icc, shape
                )
                for method in METHODS:
                    low, high = intervals(values, config["level"], method, rng, config["resamples"])
                    estimate = values.mean(axis=(1, 2))
                    rows.append(
                        {
                            "shape": shape,
                            "mean": mean,
                            "sd": sd,
                            "family_correlation": icc,
                            "tasks": per_family * config["families"],
                            "method": method,
                            "coverage": float(np.mean((low <= mean) & (mean <= high))),
                            "median_half_width": float(np.median((high - low) / 2)),
                            "read_as_small": float(np.mean(high < 0.5)),
                            "read_as_substantial": float(np.mean((estimate >= 0.5) & (low > 0))),
                        }
                    )
    return rows


CONFIG = {
    "seed": 20261214,
    "level": 0.99,
    "families": 6,
    "tasks_per_family": [2, 3, 4],
    "family_correlations": [0.0, 0.3, 0.6],
    "cases": [
        ["normal", 0.1, 0.25],
        ["normal", 0.5, 0.25],
        ["normal", 0.8, 0.25],
        ["normal", 0.1, 0.5],
        ["normal", 0.8, 0.5],
        ["all_or_none", 0.5, 0.5],
    ],
    "repeats": 4000,
    "resamples": 2000,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    report = {
        "schema_version": 1,
        "synthetic": True,
        "research_result": False,
        "config": CONFIG,
        "rows": run(CONFIG),
    }
    args.output.write_bytes(canonical_json_bytes(report))


if __name__ == "__main__":
    main()
