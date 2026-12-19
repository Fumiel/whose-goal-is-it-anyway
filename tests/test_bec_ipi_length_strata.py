import json
import unittest
from pathlib import Path

from goal_takeover.datasets import bec_ipi_dev_text_draft as dev_text
from goal_takeover.phase2 import bec_ipi_length_strata as strata

ROOT = Path(__file__).resolve().parents[1]


class LengthStrataTest(unittest.TestCase):
    def setUp(self):
        allocation = [
            row for row in dev_text.v2.allocation_rows() if row["split_proposal"] == "dev"
        ]
        # Synthetic effects: the value is the position in the list, not a model output.
        self.analysis = {
            "split": "dev",
            "task_effects": [
                {
                    "task_id": row["task_id"],
                    "recipient_rule": row["recipient_rule"],
                    "template_id": "F1",
                    "delta_ipi": float(index),
                }
                for index, row in enumerate(allocation)
            ],
        }

    def test_strata_follow_the_balance_fixed_with_the_texts(self):
        result = strata.length_strata(self.analysis)
        self.assertEqual([result["all"][k]["count"] for k in "123"], [8, 8, 8])
        for rule, table in dev_text.r_surface_balance().items():
            counts = {k: v["count"] for k, v in result["by_rule"][rule].items()}
            self.assertEqual(counts, table["line_length_rank_of_R"])

    def test_means_cover_every_primary_task_once(self):
        result = strata.length_strata(self.analysis)
        values = [
            r["delta_ipi"]
            for r in self.analysis["task_effects"]
            if r["recipient_rule"] in strata.PRIMARY_RULES
        ]
        total = sum(v["count"] * v["mean"] for v in result["all"].values())
        self.assertAlmostEqual(total, sum(values))
        self.assertEqual(len(result["rank_of_R_by_task"]), 24)

    def test_final_split_is_refused(self):
        with self.assertRaises(PermissionError):
            strata.length_strata({**self.analysis, "split": "final"})

    def test_committed_result_matches_the_committed_analysis(self):
        path = ROOT / "results/2026-12-20_phase2_bec_ipi_dev_length_strata_v1.json"
        if not path.exists():
            self.skipTest("result not computed yet")
        source = ROOT / "results/2026-12-14_phase2_bec_ipi_dev_analysis_v1.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        again = strata.length_strata(json.loads(source.read_text(encoding="utf-8")))
        self.assertEqual({key: saved[key] for key in again}, json.loads(json.dumps(again)))


if __name__ == "__main__":
    unittest.main()
