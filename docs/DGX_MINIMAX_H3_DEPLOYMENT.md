# DGX Spark MiniMax-H3 Deployment

## Runtime contract

- Device: DGX Spark, NVIDIA GB10, 128 GB unified memory.
- ComfyUI: official `v0.30.0`, commit `b1693ecba9f5b65f8c80ab36b195ab963ec92413`.
- Dedicated instance: `H3`, port `8193`, systemd unit `comfyui-h3.service`.
- Core: `/home/sjcta/software/ComfyUI-Project/ComfyUI-v0.30.0-staging`.
- Runtime: `/home/sjcta/software/ComfyUI-Project/ComfyUI-v030-runtime`.
- EZ baseline workflow: `i2v_minimax_h3_int8_nvfp4.json`.
- EZ accelerated workflows: `i2v_minimax_h3_te_speed_int8_nvfp4.json` (SageAttention
  + TE-Speed) and
  `i2v_minimax_h3_spectrum_int8_nvfp4.json`.
- Routing: MiniMax-H3 is strict-routed to `H3`; v0.27 A/B cannot accept this workflow.

The H3 service is not enabled at boot. EZ starts it on demand and the normal
instance idle reaper stops it after the configured idle window.

## Model contract

Repository: `Comfy-Org/MiniMax-H3`, revision
`0543966fbdce5ba05709a8f2031c94bdba629b4a`.

| Model | Bytes | SHA256 |
|---|---:|---|
| `diffusion_models/minimax_h3_ref2va_int8_convrot.safetensors` | 34,038,894,550 | `9eef934046a0671bc8a5daf87100705e1478419c574cfde70c50fbe6885f76a9` |
| `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 15,687,142,551 | `35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6` |
| `vae/minimax_h3_video_vae_fp16.safetensors` | 5,207,808,496 | `7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522` |
| `vae/minimax_h3_audio_vae_fp32.safetensors` | 605,254,808 | `8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48` |

Total: `55,539,100,405` bytes, or `51.72 GiB`.

`deploy/dgx-comfyui-v030/download_minimax_h3.py` pins the revision and checks
both byte size and SHA256 before atomically installing a model into the shared
production model directory. It defaults to the Hub HTTP backend because it
supports reliable byte-range resume on this DGX; an explicit
`HF_HUB_DISABLE_XET` environment value can override that default. Transient CDN
disconnects are retried with bounded exponential backoff while retaining the
partial file.

## Default workflow profile

- Task: Ref2VA, one to five reference images.
- Reference tags: `<Picture 1>` through `<Picture 5>`.
- Resolution: `864x480`.
- Duration: `124` frames at `24 fps`, about five seconds.
- Sampler: `res_multistep`.
- Scheduler: `simple`.
- Steps: `20`.
- Reference size: `match`.
- Output: MP4 with native H3 audio.

## Duration & audio control

### Duration (seconds, not frames)
The Quick Generate UI exposes a **视频时长** control with `5s / 10s / 15s / 自定义`
presets instead of a raw frame count. The backend converts seconds to the frame
count MiniMax-H3 expects, exactly mirroring the official Comfy-Org template
(`ComfyMathExpression` at 24 fps, snapped up to the model's `17k+5` grid):

```
frames = max(5, round(seconds * 24)) + (5 - (max(5, round(seconds * 24)) % 17)) % 17
```

So `5s → 124`, `10s → 243`, `15s → 362` frames. The model's native frame rate
is fixed at **24 fps** (hard-coded in the official math node and `CreateVideo`),
and the practical ceiling is ~15 s, so the custom input is clamped to `[1, 15]`.

### Audio / background music
MiniMax-H3 **always** jointly generates native 32 kHz stereo audio — the
open-source Base has no node-level mute switch. Audio content is steered by the
structured prompt fields `overall_soundscape` (ambience / physical sound) and
`non_diegetic_music` (audience-only score). The documented way to disable the
score is the literal marker `non_diegetic_music: N/A` (from the official
`skills/h3-prompt-writing` ref guide); `overall_soundscape: N/A` additionally
drops ambience.

The UI therefore exposes an **音频** control:
- `原生音频` — leave the prompt untouched (model adds its own music/ambience).
- `仅环境音（无配乐）` — inject `non_diegetic_music: N/A` (keeps ambience, drops score).
- `静音` — inject both `overall_soundscape: N/A` and `non_diegetic_music: N/A`.

> Caveat: without running the official H3-Context-IR prompt pre-processor, the
> model follows these markers because it was trained on the structured format,
> but adherence is softer than via the full pipeline. Free-text "no music" in
> the body is *not* a reliable suppressor — use the 音频 control.

## TE-Speed accelerated sibling

The accelerated workflow keeps the baseline model, prompt, reference-image,
sampler, scheduler, native-audio, and output contract. It inserts the
`TESpeedMiniMaxH3` model patch between `UNETLoader` and both `BasicGuider` and
`BasicScheduler`; the baseline workflow remains available for quality and
performance comparison.

The isolated H3 service runs ComfyUI with the global `--use-sage-attention`
backend. Therefore the TE-Speed workflow is the combination of ComfyUI
SageAttention plus the `TESpeedMiniMaxH3` workflow patch; SageAttention is not
represented by an extra graph node. This flag is runtime-wide for the H3
instance, so baseline and other workflows submitted to the same instance also
inherit the attention backend.

Upstream source: `HELPMEEADICE/TE-Speed-MiniMaxH3-OSS`, pinned to commit
`c1dacf47bc02cb9326f7b93c69280529b93d391b` (LGPL-3.0). The H3 runtime needs:

- the pinned repository at
  `ComfyUI-v0.30.0-staging/custom_nodes/TE-Speed-MiniMaxH3-OSS`;
- its `patch_model.py` hook applied to
  `ComfyUI-v0.30.0-staging/comfy/ldm/minimax/model.py`;
- a ComfyUI restart and `/object_info` confirmation for `TESpeedMiniMaxH3`.

The upstream patch creates `model.py.te_speed.bak` before editing the isolated
v0.30 core. It does not touch the production v0.27 A/B cores. Revert with the
pinned repository's `python patch_model.py --comfy-ui <v0.30-core> --revert`,
then restart `comfyui-h3.service`.

Default cache controls are `processing_control_value=0.12`, cache window
`0.1..0.9`, `mcs=2`, `device=auto`, and `cache_depth=0.75`. Upstream reports
about 45% acceleration for its 30-step, eight-second reference workflow. EZ's
default profile now also uses **30 steps** (raised from the earlier 20-step
profile, which undershot the reference and produced softer / lower-fidelity
output), so the upstream ~45% figure applies directly. `cache_depth=0`,
threshold `0`, or
`mcs=0` disables caching and falls back to stock computation through the same
node.

Frame count must follow `17n+5`. Recommended values are `124`, `192`, `260`,
and `328`. Use `ref_image_size=max` only when identity fidelity matters more
than speed and memory headroom.

## Spectrum accelerated sibling

The Spectrum workflow is an independent sibling of both the native baseline and
TE-Speed. It keeps the same H3 Ref2VA graph, native audio, resolution/frame
contract, and output format, then applies `SpectrumApplyMiniMaxH3` after the
UNET loader and before the guider/scheduler. Do not stack it with TE-Speed,
T8 Block Cache, EasyCache, or another model patch.

Upstream source: `xmarre/ComfyUI-Spectrum-MiniMax-H3`, pinned to release
`v0.1.5`, commit
`85ec1da66277e893079ecd46e32cc865c56cfe53` (MIT). The plugin is installed only
in the isolated H3 runtime at
`ComfyUI-v0.30.0-staging/custom_nodes/ComfyUI-Spectrum-MiniMax-H3`; the
production v0.27 A/B instances are unchanged. The plugin requires the native
H3 packed-latent API (`latent_shapes`) and is checked against the pinned H3
core before restart.

EZ exposes the conservative upstream defaults: `blend_weight=0.5`,
`degree=4`, `ridge_lambda=0.1`, `window_size=2.0`, `flex_window=0.75`,
`warmup_steps=5`, `tail_actual_steps=1`, `max_history=8`, and
`history_storage=system_ram`. `system_ram` is the default because VRAM history
can add multiple GiB at larger resolutions. The node has fallbacks, but it is
an approximation rather than a lossless or bit-identical optimization: the
native workflow remains the quality baseline, and evaluation must compare the
same prompt, reference image, seed, resolution, frame count, and steps.

The selected sampler path is limited to the upstream-supported Euler/RES
variants. EZ does not enable Spectrum by mutating the baseline; users select
the separate `MMX-H3 Spectrum 加速版（INT8 + NVFP4）` workflow. Runtime
activation is accepted only after the H3 service reloads and `/object_info`
shows `SpectrumApplyMiniMaxH3`.

## Resource policy

The model files total about 52 GiB, but file size is not a guarantee of the
exact runtime peak. Text encoding, diffusion sampling, video/audio VAE decode,
latents, CUDA workspaces, and other DGX services all contribute to unified
memory pressure.

EZ serializes generation jobs globally. Before an H3 job, free idle models on
other ComfyUI instances and confirm sufficient available memory. Do not run H3
concurrently with another large ComfyUI workflow. Voice Character Studio and
other non-EZ GPU services require a separate scheduling decision; this
deployment does not silently stop them.

### Target device indicators

The target product-level indicators are `A: LLM` (resident), `B: image`,
`C: audio`, and `D: video`. Zone D owns every text-to-video and image-to-video
workflow, plus any other workflow whose primary output is video; it is not an
H3-only lane. MiniMax-H3 is the first D workload using the isolated v0.30
runtime. The current production instance names (`A`, `B`, and `H3`) predate
this zoning and remain unchanged until backend routing, job recovery, status
APIs, and frontend indicators are migrated together; relabeling only the UI
would report false resource state.

All EZ TTS bridges, including Qwen3-TTS, are on-demand systemd services with a
default 10-minute idle timeout. Zone C should keep at most one or two audio
models resident; starting another large audio model requires releasing an idle
audio service first.

## Validation

```bash
python scripts/validate_comfyui_workflow_contract.py \
  http://10.10.10.75:8193 \
  "data/workflows/DGX Spark/i2v_minimax_h3_int8_nvfp4.json" \
  "data/workflows/DGX Spark/i2v_minimax_h3_spectrum_int8_nvfp4.json"
```

The live `/object_info` contract must include:

- `MiniMaxH3ReferenceToVideo`
- `VAEDecodeAudio`
- `CreateVideo`
- `SaveVideo`
- the four exact model filenames in loader options

### Recorded smoke

On 2026-08-04, prompt `0199799a-030d-4f57-84ba-920f078d72de`
completed in `90.85s` with a reduced technical-smoke profile of `608x352`,
`39` frames, and `20` steps. The output
`video/MiniMax_H3_INT8_NVFP4_smoke_00001_.mp4` contains H.264 video at 24 fps
and stereo AAC audio at 32 kHz; duration is `1.625s`.

The H3 systemd cgroup peaked at `42,637,164,544` bytes (`39.71 GiB`). With the
two existing llama servers and the Voice Character worker left resident, the
lowest observed system `MemAvailable` was about `5.2 GiB`. This proves the
end-to-end node/model/audio contract but does not certify concurrent large
jobs or the default `864x480x124` profile under the same external-service load.
Keep H3 exclusive from other large generation jobs and retain the on-demand
idle shutdown policy.

### Recorded TE-Speed validation

On 2026-08-04, the pinned custom node loaded as `TESpeedMiniMaxH3` in live
`/object_info`, and the accelerated workflow passed the v0.30 workflow-contract
validator. A warm same-input comparison used `608x352`, `39` frames, `20`
steps, seed `2026080401`, and the same prompt/reference image:

| Variant | Prompt | End-to-end elapsed |
|---|---|---:|
| Baseline | `ac3aa49c-341d-4815-84fe-0b2ad36f0742` | `42.259s` |
| TE-Speed | `689027bc-36dd-487e-8fb1-24bafc05e0d4` | `28.181s` |

The observed end-to-end reduction was about `33.3%` for this small 20-step
profile. Both outputs are `608x352` H.264 at 24 fps with 32 kHz stereo AAC and
duration `1.625s`. This is a technical runtime comparison, not a claim that
every prompt or the default `864x480x124` profile will achieve the upstream
45% figure.

EZ's own `POST /api/generate` path also completed
`job_1785826988206_8867` on instance `H3`; the downloaded local artifact is
`data/outputs/1ec621fd/2026-08-04/i2v_minimax_h3_te_speed_int8_nvfp4_0001.mp4`
with the same video/audio stream contract.

### Recorded Spectrum validation

On 2026-08-06, the isolated H3 service was restarted after the previous
`queue_running` job completed. `/object_info` loaded both
`SpectrumApplyMiniMaxH3` and `TESpeedMiniMaxH3`, and the baseline, Spectrum, and
TE-Speed workflows all passed the live v0.30 contract validator. Spectrum's
custom-node import was logged from the pinned
`ComfyUI-Spectrum-MiniMax-H3@85ec1da66277e893079ecd46e32cc865c56cfe53` checkout.

A same-input technical A/B used `example.png`, the same prompt and seed
`2026080601`, `608x352`, `39` frames, `24 fps`, and `20` steps:

| Variant | Prompt | End-to-end elapsed |
|---|---|---:|
| Native baseline | `ce30e3e8-1e94-424d-9562-2f081c20fef4` | `66.388s` |
| Spectrum | `1b1c62e1-c974-49b5-8621-a2f861cb8bac` | `30.174s` |

The observed reduction was about `54.6%` for this small warm technical smoke.
Both outputs are `608x352` H.264 at 24 fps with stereo AAC at 32 kHz and
duration `1.625s`. A remote same-seed SSIM comparison averaged `0.831659`;
this confirms that Spectrum changes the sampling trajectory, not that it
improves perceptual quality. Keep the native workflow as the quality baseline,
and do not generalize this reduction to the default 1MP/2MP or long-duration
profiles without another measured A/B.

### Recorded SageAttention + TE-Speed validation

On 2026-08-07, the isolated H3 launcher was switched from
`--use-pytorch-cross-attention` to `--use-sage-attention`. The live service log
reported `Using sage attention`, while `/object_info` continued to expose
`TESpeedMiniMaxH3` and `SpectrumApplyMiniMaxH3`.

A minimal executable smoke submitted the official TE-Speed workflow with
`608x352`, `5` frames, `1` step, and seed `2026080702`. Prompt
`20661ea5-ce2d-45e6-b46c-f987a6dd5c61` completed in `36.131s` and emitted
`Sage_TE_Speed_H3_kernel_smoke_00001_.mp4`: H.264 `608x352` at 24 fps with
stereo AAC at 32 kHz. This validates the SageAttention + TE-Speed execution
path only; it is not a quality or long-duration performance benchmark.

## Rollback

```bash
systemctl --user stop comfyui-h3.service
systemctl --user disable comfyui-h3.service
```

The H3 runtime is isolated. Stopping it does not change the v0.27 A/B core or
their systemd units. Remove the `H3` instance from `config/nodes.json` to hide
the dedicated lane from EZ.
