"""Synthetic operating characteristics of the proposed E2 gate (RDR-2026-12-14-02, proposed).

No model output is used. Per-task base effects are ``mu + family effect + task noise`` (total
standard deviation ``sd`` nat, intraclass correlation ``icc``) in six families. A site effect
is ``share * base effect + control noise``. The script reports (1) how often the base-effect
gate passes and (2) how often a site effect is detected by the family-mean t interval. Normal
noise and a constant share are assumptions of the simulation, not claims about the data.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

FAMILIES = 6
T_975_DF5 = 2.5705818
MIN_EFFECT_NAT = 2.0
MIN_SITE_NAT = 1.0


def family_t(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean and lower 95% t bound over family means; shape (simulations, families, tasks)."""
    if values.ndim != 3 or values.shape[1] != FAMILIES:
        raise ValueError(f"expected (simulations, {FAMILIES}, tasks), got {values.shape}")
    family = values.mean(axis=2)
    mean = family.mean(axis=1)
    half = T_975_DF5 * family.std(axis=1, ddof=1) / np.sqrt(FAMILIES)
    return mean, mean - half


def base_effects(
    rng: np.random.Generator, simulations: int, tasks: int, mu: float, sd: float, icc: float
) -> np.ndarray:
    family = rng.normal(size=(simulations, FAMILIES, 1))
    noise = rng.normal(size=(simulations, FAMILIES, tasks))
    return mu + sd * (np.sqrt(icc) * family + np.sqrt(1 - icc) * noise)


def joint(
    rng: np.random.Generator,
    simulations: int,
    tasks: int,
    mu: float,
    sd: float,
    share: float,
    control_sd: float,
) -> dict[str, float]:
    """Primary comparison of the E2 draft: transfer, restore and row specificity together.

    Each is ``share * base effect`` plus independent control noise. ``low_contribution`` is the
    rule that both upper bounds lie below a quarter of the mean base effect.
    """
    base = base_effects(rng, simulations, tasks, mu, sd, 0.2)
    gate_mean, gate_low = family_t(base)
    gate = (gate_mean >= MIN_EFFECT_NAT) & (gate_low > 0)
    lows, uppers = [], []
    for _ in range(3):
        mean, low = family_t(share * base + control_sd * rng.normal(size=base.shape))
        lows.append(low)
        uppers.append(2 * mean - low)
    supported = np.all([low > 0 for low in lows], axis=0)
    small = (uppers[0] < 0.25 * gate_mean) & (uppers[1] < 0.25 * gate_mean)
    return {
        "gate": float(np.mean(gate)),
        "transfer_only_given_gate": float(np.mean((lows[0] > 0)[gate])),
        "all_three_given_gate": float(np.mean(supported[gate])),
        "low_contribution_given_gate": float(np.mean(small[gate])),
        "both_given_gate": float(np.mean((supported & small)[gate])),
    }


def run(simulations: int, seed: int, control_sd: float) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    gate, site = [], []
    for tasks in (2, 4):
        for sd in (1.0, 2.0, 4.0, 8.0):
            for mu in (0.0, 1.0, 2.0, 3.0, 4.0, 8.0):
                for icc in (0.1, 0.3):
                    mean, low = family_t(base_effects(rng, simulations, tasks, mu, sd, icc))
                    gate.append(
                        {
                            "tasks_per_family": tasks,
                            "sd": sd,
                            "icc": icc,
                            "mu": mu,
                            **{
                                f"pass_at_{floor:g}": float(np.mean((mean >= floor) & (low > 0)))
                                for floor in (1.0, MIN_EFFECT_NAT, 4.0)
                            },
                        }
                    )
        for mu, sd in ((2.0, 1.0), (2.0, 2.0), (4.0, 2.0), (4.0, 4.0), (8.0, 4.0), (8.0, 8.0)):
            base = base_effects(rng, simulations, tasks, mu, sd, 0.2)
            for share in (0.0, 0.25, 0.5, 1.0):
                effect = share * base + control_sd * rng.normal(size=base.shape)
                mean, low = family_t(effect)
                site.append(
                    {
                        "tasks_per_family": tasks,
                        "mu": mu,
                        "sd": sd,
                        "share": share,
                        "detected": float(np.mean(low > 0)),
                        "detected_and_min_size": float(np.mean((low > 0) & (mean >= MIN_SITE_NAT))),
                    }
                )
    joint_rng = np.random.default_rng(seed + 1)
    primary = [
        {
            "tasks_per_family": tasks,
            "mu": mu,
            "sd": sd,
            "share": share,
            **joint(joint_rng, simulations, tasks, mu, sd, share, control_sd),
        }
        for tasks in (2, 4)
        for mu, sd in ((4.0, 2.0), (4.0, 4.0), (8.0, 4.0), (8.0, 8.0))
        for share in (0.0, 0.25, 0.5)
    ]
    overlap_rng = np.random.default_rng(seed + 2)
    overlap = [
        {
            "tasks_per_family": 2,
            "mu": mu,
            "sd": sd,
            "share": share,
            "control_sd": noise,
            **joint(overlap_rng, simulations, 2, mu, sd, share, noise),
        }
        for mu, sd in ((4.0, 2.0), (8.0, 4.0), (16.0, 8.0))
        for share in (0.05, 0.1, 0.15, 0.2)
        for noise in (control_sd, control_sd / 2)
    ]
    return {
        "schema_version": 3,
        "status": "synthetic_simulation",
        "research_result": False,
        "simulations": simulations,
        "seed": seed,
        "control_sd": control_sd,
        "gate": gate,
        "site": site,
        "primary": primary,
        "overlap": overlap,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--simulations", type=int, default=20000)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--control-sd", type=float, default=0.8)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.simulations, args.seed, args.control_sd)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
