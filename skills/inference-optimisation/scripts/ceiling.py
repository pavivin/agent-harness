#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Roofline / floor arithmetic for LLM serving. Estimates, not measurements.

Decode step (memory-bound): every step reads all active weights once plus the KV cache of
every sequence in the batch.
    floor_ms_per_step = (weight_bytes + batch * context * kv_bytes_per_token) / bandwidth
    compute_ms_per_step = 2 * active_params * batch / FLOPs
    step time floor = max(memory, compute); per-token latency floor = step time.
Prefill (compute-bound): 2 * active_params * prompt_tokens / FLOPs.
KV capacity: (gpu_mem * mem_util - weight_bytes - reserve) / kv_bytes_per_token.

Use --efficiency (e.g. 0.8 for bandwidth, 0.5 for FLOPs) for realistic attainable floors.
"""
from __future__ import annotations

import argparse
import json
import re
import sys

UNITS = {"": 1, "b": 1, "k": 1e3, "kb": 1e3, "m": 1e6, "mb": 1e6, "g": 1e9, "gb": 1e9,
         "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4, "t": 1e12, "tb": 1e12}


def size(s: str) -> float:
    m = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*([a-zA-Z]*)\s*", s)
    if not m or m.group(2).lower() not in UNITS:
        raise argparse.ArgumentTypeError(f"bad size '{s}' (e.g. 524288, 0.5MiB, 160KiB)")
    return float(m.group(1)) * UNITS[m.group(2).lower()]


def kv_per_token(layers: int, kv_heads: int, head_dim: int, kv_bytes: float) -> float:
    return 2 * layers * kv_heads * head_dim * kv_bytes  # K and V


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--params-b", type=float, required=True, help="total parameters, billions")
    ap.add_argument("--active-params-b", type=float, help="active params per token (MoE), billions; default = total")
    ap.add_argument("--bytes-per-param", type=float, default=2.0, help="2 bf16, 1 fp8/int8, 0.5 int4")
    ap.add_argument("--weight-bytes", type=size, help="override total weight bytes (e.g. 54GiB)")
    kv = ap.add_mutually_exclusive_group(required=True)
    kv.add_argument("--kv-bytes-per-token", type=size, help="KV cache bytes per token, all layers (e.g. 0.5MiB)")
    kv.add_argument("--kv-shape", help="LAYERS,KV_HEADS,HEAD_DIM[,BYTES] e.g. 62,16,128,2")
    ap.add_argument("--gpu-bw-gbs", type=float, required=True, help="HBM bandwidth GB/s (H100 SXM 3350, H200 4800, B200 8000, RTX6000 Pro 1792)")
    ap.add_argument("--gpu-tflops", type=float, required=True, help="dense TFLOPs at the compute dtype (H100 bf16 989)")
    ap.add_argument("--gpu-mem-gb", type=float, required=True, help="GPU memory GB (per GPU)")
    ap.add_argument("--tp", type=int, default=1, help="tensor parallel GPUs (bandwidth, FLOPs and memory scale; comms ignored)")
    ap.add_argument("--mem-util", type=float, default=0.9, help="fraction of memory the engine may use (vLLM gpu_memory_utilization)")
    ap.add_argument("--reserve-gb", type=float, default=2.0, help="activations/graphs/overhead per GPU, GB")
    ap.add_argument("--context", type=int, default=2048, help="mean tokens in context per sequence during decode")
    ap.add_argument("--prompt-tokens", type=int, default=1500, help="prompt length for the prefill floor")
    ap.add_argument("--batch", default="1,8,32,64", help="comma list of decode batch sizes")
    ap.add_argument("--bw-eff", type=float, default=1.0, help="attainable fraction of bandwidth (0.7-0.85 typical)")
    ap.add_argument("--flops-eff", type=float, default=1.0, help="attainable fraction of FLOPs (0.4-0.6 typical)")
    ap.add_argument("--json", action="store_true", help="print one JSON object instead of a table")
    a = ap.parse_args()

    active = (a.active_params_b or a.params_b) * 1e9
    weight_bytes = a.weight_bytes or a.params_b * 1e9 * a.bytes_per_param
    active_weight_bytes = weight_bytes * (active / (a.params_b * 1e9))
    if a.kv_shape:
        parts = [float(x) for x in a.kv_shape.split(",")]
        if len(parts) not in (3, 4):
            ap.error("--kv-shape needs LAYERS,KV_HEADS,HEAD_DIM[,BYTES]")
        kvb = kv_per_token(int(parts[0]), int(parts[1]), int(parts[2]), parts[3] if len(parts) == 4 else 2.0)
    else:
        kvb = a.kv_bytes_per_token
    bw = a.gpu_bw_gbs * 1e9 * a.tp * a.bw_eff
    flops = a.gpu_tflops * 1e12 * a.tp * a.flops_eff
    mem = a.gpu_mem_gb * 1e9 * a.tp

    kv_pool = mem * a.mem_util - weight_bytes - a.reserve_gb * 1e9 * a.tp
    max_kv_tokens = int(kv_pool / kvb) if kv_pool > 0 else 0
    prefill_ms = 2 * active * a.prompt_tokens / flops * 1000

    rows = []
    for b in [int(x) for x in a.batch.split(",") if x.strip()]:
        mem_bytes = active_weight_bytes + b * a.context * kvb
        mem_ms = mem_bytes / bw * 1000
        cmp_ms = 2 * active * b / flops * 1000
        step = max(mem_ms, cmp_ms)
        rows.append({"batch": b, "mem_ms": round(mem_ms, 3), "compute_ms": round(cmp_ms, 3),
                     "floor_ms_per_token": round(step, 3), "bound": "memory" if mem_ms >= cmp_ms else "compute",
                     "max_out_tok_s": round(b / step * 1000, 1),
                     "fits_kv": b * a.context <= max_kv_tokens})
    # batch where compute catches up with weight reads (ignores KV): arithmetic intensity knee
    knee = active_weight_bytes / bw / (2 * active / flops)

    out = {"weight_gb": round(weight_bytes / 1e9, 2), "kv_bytes_per_token": int(kvb),
           "kv_pool_gb": round(kv_pool / 1e9, 2), "max_kv_tokens": max_kv_tokens,
           "max_seqs_at_context": max_kv_tokens // a.context if a.context else None,
           "prefill_floor_ms": round(prefill_ms, 2), "prompt_tokens": a.prompt_tokens,
           "compute_knee_batch": round(knee, 1), "context": a.context, "tp": a.tp,
           "bw_eff": a.bw_eff, "flops_eff": a.flops_eff, "decode": rows, "note": "estimates, not measurements"}
    if a.json:
        print(json.dumps(out))
        return 0
    print(f"weights {out['weight_gb']} GB | KV {kvb/1024:.1f} KiB/token | KV pool {out['kv_pool_gb']} GB "
          f"-> max {max_kv_tokens:,} KV tokens = {out['max_seqs_at_context']} seqs at {a.context} ctx")
    print(f"prefill floor {prefill_ms:.1f} ms for {a.prompt_tokens} tokens | compute knee ~batch {knee:.0f}")
    print(f"{'batch':>6} {'mem ms':>9} {'cmp ms':>9} {'floor ms/tok':>13} {'bound':>8} {'max tok/s':>10} {'KV fits':>8}")
    for r in rows:
        print(f"{r['batch']:>6} {r['mem_ms']:>9} {r['compute_ms']:>9} {r['floor_ms_per_token']:>13} "
              f"{r['bound']:>8} {r['max_out_tok_s']:>10} {str(r['fits_kv']):>8}")
    print("(estimates, not measurements)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
