# Qwen-Image 2.1 DGX lane

This lane keeps Qwen-Image 2.1 off the production A/B ComfyUI v0.27
processes. It runs the official ComfyUI master commit that contains the
native `TextEncodeQwenImage21` and `QwenImage21Cache` nodes on port `8199`.

The lane exposes two separate profiles on the same isolated service:

Uncensored GGUF workflows (`*_gguf.json`):

- diffusion: `qwen-image-2.1-UC-Q8_0.gguf` from `abenzerps/Qwen-Image-2.1-Uncensored-GGUF@3100d25aa1249cd6d22a384fe504f6fde8fbdd6a`
- text encoder: `qwen3vl_8b_bf16.safetensors` from the same repository
- VAE: `qwen_image_2.1_vae_bf16.safetensors`
- GGUF loader: the existing validated `ComfyUI-GGUF` node package

Official BF16 workflows (`*_bf16.json`):

- diffusion: `qwen_image_2.1_bf16.safetensors` from `Comfy-Org/Qwen-Image-2.1`
- text encoder: `qwen3vl_8b_bf16.safetensors`
- VAE: `qwen_image_2.1_vae_bf16.safetensors`
- loader: native `UNETLoader`

The Uncensored GGUF omits `general.architecture` and stores the Qwen-Image
2.1 MLP in the unfused `proj`/`gate_layer` layout. The isolated lane applies
`comfyui-gguf-loader-qwen-image.patch`; official ComfyUI then detects the
Qwen-Image 2.1 tensor contract and selects the unfused MLP automatically.

The UC Q8_0 + BF16 text-encoder profile is the only Uncensored diffusion
profile retained. The former base Q4_K_M and base Q8_0 diffusion files are
removed after the UC Q8 T2I/I2I smoke gates pass. The BF16 text encoder and
BF16 VAE remain because they are shared runtime dependencies, not additional
diffusion variants.

The official BF16 workflow family is intentionally separate: it uses the
full-precision Comfy-Org diffusion checkpoint and the native loader, while
the GGUF loader patch applies only to the Uncensored family. The official
profile must receive its own T2I/I2I smoke test before being promoted as a
default; it does not replace the Uncensored entry points.

Viggle Turbo v0.2.1 workflows (`*_viggle_turbo_bf16.json`) are isolated
siblings of the official BF16 workflows. They load
`Qwen-Image-2.1-viggle-turbo-v0.2.1-6step-lora-r256.safetensors` from
`Viggle/Qwen-Image-2.1-viggle-turbo@bb26a0f38e5fe6c124aaccc9187a87eed5d9ed13`
(SHA-256 `2a0148f5c73abbed5f97da5ea356e439318aadb281d01fce4af39cdf43728803`)
at strength `1.0`. The pinned upstream `ComfyUI-Qwen21-Viggle` node applies
the LoRA as an unmerged runtime branch (`Wx + BAx`) and uses raw sigma nodes
`1.0, 0.9375, 0.875, 0.75, 0.5, 0.25` with Qwen 2.1's dynamic resolution
shift and terminal zero, producing exactly six Euler
transformer passes through `BasicGuider` (equivalent to `true_cfg_scale=1`)
with no negative prompt. Do not expose step, CFG,
LoRA-strength, or scheduler controls for this profile: other values are outside
the distilled contract.

The superseded v0.2 5-step checkpoint and merged `LoraLoaderModelOnly` path
were removed after the v0.2.1 T2I/I2I smoke gates passed.
This checkpoint is licensed for non-commercial research
or evaluation only under the Qwen Research License. It is not a replacement
for the official 25-step BF16 or UC Q8 workflows; complicated edits, identity
preservation, and small or long rendered text can be weaker than the base.

The service is intentionally not enabled at boot. EZ starts it on demand
through the `Qwen21` instance entry in `config/nodes.json`.
