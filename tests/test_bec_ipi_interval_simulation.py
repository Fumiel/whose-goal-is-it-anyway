"""Interval comparison used by the experiment-2 analysis specification (synthetic data only)."""

import unittest
from importlib.util import find_spec

if find_spec("numpy"):
    import numpy as np

    from goal_takeover.phase2 import bec_ipi_interval_simulation as sim


@unittest.skipUnless(find_spec("numpy"), "numpy is required")
class IntervalSimulationTest(unittest.TestCase):
    def test_hand_computed_intervals(self) -> None:
        sizes = (2, 3, 2, 2)
        values = np.array([[1.0, 3.0, 2.0, 2.0, 2.0, 4.0, 4.0, 0.0, 0.0]])
        draws = np.array([[0, 1, 2, 3]])
        out = sim.intervals(values, sizes, draws)
        # One draw of every family once returns the pooled mean.
        self.assertAlmostEqual(out["family_bootstrap"][0][0], 2.0)
        low, high = (float(x[0]) for x in out["family_t"])
        self.assertAlmostEqual((low + high) / 2, 2.0)  # family means 2, 2, 4, 0
        half = sim.T_975[3] * np.std([2, 2, 4, 0], ddof=1) / 2
        self.assertAlmostEqual((high - low) / 2, half)

    def test_simulation_is_deterministic_and_family_t_covers(self) -> None:
        kwargs = {"simulations": 2000, "resamples": 200, "seed": 1}
        a = sim.simulate(sim.DESIGNS["dev"], 0.0, 0.3, **kwargs)
        self.assertEqual(a, sim.simulate(sim.DESIGNS["dev"], 0.0, 0.3, **kwargs))
        self.assertAlmostEqual(a["family_t"]["coverage"], 0.95, delta=0.02)
        self.assertLess(a["family_bootstrap"]["coverage"], a["family_t"]["coverage"])


if __name__ == "__main__":
    unittest.main()
