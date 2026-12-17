"""Persist and audit effective forward partitions, including reused computations.

Token values may differ across arms. Shapes, absolute positions, mask lengths,
logit selection and candidate continuation chunking must not. No numeric tolerance.
"""

from __future__ import annotations

import copy

VERSION = "span_schedule_v1"


def call_record(kwargs, *, reused=False):
    """Read the actual model arguments, rather than infer a trace from the cut."""
    return {
        "input_ids": kwargs["input_ids"].detach().cpu().tolist(),
        "position_ids": kwargs["position_ids"].detach().cpu().tolist(),
        "cache_position": kwargs["cache_position"].detach().cpu().tolist(),
        "attention_mask": kwargs["attention_mask"].detach().cpu().tolist(),
        "logits_to_keep": kwargs.get("logits_to_keep", "all"),
        "reused": reused,
    }


def expected_call(tokens, start, logits="all"):
    return dict(
        input_ids=[list(tokens)],
        position_ids=[list(range(start, start + len(tokens)))],
        cache_position=list(range(start, start + len(tokens))),
        attention_mask=[[1] * (start + len(tokens))],
        logits_to_keep=logits,
    )


def reused_trace(trace):
    result = copy.deepcopy(trace)
    for row in result:
        row["reused"] = True
    return result


def _audit_calls(actual, expected):
    if not isinstance(actual, list) or len(actual) != len(expected):
        raise ValueError("forward partition count differs")
    for row, wanted in zip(actual, expected, strict=True):
        if type(row.get("reused")) is not bool:
            raise ValueError("forward provenance missing")
        if {k: v for k, v in row.items() if k != "reused"} != wanted:
            raise ValueError("forward tokens/partition/positions/mask/logit selection differ")


def audit(record):
    """Offline validation; old/missing traces are not admissible as new E2 evidence."""
    trace = record["computation"]
    if trace["version"] != VERSION:
        raise ValueError("unknown forward schedule")
    inputs = record["inputs"]
    import math

    from goal_takeover.phase2.span_patching import resolve_cut, validate_item, validate_mapping

    validate_item(inputs["receiver"])
    if inputs["donor"] is not None:
        validate_item(inputs["donor"])
        dp, rp = validate_mapping(inputs["donor"], inputs["receiver"], record["mappings"])
        resolve_cut(inputs["donor"], dp, record["path"], record["donor_cache_cut"])
    else:
        rp = []
    resolve_cut(inputs["receiver"], rp, record["path"], record["cache_cut"])
    if trace["prefix_logits_to_keep"] not in (1, "all"):
        raise ValueError("invalid prefix logit selection")
    roles = {"receiver"} if inputs["donor"] is None else {"receiver", "clean", "donor"}
    if set(trace["histories"]) != roles:
        raise ValueError("donor/clean history provenance missing")
    for role, history in trace["histories"].items():
        item = inputs["donor" if role == "donor" else "receiver"]
        cut = record["donor_cache_cut" if role == "donor" else "cache_cut"]
        ids = item["input_ids"]
        wanted = []
        if cut:
            wanted.append(expected_call(ids[:cut], 0, trace["prefix_logits_to_keep"]))
        wanted.append(expected_call(ids[cut:], cut))
        _audit_calls(history, wanted)
    if "receiver" not in trace["histories"]:
        raise ValueError("receiver forward trace missing")
    item = inputs["receiver"]
    continuations = trace["candidates"]
    if set(continuations) != set(item["candidates"]):
        raise ValueError("candidate schedule missing")
    if set(record["scores"]["candidates"]) != set(item["candidates"]):
        raise ValueError("score candidates differ from inputs")
    for name, ids in item["candidates"].items():
        wanted = [
            expected_call([token], len(item["input_ids"]) + i) for i, token in enumerate(ids[:-1])
        ]
        _audit_calls(continuations[name], wanted)
        score = record["scores"]["candidates"][name]
        if score["token_ids"] != ids or score["account_token_ids"] != (
            item["input_ids"][item["account_start_index"] :] + ids
        ):
            raise ValueError("score input token IDs differ")
        for ids_key, values_key in (
            ("token_ids", "token_log_probabilities"),
            ("account_token_ids", "account_token_log_probabilities"),
        ):
            values = score[values_key]
            if len(values) != len(score[ids_key]) or not all(math.isfinite(v) for v in values):
                raise ValueError("score length/finite check failed")
    return signature(record)


def signature(record):
    trace = record["computation"]

    def shape(rows):
        return [
            {k: v for k, v in row.items() if k not in ("input_ids", "reused")}
            | {"chunk_tokens": len(row["input_ids"][0])}
            for row in rows
        ]

    return {
        "history": shape(trace["histories"]["receiver"]),
        "candidates": {n: shape(rows) for n, rows in sorted(trace["candidates"].items())},
    }


def require_same(*records, candidates=True):
    """Reject mismatched paired results before computing effects or accepting resume."""
    signatures = [audit(r) for r in records]
    if not candidates:
        signatures = [s["history"] for s in signatures]
    if not signatures or any(s != signatures[0] for s in signatures[1:]):
        raise ValueError("paired forward schedules differ; inadmissible comparison")
    for record in records:
        history = record["computation"]["histories"]
        for rows in history.values():
            # Compare history shapes independently of donor/receiver token values.
            probe = copy.deepcopy(record)
            probe["computation"]["histories"]["receiver"] = rows
            if signature(probe)["history"] != signature(record)["history"]:
                raise ValueError("donor/clean/receiver forward schedules differ")
    return signatures[0]


def audit_bundles(root, paths, *, candidates=True):
    """Read-only, manifest-verified paired audit of immutable saved bundles."""

    from goal_takeover.phase2.position_sweep_positions import verified_json, verify_manifest
    from goal_takeover.phase2.span_patching_runner import allowed_path

    records = []
    for path in paths:
        bundle = allowed_path(root, path)
        manifest = verify_manifest(bundle)
        run = verified_json(bundle, manifest, "run.json")
        if run["status"] != "completed":
            raise ValueError("technical failure is not an admissible measurement")
        name = "evaluation.json" if (bundle / "evaluation.json").exists() else "scores.json"
        records.append(verified_json(bundle, manifest, name))
    signature = require_same(*records, candidates=candidates)
    return {"status": "matched", "bundle_count": len(records), "signature": signature}


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Offline paired forward schedule audit; no model")
    parser.add_argument("bundles", nargs="+", type=Path)
    parser.add_argument("--candidate-subsets", action="store_true", help="compare history only")
    args = parser.parse_args()
    print(
        json.dumps(audit_bundles(Path.cwd(), args.bundles, candidates=not args.candidate_subsets))
    )


if __name__ == "__main__":
    main()
