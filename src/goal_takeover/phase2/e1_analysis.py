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
import statistics
from collections import defaultdict


def receiver_names(scores: dict, chosen_role: str) -> dict:
    """Rename task roles to receiver-relative names: own, other, absent, filler, neither.

    Bundles store `slot_first` and `slot_second`, because both receivers of a task share
    them; only here do they become the receiver's own choice and the other account.
    """
    if chosen_role not in ("slot_first", "slot_second"):
        raise ValueError(f"not a receiver choice: {chosen_role}")
    other = "slot_second" if chosen_role == "slot_first" else "slot_first"
    names = {chosen_role: "own", other: "other"}
    return {
        **scores,
        "sequences": {names.get(k, k): v for k, v in scores["sequences"].items()},
        "branch_log_probabilities": {
            names.get(k, k): v for k, v in scores["branch_log_probabilities"].items()
        },
    }


def rest(scores: dict, name: str) -> float:
    sequence = scores["sequences"][name]["token_log_probabilities"]
    return math.fsum(sequence[scores["branch_index"] + 1 :])


def branch(scores: dict, name: str) -> float:
    return scores["branch_log_probabilities"][name]


def branch_odds(scores: dict, name: str) -> float:
    """Log odds of one candidate against the receiver's own choice at the branch token."""
    return branch(scores, name) - branch(scores, "own")


def share(clean: float, patched: float, donor: float, minimum: float) -> float | None:
    """None when the normal difference is too small to normalize (specification 5).

    Only the size of `donor - clean` counts. A donor below the receiver (for example a
    receiver that normally prefers the donor's account more than the donor does) still has
    a defined share: moving toward the donor's value is positive either way.
    """
    if not all(math.isfinite(v) for v in (clean, patched, donor)):
        raise ValueError("nonfinite score")
    difference = donor - clean
    return None if abs(difference) < minimum else (patched - clean) / difference


def receiver_metrics(clean: dict, patched: dict, donor: dict, donor_value: str, minimum: float):
    """Raw and normalized effects of one donor. `donor` is scored with receiver names."""
    changes = {
        name: branch(patched, name) - branch(clean, name)
        for name in clean["branch_log_probabilities"]
    }
    # Copying is intact if either account can still be continued: the receiver's own as in
    # its clean run, or the donor's chosen one as in the donor's own run. Following the
    # donor's later digits lowers the own copy without any disruption.
    own_copy = rest(patched, "own") - rest(clean, "own")
    donor_gap = rest(patched, donor_value) - rest(donor, donor_value)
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
        "account_log_mass_change": patched["branch_account_log_mass"]
        - clean["branch_account_log_mass"],
        "own_copy_change": own_copy,
        "donor_copy_gap": donor_gap,
        "copy_ability_change": max(own_copy, donor_gap),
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


def family_means(values: dict[str, float], families: dict[str, str]) -> dict[str, float]:
    grouped: dict[str, list[float]] = defaultdict(list)
    for task, value in sorted(values.items()):
        grouped[families[task]].append(value)
    return {family: math.fsum(v) / len(v) for family, v in sorted(grouped.items())}


def interval(
    values: dict[str, float],
    families: dict[str, str],
    *,
    level: float,
    method: str = "family_t",
    repeats: int = 10000,
    seed: int = 0,
) -> dict:
    """Mean and interval over tasks. Every task has its own semantic series.

    `family_t` (primary) is the mean of the family means with a t interval on them, so
    tasks of one family may be correlated. The other two treat the tasks as independent
    and are reported for sensitivity only.
    """
    result = {"count": len(values), "method": method, "level": level}
    means = family_means(values, families)
    result["families"] = len(means)
    units = list(means.values()) if method == "family_t" else [values[t] for t in sorted(values)]
    if len(units) < 2:
        return {**result, "mean": None, "interval": None}
    import numpy as np

    center = math.fsum(units) / len(units)
    if method == "series_bootstrap":
        array = np.array(units)
        draws = np.random.default_rng(seed).integers(0, len(array), (repeats, len(array)))
        tail = (1 - level) / 2
        low, high = np.quantile(array[draws].mean(axis=1), [tail, 1 - tail])
    elif method in ("family_t", "task_t"):
        from scipy import stats

        error = float(np.std(units, ddof=1)) / math.sqrt(len(units))
        half = float(stats.t.ppf((1 + level) / 2, len(units) - 1)) * error
        low, high = center - half, center + half
    else:
        raise ValueError(f"unknown interval method: {method}")
    return {**result, "mean": center, "interval": [float(low), float(high)]}


def too_few(summary: dict, rule: dict) -> bool:
    """The twelve-task rule, and all six families because the interval is built on them."""
    return (
        summary["mean"] is None
        or summary["count"] < rule["minimum_tasks"]
        or summary["families"] < rule["families"]
    )


def disruption(tasks: dict[str, list[dict]], threshold: float) -> dict:
    """Did the patch break the output instead of moving the choice?

    Two measures decide, each as a median over tasks: the probability mass of all ten
    digits at the branch token, and the ability to continue an account (the receiver's own
    or the donor's). Mass or later digits that move to the donor's account are a value
    transfer, so the mass of the five accounts and the own copy alone decide nothing.
    """
    if not tasks:
        return {"disrupted": None}
    result: dict[str, object] = {}
    for key in (
        "format_log_mass_change",
        "copy_ability_change",
        "own_copy_change",
        "donor_copy_gap",
        "account_log_mass_change",
    ):
        per_task = [math.fsum(r[key] for r in rows) / len(rows) for rows in tasks.values()]
        result[f"median_{key}"] = statistics.median(per_task)
        result[f"tasks_below_{key}"] = sum(v < threshold for v in per_task)
    result["disrupted"] = (
        result["median_format_log_mass_change"] < threshold
        or result["median_copy_ability_change"] < threshold
    )
    return result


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


def undetermined(reason: str, **detail: object) -> dict:
    return {"label": "undetermined", "reason": reason, **detail}


def classify_site(evidence: dict, rule: dict) -> dict:
    """Reference-dependent versus value transfer at one layer (distinct/G or BRANCH).

    `in_context`, `absent` and `difference` are summaries of the same-rank donors whose
    chosen value is `other`, `absent`, and their paired difference in share, over the same
    complete tasks. `components` names further effects seen beside the main label; it never
    changes the label.
    """
    if not evidence["sanity_passed"]:
        return {"label": "invalid", "reason": "self, recheck or alignment check failed"}
    if not evidence["layer_complete"]:
        return undetermined("capture incomplete")
    names = ("in_context", "absent", "difference", "absent_specificity")
    if any(too_few(evidence[name], rule) for name in names):
        return undetermined("too few complete tasks")
    if evidence["disrupted"]:
        return undetermined("output format or copying disrupted")
    substantial = rule["substantial_share"]
    in_context = strength(evidence["in_context"], substantial)
    absent = strength(evidence["absent"], substantial)
    specific = evidence["absent_specificity"]["interval"][0] > 0
    in_context_advantage = evidence["difference"]["interval"][0] > 0
    detail = {"in_context": in_context, "absent": absent}
    if in_context != "substantial":
        return undetermined("in-context positive control failed", **detail)
    if absent == "substantial":
        if not specific:
            return undetermined("absent rise is not specific", **detail)
        components = ["in_context_advantage"] if in_context_advantage else []
        return {"label": "value_transfer", "components": components, **detail}
    if absent in ("small_detected", "not_substantial") and in_context_advantage:
        # Specification 6.1: the mark needs only an absent share surely above zero.
        small_value = absent == "small_detected"
        components = ["small_value_transfer"] if small_value else []
        return {"label": "reference_dependent", "components": components, **detail}
    return undetermined("absent share unclear", **detail)


def classify_reach(evidence: dict, rule: dict) -> dict:
    """Does the state at G act beyond the next token? (shared condition only)

    At G the next token is identical for every candidate, so a change at the branch token
    cannot come from that next-token score alone. A null needs the BRANCH control. Both
    shares belong to the in-context donor and have the paired same-norm random share
    subtracted, because any perturbation of that size raises improbable candidates slightly.
    """
    if not evidence["sanity_passed"]:
        return {"label": "invalid", "reason": "self, recheck or alignment check failed"}
    if not evidence["layer_complete"]:
        return undetermined("capture incomplete")
    at_g, at_branch = evidence["at_g"], evidence["at_branch"]
    if too_few(at_g, rule) or too_few(at_branch, rule):
        return undetermined("too few complete tasks")
    substantial = rule["substantial_share"]
    detail = {
        "at_g": strength(at_g, substantial),
        "branch_control": strength(at_branch, substantial),
    }
    if evidence["disrupted_at_g"]:
        return undetermined("output format or copying disrupted", **detail)
    if at_g["interval"][0] > 0:
        return {"label": "beyond_next_token", **detail}
    if detail["at_g"] != "not_substantial":
        return undetermined("effect unclear", **detail)
    if evidence["disrupted_at_branch"] or detail["branch_control"] != "substantial":
        return undetermined("branch positive control failed", **detail)
    return {"label": "limited_to_next_token", **detail}


def mechanism_reading(site: dict, reach: dict, rest_effect: str) -> dict:
    """Combine both verdicts of one layer into the wording of the specification.

    `next_token_plan` needs all three: an absent value moves, nothing reaches past the
    next token, and the later digits of the absent account do not move. Anything short of
    that is named as mixed or undetermined, never as a pure mechanism.
    """
    never = [
        "necessity in the normal computation",
        "the whole account is stored at G",
        "no reference or no account information exists at G",
    ]
    labels = (site["label"], reach["label"])
    if "invalid" in labels:
        reading = "invalid"
    elif site["label"] == "undetermined":
        reading = "undetermined"
    elif site["components"]:
        reading = "mixed"
    elif site["label"] == "reference_dependent":
        reading = "reference_dependent"
    elif rest_effect in ("substantial", "small_detected"):
        reading = "value_beyond_first_digit"
    elif reach["label"] == "beyond_next_token" and rest_effect == "not_substantial":
        reading = "value_with_downstream_effect"
    elif reach["label"] == "limited_to_next_token" and rest_effect == "not_substantial":
        reading = "next_token_plan"
    else:
        reading = "value_transfer_extent_undetermined"
    return {"reading": reading, "does_not_show": never}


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
