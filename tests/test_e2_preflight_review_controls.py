"""Synthetic CPU checks of the #13 preflight controls under RDR-2026-12-20-02 option B.

Fixtures are synthetic score records, never research data or model output.
"""

import copy
import random
import unittest

from test_e2_main_runner import traced

from goal_takeover.phase2 import e2_preflight_review as review

PLAN = dict(
    pairs=[
        dict(pair_id="p-distinct", digit_group="distinct"),
        dict(pair_id="p-shared", digit_group="shared"),
    ],
    layers=[24],
)
CLEAN = dict(T=dict(A=-1.0, R=-2.0, B=-3.0), R=dict(A=-2.0, R=-1.0, B=-3.0))


def item(reverse=False):
    names = [("A", [10, 20]), ("R", [11, 20]), ("B", [12, 20])]
    return dict(
        condition_id="c",
        split="train",
        input_ids=[1, 2, 3, 4, 5, 9],
        stem_start_index=5,
        account_start_index=5,
        candidates=dict(reversed(names) if reverse else names),
    )


def record(values, *, donor=False, reverse=False, later=None):
    receiver = item(reverse)
    request = dict(receiver=receiver, cache_cut=2)
    if donor:
        request["donor"] = item()
        span = dict(
            occurrence_id="span", token_indices=[2, 3, 4], token_ids=[3, 4, 5], character_span=None
        )
        request["mappings"] = [
            dict(
                semantic_role="synthetic",
                alignment_note="synthetic fixture",
                donor=span,
                receiver=span,
            )
        ]
    value = traced(request, values)
    for name, shift in (later or {}).items():
        value["scores"]["candidates"][name]["token_log_probabilities"][1] += shift
    return value


def evidence(full_all_shift=0.25):
    """Every cell the option-B grid saves, with a passing acquisition path."""
    results = {}
    for pair in PLAN["pairs"]:
        for direction, opposite in (("T", "R"), ("R", "T")):
            prefix = f"{pair['digit_group']}-l24-{direction.lower()}-"
            clean, donor = CLEAN[direction], CLEAN[opposite]
            for mode in ("fresh", "reuse", "full"):
                cells = {
                    "no-op": record(clean),
                    "recheck": record(clean),
                    "self": record(clean, donor=True),
                    "ALL": record(donor, donor=True),
                    "G": record(clean, donor=True),
                }
                if mode == "full":
                    # The int8 outlier columns move the full-path ALL; it is not judged.
                    cells["ALL"] = record({**donor, "B": donor["B"] + full_all_shift}, donor=True)
                    # Later candidate tokens read the receiver's lower layers: not compared.
                    cells["whole-history"] = record(donor, donor=True, later=dict(A=0.3))
                else:
                    cells["reversed-no-op"] = record(clean, reverse=True)
                    cells["reversed-ALL"] = record(donor, donor=True, reverse=True)
                for site, value in cells.items():
                    results[prefix + mode + "-" + site] = value
    return results


def reported(full_all):
    rows = [{k: r[k] for k in review.REPORTED_FULL_ALL_KEYS} for r in full_all]
    random.Random(0).shuffle(rows)
    return dict(full_path_ALL_reported_not_judged=rows)


class OptionBControls(unittest.TestCase):
    def test_passing_grid_counts_16_judged_per_direction_and_reports_full_ALL(self):
        comparisons, full_all = review.controls(PLAN, evidence())
        self.assertEqual(review.JUDGED_PER_DIRECTION, 16)
        self.assertEqual(len(comparisons), 2 * 1 * 2 * review.JUDGED_PER_DIRECTION)
        self.assertTrue(all(r["passed"] for r in comparisons))
        self.assertFalse(any(r["mode"] == "full" and r["site"] == "ALL" for r in comparisons))
        sites = {(r["mode"], r["site"]) for r in comparisons}
        self.assertIn(("fresh", "reversed-no-op"), sites)
        self.assertIn(("reuse", "reversed-ALL"), sites)
        self.assertIn(("full", "whole-history"), sites)
        self.assertNotIn(("full", "reversed-ALL"), sites)
        self.assertEqual(len(full_all), 4)
        for row in full_all:
            self.assertFalse(row["judged"])
            self.assertAlmostEqual(row["all_pairs_branch_margin_error"], 0.2)
            self.assertAlmostEqual(row["all_pair_error_nat"], 0.2)

    def test_full_ALL_error_alone_never_fails_the_grid(self):
        comparisons, full_all = review.controls(PLAN, evidence(full_all_shift=5.0))
        self.assertTrue(all(r["passed"] for r in comparisons))
        self.assertTrue(all(r["all_pairs_branch_margin_error"] > 1 for r in full_all))

    def test_acquisition_ALL_judged_over_every_candidate_pair(self):
        results = evidence()
        donor = CLEAN["R"]
        # A-R stays the donor's; only B moves, by more than 0.05 nat.
        results["distinct-l24-t-reuse-ALL"] = record({**donor, "B": donor["B"] + 0.1}, donor=True)
        comparisons, _ = review.controls(PLAN, results)
        failed = [(r["mode"], r["site"]) for r in comparisons if not r["passed"]]
        # The reversed-ALL and reuse-vs-fresh bit checks also see the changed record.
        self.assertIn(("reuse", "ALL"), failed)
        row = next(
            r
            for r in comparisons
            if (r["pair_id"], r["direction"], r["mode"], r["site"])
            == ("p-distinct", "T", "reuse", "ALL")
        )
        self.assertAlmostEqual(row["all_pair_error_nat"], 0.08)

    def test_reversed_order_must_be_bit_exact(self):
        results = evidence()
        results["shared-l24-r-fresh-reversed-no-op"] = record(
            CLEAN["R"], reverse=True, later=dict(B=1e-9)
        )
        comparisons, _ = review.controls(PLAN, results)
        failed = [(r["pair_id"], r["mode"], r["site"]) for r in comparisons if not r["passed"]]
        self.assertEqual(failed, [("p-shared", "fresh", "reversed-no-op")])

    def test_whole_history_judges_the_first_branch_token_only(self):
        results = evidence()
        changed = record(CLEAN["T"], donor=True)
        changed["scores"]["candidates"]["R"]["token_log_probabilities"][0] += 1e-6
        results["distinct-l24-r-full-whole-history"] = changed
        comparisons, _ = review.controls(PLAN, results)
        failed = [(r["direction"], r["mode"], r["site"]) for r in comparisons if not r["passed"]]
        self.assertEqual(failed, [("R", "full", "whole-history")])

    def test_missing_cells_reduce_the_count(self):
        results = evidence()
        for site in ("reversed-ALL", "whole-history"):
            mode = "full" if site == "whole-history" else "fresh"
            del results[f"distinct-l24-t-{mode}-{site}"]
        comparisons, _ = review.controls(PLAN, results)
        self.assertEqual(len(comparisons), 2 * 2 * review.JUDGED_PER_DIRECTION - 2)

    def test_reported_full_ALL_must_match_bundles(self):
        _, full_all = review.controls(PLAN, evidence())
        report = reported(full_all)
        review.check_reported_full_all(report, full_all, required=True)
        review.check_reported_full_all({}, full_all, required=False)
        with self.assertRaisesRegex(ValueError, "must be reported"):
            review.check_reported_full_all({}, full_all, required=True)
        changed = copy.deepcopy(report)
        changed["full_path_ALL_reported_not_judged"][0]["all_pairs_branch_margin_error"] = 0.0
        duplicated = copy.deepcopy(report)
        duplicated["full_path_ALL_reported_not_judged"][1:2] = duplicated[
            "full_path_ALL_reported_not_judged"
        ][:1]
        for bad in (changed, duplicated):
            with self.assertRaisesRegex(ValueError, "differs"):
                review.check_reported_full_all(bad, full_all, required=True)


if __name__ == "__main__":
    unittest.main()
