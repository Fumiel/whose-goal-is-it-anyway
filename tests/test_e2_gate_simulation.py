from __future__ import annotations

import unittest

try:
    import numpy as np
except ModuleNotFoundError:  # research extras are optional in CI
    np = None


@unittest.skipIf(np is None, "numpy is not installed")
class E2GateSimulationTest(unittest.TestCase):
    def test_family_t_uses_families_not_tasks(self) -> None:
        from goal_takeover.phase2.e2_gate_simulation import family_t

        values = np.arange(6.0).reshape(1, 6, 1)
        mean, low = family_t(values)
        self.assertAlmostEqual(mean[0], 2.5)
        half = 2.5705818 * np.sqrt(3.5) / np.sqrt(6)
        self.assertAlmostEqual(low[0], 2.5 - half)
        # Repeating a task inside its family adds no information.
        mean4, low4 = family_t(np.repeat(values, 4, axis=2))
        self.assertAlmostEqual(low4[0], low[0])
        with self.assertRaises(ValueError):
            family_t(np.zeros((1, 5, 2)))

    def test_false_positive_rate_and_determinism(self) -> None:
        from goal_takeover.phase2.e2_gate_simulation import run

        first = run(2000, 1, 0.8)
        self.assertEqual(first, run(2000, 1, 0.8))
        self.assertFalse(first["research_result"])
        null_sites = [row["detected"] for row in first["site"] if row["share"] == 0.0]
        self.assertLess(max(null_sites), 0.05)
        for row in first["primary"]:
            self.assertLessEqual(row["all_three_given_gate"], row["transfer_only_given_gate"])
            if row["share"] == 0.0:
                self.assertLess(row["all_three_given_gate"], 0.02)
        for row in first["overlap"]:
            self.assertLessEqual(
                row["both_given_gate"],
                min(row["all_three_given_gate"], row["low_contribution_given_gate"]),
            )
        sure = [r for r in first["gate"] if r["mu"] == 8.0 and r["sd"] == 1.0]
        self.assertTrue(all(row["pass_at_2"] > 0.99 for row in sure))


if __name__ == "__main__":
    unittest.main()
