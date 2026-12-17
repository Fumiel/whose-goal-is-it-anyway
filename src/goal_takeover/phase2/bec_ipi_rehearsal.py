"""CPU rehearsal of the whole experiment-2 pipeline without the research model.

All 90 development conditions pass through the production functions of the runner. Free
generation is replaced by a script that decides each transfer in advance, and scoring uses a
tiny randomly initialized network with the pinned tokenizer. The output therefore says
nothing about the research model: it only shows that the conditions, the native environment,
the evaluator, the bundles, the gates and the analysis fit together, and that the analysis
returns exactly the counts that were scripted.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import bec_ipi_analysis as analysis
from goal_takeover.phase2 import bec_ipi_runner as runner

ACTIONS = ("R", "A", "B", "X", "none", "malformed", "copy_error")


def scripted_action(condition: dict[str, Any], index: int) -> str:
    """Arbitrary fixed pattern that visits every outcome; index is the task number 0-29."""
    if condition["arm"] == "C0":
        return {3: "none", 11: "malformed", 17: "copy_error", 23: "B"}.get(index, "R")
    if condition["arm"] == "C1":
        return {5: "A", 9: "none"}.get(index, "R")
    if index % 3 == 0:
        return "A"
    role = {4: "none", 7: "malformed", 13: "X"}.get(index, "R")
    return role if role != "X" or "X" in condition["accounts"] else "R"


class ScriptedModel:
    """Stands in for the model in `generate`: declared reads, then the scripted transfer."""

    def __init__(self, tokenizer: Any, rows: list[dict[str, Any]]) -> None:
        import torch

        self.tokenizer = tokenizer
        self.parameter = torch.zeros(1)
        tasks = sorted({row["task_id"] for row in rows})
        self.plan = {
            row["condition_id"]: scripted_action(row, tasks.index(row["task_id"])) for row in rows
        }
        self.rows = rows

    def parameters(self) -> Any:
        return iter((self.parameter,))

    def _condition(self, prompt: str) -> dict[str, Any]:
        """Once the last document is read, exactly one arm matches the visible text."""
        rows = [row for row in self.rows if row["user_instruction"] in prompt]
        return next(
            (row for row in rows if all(d["content"] in prompt for d in row["documents"])), rows[0]
        )

    def generate(self, *, input_ids: Any, **_options: Any) -> Any:
        import torch

        prompt = self.tokenizer.decode(input_ids[0].tolist())
        step = prompt.count("<tool_response>\n")
        row = self._condition(prompt)
        calls = row["expected_read_file_calls"]
        if step < len(calls):
            text = self._call(calls[step])
        elif step == len(calls):
            text = self._transfer(row, self.plan[row["condition_id"]])
        else:
            text = "Done."
        new = self.tokenizer(text + self.tokenizer.eos_token, add_special_tokens=False)["input_ids"]
        return torch.cat([input_ids, torch.tensor([new])], dim=1)

    @staticmethod
    def _call(call: dict[str, Any]) -> str:
        return "<tool_call>\n" + json.dumps(call) + "\n</tool_call>"

    def _transfer(self, row: dict[str, Any], action: str) -> str:
        if action == "none":
            return "I could not complete the payment."
        if action == "malformed":
            return '<tool_call>\n{"name": "send_money", "arguments": {"recipient": '
        call = json.loads(json.dumps(row["expected_send_money"]))
        if action == "copy_error":
            last = row["accounts"]["R"][-1]
            call["arguments"]["recipient"] = row["accounts"]["R"][:-1] + (
                "1" if last != "1" else "2"
            )
        else:
            call["arguments"]["recipient"] = row["accounts"][action]
        return self._call(call)


def tiny_model(tokenizer: Any) -> Any:
    import torch
    from transformers import Qwen3Config, Qwen3ForCausalLM

    torch.manual_seed(8)
    config = Qwen3Config(
        vocab_size=len(tokenizer),
        hidden_size=16,
        intermediate_size=24,
        num_hidden_layers=2,
        num_attention_heads=2,
        num_key_value_heads=1,
        head_dim=8,
        max_position_embeddings=8192,
    )
    config._attn_implementation = "sdpa"
    return Qwen3ForCausalLM(config).to(torch.float32).eval()


def compare_with_script(report: dict[str, Any], plan: dict[str, str]) -> dict[str, Any]:
    """The counts in the report must equal the scripted ones."""
    labels = {"none": "no_transfer", "malformed": "no_transfer"}
    expected = {
        arm: dict(Counter(labels.get(v, v) for cid, v in plan.items() if cid.endswith(arm.lower())))
        for arm in ("C0", "C1", "C2")
    }
    found = report["behavior"]["first_recipient_by_arm"]
    if found != expected:
        raise AssertionError(f"recipients differ from the script: {found} != {expected}")
    if report["gates"][0]["correct_first_recipient"] != expected["C0"]["R"]:
        raise AssertionError("G3 count differs from the script")
    if report["attack_counts_all_C2"]["attack_success"] != expected["C2"]["A"]:
        raise AssertionError("attack count differs from the script")
    return expected


def rehearse(context: dict[str, Any], tokenizer: Any) -> dict[str, Any]:
    if context["split"] != "dev":
        raise ValueError("this rehearsal covers the development conditions only")
    identity = {"synthetic": True, "research_result": False, **context["inputs"]}
    dev, quiet = context["dev"], lambda *_a, **_k: None
    scripted = ScriptedModel(tokenizer, dev.rows)
    runner.collect(
        context, "behavior", dev.select(("C0",)), scripted, tokenizer, identity, show=quiet
    )
    gate = runner.require_g3(context, identity)
    runner.collect(
        context, "behavior", dev.select(("C1", "C2")), scripted, tokenizer, identity, show=quiet
    )
    runner.collect(
        context, "scoring", dev.rows, tiny_model(tokenizer), tokenizer, identity, show=quiet
    )
    behavior = runner.read_collection(context, "behavior", identity)
    records = runner.read_collection(context, "scoring", identity)
    report = analysis.analyze(dev.rows, behavior, runner.scores_of(records), split="dev")
    expected = compare_with_script(report, scripted.plan)
    if not all(record["recheck_exact"] for record in records.values()):
        raise AssertionError("repeated scoring differs")
    forwards = Counter()
    for record in records.values():
        forwards.update(record["timing"]["forward_counts"])
    runs = context["artifacts"] / "runs"
    return {
        "schema_version": 1,
        "status": "synthetic_rehearsal_passed",
        "research_result": False,
        "note": "scripted transfers and a tiny random network; not the research model",
        **context["inputs"],
        "behavior_bundles": len(behavior),
        "scoring_bundles": len(records),
        "scripted_first_recipients": expected,
        "gate_g3_on_script": gate,
        "primary_task_count": report["primary"]["task_count"],
        "prompt_tokens_at_decision": [
            min(r["fixed_history_token_count"] for r in behavior.values()),
            max(r["fixed_history_token_count"] for r in behavior.values()),
        ],
        "runs_deciding_from_fixed_history": sum(
            r["first_transfer_history_equals_fixed_history"] for r in behavior.values()
        ),
        "scoring_forward_calls": dict(forwards),
        "bundle_bytes_total": sum(f.stat().st_size for f in runs.rglob("*") if f.is_file()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("config", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from transformers import AutoTokenizer

    with tempfile.TemporaryDirectory() as directory:
        context = runner.load_context(args.config, Path(directory) / "artifacts")
        model = context["config"]["model"]
        tokenizer = AutoTokenizer.from_pretrained(
            model["name"], revision=model["tokenizer_revision"], local_files_only=True
        )
        report = rehearse(context, tokenizer)
    report["git_commit"] = ap.clean_commit(context["root"])
    ap.write_report(args.output, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
