# DGX Qwen A/B Runtime

The production API on port `8000` now runs Qwen3.6-35B-A3B community Q4_K_M +
BF16 vision projector with llama.cpp. `start_qwen36_production_8000.sh` is the
pinned, queue-safe production launcher. It fixes the container healthcheck to
the real internal port `8000` and retains the watchdog-compatible container
name `qwen36-gguf-llm`.

The former Qwen3.8 llama.cpp production container is retained stopped as
`qwen38-llamacpp-rollback-20260819`. The SGLang + NVFP4 + DSpark candidate also
remains installed on port `8008`, but its user service is intentionally
disabled because it and ComfyUI share the DGX Spark unified-memory pool.

The former disabled port `8009` Qwen3.6 A/B unit remains only as a rollback
artifact. Production deliberately does not claim MTP: the retained local
Qwen3.6 model directory has no compatible separate draft checkpoint, so it is
`llama.cpp/no-spec`.

The selected secondary on port `8009` is now Unsloth Qwen3.8-27B NVFP4
with SGLang0.5.19, FlashInfer full attention and MTP3. See
[selected/README.md](selected/README.md) for the pinned launcher, credential
handling, memory admission guard and rollback. It retains the historical
`qwen38-uncensored-8009.service` unit ID and alias `qwen38`, but its weights
are Unsloth rather than the old Uncensored GGUF. Qwen3.6 on8000 remains the
primary profile. The original GGUF launcher and weights are retained for rollback.

The following wrapper/patch instructions concern the older port8008 DSpark
candidate, not the selected port8009 service.

The start wrapper refuses to run when:

- the production `qwen36-gguf-llm` container is still running;
- port `8008` is occupied; or
- any known ComfyUI lane has a running or pending job.

DGX Spark keeps `nvidia-cuda-mps-server` running even when no model job is
active. Apply `run-sh-ignore-tegra-mps.patch` to the pinned upstream `run.sh` so
that this one infrastructure process is ignored; actual GPU clients still
block startup.

Also apply `run-sh-pin-model-revisions.patch`. The upstream installer downloads
fixed revisions, but its launch command otherwise resolves both repository IDs
again at runtime and can silently follow a newer `main` snapshot.

Finally apply `run-sh-validate-pinned-snapshots.patch`; without it, the
preflight checks the lexicographically first snapshot instead of the pinned one.

Typical controlled rotation to the SGLang candidate and back:

```bash
systemctl --user stop qwen36-gguf-llm-watchdog.timer
docker stop qwen36-gguf-llm
systemctl --user start qwen38-sglang-8008.service

# benchmark http://127.0.0.1:8008/v1

systemctl --user stop qwen38-sglang-8008.service
docker start qwen36-gguf-llm
systemctl --user start qwen36-gguf-llm-watchdog.timer
```

On this host, ComfyUI lanes can be explicitly restarted by the application
during the benchmark window. Install `comfyui-ab-lock.conf` as a runtime
drop-in named `zz-qwen-ab-lock.conf` for each ComfyUI unit, reload systemd, and
remove those exact runtime drop-ins during restoration.

Always verify `/health`, `/v1/models`, authenticated text chat, multimodal chat,
and all ComfyUI queues after restoring production.
