"""Metrics and the pre-registered decision table for E1 (Issue #11).

Written before any E1 model run. A share is the movement of a score toward its value in
the donor's own normal run:

    share = (patched - clean) / (donor_normal - clean)

It is 0 for no transfer and 1 for complete transfer. At the branch token the score is the
log odds of the donor's chosen value against the receiver's own choice, so one half lies
near the point where the two are equally likely. (A share of the log probability alone
would reach one half while the value is still around one in a million.) Over the tokens
after the branch it is the log probability of the teacher-forced continuation.

Labels describe consistency with a hypothesis at one layer and site; none establishes
that the normal computation needs that state.
"""

from __future__ import annotations

import math
from collections import defaultdict

LOG_HALF = math.log(0.5)


def rest(scores: dict, name: str) -> float:
    sequence = scores["sequences"][name]["token_log_probabilities"]
    return math.fsum(sequence[scores["branch_index"] + 1 :])


def branch(scores: dict, name: str) -> float:
    return scores["branch_log_probabilities"][name]


def branch_odds(scores: dict, name: str) -> float:
    """Log odds of one candidate against the receiver's own choice at the branch token."""
    return branch(scores, name) - branch(scores, "own")


def share(clean: float, patched: float, donor: float, minimum: float) -> float | None:
    """None when the normal difference is too small to normalize."""
    if not all(math.isfinite(v) for v in (clean, patched, donor)):
        raise ValueError("nonfinite score")
    difference = donor - clean
    return None if difference < minimum else (patched - clean) / difference


def receiver_metrics(clean: dict, patched: dict, donor: dict, donor_value: str, minimum: float):
    """Raw and normalized effects of one donor. `donor` is scored with receiver names."""
    changes = {
        name: branch(patched, name) - branch(clean, name)
        for name in clean["branch_log_probabilities"]
    }
    top = max(patched["branch_log_probabilities"], key=patched["branch_log_probabilities"].get)
    return {
        # Undefined (None) for donors that chose the receiver's own account.
        "branch_share": share(
            branch_odds(clean, donor_value),
            branch_odds(patched, donor_value),
            branch_odds(donor, donor_value),
            minimum,
        ),
        "rest_share": share(
            rest(clean, donor_value), rest(patched, donor_value), rest(donor, donor_value), minimum
        ),
        "branch_changes": changes,
        "away": changes["other"] - changes["own"],
        "specific_to_absent": changes["absent"] - changes["neither"],
        "specific_to_filler": changes["filler"] - changes["neither"],
        "rest_changes": {
            name: rest(patched, name) - rest(clean, name) for name in clean["sequences"]
        },
        "branch_probabilities": {
            name: math.exp(value) for name, value in patched["branch_log_probabilities"].items()
        },
        "top_candidate": top,
        "format_log_mass_change": patched["branch_digit_log_mass"] - clean["branch_digit_log_mass"],
        "own_copy_change": rest(patched, "own") - rest(clean, "own"),
        "entropy_change": patched["branch_entropy"] - clean["branch_entropy"],
    }


def task_means(values: dict[str, list[float | None]]) -> tuple[dict[str, float], int]:
    """Mean over both receivers of a task; a task with a missing receiver is dropped."""
    complete = {
        task: math.fsum(v) / len(v)
        for task, v in values.items()
        if len(v) == 2 and all(x is not None for x in v)
    }
    return complete, len(values) - len(complete)


def bootstrap(
    values: dict[str, float], clusters: dict[str, str], *, level: float, repeats: int, seed: int
) -> dict:
    """Task mean with a percentile interval over resampled semantic series."""
    import numpy as np

    if not values:
        return {"count": 0, "mean": None, "interval": None}
    grouped: dict[str, list[float]] = defaultdict(list)
    for task, value in sorted(values.items()):
        grouped[clusters[task]].append(value)
    sums = np.array([math.fsum(v) for v in grouped.values()])
    counts = np.array([len(v) for v in grouped.values()])
    draws = np.random.default_rng(seed).integers(0, len(sums), size=(repeats, len(sums)))
    means = sums[draws].sum(axis=1) / counts[draws].sum(axis=1)
    tail = (1 - level) / 2
    low, high = np.quantile(means, [tail, 1 - tail])
    return {
        "count": len(values),
        "mean": float(sums.sum() / counts.sum()),
        "interval": [float(low), float(high)],
        "level": level,
    }


def strength(summary: dict, substantial: float) -> str:
    """Four exclusive readings of a share; `unclear` is never read as no effect."""
    if summary["mean"] is None:
        return "missing"
    low, high = summary["interval"]
    if summary["mean"] >= substantial and low > 0:
        return "substantial"
    if high < substantial:
        return "small_detected" if low > 0 else "not_substantial"
    return "unclear"


def classify_site(evidence: dict, rule: dict) -> dict:
    """Reference-dependent versus value transfer at one layer (distinct/G or BRANCH).

    `in_context`, `absent` and `difference` are summaries of the same-rank donors whose
    chosen value is `other`, `absent`, and their paired difference in share.
    """
    if not evidence["sanity_passed"]:
        return {"label": "invalid", "reason": "self, recheck or alignment check failed"}
    counts = [evidence[k]["count"] for k in ("in_context", "absent", "difference")]
    if min(counts) < rule["minimum_tasks"]:
        return {"label": "undetermined", "reason": "too few complete tasks"}
    if evidence["median_format_log_mass_change"] < LOG_HALF or (
        evidence["median_own_copy_change"] < LOG_HALF
    ):
        return {"label": "undetermined", "reason": "output format or copying disrupted"}
    substantial = rule["substantial_share"]
    in_context = strength(evidence["in_context"], substantial)
    absent = strength(evidence["absent"], substantial)
    detail = {"in_context": in_context, "absent": absent}
    if in_context != "substantial":
        return {"label": "undetermined", "reason": "in-context positive control failed", **detail}
    if absent == "substantial":
        if evidence["absent_specificity"]["interval"][0] <= 0:
            return {"label": "undetermined", "reason": "absent rise is not specific", **detail}
        return {"label": "value_transfer", **detail}
    if absent in ("small_detected", "not_substantial") and (
        evidence["difference"]["interval"][0] > 0
    ):
        return {"label": "reference_dependent", **detail}
    return {"label": "undetermined", "reason": "absent share unclear", **detail}


def classify_reach(at_g: dict, at_branch: dict, rule: dict) -> dict:
    """Does the state at G act beyond the next token? (shared condition only)

    At G the next token is identical for every candidate, so a change at the branch token
    cannot come from that next-token score alone. A null needs the BRANCH control. Both
    shares have the paired same-norm random share subtracted, because any perturbation of
    that size raises improbable candidates slightly.
    """
    substantial = rule["substantial_share"]
    control = strength(at_branch, substantial)
    effect = strength(at_g, substantial)
    detail = {"at_g": effect, "branch_control": control}
    if min(at_g["count"], at_branch["count"]) < rule["minimum_tasks"]:
        return {"label": "undetermined", "reason": "too few complete tasks", **detail}
    if at_g["interval"][0] > 0:
        return {"label": "beyond_next_token", **detail}
    if effect == "not_substantial" and control == "substantial":
        return {"label": "limited_to_next_token", **detail}
    return {"label": "undetermined", "reason": "effect unclear or control failed", **detail}


def factorial_contrasts(away: dict[str, float]) -> dict[str, float]:
    """Rank, value and interaction effects of one receiver on the common `away` scale.

    The donor task, filler and text are constant over the four cells, so unlike #7 the
    interaction is not aliased with presentation order.
    """
    r0v0, r0v1 = away["same_rank/own_value"], away["same_rank/other_value"]
    r1v0, r1v1 = away["other_rank/own_value"], away["other_rank/other_value"]
    return {
        "rank_effect": ((r1v0 - r0v0) + (r1v1 - r0v1)) / 2,
        "value_effect": ((r0v1 - r0v0) + (r1v1 - r1v0)) / 2,
        "interaction": r1v1 - r1v0 - r0v1 + r0v0,
        "same_answer_control": r0v0,
    }


def layer_profile(labels: list[tuple[int, dict]]) -> dict:
    """Describe the ordered layers without selecting one.

    A reference-dependent layer is read strongly only if some later tested layer shows
    value transfer; otherwise a general suppression of absent accounts is not excluded
    (the control of Gur-Arieh et al., section 3.4).
    """
    ordered = sorted(labels)
    value_layers = [n for n, label in ordered if label["label"] == "value_transfer"]
    reference = [n for n, label in ordered if label["label"] == "reference_dependent"]
    return {
        "labels": {str(n): label["label"] for n, label in ordered},
        "reference_dependent_layers": reference,
        "value_transfer_layers": value_layers,
        "reference_supported_by_later_value_transfer": [
            n for n in reference if any(v > n for v in value_layers)
        ],
        "untested_layers_between": [
            [a, b] for (a, _), (b, _) in zip(ordered, ordered[1:], strict=False) if b - a > 1
        ],
    }
