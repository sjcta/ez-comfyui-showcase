# Qwen-Image 2.1 PDD private research lane

- Dedicated instance: Qwen21PDD / 8202; service `comfyui-qwen21-pdd`, on demand, disabled at boot.
- Core: Comfy-Org/ComfyUI `651ca296a73cd21c12a57eb8741d52e40dc6528f`, reports 0.38.0. The v0.36.0 release tag lacked TextEncodeQwenImage21 despite the plugin README minimum version; schema must be checked.
- Third-party node: T8mars/Comfyui-Qwen-Image-2.1-Fun-Acc-LoRAs-T8 `11bb4ba146507f06f23480f44ebbe8bf9d63cfc4`.
- Node file SHA256: `24bc72721b004944d6424fb4ed661f1e561977ebc53ca099fbb0a1c80d2949da`; __init__: `17fb9171771d02a05af387243ec8934be3fc2ec00b5cb810e2badc19d655a2be`.
- T8 repository has no independent code LICENSE at the pinned revision. Installed separately on the user's DGX under explicit private research authorization; source is not redistributed in this project, no license grants are inferred.
- Adapter: t8star/Qwen-Image-2.1-Fun-Acc-LoRAs-Comfy `98035ba8805cf7bf83246cb97220fb2913e1e966`, 345632904 bytes, SHA256 `6f6fc81bea6ce13f2515e21cc2b62de374fa77ecc43f18988028bbf1b3403ee4`.
- Official original adapter: Alibaba PAI `f7545234760e1847cd8e89e52bd951cb0b7e327f`, SHA256 `764c56ae94f330b6d06ccc322f95e1b8ce46424ddde5899a15432f95f720d558`. T8 adds identification metadata to its 528 tensor payloads.
- Adapter use: Qwen Research License; non-commercial research/evaluation only. This is distinct from Viggle, Lightning, or UC GGUF.
- Reuses existing official Qwen-Image 2.1 BF16 diffusion, Qwen3-VL 8B BF16 encoder (4096 dim), and BF16 VAE. No duplicate base downloads.
- Runtime samples four Euler passes at `[1,0.9169867038726807,0.7861579060554504,0.5494909882545471,0]`, applies 231 LoRA pairs, 65 full weights, and one of four output heads per pass. No ordinary CFG/steps/LoRA controls; no KV-cache patch assumed compatible.
- Independent venv overlays required Comfy packages and reads pre-existing CUDA PyTorch packages; pinned torch 2.11.0+cu130. Does not mutate old venv. Global pip-check reports inherited SGLang/vLLM dependency conflicts unrelated to the PDD runtime; scoped core requirements and actual loading determine acceptance.
- Workflows initially private/disabled until real EZ smoke and quality inspection. Production main service must load new Python routes before activation; staging tests use 18003.

Audit: runtime nodes.py and __init__.py contain no network calls, subprocess/exec, credential reads, or install hooks. Reads safetensors with safe_load, validates metadata, tensor counts, conditioning dim, and shape compatibility. This is a scoped review, not a general security certification.


## Actual acceptance tests (2026-10-01)

Isolated EZ instance 18003 completed the normal API upload → generate → websocket tracking → image download path. Deterministic seed 424242; hot timing uses 424243 to force sampling rather than replay a cached output. Same BF16 base/encoder/VAE and one image per job; prompt optimization disabled for comparability.

| Run | API total seconds | Execution seconds |
| --- | ---: | ---: |
| PDD 1024 clean cold | 18.552 | 13.854 |
| PDD 1024 hot, new seed | 10.519 | 10.343 |
| PDD 2048×2048 (current UI maximum) | 30.964 | 30.701 |
| Original BF16 25-step text-to-image | 26.990 | 26.828 |
| PDD image edit 1024 | 20.850 | 20.648 |
| Original BF16 25-step image edit | 34.338 | 34.129 |

Cold service readiness took 4.431 seconds. An earlier 512 startup included retries after an invalid CLI flag and must not be presented as clean cold performance. Original controls ran the original Euler/simple + Qwen21KVCache workflow on the same isolated 0.38 core; these audit-only control workflows are not production options. This small paired test is not a broad quality benchmark.

Visual review: PDD text-to-image at 1024 and 2048 yields a bright recognizable red teapot and legible TEA 25 card. Both editing runs change the teapot blue and preserve the card text, but both also alter the cream background into a textured surface (more strongly in the original 25-step control). Exact localized preservation has not passed; retain private experimental labeling.

Memory: 2048 completed with six 5-second samples, minimum MemAvailable 43.204 GiB and stable swap use 21.314 GiB. This was an authorized resource window with qwen36 temporarily stopped; these values do not establish safe coexistence at every concurrency level. No TTS service was changed. Default dynamic VRAM loading with --disable-smart-memory is used; --highvram double residency hit the memory guard, and --normalvram is unsupported by this core. Do not revert to the initial high-VRAM setup.

End state: independent PDD service stopped, disabled at boot; exact original qwen36 container restored healthy with API health ok, idle slot, and original watchdog timer active/enabled. Its watchdog was stopped normally only for the authorized test window, never disabled or reconfigured.
