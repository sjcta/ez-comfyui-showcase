# MMX-H3 三重加速版

## 交付物

统一工作流：`mmx_h3_triple_accel_tir2v.json`

- `auto`：无参考素材走 T2V；单张图片按提示词意图选择 I2V 或 R2V；多图、参考视频或参考音频走 R2V。
- `t2v`：使用 FL2VA pruned INT8 diffusion + INT8 ConvRot text encoder。
- `i2v`：使用 FL2VA pruned INT8 diffusion + NVFP4 text encoder，1 张参考图作为首帧。
- `r2v`：使用 REF2VA pruned INT8 diffusion + NVFP4 text encoder，支持 1–5 张参考图和可选参考视频/音频。

I2V 首帧先经过 `ImageScale(crop=center)` 适配目标画布，避免 H3 官方首帧输入在宽高比不一致时直接拉伸。
输出使用 DGX H3 已验证的 `CreateVideo -> SaveVideo`，没有引入 `VHS_VideoCombine`。

## 三重加速链

扩散模型的实际连接顺序是：

`UNETLoader -> PathchSageAttentionKJ -> SolAttnPatch -> EasyCache`

三个 patch 的输出同时进入 `BasicGuider` 和 `BasicScheduler`。当前参数保持用户提供的 fast API workflow：

- SageAttention：DGX GB10 使用 `sageattn3`（`sageattn3_blackwell`），`allow_compile=false`。社区 API 中的 `sageattn_qk_int8_pv_fp8_cuda++` 在当前 venv 的 `sageattention 1.0.6` 不导出对应符号，会在真实执行时 ImportError，因此已按硬件兼容性替换为 KJNodes 已支持的 SageAttention3。
- SolAttn：`tau=1.2`、`start_percent=0.2`、`end_percent=0.9`、`min_tokens=4096`、`sink_conditioning=exact_kv`、`morton=true`、`morton_curve=3d`
- EasyCache：`reuse_threshold=0.3`、`start_percent=0.2`、`end_percent=0.9`

SolAttn 当前节点版本还要求显式提供 `int8_pv=false`、`use_tma=false`、`dense_blocks=""`；这是为匹配当前运行时 object_info 增补的兼容字段，不改变用户给出的核心参数。

## DGX 运行时固定版本

- H3 ComfyUI：`b1693ecba9f5b65f8c80ab36b195ab963ec92413`
- `kijai/ComfyUI-KJNodes`：`35e5956193769d18a13136cdedb73a36a05c73e6`
- `kijai/ComfyUI-SolAttn_triton`：`0e334dc981cfe3b0ed926ee13ad43f64914b7f5b`
- DGX Python packages：`sageattention 1.0.6` + `sageattn3 1.0.0`；实际 lane 采用 `sageattn3`
- Comfy-Org 模型仓库 revision：`eb8a16107c595128b3a578f82d2ce2f75920c355`

模型文件放在共享目录 `ComfyUI/models/diffusion_models`：

- `minimax_h3_fl2va_pruned_int8_convrot.safetensors`（20,970,379,616 bytes）
- `minimax_h3_ref2va_pruned_int8_convrot.safetensors`（20,970,379,616 bytes）

## 已完成验证

```bash
python3 scripts/validate_comfyui_workflow_contract.py \
  http://10.10.10.75:8193 \
  "data/workflows/DGX Spark/mmx_h3_triple_accel_tir2v.json"
```

已在 DGX `10.10.10.75:8193` 完成：

1. `/object_info` 同时包含 `PathchSageAttentionKJ`、`SolAttnPatch`、`EasyCache`、T2V/I2V/R2V 条件节点和 `CreateVideo -> SaveVideo`。
2. 两个 pruned INT8 模型都出现在 `UNETLoader` 的模型枚举中，并已通过 SHA256 校验。
3. T2V 路由、I2V 路由、R2V 路由分别通过真实远端 object_info 契约检查。
4. SageAttention3 + SolAttn + EasyCache 真实 smoke 成功：5 帧、4 步、864×480、24fps，耗时约 514.6 秒，输出 H.264/AAC MP4，5 帧。

SolAttn 首次运行会编译 Triton kernel；这个 smoke 也确认它已实际挂接并执行。GB10 上 H3 的动态模型换入/换出很慢，不能把上述 514.6 秒作为正常 5 秒视频的产品 SLA。
