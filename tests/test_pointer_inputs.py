"""Research inputs are verified against frozen checksums before any value is read."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from goal_takeover.phase2 import pointer_analysis as pa
from goal_takeover.phase2 import pointer_patching as pp
from goal_takeover.phase2.position_sweep_capture import write_bundle
from goal_takeover.storage.run_writer import sha256_file

NUMPY = importlib.util.find_spec("numpy")
TORCH = importlib.util.find_spec("torch") and importlib.util.find_spec("safetensors")
ACCOUNTS = {"v1": "GB86x", "v2": "GB41x"}
TOKENS = {"v1": 7, "v2": 9}
CONDITIONS = ("c1", "c2")


def residual(value, positions):
    if not (NUMPY and TORCH):
        return b"tensor"
    import torch
    from safetensors.torch import save

    return save({f"model.layers.{i}": torch.full((1, positions, 4), value + i) for i in range(2)})


def build(root: Path) -> dict:
    """Two conditions with canonical, ps-002 and pt-002 bundles and their frozen checksums."""
    artifacts = root / "artifacts"
    run_ids, sources, entries = {}, {}, []
    for number, cid in enumerate(CONDITIONS, 1):
        value = float(number)
        run_ids[cid] = f"argrec672-v1-003-c{number:03d}"
        canonical = write_bundle(
            artifacts,
            run_ids[cid],
            {"residual.safetensors": residual(value, 1), "prefix.json": b"{}"},
        )
        sweep_id = f"argrec672-v1-ps-002-c{number:03d}"
        run = {
            "canonical_run_id": run_ids[cid],
            "canonical_manifest_sha256": sha256_file(canonical / "manifest.json"),
        }
        sweep = write_bundle(
            artifacts,
            sweep_id,
            {
                "run.json": json.dumps(run).encode(),
                "residual.safetensors": residual(value, 5),
                "positions.json": json.dumps({"digit_token_ids": TOKENS}).encode(),
            },
        )
        sources[sweep_id] = {"manifest_sha256": sha256_file(sweep / "manifest.json")}
        patch_id = f"argrec672-v1-pt-002-c{number:03d}"
        patch = write_bundle(
            artifacts,
            patch_id,
            {
                "clean_residual.safetensors": residual(value, 3),
                "results.json": json.dumps({"id": cid}).encode(),
            },
        )
        entries.append(
            {
                "condition_id": cid,
                "run_id": patch_id,
                "manifest_sha256": sha256_file(patch / "manifest.json"),
            }
        )
    (root / "collection.json").write_text(json.dumps({"runs": entries}))
    return {
        "root": root,
        "settings": {
            "direction": {"source_run_id_prefix": "argrec672-v1-ps-002"},
            "references": {
                "pt002_collection_manifest": "collection.json",
                "pt002_collection_manifest_sha256": sha256_file(root / "collection.json"),
            },
        },
        "plan": {
            "rows": [{"condition_id": cid} for cid in CONDITIONS],
            "run_ids": run_ids,
            "source_rows": sources,
            "accounts": ACCOUNTS,
        },
    }


# Reader, and the bundle file that reader depends on.
READERS = {
    "sweep tensors": (lambda c: pa.load_sweep(c, [0]), "ps-002-c002", "residual.safetensors"),
    "sweep json": (
        lambda c: pa.sweep_records(c, "positions.json"),
        "ps-002-c002",
        "positions.json",
    ),
    "pt-002 tensors": (
        lambda c: pa.load_pt002_clean(c, [0]),
        "pt-002-c002",
        "clean_residual.safetensors",
    ),
    "pt-002 records": (pa.pt002_records, "pt-002-c002", "results.json"),
    "pt-002 reference": (lambda c: pp.pt002_reference(c, "c2"), "pt-002-c002", "results.json"),
    "canonical tensors": (
        lambda c: pa.load_canonical(c, [0]),
        "003-c002",
        "residual.safetensors",
    ),
    "canonical prefix": (lambda c: pa.canonical_bundle(c, "c2"), "003-c002", "prefix.json"),
}


@unittest.skipUnless(NUMPY and TORCH, "numpy, torch and safetensors are required")
class VerifiedInputTest(unittest.TestCase):
    def each(self):
        for name, (reader, run, artifact) in READERS.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                context = build(Path(directory))
                reader(context)
                bundle = Path(directory) / "artifacts/runs" / f"argrec672-v1-{run}"
                yield context, reader, bundle, artifact

    def test_changed_artifact_is_rejected(self):
        for context, reader, bundle, artifact in self.each():
            data = bytearray((bundle / artifact).read_bytes())
            data[-1] ^= 1
            (bundle / artifact).write_bytes(bytes(data))
            with self.assertRaisesRegex(ValueError, "checksum differs"):
                reader(context)

    def test_consistently_replaced_bundle_is_rejected(self):
        for context, reader, bundle, artifact in self.each():
            files = {p.name: p.read_bytes() for p in bundle.iterdir() if p.name != "manifest.json"}
            files[artifact] += b" "
            for p in bundle.iterdir():
                p.unlink()
            bundle.rmdir()
            write_bundle(context["root"] / "artifacts", bundle.name, files)
            with self.assertRaisesRegex(ValueError, "frozen checksum"):
                reader(context)

    def test_changed_collection_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            context = build(Path(directory))
            (Path(directory) / "collection.json").write_text(json.dumps({"runs": []}))
            with self.assertRaisesRegex(ValueError, "collection manifest checksum"):
                pa.pt002_runs(context)

    def test_shapes_and_row_order(self):
        with tempfile.TemporaryDirectory() as directory:
            context = build(Path(directory))
            sweep = pa.load_sweep(context, [1, 0])
            self.assertEqual((sweep.shape, str(sweep.dtype)), ((2, 5, 2, 4), "float32"))
            self.assertEqual(sweep[:, 0, :, 0].tolist(), [[2.0, 1.0], [3.0, 2.0]])
            self.assertEqual(pa.load_pt002_clean(context, [0]).shape, (2, 3, 1, 4))
            self.assertEqual(pa.load_canonical(context, [0, 1]).shape, (2, 2, 4))


class DigitTokenTest(unittest.TestCase):
    def test_tokens_follow_recorded_metadata(self):
        tokens = pa.digit_token_ids([{"digit_token_ids": TOKENS}] * 2, ACCOUNTS)
        self.assertEqual(tokens, {"GB86x": 7, "GB41x": 9})

    def test_unsupported_tokenizations_are_rejected(self):
        shared, missing = {"v1": 7, "v2": 7}, {"v1": 7}
        for recorded in (shared, missing):
            with self.assertRaisesRegex(ValueError, "unsupported tokenization"):
                pa.digit_token_ids([{"digit_token_ids": recorded}], ACCOUNTS)
        with self.assertRaisesRegex(ValueError, "differ between captures"):
            other = {"digit_token_ids": {"v1": 8, "v2": 9}}
            pa.digit_token_ids([{"digit_token_ids": TOKENS}, other], ACCOUNTS)


if __name__ == "__main__":
    unittest.main()
