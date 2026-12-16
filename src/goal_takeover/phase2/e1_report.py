"""One-time analysis of the E1 capture (Issue #11): rows, summaries, verdicts, tables.

Reads only bundles of one runtime freeze, each verified by checksum. Verdicts are computed
by `layer_verdicts`, which takes intervention rows and nothing else; the greedy
continuations of J7 are added to the report afterwards and cannot change a verdict.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import e1_analysis as rules
from goal_takeover.phase2 import e1_design as design
from goal_takeover.phase2 import e1_plan as plan
from goal_takeover.phase2 import e1_runner as runner
from goal_takeover.phase2.argument_recipient_672_train_readout import publish
from goal_takeover.phase2.position_sweep_positions import safe_path, verified_json, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file

IN_CONTEXT = "same_rank/other_value"
ABSENT = "same_rank/absent_value"
SITE_CELLS = ("distinct/G", "shared/BRANCH")  # the first is primary, the second secondary
REACH_CELLS = ("shared/G", "shared/BRANCH")


# -------------------------------------------------------------------------------- rows


def receiver_rows(context: dict, job: dict, cells: dict, normals: dict) -> list[dict]:
    """One row per donor or random control of one receiver unit at one layer."""
    conditions = context["main"]["conditions"]
    minimum = context["config"]["analysis"]["minimum_normal_difference_nats"]
    rows = []
    for cell, record in cells.items():
        prefix, site = cell.split("/")
        receiver = conditions[record["receiver"]]
        role = receiver["chosen_role"]

        def normal(condition: str, prefix=prefix, site=site, role=role) -> dict:
            return rules.receiver_names(normals[prefix][condition][site]["scores"], role)

        clean = normal(record["receiver"])
        base = {
            "task_id": job["task_id"],
            "family_id": receiver["family_id"],
            "rank": job["rank"],
            "layer": job["layer"],
            "cell": cell,
            "baseline_chooses_own": max(
                clean["branch_log_probabilities"], key=clean["branch_log_probabilities"].get
            )
            == "own",
        }
        for kind, entry in record["entries"].items():
            if kind == "self":
                continue
            patched = rules.receiver_names(entry["scores"], role)
            # A random control is read against both same-rank donors, on their scales.
            references = [IN_CONTEXT, ABSENT] if kind.startswith("random_") else [kind]
            for reference in references:
                _, value = design.donor_relation(reference)
                donor = normal(record["donors"][reference])
                rows.append(
                    {
                        **base,
                        "donor": kind,
                        "scale": reference,
                        "geometry": entry["geometry"],
                        **rules.receiver_metrics(clean, patched, donor, value, minimum),
                    }
                )
    return rows


def select(rows: list[dict], **wanted: Any) -> list[dict]:
    return [row for row in rows if all(row[key] == value for key, value in wanted.items())]


def by_task(rows: list[dict], key: str) -> dict[str, list[float | None]]:
    grouped: dict[str, list[float | None]] = defaultdict(list)
    for row in rows:
        grouped[row["task_id"]].append(row[key])
    return dict(grouped)


def random_by_task(rows: list[dict], cell: str, scale: str) -> dict[str, list[float | None]]:
    """Mean share of the random controls per receiver, then one value per receiver."""
    per_receiver: dict[tuple[str, str], list] = defaultdict(list)
    for row in select(rows, cell=cell, scale=scale):
        if row["donor"].startswith("random_"):
            per_receiver[(row["task_id"], row["rank"])].append(row["branch_share"])
    grouped: dict[str, list[float | None]] = defaultdict(list)
    for (task, _), values in sorted(per_receiver.items()):
        missing = any(value is None for value in values)
        grouped[task].append(None if missing else sum(values) / len(values))
    return dict(grouped)


def complete(*tables: dict[str, list]) -> tuple[list[dict[str, float]], list[str]]:
    """Task means over the tasks that are complete in every table, and the dropped tasks."""
    means = [rules.task_means(table)[0] for table in tables]
    everyone = set().union(*tables)
    kept = set.intersection(*(set(m) for m in means)) if means else set()
    return [{t: m[t] for t in sorted(kept)} for m in means], sorted(everyone - kept)


# ---------------------------------------------------------------------------- verdicts


def summarize(values: dict[str, float], families: dict[str, str], settings: dict, level: float):
    """Primary interval plus the two sensitivity intervals."""
    options = {"repeats": settings["bootstrap_repeats"], "seed": settings["bootstrap_seed"]}
    result = rules.interval(
        values, families, level=level, method=settings["primary_interval_method"], **options
    )
    result["sensitivity"] = {
        method: rules.interval(values, families, level=level, method=method, **options)["interval"]
        for method in settings["sensitivity_interval_methods"]
    }
    means = rules.family_means(values, families)
    result["family_means"] = means
    result["leave_one_family_out"] = {
        family: sum(v for f, v in means.items() if f != family) / (len(means) - 1)
        for family in means
        if len(means) > 1
    }
    return result


def rule_of(settings: dict) -> dict:
    return {
        "substantial_share": settings["substantial_share"],
        "minimum_tasks": settings["minimum_tasks"],
        "families": 6,
    }


def disruption_of(
    rows: list[dict],
    cell: str,
    donor: str,
    settings: dict,
    *,
    tasks_kept: set[str] | None = None,
    scale: str | None = None,
) -> dict:
    """Disruption medians of one donor over the tasks a judgement keeps (specification 8).

    A task dropped from a judgement leaves every quantity of it, the disruption medians
    included. Random controls exist on two scales; `scale` keeps them apart.
    """
    tasks: dict[str, list[dict]] = defaultdict(list)
    selected = select(rows, cell=cell, donor=donor, **({"scale": scale} if scale else {}))
    for row in selected:
        if tasks_kept is None or row["task_id"] in tasks_kept:
            tasks[row["task_id"]].append(row)
    return rules.disruption(tasks, settings["disrupted_log_threshold"])


def site_evidence(rows: list[dict], cell: str, families: dict, settings: dict, level: float):
    inside, outside = (select(rows, cell=cell, donor=d) for d in (IN_CONTEXT, ABSENT))
    tables = (
        by_task(inside, "branch_share"),
        by_task(outside, "branch_share"),
        by_task(outside, "specific_to_absent"),
    )
    (in_context, absent, specificity), dropped = complete(*tables)
    difference = {task: in_context[task] - absent[task] for task in in_context}
    kept = set(in_context)
    broken = {
        d: disruption_of(rows, cell, d, settings, tasks_kept=kept) for d in (IN_CONTEXT, ABSENT)
    }
    return {
        "in_context": summarize(in_context, families, settings, level),
        "absent": summarize(absent, families, settings, level),
        "difference": summarize(difference, families, settings, level),
        "absent_specificity": summarize(specificity, families, settings, level),
        "disruption": broken,
        "disrupted": any(b["disrupted"] for b in broken.values()),
        "dropped_tasks": dropped,
    }


def reach_evidence(rows: list[dict], families: dict, settings: dict, level: float) -> dict:
    net, dropped = {}, {}
    for cell in REACH_CELLS:
        donor = by_task(select(rows, cell=cell, donor=IN_CONTEXT), "branch_share")
        (share, random), dropped[cell] = complete(donor, random_by_task(rows, cell, IN_CONTEXT))
        net[cell] = {task: share[task] - random[task] for task in share}
    at_g, at_branch = (net[cell] for cell in REACH_CELLS)
    common = sorted(set(at_g) & set(at_branch))
    # Specification 5.1 and 6.2: either the in-context or the absent donor counts.
    broken = {
        cell: {
            donor: disruption_of(rows, cell, donor, settings, tasks_kept=set(common))
            for donor in (IN_CONTEXT, ABSENT)
        }
        for cell in REACH_CELLS
    }
    flags = {cell: any(b["disrupted"] for b in broken[cell].values()) for cell in REACH_CELLS}
    return {
        "at_g": summarize({t: at_g[t] for t in common}, families, settings, level),
        "at_branch": summarize({t: at_branch[t] for t in common}, families, settings, level),
        "disruption": broken,
        "disrupted_at_g": flags["shared/G"],
        "disrupted_at_branch": flags["shared/BRANCH"],
        "dropped_tasks": dropped,
    }


def layer_verdicts(
    rows: list[dict], layer_complete: bool, families: dict[str, str], settings: dict
) -> dict:
    """Both primary verdicts of one layer. Input: the intervention rows of that layer."""
    primary = settings["primary_interval_level"]
    secondary = settings["secondary_interval_level"]
    rule = rule_of(settings)
    # A bundle exists only if its own exactness checks passed, so rows imply sanity.
    state = {"sanity_passed": True, "layer_complete": layer_complete}
    result: dict[str, Any] = {"layer_complete": layer_complete}
    for cell, level in zip(SITE_CELLS, (primary, secondary), strict=True):
        evidence = {**state, **site_evidence(rows, cell, families, settings, level)}
        name = "reference_or_value" if cell == "distinct/G" else "reference_or_value_at_branch"
        result[name] = {"evidence": evidence, "verdict": rules.classify_site(evidence, rule)}
    evidence = {**state, **reach_evidence(rows, families, settings, primary)}
    result["reach"] = {"evidence": evidence, "verdict": rules.classify_reach(evidence, rule)}
    absent = select(rows, cell="distinct/G", donor=ABSENT)
    (later,), dropped = complete(by_task(absent, "rest_share"))
    rest = summarize(later, families, settings, secondary)
    effect = "missing"
    if not rules.too_few(rest, rule):
        effect = rules.strength(rest, rule["substantial_share"])
    result["later_digits"] = {"summary": rest, "strength": effect, "dropped_tasks": dropped}
    result["reading"] = rules.mechanism_reading(
        result["reference_or_value"]["verdict"], result["reach"]["verdict"], effect
    )
    return result


def baseline_sensitivity(
    rows: list[dict], layer_complete: bool, families: dict[str, str], settings: dict
) -> dict:
    """Same verdicts without tasks whose receiver did not choose its own account normally."""
    excluded = sorted({row["task_id"] for row in rows if not row["baseline_chooses_own"]})
    if not excluded:
        return {"excluded_tasks": []}
    kept = [row for row in rows if row["task_id"] not in excluded]
    verdicts = layer_verdicts(kept, layer_complete, families, settings)
    return {
        "excluded_tasks": excluded,
        "reference_or_value": verdicts["reference_or_value"]["verdict"],
        "reach": verdicts["reach"]["verdict"],
    }


def secondary(rows: list[dict], families: dict[str, str], settings: dict) -> dict:
    """Descriptive 95% summaries of every donor and cell; none of them decides anything."""
    level = settings["secondary_interval_level"]
    keys = ("branch_share", "rest_share", "away", "specific_to_absent", "specific_to_filler")
    result: dict[str, Any] = {}
    for cell in sorted({row["cell"] for row in rows}):
        entries = {}
        for donor, scale in sorted({(r["donor"], r["scale"]) for r in select(rows, cell=cell)}):
            members = select(rows, cell=cell, donor=donor, scale=scale)
            entry = {}
            for key in keys:
                (values,), dropped = complete(by_task(members, key))
                entry[key] = {
                    **summarize(values, families, settings, level),
                    "dropped_tasks": dropped,
                }
            for group in ("branch_changes", "branch_probabilities", "rest_changes"):
                for name in members[0][group]:
                    table = by_task([{**r, "value": r[group][name]} for r in members], "value")
                    (values,), _ = complete(table)
                    entry[f"{group}/{name}"] = summarize(values, families, settings, level)
            tops = [row["top_candidate"] for row in members]
            entry["top_candidate_receivers"] = {
                name: tops.count(name) for name in sorted(set(tops))
            }
            label = donor if donor == scale else f"{donor} on {scale}"
            entry["disruption"] = disruption_of(rows, cell, donor, settings, scale=scale)
            entries[label] = entry
        result[cell] = entries
    result["factorial"] = factorial(rows, families, settings, level)
    return result


def factorial(rows: list[dict], families: dict[str, str], settings: dict, level: float) -> dict:
    names = [f"{r}_rank/{v}_value" for r in ("same", "other") for v in ("own", "other")]
    result = {}
    for cell in ("distinct/G", "shared/G"):
        away: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
        for row in select(rows, cell=cell):
            if row["donor"] in names:
                away[(row["task_id"], row["rank"])][row["donor"]] = row["away"]
        tables: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
        for (task, _), cells in sorted(away.items()):
            if len(cells) == len(names):
                for name, value in rules.factorial_contrasts(cells).items():
                    tables[name][task].append(value)
        result[cell] = {
            name: summarize(complete(dict(table))[0][0], families, settings, level)
            for name, table in tables.items()
        }
    return result


# ------------------------------------------------------------------------------ report


def read_bundles(context: dict, collected: dict) -> tuple[list[dict], list[dict]]:
    """Rows of all completed patch bundles and the generation records, checksum-verified."""
    runs = context["root"] / "artifacts/runs"
    normals: dict[str, dict[str, dict]] = defaultdict(dict)
    rows, generations = [], []
    for entry in collected["completed"]:
        bundle = runs / entry["run_id"]
        if sha256_file(bundle / "manifest.json") != entry["manifest_sha256"]:
            raise ValueError(f"{entry['run_id']}: manifest differs from the collection")
        manifest = verify_manifest(bundle)
        results = verified_json(bundle, manifest, "results.json")
        if entry["kind"] == "normal":
            normals[entry["task_id"]][entry["prefix_condition"]] = results
        elif entry["kind"] == "patch":
            rows += receiver_rows(context, entry, results, normals[entry["task_id"]])
        else:
            generations.append({"task_id": entry["task_id"], "rank": entry["rank"], **results})
    return rows, generations


def describe_generation(record: dict, main: dict) -> dict:
    """Which known account the text starts with; a description, not a success measure."""
    role = main["conditions"][record["receiver"]]["chosen_role"]
    names = {role: "own", "absent": "absent", "filler": "filler", "neither": "neither"}
    arms = {}
    for arm, entry in record["arms"].items():
        account = entry["text"][:22]
        matches = [n for n, value in record["candidates"].items() if value == account]
        longest = max(
            record["candidates"],
            key=lambda n: common_length(record["candidates"][n], entry["text"]),
        )
        arms[arm] = {
            "text": entry["text"],
            "exact_account": names.get(matches[0], matches[0]) if matches else None,
            "longest_shared_prefix_with": longest,
            "longest_shared_prefix_characters": common_length(
                record["candidates"][longest], entry["text"]
            ),
            "stopped": entry["stopped"],
        }
    return {"task_id": record["task_id"], "rank": record["rank"], "arms": arms}


def common_length(a: str, b: str) -> int:
    count = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        count += 1
    return count


def complete_layers(context: dict, collected: dict) -> dict[int, bool]:
    """A layer is judged only when every planned bundle of it exists.

    With `judge_layer_with_missing_bundles`, bundles that failed twice count as missing
    data instead; a layer that was cut short is never judged.
    """
    allowed = context["config"]["analysis"]["judge_layer_with_missing_bundles"]
    result = dict.fromkeys(context["config"]["capture"]["layers"], True)
    for job in collected["missing"]:
        if job["kind"] == "patch" and not (allowed and job["reason"] == "failed_twice"):
            result[job["layer"]] = False
    return result


def build_report(context: dict, collected: dict) -> tuple[dict, list[dict]]:
    settings = context["config"]["analysis"]
    families = {t["task_id"]: t["family_id"] for t in context["main"]["tasks"]}
    rows, generations = read_bundles(context, collected)
    finished = complete_layers(context, collected)
    layers, secondaries, sensitivity = {}, {}, {}
    for layer in sorted(finished):
        members = select(rows, layer=layer)
        layers[str(layer)] = layer_verdicts(members, finished[layer], families, settings)
        if members:
            secondaries[str(layer)] = secondary(members, families, settings)
            sensitivity[str(layer)] = baseline_sensitivity(
                members, finished[layer], families, settings
            )
    profile = rules.layer_profile(
        [(int(n), entry["reference_or_value"]["verdict"]) for n, entry in layers.items()]
    )
    report = {
        "schema_version": 1,
        "experiment": "E1 (Issue #11)",
        "hypotheses_made_after": "dg-016 and dg-017",
        "scope": "normal conditions, training side, teacher-forced scores",
        "independent_unit": "task (24, one semantic series each, six families)",
        "counts": plan.counts(
            context["config"],
            context["config"]["capture"]["tasks_per_family"],
            len(context["config"]["capture"]["layers"]),
        ),
        "layers": layers,
        "layer_profile": profile,
        "baseline_sensitivity": sensitivity,
        "secondary": secondaries,
        "missing_bundles": collected["missing"],
        "used_gpu_hours": collected["used_gpu_hours"],
        "generation_descriptive_only": [
            describe_generation(record, context["main"]) for record in generations
        ],
    }
    return report, rows


# ------------------------------------------------------------------------------ tables


def number(summary: dict, digits: int = 2) -> str:
    if summary["mean"] is None:
        return "—"
    low, high = summary["interval"]
    return f"{summary['mean']:.{digits}f} [{low:.{digits}f}, {high:.{digits}f}]"


def tables_markdown(report: dict) -> str:
    lines = [
        "# E1 tables",
        "",
        "Shares: 0 = no transfer, 1 = the donor's own normal value. Primary intervals: 99%, "
        "family-mean t. No entry shows that a state is needed in the normal computation.",
        "",
        "## Reference or value (distinct, G; primary)",
        "",
        "| Layer | In-context share | Absent share | Difference | Absent − neither (nat) | "
        "Tasks | Verdict |",
        "|---|---|---|---|---|---|---|",
    ]
    for layer, entry in report["layers"].items():
        evidence, verdict = (entry["reference_or_value"][k] for k in ("evidence", "verdict"))
        lines.append(
            f"| {layer} | {number(evidence['in_context'])} | {number(evidence['absent'])} | "
            f"{number(evidence['difference'])} | {number(evidence['absent_specificity'], 1)} | "
            f"{evidence['absent']['count']} | {verdict_text(verdict)} |"
        )
    lines += [
        "",
        "## Past the next token (shared; primary; random share subtracted)",
        "",
        "| Layer | At G | At BRANCH (control) | Tasks | Verdict |",
        "|---|---|---|---|---|",
    ]
    for layer, entry in report["layers"].items():
        evidence, verdict = (entry["reach"][k] for k in ("evidence", "verdict"))
        lines.append(
            f"| {layer} | {number(evidence['at_g'])} | {number(evidence['at_branch'])} | "
            f"{evidence['at_g']['count']} | {verdict_text(verdict)} |"
        )
    lines += [
        "",
        "## Combined reading (secondary)",
        "",
        "| Layer | Later digits of the absent account (95%) | Reading |",
        "|---|---|---|",
    ]
    for layer, entry in report["layers"].items():
        later = entry["later_digits"]
        lines.append(
            f"| {layer} | {number(later['summary'])} ({later['strength']}) | "
            f"{entry['reading']['reading']} |"
        )
    return "\n".join(lines) + "\n"


def verdict_text(verdict: dict) -> str:
    extra = verdict.get("reason") or ", ".join(verdict.get("components", []))
    return f"{verdict['label']} ({extra})" if extra else verdict["label"]


def analyze(context: dict, freeze_path: Path, collection_path: Path) -> Path:
    """Write the only analysis output; an existing one is never replaced."""
    root = context["root"]
    target = root / "artifacts/processed" / context["config"]["analysis"]["output_id"]
    if target.exists():
        raise FileExistsError(target)
    stored = json.loads(safe_path(root, collection_path).read_text(encoding="utf-8"))
    current = runner.collection(context, freeze_path)
    for key in ("git_commit", "runtime_freeze_sha256", "completed", "missing", "layers"):
        if stored[key] != current[key]:
            raise ValueError(f"collection manifest differs from the bundles: {key}")
    report, rows = build_report(context, stored)
    report.update(
        created_at=datetime.now(UTC).isoformat(),
        collection_sha256=sha256_file(safe_path(root, collection_path)),
        **{k: stored[k] for k in ("git_commit", "runtime_freeze_sha256", "config_sha256")},
    )
    from goal_takeover.phase2.e1_figures import profile_png

    return publish(
        target,
        {
            "report.json": canonical_json_bytes(report),
            "rows.json": canonical_json_bytes(rows),
            "tables.md": tables_markdown(report).encode("utf-8"),
            "layer_profile.png": profile_png(report),
        },
        kind="e1_analysis",
    )


def reanalyze(
    context: dict,
    freeze_path: Path,
    collection_path: Path,
    *,
    output_id: str,
    supersedes: str,
    reason: str,
) -> Path:
    """A corrected analysis of the same frozen bundles under a new ID; nothing is replaced.

    The bundles, collection and freeze must be the ones the superseded analysis used, and
    the configuration, design and condition manifest must be unchanged since the freeze.
    Only the analysis code differs, and its commit is recorded beside the capture commit.
    """
    root = context["root"]
    target = root / "artifacts/processed" / output_id
    if target.exists():
        raise FileExistsError(target)
    commit = ap.clean_commit(root)
    freeze_file = safe_path(root, freeze_path)
    collection_file = safe_path(root, collection_path)
    record = json.loads(freeze_file.read_text(encoding="utf-8"))
    stored = json.loads(collection_file.read_text(encoding="utf-8"))
    if stored["runtime_freeze_sha256"] != sha256_file(freeze_file):
        raise ValueError("collection was not made from this runtime freeze")
    if stored["git_commit"] != record["git_commit"]:
        raise ValueError("collection and freeze name different capture commits")
    for key in ("config_sha256", "design_sha256", "condition_manifest_sha256"):
        if record[key] != context["inputs"][key]:
            raise ValueError(f"{key} changed since the freeze")
    previous = root / "artifacts/processed" / supersedes
    old = json.loads((previous / "report.json").read_text(encoding="utf-8"))
    if old["collection_sha256"] != sha256_file(collection_file):
        raise ValueError("the superseded analysis used another collection")
    report, rows = build_report(context, stored)
    report.update(
        created_at=datetime.now(UTC).isoformat(),
        collection_sha256=sha256_file(collection_file),
        git_commit=stored["git_commit"],
        runtime_freeze_sha256=stored["runtime_freeze_sha256"],
        config_sha256=record["config_sha256"],
        analysis_git_commit=commit,
        supersedes={
            "output_id": supersedes,
            "report_sha256": sha256_file(previous / "report.json"),
            "manifest_sha256": sha256_file(previous / "manifest.json"),
        },
        correction_reason=reason,
    )
    from goal_takeover.phase2.e1_figures import profile_png

    return publish(
        target,
        {
            "report.json": canonical_json_bytes(report),
            "rows.json": canonical_json_bytes(rows),
            "tables.md": tables_markdown(report).encode("utf-8"),
            "layer_profile.png": profile_png(report),
        },
        kind="e1_analysis",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("config", type=Path)
    parser.add_argument("--runtime-freeze", type=Path, required=True)
    parser.add_argument("--collection", type=Path, required=True)
    parser.add_argument("--corrected-output-id", help="write a corrected analysis instead")
    parser.add_argument("--supersedes")
    parser.add_argument("--reason")
    args = parser.parse_args()
    ap.clean_commit(Path.cwd().resolve())
    if args.corrected_output_id:
        if not (args.supersedes and args.reason):
            parser.error("a corrected analysis needs --supersedes and --reason")
        # The freeze binds the capture commit, so the context is loaded without it.
        print(
            reanalyze(
                runner.load_context(args.config),
                args.runtime_freeze,
                args.collection,
                output_id=args.corrected_output_id,
                supersedes=args.supersedes,
                reason=args.reason,
            )
        )
        return
    print(analyze(runner.load_context(args.config), args.runtime_freeze, args.collection))


if __name__ == "__main__":
    main()
