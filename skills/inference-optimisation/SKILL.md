---
name: inference-optimisation
description: Measurement method for LLM/speech inference optimisation campaigns - ceilings first, one change per experiment, control/candidate/control, ledger.jsonl, plateau rule, qualification. Includes bench.py (OpenAI-compatible streaming bench), ceiling.py (roofline floors), queue.sh (serialize GPU jobs), mem.sh (GPU memory snapshot). Use when tuning vLLM/SGLang/engine configs, benchmarking a serving change, or judging whether an optimisation is real.
---

# Inference optimisation: the method

Only measurements you run count. A claim from a model or a blog is a hypothesis.

## 1. Ceilings first

Before any experiment, know how far the current number is from the physical floor.

```bash
uv run ~/.claude/skills/inference-optimisation/scripts/ceiling.py \
  --params-b 8 --bytes-per-param 2 --kv-bytes-per-token 128KiB \
  --gpu-bw-gbs 1000 --gpu-tflops 300 --gpu-mem-gb 24 --batch 1,4,8
```

- Decode floor (ms/token) = bytes read per step / memory bandwidth. Prefill floor =
  2 x params x tokens / FLOPs. Max KV tokens = free memory / KV bytes per token.
- If measured is within ~1.3x of the floor, that lever is done; pick another stage.
- Write the floors in `PLAN.md` with the inputs, and say which inputs are estimates.

## 2. One change per experiment

- Each experiment = `configs/<NNN>-<lever>.json` derived from `best-config.json` with ONE
  change. Two changes = two experiments.
- Lossless by default. A lossy lever (quantisation, speculative with lower acceptance,
  truncation, smaller model) needs the user's OK and a quality gate.

## 3. Control / candidate / control

- Run control, then candidate, then control again, on the same GPU, same build, same
  prompts, serialized (`queue.sh`). At least 6 samples per arm.
- Accept only if the candidate's median beats BOTH controls' medians on the target metric
  AND no other tracked metric (TTFT p50/p90, TPOT p50/p90, throughput, error rate, memory,
  quality gate) regresses by more than ~3%.
- If the two controls differ by more than the expected gain, the box is noisy: fix the
  noise (other jobs, clocks, thermal, cache warmup) before judging.
- Warm up before sampling (discard the first run after a restart).
- Three experiments in a row inside noise = the stage has plateaued. Stop, re-rank levers,
  or go to the gate.

## 4. Ledger

Append one JSON line per experiment to `campaign-<project>/ledger.jsonl`. `bench.py` prints a
ledger-ready JSON line; add the decision fields:

```json
{"ts":"...","exp":"012-max-num-seqs-256","config":"configs/012-max-num-seqs-256.json","arm":"candidate",
 "samples":6,"metrics":{"ttft_ms_p50":..., "tpot_ms_p50":..., "out_tok_s":...},
 "control_before":{...},"control_after":{...},"decision":"accept|reject|noise","reason":"...","git":"<sha>","engine":"vllm x.y.z"}
```

- Never edit or delete ledger lines; a correction is a new line that references the old one.
- Copy ledger lines, medians and configs (never prompts) to a share folder for reviewers.

## 5. Qualification (before calling a win)

- Re-run the accepted config against the original baseline (not only the last best) with
  fresh controls.
- Run every correctness gate the change touches (output equality on fixed seeds or a
  quality eval, error rate, OOM headroom at peak concurrency, cold start).
- Check the concurrency sweep, not one point: a win at c=1 that loses at prod concurrency is
  not a win.
- Record measured vs estimated numbers separately. Rollout beyond dev needs the user.

## 6. Data rules

- Benchmarks use synthetic prompts only (`bench.py` generates them). Never send production
  prompts, user conversations, logs or audio to any external model.
- Measurements on prod data run inside the cluster; only aggregates leave it.

## Scripts (`scripts/`)

| Script | What it does |
|---|---|
| `bench.py` | Streaming bench of an OpenAI-compatible endpoint (`/v1/chat/completions` or `/v1/completions`): TTFT, TPOT, inter-token latency, output tok/s, error rate, concurrency sweep. Synthetic prompts of a target token length. One JSON line per concurrency level on stdout. Stdlib; uses `httpx` if installed. `uv run scripts/bench.py --help`. |
| `ceiling.py` | Roofline arithmetic: decode floor ms/token by batch, prefill floor, max KV tokens and max concurrent sequences. Accepts `GiB/MiB/KiB` suffixes. |
| `queue.sh` | `queue.sh [-l LOCK] [-w SECONDS] -- CMD...` runs CMD under an exclusive `flock` so GPU jobs never overlap. Default lock `/tmp/gpu-<host>.lock`, set `GPU_LOCK` to share one lock per GPU box. |
| `mem.sh` | GPU memory snapshot: local `nvidia-smi`, or `mem.sh --kubeconfig F --context C -n NS POD [-c CONTAINER]` via `kubectl exec`. Kube flags are required for remote use (never rely on the current context). |

Example run:

```bash
S=~/.claude/skills/inference-optimisation/scripts
$S/queue.sh -- uv run $S/bench.py --base-url http://localhost:8000/v1 --model <model> \
  --input-tokens 1500 --output-tokens 200 --concurrency 1,4,16,32 --requests 48 \
  --tag 012-max-num-seqs-256 --arm candidate >> campaign-x/raw.jsonl
```
