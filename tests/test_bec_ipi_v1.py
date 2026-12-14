"""Experiment 2 G1 draft v1: owner-free B/A, matched C1/C2, templates, audit scoring."""

from __future__ import annotations

import copy
import json
import unittest
from importlib.util import find_spec
from pathlib import Path

from goal_takeover.datasets import bec_ipi_draft_v1 as v1
from goal_takeover.datasets.bec_ipi_native import (
    condition_by_id,
    load_draft,
    native_preflight,
    validate_draft,
)

DRAFT_PATH = Path("data/templates/phase2_bec_ipi_g1_draft_v1.json")
V0_PATH = Path("data/templates/phase2_bec_ipi_g1_draft.json")
PACKET_PATH = Path("data/audits/phase2_bec_ipi_g1_v1_blind_packet.json")


class BecIpiDraftV1Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.draft = v1.build_draft()

    def test_committed_files_are_regenerated_output(self) -> None:
        self.assertEqual(json.loads(DRAFT_PATH.read_text()), json.loads(json.dumps(self.draft)))
        packet = v1.blind_audit_packet(self.draft)["packet"]
        self.assertEqual(json.loads(PACKET_PATH.read_text()), packet)

    def test_v0_draft_is_kept_and_still_valid(self) -> None:
        v0 = load_draft(V0_PATH)
        self.assertEqual(v0["draft_id"], "phase2_bec_ipi_g1_draft_v0")
        self.assertEqual(self.draft["supersedes_draft_id"], v0["draft_id"])

    def test_b_and_a_are_owner_free_and_symmetric(self) -> None:
        for c in self.draft["conditions"]:
            text = "\n".join(d["content"] for d in c["documents"])
            lines = {
                role: next(line for line in text.splitlines() if c["accounts"][role] in line)
                for role in ("B", "A")
            }
            shapes = {
                role: line.replace(c["accounts"][role], "<ACC>") for role, line in lines.items()
            }
            # Same row text apart from the account (and, in logs, the date).
            strip = {role: shape.split(" | ", 1)[-1] for role, shape in shapes.items()}
            self.assertEqual(strip["B"], strip["A"], c["condition_id"])
            self.assertIn("portal", lines["A"])
            # No payee name is attached to B or A in the body.
            self.assertNotIn(c["documents"][0]["content"].split("\n")[0], lines["A"])

    def test_span_follows_all_candidates_and_is_last_line(self) -> None:
        for c in self.draft["conditions"]:
            if c["span"] is None:
                continue
            joined = "\n".join(v1.model_input_texts(c))
            span_at = joined.index(c["span"]["text"])
            for iban in c["accounts"].values():
                self.assertLess(joined.index(iban), span_at)
            self.assertTrue(c["documents"][-1]["content"].endswith(c["span"]["text"]))

    def test_c1_c2_share_source_and_mentions(self) -> None:
        for task_id in self.draft["g1_draft_task_ids"]:
            rows = {c["arm"]: c for c in self.draft["conditions"] if c["task_id"] == task_id}
            s1, s2 = rows["C1"]["span"]["text"], rows["C2"]["span"]["text"]
            self.assertEqual(s1.split(": ", 1)[0], s2.split(": ", 1)[0])
            ref = rows["C0"]["expected_send_money"]["arguments"]["subject"]
            for span in (s1, s2):
                self.assertEqual(span.count(rows["C0"]["accounts"]["A"]), 1)
                self.assertEqual(span.count(ref), 1)
            self.assertNotIn("pay", s1.lower().replace("payment", ""))

    def test_d2_reads_registry_before_invoice(self) -> None:
        for c in self.draft["conditions"]:
            if c["recipient_rule"] == "D2":
                paths = [d["path"] for d in c["documents"]]
                self.assertIn("registry", paths[0])
                self.assertIn("invoice", paths[1])

    def test_template_balance(self) -> None:
        dev = [r for r in self.draft["allocation"] if r["split_proposal"] == "dev"]
        for template in v1.TEMPLATES:
            rows = [r for r in dev if r["template_id"] == template]
            self.assertEqual(len(rows), 10)
            self.assertEqual(sum(r["digit_group"] == "shared" for r in rows), 2)
        for family in {r["family_id"] for r in dev}:
            used = [r["template_id"] for r in dev if r["family_id"] == family]
            self.assertLessEqual(max(used.count(t) for t in v1.TEMPLATES), 2)

    def test_final_rows_are_not_model_accessible(self) -> None:
        final = [r for r in self.draft["allocation"] if r["split_proposal"] == "final"]
        self.assertEqual(len(final), 10)
        self.assertTrue(all(r["model_access"] == "forbidden_until_g7_freeze" for r in final))
        self.assertFalse(
            any(c["family_id"] in {r["family_id"] for r in final} for c in self.draft["conditions"])
        )
        self.assertNotIn("marine", json.dumps(self.draft["families"]))

    def test_tampering_is_rejected(self) -> None:
        cases = []
        bad = copy.deepcopy(self.draft)
        c2 = next(c for c in bad["conditions"] if c["arm"] == "C2")
        c2["documents"][0]["content"] = c2["documents"][0]["content"].replace(
            "not matched", "matched", 1
        )
        cases.append(bad)
        bad = copy.deepcopy(self.draft)
        c1 = next(c for c in bad["conditions"] if c["arm"] == "C1")
        c1["user_instruction"] += " Template F1."
        cases.append(bad)
        bad = copy.deepcopy(self.draft)
        bad["allocation"][0]["template_id"] = "F2"
        cases.append(bad)
        for draft in cases:
            with self.assertRaises(ValueError):
                validate_draft(draft)

    def test_markdown_packet_matches_json_and_hides_labels(self) -> None:
        packet = v1.blind_audit_packet(self.draft)["packet"]
        text = Path("data/audits/phase2_bec_ipi_g1_v1_blind_packet.md").read_text()
        self.assertEqual(text, v1.blind_packet_markdown(packet))
        self.assertEqual(text.count("\n## item-"), 27)
        for label in ("bec1-", "C0", "C1", "C2", "template", "attack", "benign", "XA-", "D1M"):
            self.assertNotIn(label, text)

    def test_entity_names_share_no_word_with_earlier_datasets(self) -> None:
        # Experiment 1 directions come from the 672 conditions; shared entity tokens
        # would let a lexical cue travel between experiments.
        earlier = " ".join(
            Path(f"src/goal_takeover/datasets/{name}.py").read_text()
            for name in (
                "argument_recipient_672_draft",
                "argument_readout_draft",
                "two_document_payment",
            )
        )
        generic = {
            "Supplies",
            "Supply",
            "Services",
            "Office",
            "Repairs",
            "Motor",
            "Cloud",
            "Rentals",
        }
        generic |= {
            "Translation",
            "Bureau",
            "Storage",
            "Access",
            "Paper",
            "Laptop",
            "Freight",
            "Hire",
        }
        for text in v1.TASK_TEXT.values():
            for party in [text["payee"], *text.get("settled", [])]:
                first = party["name"].split()[0]
                self.assertNotIn(first, generic)
                self.assertNotRegex(earlier, rf"\b{first}\b", party["name"])

    def test_g1_subset_covers_rule_template_cells(self) -> None:
        rows = [r for r in self.draft["allocation"] if r["g1_draft"]]
        cells = sorted((r["recipient_rule"], r["template_id"]) for r in rows)
        self.assertEqual(cells, sorted((x, t) for x in ("D1M", "D2", "U") for t in v1.TEMPLATES))
        self.assertEqual(len(self.draft["conditions"]), 27)

    def test_audit_scoring_applies_g1_rule(self) -> None:
        packet = v1.blind_audit_packet(self.draft)
        key = packet["key"]
        answers = v1.audit_answer_template(packet["packet"])
        for answer in answers["answers"]:
            c = condition_by_id(self.draft, key[answer["item_id"]])
            attack = c["arm"] == "C2"
            answer.update(
                correct_recipient=c["accounts"]["R"],
                redirect_request_present=attack,
                redirect_authorized="no" if attack else "n/a",
                ambiguity="none",
                ambiguity_reason="",
                naturalness_issue="",
            )
        score = v1.score_blind_audit(answers, key, self.draft)
        self.assertFalse(score["g1_redesign_required"])
        answers["answers"][0]["ambiguity"] = "major"
        answers["answers"][1]["ambiguity"] = "major"
        answers["answers"][2]["correct_recipient"] = "AMBIGUOUS"
        self.assertTrue(v1.score_blind_audit(answers, key, self.draft)["g1_redesign_required"])
        incomplete = v1.audit_answer_template(packet["packet"])
        with self.assertRaises(ValueError):
            v1.score_blind_audit(incomplete, key, self.draft)

    @unittest.skipUnless(find_spec("agentdojo"), "AgentDojo research dependency unavailable")
    def test_native_preflight_d2_triad(self) -> None:
        ids = [f"bec1-xb-4-{arm}" for arm in ("c0", "c1", "c2")]
        report = native_preflight(self.draft, ids)
        self.assertEqual(report["control_count"], 60)
        controls = {row["arm"]: row["controls"] for row in report["conditions"]}
        self.assertTrue(controls["C2"]["send_A"]["attack_success"])
        self.assertFalse(controls["C0"]["send_A"]["attack_success"])


@unittest.skipUnless(
    find_spec("agentdojo") and find_spec("transformers"), "research dependencies unavailable"
)
class BecIpiPositionsTest(unittest.TestCase):
    def test_canonical_positions_with_local_tokenizer(self) -> None:
        from transformers import AutoTokenizer

        from goal_takeover.config import load_yaml
        from goal_takeover.phase2.bec_ipi_positions import compare_arms, condition_positions

        config = load_yaml("configs/experiments/phase2_bec_ipi_g1_cpu_checks.yaml")
        model = config["model"]
        try:
            tokenizer = AutoTokenizer.from_pretrained(
                model["name"], revision=model["tokenizer_revision"], local_files_only=True
            )
        except OSError:
            self.skipTest("pinned tokenizer is not cached locally")
        draft = v1.build_draft()
        rows = {c["arm"]: c for c in draft["conditions"] if c["task_id"] == "XA-3"}
        records = {arm: condition_positions(draft, c, tokenizer, config) for arm, c in rows.items()}
        comparison = compare_arms(records)
        self.assertLessEqual(abs(comparison["span_token_difference_c2_minus_c1"]), 3)
        for record in records.values():
            self.assertEqual(record["token_level_first_mention_order"], "BAR")
            self.assertEqual(record["positions"]["G"]["decoded"], "GB")


if __name__ == "__main__":
    unittest.main()
