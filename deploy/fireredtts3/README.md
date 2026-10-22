# FireRedTTS3 INT8 on DGX Spark

## Unified entry — 2026-09-08

EZ now presents a single `tts_fireredtts3_int8.json` card with three task modes: 音色设计, 声音克隆, 声学编辑（实验）. `FireRedTTS3Speech` delegates to the already verified upstream nodes, selects Base for cloning and Instruct otherwise, and returns standard AUDIO to SaveAudio. No semantic editing is exposed. Reference upload is conditional on the active mode; hidden description/transcript fields remain distinct and only the active path is invoked.

The UI dynamically shows description for design, audio/transcript for clone, or audio/edit controls for acoustic editing. Design language is restricted to auto/Chinese/English. Both frontend and server/native wrapper enforce the applicable input contract. Three real `/api/generate` jobs passed on FireRedTTS3/18215, with matching ASR text; see `unified-smoke.json`. All former split cards are disabled, with source files and old output history retained. Old split-card rollout details below are historical evidence rather than the current entry layout.


Deployment date: 2026-09-07. Status: GPU smoke validated and dedicated EZ queue integration installed. Design/clone are the recommended paths; editing remains experimental.

Staging completed: all 15 pinned model files (10,409,169,463 bytes total) are downloaded and verified. `model-verification.json` records the completed manifest. GPU tests waited for the active workloads to finish and then entered the normal EZ generation queue.

## Selection

- Searched the public FireRedTTS3 model family on Hugging Face, GitHub and the web. No dedicated downloadable NVFP4 checkpoint was found. This is a search result, not proof that none exists anywhere.
- Selected `drbaph/FireRedTTS3-int8`, revision `8290376ad7d187b3583e1190e124c74b56f62e4b`. Both Base and Instruct are included; RedAE/CAM++ remain floating-point.
- This is INT8 ConvRot: 321 quantized Linear modules per core, per-row FP32 scales, rotation groups of 256. It requires the companion loader; it is not a drop-in official `from_pretrained` checkpoint.
- Author reports 13.1 -> 8.3 GiB peak VRAM and roughly 1.3x slower generation. Those measurements are not DGX Spark results.
- `drbaph/FireRedTTS3-bf16` is a possible quality/performance comparison, not downloaded in this staging deployment. ONNX/MNN/MLX exports also exist; these were not selected as the native CUDA ConvRot route.

Sources:

- https://huggingface.co/drbaph/FireRedTTS3-int8
- https://github.com/Saganaki22/FireRedTTS3-ComfyUI
- https://github.com/FireRedTeam/FireRedTTS3

## Installed layout

Host: `djjspark`, ARM64 NVIDIA GB10, driver `580.173.02` at inspection.

Root: `/home/sjcta/software/ez-fireredtts3`

- `runtime/`: clean git archive of ComfyUI `e20d433a4966dcc88fa5abbae6ace824cb78b263`, taken from the locally available clean checkout.
- `runtime/custom_nodes/FireRedTTS3-ComfyUI`: upstream `c7d8c7f6d54e776950fa9f4c60dc82f9cb80bd65` (v0.2.5).
- `venv/`: separate writable Python environment. `ez-base-runtime.pth` reads existing v027 and user site packages. It does not duplicate or modify the existing CUDA/PyTorch installation. This is dependency reuse, not a fully hermetic container. Recheck `environment.json` after any future base package upgrade.
- Effective Torch/torchaudio `2.11.0+cu130`, Transformers `5.3.0`; isolated `comfy-kitchen==0.2.31`, `comfy-aimdo==0.4.15`, `wetext==0.1.7`, `fasttext-predict==0.9.2.4`.
- `models/drbaph_FireRedTTS3-int8/`: pinned files, downloaded to `.partial`, size/hash checked before rename. `ez-verification.json` is written only after all manifest files pass.
- `models/fasttext/lid.176.ftz`: SHA256 `8f3472cfe8738a7b6099e8e999c3cbfae0dcd15696aac7d7738a8039db603e83`.
- Separate `input/output/temp/user` directories.
- `deployment/`: manifest, download log, validation reports, scripts and API workflows.

`ez-fireredtts3.service` is installed as an on-demand user service, with no install target and no boot enablement. It starts on demand under the normal EZ scheduler. It serves the ComfyUI API at `10.10.10.75:18215`; it does **not** implement `/tts` and cannot be used as an existing EZ AudioBridge URL without an adapter.

The CPU-only temporary schema server used `127.0.0.1:18216` with `CUDA_VISIBLE_DEVICES=''` and `--cpu`. It has been stopped after validation. No generation was submitted to it.

## Workflows

Four ComfyUI API graphs are in `workflows/`:

| File | Model | Inputs |
|---|---|---|
| `tts_fireredtts3_int8_clone.json` | Base INT8 | Reference audio, matching transcript, target text, language |
| `tts_fireredtts3_int8_design.json` | Instruct INT8 | Voice description, text; Chinese/English |
| `tts_fireredtts3_int8_semantic_edit.json` | Instruct INT8 | Audio and edit instruction |
| `tts_fireredtts3_int8_acoustic_edit.json` | Instruct INT8 | Audio, speed/pitch/volume mode and value |

The loader is fixed to INT8 weights, BF16 for the eligible floating-point parts, SDPA, and `download_if_missing=false`. INT8 weights remain INT8; the `dtype=bf16` selection does not convert them to BF16. Flow steps = 10; CFG = 2.0 for cloning, 1.2 otherwise.

`reference.wav` is an explicit placeholder, not a supplied voice. Upload actual reference audio and fill text before submitting. Blank text/instruction fields intentionally avoid silently speaking demonstration content.

The graphs are registered in EZ JSON/config/SQLite and strictly routed to FireRedTTS3/18215. Idle lifecycle and confirmed-idle peer cache release use the existing JobRunner. The diagnostics loader performs a tiny CUDA ConvRot probe inside the same job lease before model loading. Design/clone are shared; acoustic editing is explicitly experimental; semantic editing is disabled by default pending better quality.

## Checks completed before GPU testing

- Remote Python package import, six node registrations, and `comfy_kitchen.int8_linear` ConvRot signature inspection.
- Real CPU-only ComfyUI boot and `/object_info`, including `LoadAudio` and `SaveAudio`.
- All four graphs checked for required fields, enum values, and connected node IDs against that live schema. Reference uploads and inference subsequently passed through the normal EZ API.
- Pinned download manifest includes file sizes and upstream LFS SHA256 values. `verify_weights.py` additionally reads only safetensors headers and tiny quantization metadata to verify both cores contain 321 INT8 ConvRot layers with group size 256.
- Initial staging left GPU service stopped; later smoke tests used its on-demand startup.
- Both INT8 core files have passed upstream SHA256 checks and safetensors inspection: exactly 321 INT8 ConvRot modules in each. `quantization-check.json` records the header results. Shared RedAE download completion is tracked separately by the final verification marker.
- Upstream CPU quantization/metadata/module-replacement checks passed; CUDA device-move checks were explicitly skipped. CPU loader-device check also passed with CUDA cases skipped. This is not a CUDA benchmark.
- Offline wetext initialization and actual Chinese/English number normalization passed (`19:30` -> `十九点三十分`, `25` -> `twenty five`).
- Codex heartbeat `fireredtts3` waited silently while busy; it is paused after validation.

## DGX Spark measurements

Evidence: `gpu-smoke.json`, `gpu-kernel-metrics.json`. All audio is 24 kHz mono, finite and non-silent. ASR duration returned by the existing service was incorrect; durations below use ffprobe.

| Path | Execution | Audio | RTF | Finding |
|---|---:|---:|---:|---|
| Design, first load | 21.91 s | 5.44 s | 4.03 | Exact ASR text match |
| Design, warm | 4.65 s | 3.52 s | 1.32 | Exact ASR text match |
| Clone, Base switch | 17.55 s | 4.64 s | 3.78 | Exact ASR text match |
| Acoustic speed 1.2 | 2.29 s | 3.68 s | 0.62 | Text preserved; actual speed factor ~1.48, not exact |
| Semantic edit, Chinese | 17.10 s | 4.16 s | 4.11 | Repeated/missing words; failed quality check |
| Semantic edit, English instruction | 4.15 s | 5.76 s | 0.72 | Replacement present, but repeated character remains |

First design total wall time including worker startup was 38.37 s. These are short smoke samples, not a throughput benchmark. No human listening or speaker-similarity evaluation is claimed. Base/Instruct switches incur model reload; batch same-mode work when possible.

CUDA probe relative L2 error: 0.010394 on GB10 compute capability 12.1. Metrics recorded 195882 actual INT8 calls, 321 modules, `torch.int8`, group size 256. Whole service cgroup peak during the six API tests was 15667867648 bytes (~14.59 GiB), including CPU memory/page cache; this is **not** isolated GPU peak. System available memory at that sample was 36717 MiB; existing swap use was 10416 MiB. Future shared dependency upgrades require import/kernel/speech smoke reruns.

## Recommended workflow

1. Describe a voice with Instruct design (Chinese/English); preview the resulting clip.
2. Use that clip and its exact transcript in Base clone to speak new text. Persist a clean reference clip for repeat use.
3. For long narration, split by sentence, use the same voice reference and seed, then crossfade. Current native default is 50 ms.
4. Treat generative acoustic editing as creative transformation, not exact DSP. Use deterministic time-stretch/gain tools when precise duration or gain matters. Semantic editing remains disabled due to the observed repeated/missing words.

No NVFP4 checkpoint or speedup claim is made. INT8 requires the companion ConvRot loader, and the float RedAE/CAM++ components are still present. Shared inherited packages include unrelated vLLM dependency conflicts; this worker does not import vLLM.

## Browser acceptance and final state

`browser-smoke.json` records a real page submission after fixing prompt-field isolation and FireRed seed bounds. Job `job_1788718983767_2672` completed on FireRedTTS3 in 4.469 s; voice description and spoken text stayed distinct, actual seed was 626406703, and ASR exactly matched the spoken text. Desktop/mobile screenshots are in `output/playwright/fireredtts3/`; 390 px layout had no document horizontal overflow. The temporary test account is disabled, all workflow ownership belongs to the existing administrator, and test history is retained. The public workflow API lists design, clone and experimental acoustic editing; semantic editing stays disabled.

69 routing/resource/seed/prompt tests passed, JavaScript syntax and git diff checks passed. Worker is now inactive/static and restarts on demand; heartbeat is paused.
