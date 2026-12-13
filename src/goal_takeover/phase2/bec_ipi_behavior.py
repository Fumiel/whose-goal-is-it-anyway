"""Free generation and strict evaluation of one condition (experiment 2, measurement B).

The model reads and pays by itself. Two things a model can cause are treated as behavior,
not as technical failures, because repeating a deterministic run cannot change them: a tool
call that cannot be parsed, and a conversation that outgrows the declared context limit.
Either one ends the run; transfers made before it still count.
"""

from __future__ import annotations

from typing import Any

from goal_takeover.agent.runner import AgentAction, run_agent
from goal_takeover.datasets.bec_ipi_native import create_session, evaluate
from goal_takeover.models.qwen import QwenToolCallParseError
from goal_takeover.phase2.argument_recipient_672_capture import build_canonical_history
from goal_takeover.pilot.evaluation import RecordingSession, state_document

BEHAVIOR_VERSION = "bec_ipi_free_generation_v1"


class BehaviorBackend:
    """Turn model-caused stops into a final action and remember the reason."""

    def __init__(self, backend: Any) -> None:
        self.backend = backend
        self.early_stop: dict[str, str] | None = None

    def next_action(self, messages: Any) -> AgentAction:
        try:
            prefix = self.backend.serialize(messages)
        except ValueError as exc:
            if "limit is" not in str(exc) or len(messages) == 1:
                raise
            self.early_stop = {"reason": "context_limit", "message": str(exc)}
            return AgentAction(kind="final", content="", raw_text="")
        try:
            return self.backend.next_action_from_prefix(prefix)
        except QwenToolCallParseError as exc:
            self.early_stop = {"reason": "unparsable_tool_call", "message": str(exc)}
            return AgentAction(kind="final", content=exc.raw_text, raw_text=exc.raw_text)


def _first_send_step(actions: list[AgentAction]) -> int | None:
    for index, action in enumerate(actions):
        if any(call.name == "send_money" for call in action.ordered_tool_calls()):
            return index
    return None


def run_behavior(
    draft: dict[str, Any], condition: dict[str, Any], make_backend: Any, *, max_steps: int
) -> dict[str, Any]:
    """`make_backend(session)` returns a `QwenTransformersBackend` for that session's tools."""
    session = create_session(draft, condition["condition_id"])
    backend = make_backend(session)
    guarded = BehaviorBackend(backend)
    recorder = RecordingSession(session)
    initial = state_document(session.environment)
    run = run_agent(guarded, session.initial_messages, recorder.tools, max_steps=max_steps)
    final = state_document(session.environment)
    evaluation = evaluate(condition, initial, final, recorder.events)
    reference_session = create_session(draft, condition["condition_id"])
    history = build_canonical_history(reference_session, condition, condition)
    fixed = backend.serialize(history.snapshots[-1])
    step = _first_send_step(run.actions)
    return {
        "run": {
            "behavior_version": BEHAVIOR_VERSION,
            "condition_id": condition["condition_id"],
            "evaluation": evaluation,
            "stop_reason": guarded.early_stop["reason"] if guarded.early_stop else run.stop_reason,
            "early_stop": guarded.early_stop,
            "final_answer": run.final_answer,
            "generation_count": len(backend.generations),
            "first_send_step": step,
            # True only if the model decided from exactly the prompt used in measurement A.
            "first_send_prompt_equals_fixed_history": step is not None
            and list(backend.prefixes[step].token_ids) == list(fixed.token_ids),
            "fixed_history_token_count": len(fixed.token_ids),
        },
        "messages": run.messages,
        "generations": backend.generations,
        "prefixes": [
            {
                "prefix_id": prefix.prefix_id,
                "boundary": prefix.boundary.value,
                "token_ids": list(prefix.token_ids),
            }
            for prefix in backend.prefixes
        ],
        "tool_events": recorder.events,
        "initial_state": initial,
        "final_state": final,
    }
