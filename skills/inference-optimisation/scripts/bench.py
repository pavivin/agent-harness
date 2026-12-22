#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Streaming benchmark for an OpenAI-compatible endpoint (vLLM, SGLang, TGI, llm proxies).

Measures per request: TTFT (time to first content token), TPOT (mean time per output token
after the first), inter-token gaps, output tokens, errors. Aggregates per concurrency level and
prints ONE JSON line per level on stdout (ledger-ready). Progress goes to stderr.

Synthetic prompts only: never feed production prompts or user conversations to this tool's
output files or to any external model.

Stdlib only; uses httpx if it is importable (`uv run --with httpx bench.py ...`).
Auth: optional bearer token from env BENCH_API_KEY (never printed).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

try:  # optional
    import httpx  # type: ignore
except Exception:  # pragma: no cover
    httpx = None

WORDS = (
    "time person year way day thing man world life hand part child eye woman place work week "
    "case point government company number group problem fact river garden music planet robot "
    "window yellow quiet bright simple orange forest ocean cloud story paper engine signal light "
    "number animal bridge castle dragon rocket school teacher kitchen pencil travel winter summer"
).split()


def synth_prompt(rng: random.Random, n_tokens: int, shared_prefix: str) -> str:
    # ~1.3 tokens per English word for common tokenizers; good enough for a target length.
    n_words = max(1, int(n_tokens / 1.3))
    body = " ".join(rng.choice(WORDS) for _ in range(n_words))
    nonce = f"[{rng.getrandbits(48):012x}] "  # defeats prefix caching unless shared prefix wanted
    return shared_prefix + nonce + body


def pct(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100.0
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 3)


def iter_sse_lines_urllib(req: urllib.request.Request, timeout: float):
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            yield raw.decode("utf-8", "replace").rstrip("\r\n")


def iter_sse_lines_httpx(client, url: str, headers: dict, body: dict):
    with client.stream("POST", url, headers=headers, json=body) as resp:
        resp.raise_for_status()
        for line in resp.iter_lines():
            yield line


def one_request(args, prompt: str, client=None) -> dict:
    chat = args.api == "chat"
    url = args.base_url.rstrip("/") + ("/chat/completions" if chat else "/completions")
    body: dict = {
        "model": args.model,
        "stream": True,
        "max_tokens": args.output_tokens,
        "temperature": args.temperature,
        "stream_options": {"include_usage": True},
    }
    if args.ignore_eos:
        body["ignore_eos"] = True  # vLLM/SGLang extension: fixed output length
    if chat:
        body["messages"] = [{"role": "user", "content": prompt}]
    else:
        body["prompt"] = prompt
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    key = os.environ.get("BENCH_API_KEY")
    if key:
        headers["Authorization"] = "Bearer " + key

    t0 = time.perf_counter()
    stamps: list[float] = []
    usage_out = None
    usage_in = None
    err = None
    try:
        if client is not None:
            lines = iter_sse_lines_httpx(client, url, headers, body)
        else:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
            lines = iter_sse_lines_urllib(req, args.timeout)
        for line in lines:
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                ev = json.loads(data)
            except json.JSONDecodeError:
                continue
            if ev.get("usage"):
                usage_out = ev["usage"].get("completion_tokens", usage_out)
                usage_in = ev["usage"].get("prompt_tokens", usage_in)
            for ch in ev.get("choices") or []:
                text = (ch.get("delta") or {}).get("content") if chat else ch.get("text")
                if not text and chat:
                    text = (ch.get("delta") or {}).get("reasoning_content")
                if text:
                    stamps.append(time.perf_counter())
    except urllib.error.HTTPError as e:
        err = f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001 - any failure counts as an error sample
        err = type(e).__name__ + (f": {e}"[:200] if str(e) else "")
    t_end = time.perf_counter()

    out_tokens = usage_out if usage_out is not None else len(stamps)
    res = {"ok": err is None and bool(stamps), "error": err, "e2e_ms": (t_end - t0) * 1000,
           "out_tokens": out_tokens, "in_tokens": usage_in}
    if stamps:
        res["ttft_ms"] = (stamps[0] - t0) * 1000
        if out_tokens > 1:
            res["tpot_ms"] = (stamps[-1] - stamps[0]) * 1000 / (out_tokens - 1)
        res["itl_ms"] = [(b - a) * 1000 for a, b in zip(stamps, stamps[1:])]
    elif err is None:
        res["error"] = "no content tokens"
    return res


def run_level(args, conc: int, rng: random.Random, client) -> dict:
    n = max(args.requests, conc)
    prompts = [synth_prompt(rng, args.input_tokens, args.shared_prefix) for _ in range(n)]
    # warmup (not counted)
    for p in prompts[: args.warmup]:
        one_request(args, p, client)
    lock = threading.Lock()
    results: list[dict] = []
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=conc) as pool:
        for r in pool.map(lambda p: one_request(args, p, client), prompts):
            with lock:
                results.append(r)
    wall = time.perf_counter() - t0

    ok = [r for r in results if r["ok"]]
    ttft = [r["ttft_ms"] for r in ok if "ttft_ms" in r]
    tpot = [r["tpot_ms"] for r in ok if "tpot_ms" in r]
    itl = [g for r in ok for g in r.get("itl_ms", [])]
    e2e = [r["e2e_ms"] for r in ok]
    out_tok = sum(r["out_tokens"] for r in ok)
    in_tok = [r["in_tokens"] for r in ok if r.get("in_tokens")]
    errors: dict[str, int] = {}
    for r in results:
        if not r["ok"]:
            errors[r["error"] or "unknown"] = errors.get(r["error"] or "unknown", 0) + 1

    m = {
        "ttft_ms_p50": pct(ttft, 50), "ttft_ms_p90": pct(ttft, 90), "ttft_ms_p99": pct(ttft, 99),
        "tpot_ms_p50": pct(tpot, 50), "tpot_ms_p90": pct(tpot, 90), "tpot_ms_p99": pct(tpot, 99),
        "itl_ms_p50": pct(itl, 50), "itl_ms_p99": pct(itl, 99),
        "e2e_ms_p50": pct(e2e, 50), "e2e_ms_p90": pct(e2e, 90),
        "out_tok_s": round(out_tok / wall, 2) if wall > 0 else None,
        "req_s": round(len(ok) / wall, 3) if wall > 0 else None,
        "out_tokens_mean": round(statistics.mean([r["out_tokens"] for r in ok]), 1) if ok else None,
        "in_tokens_mean": round(statistics.mean(in_tok), 1) if in_tok else None,
        "error_rate": round(1 - len(ok) / len(results), 4) if results else None,
    }
    return {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tool": "bench.py", "tag": args.tag, "arm": args.arm, "model": args.model,
        "base_url": args.base_url, "api": args.api, "concurrency": conc,
        "requests": len(results), "ok": len(ok), "wall_s": round(wall, 2),
        "input_tokens_target": args.input_tokens, "output_tokens_max": args.output_tokens,
        "ignore_eos": args.ignore_eos, "client": "httpx" if client is not None else "urllib",
        "seed": args.seed, "metrics": m, "errors": errors,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", required=True, help="e.g. http://localhost:8000/v1")
    ap.add_argument("--model", required=True)
    ap.add_argument("--api", choices=["chat", "completions"], default="chat")
    ap.add_argument("--input-tokens", type=int, default=1000, help="target prompt length (approx)")
    ap.add_argument("--output-tokens", type=int, default=200, help="max_tokens")
    ap.add_argument("--ignore-eos", action="store_true", help="send ignore_eos (vLLM/SGLang) for fixed output length")
    ap.add_argument("--concurrency", default="1", help="comma list, e.g. 1,4,16,32")
    ap.add_argument("--requests", type=int, default=24, help="requests per level (at least the concurrency)")
    ap.add_argument("--warmup", type=int, default=2, help="warmup requests per level, not counted")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--shared-prefix", default="", help="prefix shared by all prompts (to test prefix caching)")
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--tag", default="", help="experiment id, e.g. 012-max-num-seqs-256")
    ap.add_argument("--arm", default="", choices=["", "control", "candidate", "baseline"])
    ap.add_argument("--no-httpx", action="store_true", help="force the stdlib client")
    args = ap.parse_args()

    levels = [int(x) for x in args.concurrency.split(",") if x.strip()]
    if not levels or min(levels) < 1:
        ap.error("--concurrency needs positive integers")
    rng = random.Random(args.seed)
    client = None
    if httpx is not None and not args.no_httpx:
        client = httpx.Client(timeout=args.timeout, limits=httpx.Limits(max_connections=max(levels) + 4))
    try:
        for c in levels:
            print(f"bench: concurrency={c} ...", file=sys.stderr, flush=True)
            line = run_level(args, c, rng, client)
            print(json.dumps(line), flush=True)
            mm = line["metrics"]
            print(f"bench: c={c} ok={line['ok']}/{line['requests']} ttft_p50={mm['ttft_ms_p50']}ms "
                  f"tpot_p50={mm['tpot_ms_p50']}ms out_tok_s={mm['out_tok_s']}", file=sys.stderr, flush=True)
    finally:
        if client is not None:
            client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
