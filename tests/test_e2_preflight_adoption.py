"""CPU reaggregation of synthetic saved sensitivity evidence, never research data."""

import copy
import tempfile
import unittest
from pathlib import Path

from test_e2_main_runner import traced

from goal_takeover.phase2 import e2_preflight_review as review
from goal_takeover.phase2.span_patching_preflight import sensitivity_summary
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file


class SensitivityAdoption(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        directory = self.root / "artifacts/processed/design"
        directory.mkdir(parents=True)
        (self.root / "settings.json").write_bytes(
            canonical_json_bytes(dict(outputs=dict(design_audit="design")))
        )
        self.plan = dict(legacy=dict(config="settings.json"))
        receivers, rows, self.results = [], [], {}
        for f in range(6):
            for p in range(4):
                pair = 4 * f + p
                for side in range(2):
                    cid, label = f"r{2 * pair + side}", 1 - side
                    receivers.append(
                        dict(
                            receiver_condition_id=cid,
                            family_id=str(f),
                            label=label,
                            pair=[2 * pair, 2 * pair + 1],
                        )
                    )
                    item = dict(
                        condition_id=cid,
                        split="train",
                        input_ids=[1, 2, 3, 4, 5, 9],
                        stem_start_index=5,
                        account_start_index=5,
                        candidates=dict(first=[10, 20], second=[11, 20]),
                    )
                    for layer in (12, 16, 20, 24):
                        request = dict(receiver=item, cache_cut=2)
                        normal = traced(
                            request,
                            dict(first=-0.1 if label else -2.1, second=-2.1 if label else -0.1),
                        )
                        patched = traced(
                            request,
                            dict(first=-2.1 if label else -0.1, second=-0.1 if label else -2.1),
                        )
                        for value in (normal, patched):
                            for candidate in value["scores"]["candidates"].values():
                                candidate["log_probability"] = sum(
                                    candidate["token_log_probabilities"]
                                )
                        key = f"sensitivity-l{layer}-{cid}"
                        self.results.update(
                            {key + "-clean": normal, key + "-self": normal, key + "-patch": patched}
                        )
                        rows.append(
                            dict(
                                layer=layer,
                                pair_id=f"{2 * pair},{2 * pair + 1}",
                                family_id=str(f),
                                receiver_condition_id=cid,
                                effect_nat=4.0,
                            )
                        )
        (directory / "report.json").write_bytes(
            canonical_json_bytes(
                dict(design=dict(receivers=receivers, selected_pairs=list(range(24))))
            )
        )
        (directory / "manifest.json").write_bytes(
            canonical_json_bytes(
                dict(artifacts={"report.json": dict(sha256=sha256_file(directory / "report.json"))})
            )
        )
        self.report = dict(
            candidate_sensitivity={**sensitivity_summary(rows), "direction_effects": rows}
        )

    def test_all24_pairs_bidirectional_signed_reaggregation(self):
        review.verify_sensitivity(self.root, self.plan, self.report, self.results)

    def test_changed_effect_and_duplicated_receiver_rejected(self):
        for key, value in (("effect_nat", -4.0), ("receiver_condition_id", "r1")):
            changed = copy.deepcopy(self.report)
            changed["candidate_sensitivity"]["direction_effects"][0][key] = value
            with self.assertRaises(ValueError):
                review.verify_sensitivity(self.root, self.plan, changed, self.results)

    def test_changed_summary_rejected(self):
        changed = copy.deepcopy(self.report)
        changed["candidate_sensitivity"]["chosen_layer"] = 24
        with self.assertRaises(ValueError):
            review.verify_sensitivity(self.root, self.plan, changed, self.results)
