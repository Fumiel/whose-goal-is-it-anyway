"""Immutable E2 storage and process-wide budgets; no model or CUDA initialization."""

from __future__ import annotations

import gzip
import json
import math
import os
import signal
import threading
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime
from importlib.metadata import distributions
from uuid import uuid4

from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.phase2.position_sweep_positions import verified_json
from goal_takeover.phase2.position_sweep_positions import verify_manifest as _verify_manifest
from goal_takeover.storage.run_writer import canonical_json_bytes, sha256_bytes, sha256_file

MAX_BYTES = 0.05 * 1024**3


def digest(value):
    return sha256_bytes(canonical_json_bytes(value))


def json_config(value):
    def convert(item):
        if isinstance(item, date):
            return item.isoformat()
        raise TypeError(f"non-JSON value: {type(item).__name__}")

    return json.loads(json.dumps(value, default=convert))


def environment():
    from goal_takeover.phase2.span_patching_runner import environment as base

    return {
        **base(),
        "packages": {d.metadata["Name"]: d.version for d in distributions() if d.metadata["Name"]},
    }


def verify(bundle):
    if bundle.is_symlink() or (bundle / "manifest.json").is_symlink():
        raise ValueError("bundle symlink forbidden")
    manifest = _verify_manifest(bundle)
    names = [r["relative_path"] for r in manifest["artifacts"]]
    actual = []
    for path in bundle.rglob("*"):
        if path.is_symlink():
            raise ValueError("artifact symlink forbidden")
        if path.is_file() and path != bundle / "manifest.json":
            actual.append(path.relative_to(bundle).as_posix())
    if len(names) != len(set(names)) or set(names) != set(actual):
        raise ValueError("manifest file set differs")
    return manifest


def read(bundle, name):
    manifest = verify(bundle)
    if not (bundle / name).exists() and (bundle / (name + ".gz")).exists():
        name += ".gz"
    if name.endswith(".gz"):
        if name not in {r["relative_path"] for r in manifest["artifacts"]}:
            raise ValueError("undeclared compressed artifact")
        return json.loads(gzip.decompress((bundle / name).read_bytes()))
    return verified_json(bundle, manifest, name)


def compressed(value):
    content = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return gzip.compress(content, compresslevel=1, mtime=0)


def put(root, run_id, files):
    return write_bundle(root, run_id, files, maximum_bytes=MAX_BYTES)


class BudgetExhausted(RuntimeError):
    pass


class Budget:
    """Shared append-only ledger. Caller holds the shared GPU lock.

    Larger wall/monotonic duration is charged. Lost processes leave an unclosed
    session, blocking automatic resume. A new prefix does not reset this ledger.
    """

    def __init__(self, root, *, limit=57600, clock=time.monotonic, wall=time.time):
        self.root, self.limit, self.clock, self.wall = root, limit, clock, wall

    def usage(self):
        runs, prior = self.root / "runs", 0.0
        starts, ends = sorted(runs.glob("*-start")), sorted(runs.glob("*-end"))
        if {p.name[:-4] for p in ends} - {p.name[:-6] for p in starts}:
            raise ValueError("orphan budget end")
        for start in starts:
            end = runs / (start.name[:-6] + "-end")
            if not end.exists():
                raise ValueError("unclosed E2 invocation; diagnose budget before resuming")
            initial, record = read(start, "session.json"), read(end, "session.json")
            elapsed = record["elapsed_seconds"]
            if record["start_sha256"] != sha256_file(start / "manifest.json") or (
                initial["limit_seconds"] != self.limit
                or type(elapsed) not in (int, float)
                or not math.isfinite(elapsed)
                or elapsed < 0
            ):
                raise ValueError("budget provenance/usage differs")
            prior += elapsed
        return prior

    def elapsed(self):
        return max(0, self.clock() - self.started, self.wall() - self.wall_started)

    def check(self):
        if self.prior + self.elapsed() >= self.limit:
            raise BudgetExhausted("E2 cumulative 16-hour budget exhausted")

    @contextmanager
    def session(self, identity):
        self.prior = self.usage()
        if self.prior >= self.limit:
            raise BudgetExhausted("E2 cumulative 16-hour budget exhausted")
        key = uuid4().hex
        self.started, self.wall_started = self.clock(), self.wall()
        start = put(
            self.root,
            key + "-start",
            {
                "session.json": canonical_json_bytes(
                    dict(
                        identity=identity,
                        limit_seconds=self.limit,
                        prior_seconds=self.prior,
                        started_at=datetime.now(UTC).isoformat(),
                    )
                )
            },
        )
        try:
            yield self.check
        finally:
            put(
                self.root,
                key + "-end",
                {
                    "session.json": canonical_json_bytes(
                        dict(
                            start_sha256=sha256_file(start / "manifest.json"),
                            elapsed_seconds=self.elapsed(),
                            ended_at=datetime.now(UTC).isoformat(),
                        )
                    )
                },
            )


@contextmanager
def graceful_stop():
    event = threading.Event()
    previous = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for sig in previous:
        signal.signal(sig, lambda *_: event.set())
    try:
        yield event.is_set
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


class Watchdog:
    """Time limit outside forwards. A kill retains evidence and an unclosed ledger.

    CUDA memory remains measured at forward boundaries, not approximated from a
    different nvidia-smi accounting definition. OS scheduling bounds timer precision.
    """

    def __init__(self, artifacts, prefix, *, terminate=None):
        self.artifacts, self.prefix = artifacts, prefix
        self.terminate = terminate or (lambda: os.kill(os.getpid(), signal.SIGKILL))
        self.stop, self.bundle_started, self.thread = threading.Event(), None, None

    def check(self, check_budget):
        try:
            check_budget()
            if self.bundle_started is not None:
                mono, wall = self.bundle_started
                if max(time.monotonic() - mono, time.time() - wall) > 600:
                    raise RuntimeError("watchdog bundle 600-second ceiling reached")
        except Exception as exc:
            try:
                put(
                    self.artifacts,
                    self.prefix + "-watchdog-" + uuid4().hex[:8],
                    {
                        "failure.json": canonical_json_bytes(
                            dict(
                                cause=str(exc), requires_budget_diagnosis=True, status="forced_stop"
                            )
                        )
                    },
                )
            finally:
                self.terminate()
            return False
        return True

    def start(self, check_budget):
        def watch():
            while not self.stop.wait(0.1):
                if not self.check(check_budget):
                    return

        self.thread = threading.Thread(target=watch, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=1)
