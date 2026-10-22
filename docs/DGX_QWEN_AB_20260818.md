# DGX Spark Qwen engine A/B — 2026-08-18

## Production update — 2026-08-19

- Qwen3.6-35B-A3B community Q4_K_M + BF16 mmproj is now the primary LLM/VLM
  on `:8000`, served by llama.cpp without a separate speculative draft.
- The former Qwen3.8 llama.cpp container is retained stopped as
  `qwen38-llamacpp-rollback-20260819`; its model mount and pinned image were not
  deleted.
- Qwen3.8 SGLang NVFP4+DSpark remains installed as the disabled, on-demand
  `:8008` lane. The Qwen3.6 comparison service on `:8009` also remains disabled.
- Post-switch production verification returned model ID `qwen36`, passed an
  authenticated text request, scored text `1.0` and VLM `0.9167`, and reported
  `60.886 tok/s` median decode with `0.1701s` median TTFT in the one-repeat hot
  smoke. The first cold exact-answer request took `28.577s`.
- The container now has a real `:8000/health` Docker healthcheck and reports
  `healthy`. H3 Director was updated to `EZ_H3_DIRECTOR_MODEL=qwen36` and
  restarted only after its queue was empty.

## A/B decision at 2026-08-18

- Keep the restored production API on `:8000` for now.
- Keep `:8008` installed but disabled as an on-demand Qwen3.8 code/reasoning
  lane. The stock SGLang configuration is not safe to start while a heavy
  ComfyUI task can enter the unified-memory pool.
- The retained Qwen3.6 MoE GGUF on `:8009` is the best speed/memory result in
  this micro-benchmark. Promote it only after a larger task-quality evaluation;
  the tested checkpoint is an uncensored community variant, not an official
  drop-in replacement for Qwen3.8.

Production was restored after the test. Only `:8000` is listening; both A/B
services are disabled and inactive. Authenticated text and VLM restoration
smokes passed.

## Engines and current state

| Label | A/B port | Current state | Model and engine |
|---|---:|---|---|
| `qwen38-llamacpp-q4km-mtp-live-idle-v2` | 8000 | stopped rollback container | Qwen3.8-27B Q4_K_M + BF16 mmproj + MTP draft, llama.cpp |
| `qwen38-sglang-nvfp4-dspark-pinned-v2` | 8008 | installed, disabled | `RadixArk/Qwen3.8-27B-NVFP4` + `RadixArk/Qwen3.8-27B-DSpark`, SGLang DSPARK |
| `qwen36-llamacpp-q4km-nospec-v2` | 8009 | production on 8000; A/B unit disabled | retained Qwen3.6-35B-A3B community Q4_K_M + BF16 mmproj, llama.cpp, no separate draft |

SGLang was pinned to image digest
`sha256:febfb971c7352570fc445c466ebd6ffc9d896024958e544a60f2137fd85856b1`,
main revision `52d1adc5f38aa5ebf099c29ed7025ba34cfbb854`, and draft revision
`923ed3a8572615643f0137e424e4ce4edd7f1cda`.

## Fixed test contract

- One engine at a time on the same DGX Spark.
- `temperature=0`, thinking disabled, identical prompts and VLM fixtures.
- Speed: Python LRU code, train-time reasoning, and approximately 500 Chinese
  characters of prose; two repeats each.
- Text score: exact lines, strict JSON, arithmetic, and constrained Chinese
  image prompt.
- VLM score: shape counting, spatial relations, and OCR.
- The score set is a deterministic regression micro-suite, not a broad model
  intelligence benchmark.

## Results

| Engine | Median decode | Median TTFT | Median total | Text score | VLM score | Approx. available memory |
|---|---:|---:|---:|---:|---:|---:|
| Qwen3.8 llama.cpp Q4+MTP | 24.793 tok/s | 0.2831 s | 16.8939 s | 0.95 | 0.9167 | 69 GiB |
| Qwen3.8 SGLang NVFP4+DSpark | 35.734 tok/s | 0.2238 s | 13.0937 s | 1.00 | 0.9167 | 47–48 GiB |
| Qwen3.6 llama.cpp Q4 no-spec | 72.319 tok/s | 0.1004 s hot | 5.2455 s | 1.00 | 0.9167 | 91–92 GiB |

Compared with the current Qwen3.8 llama.cpp baseline, SGLang improved median
decode throughput by 44.1%, reduced median TTFT by 20.9%, and reduced median
total time by 22.5%. Qwen3.6 reached 2.92x the current median throughput, but
its first cold code request had a 23.49-second TTFT; subsequent requests were
approximately 0.09–0.13 seconds.

### Decode throughput by task

| Engine | Code | Reasoning | Chinese prose |
|---|---:|---:|---:|
| Qwen3.8 llama.cpp Q4+MTP | 25.07 | 24.79 | 16.13 tok/s |
| Qwen3.8 SGLang NVFP4+DSpark | 59.14 | 35.73 | 12.35 tok/s |
| Qwen3.6 llama.cpp Q4 no-spec | 65.04 | 72.09 | 74.71 tok/s |

SGLang's advantage is workload-dependent. It is much faster for code and the
reasoning prompt, but was about 23% slower than llama.cpp on the Chinese prose
prompt. A single headline tok/s number is therefore misleading.

All three engines made the same VLM spatial mistake: they identified the item
left of the black square as `yellow_star` instead of `orange_circle`. Shape
counting and OCR were exact. This micro-suite found no VLM accuracy advantage
for NVFP4 or Qwen3.6.

## Startup and ComfyUI impact

- Clean first SGLang startup took about 9 minutes 24 seconds. Target verify
  CUDA graph capture took 314 seconds and draft verify capture took 53 seconds.
- Clean SGLang steady state left about 47–50 GiB available. A heavy ComfyUI
  task observed during deployment independently drove host use to 116/119 GiB.
- When ComfyUI A entered during SGLang startup, swap rose to 21 GiB and the
  process had to be stopped to protect the user task. On another contaminated
  start SGLang rejected `mem-fraction-static=0.50`, because concurrently loaded
  memory was counted as model weight usage.
- Qwen3.6 loaded in about 44 seconds and left about 92 GiB available.

The forum configuration speeds up completed Qwen3.8 requests, but it does not
reserve GPU/unified memory for ComfyUI. It should be treated as an exclusive or
scheduled lane. This run did not directly measure per-token GPU energy or GPU
occupancy, so no claim about “lowest GPU use per token” is supported.

## Deployment corrections

The upstream one-command setup needed three host-specific correctness fixes:

1. Ignore only the always-running Tegra `nvidia-cuda-mps-server` in the idle-GPU
   check; real GPU clients still block startup.
2. Pass both pinned model revisions to SGLang. Without this, launch follows the
   repositories' current `main` snapshots even though install downloaded pinned
   revisions.
3. Validate the exact pinned snapshot directories instead of the
   lexicographically first snapshot.

The Qwen3.6 wrapper also had to remove a duplicated `/app/llama-server` argument
because the image already defines it as its entrypoint.

## Artifacts

- `artifacts/dgx_qwen_ab/2026-08-18/qwen38-llamacpp-q4km-mtp-live-idle-v2.json`
- `artifacts/dgx_qwen_ab/2026-08-18/qwen38-sglang-nvfp4-dspark-pinned-v2.json`
- `artifacts/dgx_qwen_ab/2026-08-18/qwen36-llamacpp-q4km-nospec-v2.json`
- `artifacts/dgx_qwen_ab/2026-08-18/qwen38-production-restored-vlm-smoke.json`
- `artifacts/dgx_qwen_ab/2026-08-19/qwen36-production-8000-postswitch.json`
- `artifacts/dgx_qwen_ab/2026-08-19/qwen36-production-8000-vlm-postswitch.json`

The repeatable runner is `scripts/benchmark_dgx_qwen_ab.py`; deployment and
runtime-safety files are under `deploy/dgx-qwen-ab/`.
