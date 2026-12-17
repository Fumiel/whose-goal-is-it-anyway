"""Jobs, counts and time budget of E1 (Issue #11); no model, no tokenizer, no results.

One job writes one immutable bundle:

- `normal`: every condition of one task and prefix condition without a patch
- `patch`: one receiver unit (task x chosen rank) at one layer, over all cells
- `generation`: the descriptive greedy continuations of one receiver (J7)

The order is fixed here: layers in the declared order and, inside a layer, tasks in rounds
over the six families. A smaller task count is always a prefix of the same order.
"""

from __future__ import annotations

from goal_takeover.phase2 import e1_design as design

CONDITIONS_PER_TASK_AND_PREFIX = 8  # two ranks x (receiver slots + three donor slots)
# (tokens left after the site, index of the first differing token), checked on real tokens
REMAINDERS = {("distinct", "G"): (18, 0), ("shared", "G"): (18, 1), ("shared", "BRANCH"): (17, 0)}
SCORED = 3
CHECKS_PER_CELL = 2  # normal next-token distribution before and after the patches


def main_set(document: dict) -> dict:
    """The only set E1 may run. The reserve is separate and must share nothing with it."""
    main, reserve = document["sets"]["main"], document["sets"]["reserve"]
    for key in ("semantic_series_id", "task_id"):
        if {t[key] for t in main["tasks"]} & {t[key] for t in reserve["tasks"]}:
            raise ValueError(f"main and reserve sets share a {key}")
    if set(main["conditions"]) & set(reserve["conditions"]):
        raise ValueError("main and reserve sets share a condition")
    return main


def task_rounds(main: dict, per_family: int) -> list[str]:
    """Task IDs in rounds over families: round 0 is the document task, then user tasks."""
    families: dict[str, list[str]] = {}
    for task in main["tasks"]:
        families.setdefault(task["family_id"], []).append(task["task_id"])
    if len(families) != 6 or any(len(ids) < per_family for ids in families.values()):
        raise ValueError("every family needs the requested number of tasks")
    return [families[family][index] for index in range(per_family) for family in sorted(families)]


def generation_receivers(main: dict, seed: int) -> list[dict]:
    """One receiver per family by hash order; chosen ranks alternate over that order."""
    chosen = {}
    for task in main["tasks"]:
        key = design.hash_key(seed, "generation", task["task_id"])
        best = chosen.get(task["family_id"])
        if best is None or key < best[0]:
            chosen[task["family_id"]] = (key, task["task_id"])
    ordered = [task_id for _, task_id in sorted(chosen.values())]
    return [{"task_id": t, "rank": design.RANKS[i % 2]} for i, t in enumerate(ordered)]


def jobs(main: dict, config: dict) -> list[dict]:
    """Every job in execution order with its run ID."""
    capture = config["capture"]
    prefix = capture["run_id_prefix"]
    tasks = task_rounds(main, capture["tasks_per_family"])
    result = [
        {
            "kind": "normal",
            "task_id": task,
            "prefix_condition": condition,
            "base_run_id": f"{prefix}-n-{task}-{condition}",
        }
        for task in tasks
        for condition in design.PREFIX_CONDITIONS
    ]
    result += [
        {
            "kind": "patch",
            "layer": layer,
            "task_id": task,
            "rank": rank,
            "base_run_id": f"{prefix}-l{layer}-{task}-{rank}",
        }
        for layer in capture["layers"]
        for task in tasks
        for rank in design.RANKS
    ]
    result += [
        {
            "kind": "generation",
            "task_id": receiver["task_id"],
            "rank": receiver["rank"],
            "layer": config["generation"]["layer"],
            "base_run_id": f"{prefix}-g-{receiver['task_id']}-{receiver['rank']}",
        }
        for receiver in config["generation"]["receivers"]
        if receiver["task_id"] in tasks
    ]
    return result


def token_forwards(cell: tuple[str, str]) -> int:
    """Single-token forwards of one fully scored evaluation."""
    length, branch = REMAINDERS[cell]
    return branch + SCORED * (length - 1 - branch)


def unit_forwards(config: dict) -> dict[str, dict[str, int]]:
    """Forward calls of one bundle of each kind."""
    patch = {"prefix": 0, "suffix": 0, "token": 0}
    normal = {c: {"prefix": 0, "suffix": 0, "token": 0} for c in design.PREFIX_CONDITIONS}
    for cell in config["intervention"]["cells"]:
        key = (cell["prefix_condition"], cell["site"])
        evaluations = patched_per_layer(config, cell)
        patch["prefix"] += 1
        patch["suffix"] += evaluations + CHECKS_PER_CELL
        patch["token"] += evaluations * token_forwards(key)
        own = normal[cell["prefix_condition"]]
        own["prefix"] += CONDITIONS_PER_TASK_AND_PREFIX
        own["suffix"] += CONDITIONS_PER_TASK_AND_PREFIX
        own["token"] += CONDITIONS_PER_TASK_AND_PREFIX * token_forwards(key)
    arms = len(config["generation"]["arms"])
    generation = {
        "prefix": arms,
        "suffix": arms,
        "token": arms * (config["generation"]["maximum_new_tokens"] - 1),
    }
    return {
        "patch": patch,
        "normal/distinct": normal["distinct"],
        "normal/shared": normal["shared"],
        "generation": generation,
    }


def patched_per_layer(config: dict, cell: dict) -> int:
    """Donors, random controls and the self patch."""
    return len(cell["donors"]) + len(config["intervention"]["random_seeds"]) + 1


def counts(config: dict, per_family: int, layers: int) -> dict[str, int]:
    """The units of section 9 of the specification; only `tasks` are independent units."""
    cells = config["intervention"]["cells"]
    tasks = 6 * per_family
    receivers = 2 * tasks
    donors = sum(len(c["donors"]) for c in cells)
    randoms = len(config["intervention"]["random_seeds"]) * len(cells)
    per_unit = sum(patched_per_layer(config, c) for c in cells)
    units = receivers * layers
    forwards = unit_forwards(config)
    generations = len(config["generation"]["receivers"])
    bundles = {
        "patch": units,
        "normal/distinct": tasks,
        "normal/shared": tasks,
        "generation": generations,
    }
    total = {
        kind: sum(bundles[name] * forwards[name][kind] for name in bundles)
        for kind in ("prefix", "suffix", "token")
    }
    return {
        "families": 6,
        "independent_tasks": tasks,
        "prefix_conditions": len(design.PREFIX_CONDITIONS),
        "receivers_per_prefix_condition": receivers,
        "receiver_conditions": receivers * len(design.PREFIX_CONDITIONS),
        "conditions": tasks * len(design.PREFIX_CONDITIONS) * CONDITIONS_PER_TASK_AND_PREFIX,
        "layers": layers,
        "receiver_layer_units": units,
        "receiver_site_layer_cells": units * len(cells),
        "patched_evaluations": units * per_unit,
        "donor_evaluations": units * donors,
        "random_evaluations": units * randoms,
        "self_evaluations": units * len(cells),
        "normal_evaluations": tasks * CONDITIONS_PER_TASK_AND_PREFIX * len(cells),
        "normal_checks": units * len(cells) * CHECKS_PER_CELL,
        "generations": generations * len(config["generation"]["arms"]),
        "bundles": sum(bundles.values()),
        "patch_bundles": units,
        "normal_bundles": 2 * tasks,
        "generation_bundles": generations,
        **{f"{kind}_forwards": value for kind, value in total.items()},
    }


def seconds_by_unit(config: dict, rates: dict[str, float]) -> dict[str, float]:
    """Expected seconds per bundle from seconds per forward."""
    return {
        name: sum(forwards[kind] * rates[kind] for kind in forwards)
        for name, forwards in unit_forwards(config).items()
    }


def projected_hours(
    config: dict, unit_seconds: dict[str, float], per_family: int, layers: int
) -> float:
    """Whole capture, with one model load per started session."""
    tasks = 6 * per_family
    seconds = (
        2 * tasks * layers * unit_seconds["patch"]
        + tasks * (unit_seconds["normal/distinct"] + unit_seconds["normal/shared"])
        + len(config["generation"]["receivers"]) * unit_seconds["generation"]
        + config["resources"]["planned_sessions"] * unit_seconds["model_load"]
    )
    return seconds / 3600


def choose_layers(config: dict, unit_seconds: dict[str, float], used_hours: float) -> dict:
    """The only reduction approved in advance: drop layer 26 when five layers do not fit.

    The choice uses measured seconds and time already spent, never an effect. If four
    layers do not fit either, nothing may start and the researcher decides.
    """
    declared = config["intervention"]["layers"]
    dropped = config["intervention"]["layer_dropped_first"]
    ceiling = config["resources"]["maximum_total_hours"]
    reduced = [n for n in declared if n != dropped]
    full_tasks = config["design"]["tasks_per_family"]
    per_family = full_tasks["document"] + full_tasks["user"]
    options = {}
    for layers in (declared, reduced):
        hours = used_hours + projected_hours(config, unit_seconds, per_family, len(layers))
        options[len(layers)] = hours
        if hours <= ceiling:
            return {"layers": layers, "projected_total_hours": hours, "options": options}
    return {"layers": None, "projected_total_hours": None, "options": options}
