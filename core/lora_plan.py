"""
core/lora_plan.py — category-adaptive LoRA/KD training plan, per GPU lane.

Pure planning (no torch import). Produces, for each category and hardware
profile, the LoRA rank/alpha/lr/KD weight and a memory-fit check, plus the
known writing and code-generation barriers the training targets.

Hardware profiles are Arc's configured lanes (config/arc_config.yaml):
RTX 5060 Ti 16 GB (fast lane, CUDA) and Arc Pro B70 32 GB (deep lane, XPU).
Mixed NVIDIA+Intel single-model training is NOT assumed: each lane trains
its own adapter independently.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

HARDWARE = {
    "rtx_5060ti": {"vram_gb": 16, "device": "cuda", "max_base_params_b": 8, "grad_ckpt": True},
    "arc_b70": {"vram_gb": 32, "device": "xpu", "max_base_params_b": 14, "grad_ckpt": True},
}

# Category -> training emphasis. kd_weight: share of loss from teacher soft
# labels (rest is ground-truth CE). Higher rank for categories needing more
# capacity (long-form writing, code); lower for precision/format-style tasks.
CATEGORIES: Dict[str, Dict[str, Any]] = {
    "precision":    {"rank": 8,  "kd_weight": 0.3, "lr": 1e-4, "max_len": 1024},
    "constraints":  {"rank": 8,  "kd_weight": 0.4, "lr": 1e-4, "max_len": 1536},
    "connection":   {"rank": 16, "kd_weight": 0.6, "lr": 2e-4, "max_len": 1536},
    "human_impact": {"rank": 16, "kd_weight": 0.5, "lr": 1.5e-4, "max_len": 2048},
    "tie_breaker":  {"rank": 8,  "kd_weight": 0.3, "lr": 1e-4, "max_len": 1024},
    "writing":      {"rank": 32, "kd_weight": 0.5, "lr": 1e-4, "max_len": 2048},
    "code":         {"rank": 32, "kd_weight": 0.4, "lr": 1e-4, "max_len": 2048},
}

BARRIERS = {
    "writing": [
        "style drift: long outputs lose the author's voice (needs style-conditioned LoRA)",
        "unsupported claims: fluent text that overstates evidence (precision/constraints categories)",
        "context loss across long documents (max_len limited by 16 GB VRAM on the fast lane)",
        "small training sets from personal samples overfit; low rank and early stopping needed",
    ],
    "code_generation": [
        "no execution feedback in Arc today: generated code is not run or tested before returning",
        "tool loop is bounded (max 8 steps) and has no file/shell edit tools",
        "repo context is not retrieved into prompts (memory search is not injected into chat)",
        "VRAM limits: 8B on 16 GB, 14B on 32 GB with QLoRA; larger models need outbound fallback",
        "Intel XPU stack (IPEX/SGLang XPU) is experimental; training must be validated per lane",
    ],
    "status": "hypotheses from code inspection; unmeasured on this hardware",
}


def estimate_vram_gb(base_params_b: float, rank: int, max_len: int, batch: int = 1) -> float:
    """Rough QLoRA estimate: 4-bit weights + adapters/optimizer + activations (grad ckpt)."""
    weights = base_params_b * 0.55
    adapters = rank * 0.004 * base_params_b
    activations = 0.5 + batch * max_len * 0.00045
    return round(weights + adapters + activations + 1.0, 1)


def plan(category: Optional[str] = None, hardware: Optional[str] = None,
         base_params_b: float = 7.0) -> Dict[str, Any]:
    cats = [category] if category else list(CATEGORIES)
    hws = [hardware] if hardware else list(HARDWARE)
    unknown = [c for c in cats if c not in CATEGORIES] + [h for h in hws if h not in HARDWARE]
    if unknown:
        return {"error": f"unknown: {unknown}", "categories": list(CATEGORIES), "hardware": list(HARDWARE)}
    out: Dict[str, Any] = {"barriers": BARRIERS, "plans": {}}
    for hw in hws:
        spec = HARDWARE[hw]
        out["plans"][hw] = {}
        for c in cats:
            p = dict(CATEGORIES[c])
            need = estimate_vram_gb(base_params_b, p["rank"], p["max_len"])
            # Step weight down (halve rank, then length) until it fits with 10% headroom.
            steps = []
            while need > spec["vram_gb"] * 0.9 and (p["rank"] > 4 or p["max_len"] > 512):
                if p["rank"] > 4:
                    p["rank"] //= 2
                else:
                    p["max_len"] //= 2
                steps.append(f"reduced to rank={p['rank']} max_len={p['max_len']}")
                need = estimate_vram_gb(base_params_b, p["rank"], p["max_len"])
            p.update(alpha=p["rank"] * 2, est_vram_gb=need, fits=need <= spec["vram_gb"] * 0.9,
                     device=spec["device"], reductions=steps)
            out["plans"][hw][c] = p
    return out


def handle(args: Dict[str, Any]) -> str:
    return json.dumps(plan(args.get("category"), args.get("hardware"),
                           float(args.get("base_params_b", 7.0))))


def register(dispatcher) -> None:
    dispatcher.register(
        "lora_plan", "Category-adaptive LoRA/KD plan per GPU lane with known writing/code barriers.",
        {"type": "object", "properties": {
            "category": {"type": "string", "enum": list(CATEGORIES)},
            "hardware": {"type": "string", "enum": list(HARDWARE)},
            "base_params_b": {"type": "number"}}},
        handle, tags=["training"], overwrite=True)
