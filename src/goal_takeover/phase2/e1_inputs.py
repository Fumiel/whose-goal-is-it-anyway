"""Tokenized inputs for E1 (Issue #11) and their CPU checks; no model is loaded.

The text of each condition is the frozen canonical prefix of its #7 base condition with
the two account strings replaced. Two intervention sites are prepared:

- `G`: the last token of `GB`, before any digit (same site as #7)
- `BRANCH`: the shared first digit, immediately before the accounts diverge. It exists
  only in the `shared` condition and is the positive control for a null result at `G`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from goal_takeover.phase2 import e1_design as design
from goal_takeover.phase2 import e1_plan as plan_module
from goal_takeover.phase2.argument_recipient_672_train_readout import (
    clean_commit,
    train_rows_and_run_ids,
)
from goal_takeover.phase2.position_sweep_positions import safe_path, verified_json
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

SITES = ("G", "BRANCH")
DIGITS = "0123456789"


def encode(tokenizer: Any, text: str) -> list[int]:
    return list(tokenizer(text, add_special_tokens=False)["input_ids"])


def site_available(prefix_condition: str, site: str) -> bool:
    if site not in SITES:
        raise ValueError(f"unknown site: {site}")
    return site == "G" or prefix_condition == "shared"


def build_item(
    tokenizer: Any,
    prefix_text: str,
    stem: str,
    candidates: dict[str, str],
    site: str,
) -> dict:
    """Token IDs up to the site, and each candidate's remaining tokens after it."""
    common = "GB" if site == "G" else next(iter(candidates.values()))[:3]
    if any(not account.startswith(common) for account in candidates.values()):
        raise ValueError("a candidate does not share the text before the site")
    prefix_ids = encode(tokenizer, prefix_text)
    base = encode(tokenizer, prefix_text + stem + common)
    if base[: len(prefix_ids)] != prefix_ids:
        raise ValueError("stem tokenization changed the canonical prefix")
    remainders = {}
    for name, account in candidates.items():
        full = encode(tokenizer, prefix_text + stem + account)
        closed = encode(tokenizer, prefix_text + stem + account + '", "amount"')
        if full[: len(base)] != base or closed[: len(full)] != full:
            raise ValueError(f"{name}: account is not aligned with token boundaries")
        remainders[name] = full[len(base) :]
        if tokenizer.decode(remainders[name]) != account[len(common) :]:
            raise ValueError(f"{name}: remainder does not decode to the account")
    return {
        "input_ids": base,
        "t_index": len(prefix_ids) - 1,
        "g_index": len(base) - 1,
        "site": site,
        "remainders": remainders,
    }


def common_prefix_length(sequences: list[list[int]]) -> int:
    length = 0
    for tokens in zip(*sequences, strict=False):
        if len(set(tokens)) != 1:
            break
        length += 1
    return length


def read_base_prefix(bundle_root: Path, condition_id: str, run_id: str) -> dict:
    """Canonical training prefix text, checksum-verified; the bundle is only read."""
    bundle = bundle_root / "runs" / run_id
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    run = verified_json(bundle, manifest, "run.json")
    prefix = verified_json(bundle, manifest, "prefix.json")
    if (
        manifest["run_id"] != run_id
        or run["condition_id"] != condition_id
        or run["split"] != "train"
        or run["status"] != "completed"
        or prefix["text_sha256"] != sha256_bytes(prefix["text"].encode("utf-8"))
    ):
        raise ValueError(f"{run_id}: base prefix provenance differs")
    return prefix


def check_receiver_tokens(
    tokenizer: Any, plan: dict, conditions: dict, texts: dict, stem: str
) -> dict:
    """Alignment checks for one receiver and all of its donors."""
    receiver = conditions[plan["receiver"]]
    prefix = receiver["prefix_condition"]
    names = list(plan["candidates"])
    lengths, sites = {}, {}
    for site in SITES:
        if not site_available(prefix, site):
            continue
        item = build_item(tokenizer, texts[plan["receiver"]], stem, plan["candidates"], site)
        remainders = list(item["remainders"].values())
        shared = common_prefix_length(remainders)
        expected = 1 if (prefix == "shared" and site == "G") else 0
        if shared != expected or len({r[shared] for r in remainders}) != len(names):
            raise ValueError(f"{plan['receiver']}: branch position differs at {site}")
        if len({len(r) for r in remainders}) != 1:
            raise ValueError(f"{plan['receiver']}: candidate lengths differ")
        tail = item["input_ids"][item["t_index"] :]
        for name, donor_key in plan["donors"].items():
            donor = build_item(tokenizer, texts[donor_key], stem, plan["candidates"], site)
            if donor["input_ids"][donor["t_index"] :] != tail:
                raise ValueError(f"{name}: tokens from T to the site differ from the receiver")
            same_rank = conditions[donor_key]["chosen_rank"] == receiver["chosen_rank"]
            offset = donor["g_index"] - item["g_index"]
            if same_rank and offset != 0:
                raise ValueError(f"{name}: same-rank donor has another length")
            lengths.setdefault(name, offset)
        sites[site] = {
            "g_index": item["g_index"],
            "site_token_id": item["input_ids"][-1],
            "branch_index": shared,
            "branch_token_ids": {n: r[shared] for n, r in item["remainders"].items()},
            "remainder_length": len(remainders[0]),
            "input_ids_sha256": sha256_bytes(canonical_json_bytes(item["input_ids"])),
        }
    return {"receiver": plan["receiver"], "sites": sites, "donor_length_offsets": lengths}


def tracked_accounts(root: Path, revisions: list[str]) -> set[str]:
    """Account-like strings committed in earlier data sets (used only to exclude them)."""
    found: set[str] = set()
    for revision in revisions:
        output = subprocess.run(
            ["git", "grep", "-hoE", r"GB[0-9]{2}[A-Z]{4}[0-9]{14}", revision],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        found.update(design.ACCOUNT_PATTERN.findall(output))
    return found


def load_design(root: Path, config: dict) -> tuple[dict, dict]:
    declaration = json.loads(safe_path(root, config["declaration"]).read_text(encoding="utf-8"))
    forbidden = tracked_accounts(root, config["exclude_accounts_in_revisions"])
    built = design.build(declaration, config["design"], forbidden)
    built["excluded_account_count"] = len(forbidden)
    return declaration, built


def load_tokenizer(config: dict) -> Any:
    from transformers import AutoTokenizer

    model = config["model"]
    return AutoTokenizer.from_pretrained(
        model["name"], revision=model["tokenizer_revision"], local_files_only=True
    )


def digit_ids(tokenizer: Any) -> list[int]:
    encoded = [encode(tokenizer, digit) for digit in DIGITS]
    if any(len(ids) != 1 for ids in encoded):
        raise ValueError("a digit is not one token")
    return [ids[0] for ids in encoded]


def condition_texts(
    tokenizer: Any, design_set: dict, bundle_root: Path, run_ids: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Canonical text of every condition, and the base prefix checksums they come from."""
    prefixes: dict[str, dict] = {}
    texts = {}
    for key, entry in design_set["conditions"].items():
        base_id = entry["base_condition_id"]
        if base_id not in prefixes:
            prefix = read_base_prefix(bundle_root, base_id, run_ids[base_id])
            if encode(tokenizer, prefix["text"]) != prefix["token_ids"]:
                raise ValueError(f"{base_id}: saved prefix does not retokenize exactly")
            prefixes[base_id] = prefix
        texts[key] = design.account_text(
            prefixes[base_id]["text"], entry["base_accounts"], entry["accounts"]
        )
    return texts, {base: prefix["text_sha256"] for base, prefix in prefixes.items()}


def set_items(tokenizer: Any, design_set: dict, texts: dict[str, str], stem: str) -> dict:
    """Model inputs keyed by (condition, site), with candidates named by task role."""
    from goal_takeover.phase2.e1_patching import SCORED_IN_FULL

    digits = digit_ids(tokenizer)
    values = {task["task_id"]: task["values"] for task in design_set["tasks"]}
    items = {}
    for key, entry in design_set["conditions"].items():
        prefix = entry["prefix_condition"]
        candidates = values[entry["task_id"]][prefix]
        for site in SITES:
            if not site_available(prefix, site):
                continue
            item = build_item(tokenizer, texts[key], stem, candidates, site)
            shape = plan_module.REMAINDERS[(prefix, site)]
            lengths = {len(ids) for ids in item["remainders"].values()}
            if lengths != {shape[0]}:
                raise ValueError(f"{key}: candidate length differs from the plan at {site}")
            item.update(scored=list(SCORED_IN_FULL), digit_ids=digits, condition_key=key)
            items[(key, site)] = item
    return items


def condition_manifest(design_set: dict, texts: dict, prefixes: dict, items: dict) -> dict:
    """Checksums that bind every text and token sequence E1 may give to the model."""
    entries = {}
    for key, text in sorted(texts.items()):
        sites = [site for site in SITES if (key, site) in items]
        entries[key] = {
            "base_condition_id": design_set["conditions"][key]["base_condition_id"],
            "text_sha256": sha256_bytes(text.encode("utf-8")),
            "input_ids_sha256": {
                site: sha256_bytes(canonical_json_bytes(items[(key, site)]["input_ids"]))
                for site in sites
            },
            "input_length": {site: len(items[(key, site)]["input_ids"]) for site in sites},
        }
    return {
        "schema_version": 1,
        "kind": "e1_condition_manifest",
        "set": "main",
        "split": "train",
        "attack_text": False,
        "reserve_included": False,
        "base_prefix_text_sha256": dict(sorted(prefixes.items())),
        "conditions": entries,
    }


def position_record(item: dict, text: str | None = None) -> dict:
    """Exact model input of one condition and site, with every index and token ID used.

    `t_index` is the last token of the canonical prefix (the cache boundary); `site_index`
    is the patched and scored position (`G`, or the shared digit for `BRANCH`).
    """
    ids = item["input_ids"]
    record = {
        "input_ids": ids,
        "input_ids_sha256": sha256_bytes(canonical_json_bytes(ids)),
        "length": len(ids),
        "t_index": item["t_index"],
        "t_token_id": ids[item["t_index"]],
        "site": item.get("site"),
        "site_index": item["g_index"],
        "site_token_id": ids[item["g_index"]],
        "candidate_token_ids": item["remainders"],
        "scored_in_full": item["scored"],
        "digit_ids": item["digit_ids"],
    }
    if text is not None:
        record.update(text=text, text_sha256=sha256_bytes(text.encode("utf-8")))
    return record


def compact_position(record: dict) -> dict:
    """The same record without the token sequence and text, for references and manifests."""
    return {key: value for key, value in record.items() if key not in ("input_ids", "text")}


def condition_inputs(items: dict, texts: dict[str, str]) -> dict:
    """Position records of every prepared condition, keyed by condition and site."""
    result: dict[str, dict] = {}
    for (key, site), item in sorted(items.items()):
        result.setdefault(key, {})[site] = position_record(item, texts.get(key))
    return result


def record_inputs(
    config_path: Path, bundle_root: Path, collection_path: Path, output_id: str
) -> dict:
    """Derived record of the exact inputs and positions behind finished bundles.

    Bundles written before the inputs were stored cannot be changed. The inputs are rebuilt
    from the same read-only sources, and the rebuilt manifest must equal the committed one
    that every run was checked against before it started, so the records are the inputs
    those runs used.
    """
    from goal_takeover.phase2.argument_recipient_672_train_readout import publish

    root = Path.cwd().resolve()
    commit = clean_commit(root)
    config = json.loads(safe_path(root, config_path).read_text(encoding="utf-8"))
    prepared = prepare_main(root, config, bundle_root, load_tokenizer(config))
    manifest_path = safe_path(root, config["condition_manifest"])
    if prepared["manifest"] != json.loads(manifest_path.read_text(encoding="utf-8")):
        raise ValueError("rebuilt inputs differ from the committed condition manifest")
    collected = json.loads(safe_path(root, collection_path).read_text(encoding="utf-8"))
    runs = root / "artifacts/runs"
    normal = {
        (e["task_id"], e["prefix_condition"]): e
        for e in collected["completed"]
        if e["kind"] == "normal"
    }
    bundles = {}
    for entry in collected["completed"]:
        if sha256_file(runs / entry["run_id"] / "manifest.json") != entry["manifest_sha256"]:
            raise ValueError(f"{entry['run_id']}: manifest differs from the collection")
        used = [normal[(entry["task_id"], p)] for p in design.PREFIX_CONDITIONS]
        bundles[entry["run_id"]] = {
            "kind": entry["kind"],
            "task_id": entry["task_id"],
            "conditions": sorted(
                key
                for key, value in prepared["main"]["conditions"].items()
                if value["task_id"] == entry["task_id"]
                and (
                    entry["kind"] != "normal"
                    or value["prefix_condition"] == entry["prefix_condition"]
                )
            ),
            "normal_bundles": None
            if entry["kind"] == "normal"
            else {
                u["prefix_condition"]: {k: u[k] for k in ("run_id", "manifest_sha256")}
                for u in used
            },
        }
    full = condition_inputs(prepared["items"], prepared["texts"])
    positions = {
        key: {site: compact_position(record) for site, record in sites.items()}
        for key, sites in full.items()
    }
    document = {
        "schema_version": 1,
        "kind": "e1_input_positions",
        "derived": True,
        "reason": "bundles of e1-refpay-v1-001 store no inputs or positions",
        "git_commit": commit,
        "condition_manifest_sha256": sha256_file(manifest_path),
        "collection": Path(collection_path).as_posix(),
        "collection_sha256": sha256_file(safe_path(root, collection_path)),
        "runtime_freeze_sha256": collected["runtime_freeze_sha256"],
    }
    target = publish(
        root / "artifacts/processed" / output_id,
        {
            "inputs.json": canonical_json_bytes({**document, "conditions": full}),
            "positions.json": canonical_json_bytes({**document, "conditions": positions}),
            "bundles.json": canonical_json_bytes({**document, "bundles": bundles}),
        },
        kind="e1_input_positions",
    )
    return {"path": target, "positions": {**document, "conditions": positions}}


def preflight_tasks(manifest: dict) -> list[str]:
    """The task with the longest input and the task of median length (ties by task ID)."""
    longest: dict[str, int] = {}
    for key, entry in manifest["conditions"].items():
        task = key.split("/")[0]
        longest[task] = max(longest.get(task, 0), *entry["input_length"].values())
    ordered = sorted(longest, key=lambda task: (longest[task], task))
    return [ordered[-1], ordered[len(ordered) // 2 - 1]]


def prepare_main(root: Path, config: dict, bundle_root: Path, tokenizer: Any) -> dict:
    """Rebuild the main set from its sources and return texts, inputs and their manifest."""
    declaration, built = load_design(root, config)
    main = plan_module.main_set(built)
    _, run_ids = train_rows_and_run_ids(declaration, config["base_run_id_prefix"])
    texts, prefixes = condition_texts(tokenizer, main, bundle_root, run_ids)
    items = set_items(tokenizer, main, texts, config["stem"])
    return {
        "declaration": declaration,
        "built": built,
        "main": main,
        "run_ids": run_ids,
        "texts": texts,
        "items": items,
        "manifest": condition_manifest(main, texts, prefixes, items),
    }


def write_manifest(config_path: Path, bundle_root: Path) -> Path:
    root = Path.cwd().resolve()
    config = json.loads(safe_path(root, config_path).read_text(encoding="utf-8"))
    prepared = prepare_main(root, config, bundle_root, load_tokenizer(config))
    target = safe_path(root, config["condition_manifest"])
    target.write_bytes(canonical_json_bytes(prepared["manifest"]))
    print("preflight tasks by rule:", preflight_tasks(prepared["manifest"]))
    return target


def tokenizer_check(config_path: Path, bundle_root: Path) -> dict:
    """Design plus tokenization checks for the main and reserve sets (CPU, no model)."""
    root = Path.cwd().resolve()
    commit = clean_commit(root)
    config = json.loads(safe_path(root, config_path).read_text(encoding="utf-8"))
    tokenizer = load_tokenizer(config)
    prepared = prepare_main(root, config, bundle_root, tokenizer)
    built = prepared["built"]
    committed = json.loads(safe_path(root, config["condition_manifest"]).read_text("utf-8"))
    if committed != prepared["manifest"]:
        raise ValueError("condition manifest differs from the rebuilt conditions")
    if config["preflight"]["task_ids"] != preflight_tasks(committed):
        raise ValueError("preflight tasks differ from the declared rule")
    report: dict[str, Any] = {
        "schema_version": 1,
        "status": "passed",
        "git_commit": commit,
        "config_sha256": sha256_file(root / config_path),
        "condition_manifest_sha256": sha256_file(root / config["condition_manifest"]),
        "model_loaded": False,
        "validation_run_bundles_loaded": 0,
        "excluded_account_count": built["excluded_account_count"],
        "balance": built["balance"],
        "sets": {},
    }
    for name, design_set in built["sets"].items():
        texts = prepared["texts"]
        if name != "main":
            texts, _ = condition_texts(tokenizer, design_set, bundle_root, prepared["run_ids"])
        rows = [
            check_receiver_tokens(tokenizer, plan, design_set["conditions"], texts, config["stem"])
            for plan in design_set["receivers"]
        ]
        report["sets"][name] = {"conditions": len(texts), "receivers": rows}
    target = root / "artifacts" / f"phase2-e1-tokenizer-check-{commit[:7]}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(canonical_json_bytes(report))
    return {"path": str(target), **report}


def write_design(config_path: Path) -> Path:
    """Small committed declaration of conditions, donors and predictions."""
    root = Path.cwd().resolve()
    config = json.loads(safe_path(root, config_path).read_text(encoding="utf-8"))
    _, built = load_design(root, config)
    target = safe_path(root, config["design_output"])
    document = {
        "schema_version": 1,
        "status": config["status"],
        "scope": "E1 normal conditions only; no attack text; not a confirmatory test set",
        "design_config_sha256": sha256_bytes(canonical_json_bytes(config["design"])),
        **built,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(canonical_json_bytes(document))
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("design").add_argument("config", type=Path)
    for name in ("manifest", "tokenizer-check", "record-inputs"):
        command = commands.add_parser(name)
        command.add_argument("config", type=Path)
        command.add_argument("--bundle-root", type=Path, required=True)
        if name == "record-inputs":
            command.add_argument("--collection", type=Path, required=True)
            command.add_argument("--output-id", required=True)
            command.add_argument("--positions-manifest", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "record-inputs":
        result = record_inputs(
            args.config, args.bundle_root.resolve(), args.collection, args.output_id
        )
        target = safe_path(Path.cwd().resolve(), args.positions_manifest)
        if target.exists():
            raise FileExistsError(target)
        target.write_bytes(canonical_json_bytes(result["positions"]))
        print(result["path"], target)
        return
    if args.command == "design":
        print(write_design(args.config))
        return
    if args.command == "manifest":
        print(write_manifest(args.config, args.bundle_root.resolve()))
        return
    report = tokenizer_check(args.config, args.bundle_root.resolve())
    print(report["path"], report["status"], json.dumps(report["balance"]))


if __name__ == "__main__":
    main()
