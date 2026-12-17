"""CUDA lifetime boundaries and measured allocated/reserved ceilings for E2."""

import gc


def snapshot():
    import torch

    return {
        name: getattr(torch.cuda, name)()
        for name in (
            "memory_allocated",
            "memory_reserved",
            "max_memory_allocated",
            "max_memory_reserved",
        )
    }


def peak_bytes(metrics):
    return max(metrics.values())


def release(model, reuse=None):
    """Drop pair-owned cache references before releasing the allocator's free blocks.

    With reuse=None only dead evaluation/candidate tensors are collected. Live
    pair caches stay valid. This function changes no model tensor or calculation.
    """
    import torch

    if reuse is not None:
        reuse.clear()
    gc.collect()
    if next(model.parameters()).device.type != "cuda":
        return {"device": "cpu", "released": False}
    torch.cuda.synchronize()
    before = snapshot()
    torch.cuda.empty_cache()
    torch.cuda.synchronize()
    return {"device": "cuda", "released": True, "before": before, "after": snapshot()}
