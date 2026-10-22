# DGX LTX-2.5 lane

This directory records the isolated ComfyUI v0.32 deployment used by the
`t2v_ltx25_distilled_nvfp4.json` and `mmx_h3_ltx25_upscale.json` workflows.

- Port: `8194`
- Service: `comfyui-ltx25.service`
- Runtime: `/home/sjcta/software/ComfyUI-Project/ComfyUI-v032-ltx25-runtime`
- Core: ComfyUI `v0.32.0`
- Transformer: LTX-2.5 22B Distilled NVFP4 for ComfyUI/Blackwell
- Text encoder: official Gemma4 12B LTX-2.5 INT8 ConvRot
- IC-LoRA: `ltx-2.3-22b-ic-lora-ingredients-0.9.safetensors`, stored under
  `models/loras/`, SHA256
  `515e4e139001ac6282357a5b35372e42e98b3affd5fcc886a52242abeed19559`
- LTX custom node checkout: `ComfyUI-LTXVideo` revision
  `229437c6b65796d6a7a63ae34be2bd5ba31fa543`; the isolated lane uses the
  compatibility entrypoint `ltxvideo_iclora_compat_init.py` so optional newer
  prompt-enhancer imports do not block the IC-LoRA nodes.

`mmx_h3_ltx25_upscale.json` follows the supplied API prompt topology: source
video VAE encode, 2x latent upsample, IC-LoRA guide, three-step distilled
sampling, guide-token crop, tiled VAE decode, and source audio/frame-rate
preservation. The canvas-only sample image, long transition prompt, and
side-by-side comparison branch are intentionally not part of the deployed
workflow.

The official Lightricks repository is gated. The download script uses a public
mirror only for files whose LFS SHA256 values were checked against the official
repository metadata at revision `28dac7acdc1f78a70e98687db261a949754f8941`.
Every download is pinned to a commit and verified before the `.part` file is
renamed into the shared model directory.

## MiniMax H3 AddGuide isolated test lane

`start_comfy_h3_addguide_test.sh` and
`comfyui-h3-addguide-test.service` describe the administrator-only test instance
used to validate the complete official AddGuide audio implementation. It is
pinned to ComfyUI commit `e20d433a4966dcc88fa5abbae6ace824cb78b263`, listens
on DGX LAN port `8196` for the EZ backend, has its own runtime/input/output/database,
and is registered as the strict `H3AddGuide` lane for the three named AddGuide
continuation workflows. The two candidate workflows remain unshared, so normal
users cannot route jobs to this instance.
