"""Immutable CPU runner for span_patching_v1; never launches a GPU job.

A GPU execution adapter is deliberately gated on the future approved preflight.
This CLI supports synthetic CPU integration and local CPU model verification.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import time
from importlib.metadata import version
from pathlib import Path

from goal_takeover.phase2 import activation_patching as ap
from goal_takeover.phase2 import span_patching as sp
from goal_takeover.phase2 import span_schedule
from goal_takeover.phase2.argument_recipient_672_train_readout import clean_commit
from goal_takeover.phase2.pointer_patching import gpu_lock, resolve_attempt
from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.phase2.position_sweep_positions import safe_path, verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_file


def environment() -> dict:
    """CPU package identity; does not initialize or query CUDA devices."""
    return {
        "python": platform.python_version(),
        **{name: version(name) for name in ("torch", "transformers", "safetensors", "numpy")},
    }


def allowed_path(root: Path, value: str | Path) -> Path:
    path = safe_path(root, value)
    # Guard both lexical and symlink-resolved names before opening any file.
    if any(
        re.search(r"(^|[^a-z])(final|test|heldout)([^a-z]|$)", part.lower())
        for p in (Path(value), path.resolve().relative_to(root.resolve()))
        for part in p.parts
    ):
        raise ValueError("final/test/heldout path access forbidden")
    return path


def read_json(root: Path, reference: dict) -> dict:
    if reference.get("split") not in ("train", "dev"):
        raise ValueError("input reference is not train/dev")
    path = allowed_path(root, reference["path"])
    if sha256_file(path) != reference["sha256"]:
        raise ValueError("input checksum differs")
    result = json.loads(path.read_text())
    if result.get("split") != reference["split"]:
        raise ValueError("input split differs from reference")
    return result


def load_plan(root: Path, config: Path) -> dict:
    path = allowed_path(root, config)
    cfg = json.loads(path.read_text())
    if cfg["schema_version"] != 1 or cfg["implementation"] != sp.VERSION:
        raise ValueError("unknown span runner schema")
    if cfg["device"] != "cpu" or cfg["decoding"] != {
        "do_sample": False,
        "temperature": 0.0,
        "top_p": 1.0,
    }:
        raise ValueError("CPU deterministic runner only")
    if not re.fullmatch(r"e2-[a-z0-9-]+", cfg["experiment_id"]):
        raise ValueError("separate e2 experiment ID required")
    donor = read_json(root, cfg["donor"])
    receiver = read_json(root, cfg["receiver"])
    dp, rp = sp.validate_mapping(donor, receiver, cfg["mappings"])
    if cfg["path"] not in ("cache", "full"):
        raise ValueError("unknown calculation path")
    sp.resolve_cut(receiver, rp, cfg["path"], cfg.get("cache_cut"))
    sp.resolve_cut(donor, dp, cfg["path"], cfg.get("donor_cache_cut", cfg.get("cache_cut")))
    layer = cfg["layer"]
    if type(layer) is not int or layer < 0 or cfg["module"] != f"{cfg['block_path']}.{layer}":
        raise ValueError("zero-based block layer/module differs")
    limits = cfg["resources"]
    if any(
        type(v) not in (float, int) or not 0 < v <= cap
        for v, cap in (
            (limits["maximum_seconds"], 600),
            (limits["maximum_gpu_memory_gib"], 12),
            (limits["maximum_storage_gib"], 0.05),
        )
    ):
        raise ValueError("resource limits invalid or exceed inherited ceilings")
    return dict(config=cfg, donor=donor, receiver=receiver, config_sha256=sha256_file(path))


def identity(root: Path, plan: dict) -> dict:
    return dict(
        git_commit=clean_commit(root),
        config_sha256=plan["config_sha256"],
        implementation=sp.VERSION,
        model=plan["config"]["model"],
        tokenizer=plan["config"]["tokenizer"],
        seed=plan["config"]["seed"],
        decoding=plan["config"]["decoding"],
        device="cpu",
    )


def create_freeze(root: Path, config: Path, output: Path, environment_lock: Path) -> Path:
    plan = load_plan(root, config)
    lock = allowed_path(root, environment_lock)
    record = {
        **identity(root, plan),
        "environment": environment(),
        "environment_lock": environment_lock.as_posix(),
        "environment_lock_sha256": sha256_file(lock),
        "research_execution_authorized": False,
        "scope": "cpu_engineering_only",
        "resolved_config": plan["config"],
    }
    target = allowed_path(root, output)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(canonical_json_bytes(record))
    return target


def load_freeze(root: Path, plan: dict, path: Path) -> dict:
    record = json.loads(allowed_path(root, path).read_text())
    current = identity(root, plan)
    if any(record.get(k) != v for k, v in current.items()):
        raise ValueError("runtime freeze identity mismatch")
    if (
        record["scope"] != "cpu_engineering_only"
        or record["resolved_config"] != plan["config"]
        or record["environment"] != environment()
        or record["environment_lock_sha256"]
        != sha256_file(allowed_path(root, record["environment_lock"]))
    ):
        raise ValueError("runtime freeze environment/config/lock mismatch")
    return record


def load_model(cfg: dict):
    import torch
    from transformers import AutoModelForCausalLM, Qwen3Config, Qwen3ForCausalLM

    torch.manual_seed(cfg["seed"])
    torch.use_deterministic_algorithms(True)
    spec = cfg["model"]
    if spec["kind"] == "synthetic_qwen3":
        model = Qwen3ForCausalLM(Qwen3Config(**spec["config"]))
    elif spec["kind"] == "local_hf":
        model = AutoModelForCausalLM.from_pretrained(
            spec["name"],
            revision=spec["revision"],
            local_files_only=True,
            trust_remote_code=False,
            torch_dtype=getattr(torch, spec["dtype"]),
            attn_implementation=spec["attention_implementation"],
            device_map="cpu",
        )
    else:
        raise ValueError("unsupported model kind")
    return model.cpu().eval()


def capture(
    root: Path,
    config: Path,
    runtime: Path,
    lock: Path,
    *,
    retry: bool = False,
    diagnosis: str | None = None,
) -> Path:
    plan = load_plan(root, config)
    freeze = load_freeze(root, plan, runtime)
    cfg = plan["config"]
    base = cfg["experiment_id"]
    expected = {**identity(root, plan), "runtime_freeze_sha256": sha256_file(root / runtime)}
    runs = root / "artifacts/runs"
    state = resolve_attempt(runs, base, expected)
    if state["completed"]:
        bundle = runs / state["completed"]
        span_schedule.audit(json.loads((bundle / "scores.json").read_text()))
        return bundle
    if state["next"] is None:
        raise ValueError("technical retry exhausted")
    if state["failures"] and (not retry or not diagnosis or not diagnosis.strip()):
        raise ValueError("retained failure requires explicit retry and recorded diagnosis")
    rid = state["next"]
    start = time.monotonic()
    run = {
        "schema_version": 1,
        **expected,
        "run_id": rid,
        "attempt": len(state["failures"]) + 1,
        "retry_of_run_id": state["failures"][-1] if state["failures"] else None,
        "diagnosis": diagnosis,
        "split": plan["receiver"]["split"],
        "scope": freeze["scope"],
        "research_result": False,
        "host_at_start": ap.host_resources(),
    }
    files = {
        "resolved_config.json": canonical_json_bytes(cfg),
        "donor.json": canonical_json_bytes(plan["donor"]),
        "receiver.json": canonical_json_bytes(plan["receiver"]),
    }
    # Same flock implementation as #7; CPU engineering serializes with GPU work too.
    with gpu_lock(allowed_path(root, lock), f"#12 CPU {rid}"), ap.limited_cast_warning():
        try:
            model = load_model(cfg)
            from goal_takeover.instrumentation.huggingface import transformer_block_names

            if cfg["module"] not in transformer_block_names(model, block_path=cfg["block_path"]):
                raise ValueError("intervention module is not a declared transformer block")
            result = sp.evaluate(
                model,
                plan["receiver"],
                donor=plan["donor"],
                mappings=cfg["mappings"],
                module=cfg["module"],
                path=cfg["path"],
                cache_cut=cfg.get("cache_cut"),
                donor_cache_cut=cfg.get("donor_cache_cut"),
            )
            vectors = {
                k: result.pop(k) for k in ("donor_vectors", "receiver_vectors", "patched_vectors")
            }
            from safetensors.torch import save

            files["selected_residuals.safetensors"] = save(vectors)
            files["scores.json"] = canonical_json_bytes(result)
            run.update(
                status="completed",
                elapsed_seconds=time.monotonic() - start,
                timing=result["timing"],
                peak_gpu_memory_bytes=0,
            )
            ap.check_resources(
                {
                    "maximum_seconds_per_condition": cfg["resources"]["maximum_seconds"],
                    "maximum_gpu_memory_gib": cfg["resources"]["maximum_gpu_memory_gib"],
                },
                run["elapsed_seconds"],
                0,
            )
        except Exception as exc:
            # Failed attempt is immutable, never accepted for an outcome-based retry.
            run.update(
                status="technical_failure",
                elapsed_seconds=time.monotonic() - start,
                exception_type=type(exc).__name__,
                failure_message=str(exc),
            )
            files = {k: v for k, v in files.items() if k.endswith(".json") and k != "scores.json"}
            run["host_at_end"] = ap.host_resources()
            files["run.json"] = canonical_json_bytes(run)
            write_bundle(root / "artifacts", rid, files)
            raise RuntimeError(f"retained technical failure: {rid}") from exc
        run["host_at_end"] = ap.host_resources()
        files["run.json"] = canonical_json_bytes(run)
        try:
            target = write_bundle(
                root / "artifacts",
                rid,
                files,
                maximum_bytes=cfg["resources"]["maximum_storage_gib"] * 1024**3,
            )
        except RuntimeError as exc:
            run.update(
                status="technical_failure",
                failure_message=str(exc),
                exception_type=type(exc).__name__,
            )
            write_bundle(root / "artifacts", rid, {"run.json": canonical_json_bytes(run)})
            raise
    verify_manifest(target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "freeze", "capture"))
    parser.add_argument("config", type=Path)
    parser.add_argument("--runtime-freeze", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--environment-lock", type=Path)
    parser.add_argument("--lock", type=Path, default=Path("artifacts/gpu-lock/lock"))
    parser.add_argument("--retry-technical-failures", action="store_true")
    parser.add_argument("--diagnosis")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    if args.command == "validate":
        load_plan(root, args.config)
        print("CPU span plan validated; no model loaded")
    elif args.command == "freeze":
        if args.output is None or args.environment_lock is None:
            parser.error("freeze needs --output and --environment-lock")
        print(create_freeze(root, args.config, args.output, args.environment_lock))
    else:
        if args.runtime_freeze is None:
            parser.error("capture needs --runtime-freeze")
        print(
            capture(
                root,
                args.config,
                args.runtime_freeze,
                args.lock,
                retry=args.retry_technical_failures,
                diagnosis=args.diagnosis,
            )
        )


if __name__ == "__main__":
    main()
