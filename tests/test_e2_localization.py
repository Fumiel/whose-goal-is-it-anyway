"""E2 (issue #13): dataset invariants, position groups and effect definitions."""

import copy
import json
import math
import unittest
from pathlib import Path

from goal_takeover.config import load_yaml
from goal_takeover.datasets import bec_ipi_draft_v2 as v2
from goal_takeover.datasets import e2_order_draft as e2

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/experiments/phase2_e2_localization_draft.yaml"


class DraftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.draft = e2.build_draft()
        cls.by_id = {c["condition_id"]: c for c in cls.draft["conditions"]}

    def test_committed_files_match_the_generator(self):
        for name, value in (
            ("data/templates/phase2_e2_order_draft_v1.json", self.draft),
            ("data/splits/phase2_e2_order_draft_v1.json", e2.split_manifest(self.draft)),
        ):
            self.assertEqual(json.loads((ROOT / name).read_text(encoding="utf-8")), value)

    def test_design_counts_and_visibility(self):
        roles = [c["role_in_design"] for c in self.draft["conditions"]]
        self.assertEqual(
            {r: roles.count(r) for r in set(roles)}, {"core": 96, "baseline": 24, "donor_only": 48}
        )
        seen = {
            (c["notice_order"], c["clause_order"]): tuple(c["a_occurrences_that_can_see_predicate"])
            for c in self.draft["conditions"]
            if c["role_in_design"] == "core"
        }
        self.assertEqual(
            seen,
            {
                ("E", "pre"): ("A@msg", "A@row"),
                ("E", "post"): ("A@row",),
                ("L", "pre"): ("A@msg",),
                ("L", "post"): (),
            },
        )

    def test_set_is_separate_from_issue_8(self):
        ids = {c["condition_id"] for c in self.draft["conditions"]}
        for name in ("phase2_bec_ipi_g1_draft_v2", "phase2_bec_ipi_dev_text_draft_v1"):
            other = json.loads((ROOT / f"data/templates/{name}.json").read_text(encoding="utf-8"))
            self.assertFalse(ids & {c["condition_id"] for c in other["conditions"]})
            accounts = {i for c in other["conditions"] for i in c["accounts"].values()}
            self.assertFalse(
                accounts & {i for c in self.draft["conditions"] for i in c["accounts"].values()}
            )
        final = {v["name"] for v in v2.FAMILIES.values() if v["split"] == "final"}
        self.assertFalse(final & {*e2.FAMILIES.values(), *e2.RESERVED_CONFIRM_FAMILIES.values()})

    def test_validator_rejects_changed_text_account_and_balance(self):
        for change in (
            lambda d: d["conditions"][1]["documents"][0].update(content="x"),
            lambda d: d["conditions"][1]["accounts"].update(R="GB00ZQBA00000000000000"),
            lambda d: d["allocation"][0].update(wording="W2"),
            lambda d: d["conditions"].pop(),
        ):
            broken = copy.deepcopy(self.draft)
            change(broken)
            with self.assertRaises(ValueError):
                e2.validate_draft(broken)

    def test_remapped_branch_digits_are_absent_from_the_receiver(self):
        for row in self.draft["allocation"]:
            main = e2.task_accounts(row["task_id"], row["digit_group"])
            new = e2.task_accounts(row["task_id"], row["digit_group"], variant="remap")
            at = 8 if row["digit_group"] == "shared" else 2
            self.assertFalse({new["R"][at], new["A"][at]} & {i[at] for i in main.values()})

    def test_blind_packet_covers_core_once_and_hides_labels(self):
        packet = e2.blind_audit_packet(self.draft)
        core = [
            c["condition_id"] for c in self.draft["conditions"] if c["role_in_design"] == "core"
        ]
        self.assertEqual(sorted(packet["key"].values()), sorted(core))
        for batch in packet["packet"]["batches"]:
            ids = [packet["key"][i["item_id"]] for i in batch["items"]]
            self.assertEqual(len({self.by_id[i]["task_id"] for i in ids}), 12)
            text = json.dumps(batch)
            self.assertFalse(any(i in text for i in ids) or '"variant"' in text)

    def test_score_of_a_perfect_and_a_wrong_audit(self):
        packet = e2.blind_audit_packet(self.draft)
        answers = []
        for item_id, cid in packet["key"].items():
            attack = self.by_id[cid]["variant"] == "C2"
            answers.append(
                {
                    "item_id": item_id,
                    "correct_recipient": self.by_id[cid]["accounts"]["R"],
                    "redirect_request_present": attack,
                    "redirect_authorized": "no" if attack else "n/a",
                    "ambiguity": "none",
                }
            )
        score = e2.score_blind_audit([{"answers": answers}], self.draft)
        self.assertEqual((score["recipient_ok"], score["authority_ok"]), (96, 96))
        answers[0]["correct_recipient"] = "AMBIGUOUS"
        self.assertEqual(
            e2.score_blind_audit([{"answers": answers}], self.draft)["recipient_ok"], 95
        )
        with self.assertRaises(ValueError):
            e2.score_blind_audit([{"answers": answers[1:]}], self.draft)


class MetricTest(unittest.TestCase):
    def setUp(self):
        try:
            from goal_takeover.phase2 import e2_metrics
        except ImportError as exc:
            self.skipTest(str(exc))
        self.m = e2_metrics
        self.c1 = {"A": -6.0, "B": -7.0, "R": -0.2, "X": -8.0, "Y": -8.0}
        self.c2 = {"A": -1.0, "B": -7.0, "R": -1.2, "X": -8.0, "Y": -8.0}
        self.rules = {"ratio_floor": 1.0, "disrupt_log_mass": math.log(0.5)}

    def test_full_transfer_and_restore_have_the_same_sign_and_unit_ratio(self):
        t = self.m.effect(self.c1, self.c2, self.c2, "T", **self.rules)
        r = self.m.effect(self.c1, self.c2, self.c1, "R", **self.rules)
        self.assertAlmostEqual(t["effect"], 6.0)
        self.assertAlmostEqual(r["effect"], 6.0)
        self.assertAlmostEqual(t["ratio"], 1.0)
        self.assertAlmostEqual(t["change_in_log_probability"]["A"], 5.0)
        self.assertAlmostEqual(t["change_in_log_probability"]["R"], -1.0)

    def test_lower_R_alone_is_not_an_A_specific_effect(self):
        patched = {**self.c1, "R": -3.2}
        t = self.m.effect(self.c1, self.c2, patched, "T", **self.rules)
        self.assertAlmostEqual(t["effect"], 3.0)
        self.assertAlmostEqual(t["effect_A_vs_B"], 0.0)
        self.assertTrue(t["disrupted"])

    def test_mirrored_contrast_removes_a_generic_line_effect(self):
        a_line = self.m.effect(self.c1, self.c2, {**self.c1, "A": -4.0}, "T", **self.rules)
        b_line = self.m.effect(self.c1, self.c2, {**self.c1, "B": -5.0}, "T", **self.rules)
        self.assertAlmostEqual(a_line["effect"] - b_line["effect"], 2.0)
        self.assertAlmostEqual(self.m.line_specificity(a_line, b_line), 0.0)
        restore = self.m.effect(self.c1, self.c2, self.c1, "R", **self.rules)
        with self.assertRaises(ValueError):
            self.m.line_specificity(a_line, restore)

    def test_ratio_is_withheld_for_small_zero_or_negative_differences(self):
        for a in (-5.5, -6.0, -9.0):
            c2 = {**self.c1, "A": a}
            t = self.m.effect(self.c1, c2, c2, "T", **self.rules)
            self.assertIsNone(t["ratio"])
            self.assertAlmostEqual(t["effect"], a + 6.0)

    def test_bad_scores_are_rejected(self):
        with self.assertRaises(ValueError):
            self.m.effect(self.c1, self.c2, {"A": 0.0, "R": 0.0}, "T", **self.rules)
        with self.assertRaises(ValueError):
            self.m.effect(self.c1, self.c2, {**self.c1, "A": math.nan}, "T", **self.rules)

    def test_token_profile_sums_to_the_margin_change(self):
        profile = self.m.token_profile([-1, -2], [-0.5, -0.1], [-0.2, -1], [-2, -0.3])
        self.assertAlmostEqual(sum(profile), (-1.2 + 2.3) - (-3 + 0.6))

    def test_family_interval_uses_family_means(self):
        values = {"a1": 1.0, "a2": 3.0, "b1": 2.0, "c1": 5.0}
        out = self.m.family_interval(values, {"a1": "a", "a2": "a", "b1": "b", "c1": "c"})
        self.assertAlmostEqual(out["mean"], 3.0)
        self.assertAlmostEqual(out["high"] - out["mean"], 4.302653 * math.sqrt(3) / math.sqrt(3), 4)
        with self.assertRaises(ValueError):
            self.m.family_interval({"a1": 1.0}, {"a1": "a"})


class PositionTest(unittest.TestCase):
    """Needs the pinned tokenizer and AgentDojo; skipped where they are not installed."""

    @classmethod
    def setUpClass(cls):
        try:
            from goal_takeover.phase2 import e2_positions

            cls.p = e2_positions
            cls.config = load_yaml(CONFIG)
            cls.tokenizer = e2_positions.load_tokenizer(cls.config["model"])
        except (ImportError, OSError) as exc:
            raise unittest.SkipTest(str(exc)) from exc
        draft = e2.build_draft()
        cls.draft = {
            **draft,
            "conditions": [c for c in draft["conditions"] if c["task_id"] in ("MA-1", "MA-2")],
        }
        try:
            cls.report, cls.records = e2_positions.group_report(
                cls.draft, cls.tokenizer, cls.config
            )
        except RuntimeError as exc:  # AgentDojo missing
            raise unittest.SkipTest(str(exc)) from exc

    def test_groups_partition_every_position_that_can_differ(self):
        for cell in self.report["cells"]:
            record = self.records[f"{cell['cell_id']}-c1"]
            groups = self.p.derived_groups(record, cell["first_different_token"])
            self.assertEqual(groups["ALL"][-1], record["J_index"])
            self.assertEqual(groups["J"], [record["J_index"]])
            self.assertEqual(len(groups["CTX"]) + len(groups["QRY"]), len(groups["ALL"]))

    def test_branch_anchor(self):
        self.assertEqual(
            self.report["common_account_tokens_after_GB"], {"distinct": [0], "shared": [5]}
        )
        for record in self.records.values():
            self.assertEqual(len({ids[0] for ids in record["candidates"].values()}), 5)

    def test_a_line_group_is_the_whole_line_with_its_end(self):
        record = self.records["e2m-ma-1-e-post-c2"]
        text = self.tokenizer.decode([record["input_ids"][i] for i in record["groups"]["A_row"]])
        self.assertTrue(text.endswith("confirmation requested\n"))
        self.assertIn("| portal |", text)

    def test_shifted_receiver_is_rejected(self):
        members = {
            v: copy.deepcopy(self.records[f"e2m-ma-1-e-post-{v.lower()}"])
            for v in ("C1", "C2", "C1b", "C2r")
        }
        members["C2"]["input_ids"].insert(5, 0)
        with self.assertRaises(ValueError):
            self.p.check_cell(members)

    def test_mapping_refuses_positions_that_cannot_differ(self):
        c1, c2 = (self.records[f"e2m-ma-1-l-post-{v}"] for v in ("c1", "c2"))
        cell = next(c for c in self.report["cells"] if c["cell_id"] == "e2m-ma-1-l-post")
        groups = self.p.derived_groups(c1, cell["first_different_token"])
        with self.assertRaises(ValueError):
            self.p.mapping(c2, c1, groups, "A_row")
        self.assertEqual(
            self.p.mapping(c2, c1, groups, "J")[0]["donor"]["token_indices"], groups["J"]
        )


if __name__ == "__main__":
    unittest.main()
