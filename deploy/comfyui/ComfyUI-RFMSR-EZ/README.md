# ComfyUI-RFMSR-EZ

Native ComfyUI nodes for the official RFMSR inference implementation:

- `RH_RFMSR_ModelLoader`
- `RH_RFMSR_Upscale`

The public node contract intentionally matches the API workflows imported into
EZ ComfyUI. The inference subset is vendored from
`Faze-Hsw/RFMSR@ae4a71660a2c35b41d18493bc7c773987b1b39e7`.
Weights are pinned to
`frozen2001/RFMSR@f406eeda843c63b140e90b586a05a234ded9cd95`.

Model assets are expected under a registered `RFMSR` model path or:

`/home/sjcta/software/ComfyUI-Project/ComfyUI/models/RFMSR`

Required files:

- `ckpts/rfmsr.safetensors`
- `ckpts/stable-diffusion-2-1-base/vae/config.json`
- `ckpts/stable-diffusion-2-1-base/vae/diffusion_pytorch_model.safetensors`
- `ckpts/torch_cache/checkpoints/dinov2_vitb14_pretrain.pth`
- `ckpts/torch_cache/facebookresearch_dinov2_main/`

The node uses the existing ComfyUI Python environment and does not install the
training/evaluation-only `basicsr`, `lpips`, or `pyiqa` dependencies.
