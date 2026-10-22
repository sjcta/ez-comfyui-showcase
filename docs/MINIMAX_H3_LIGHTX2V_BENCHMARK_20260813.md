# MiniMax-H3 LightX2V v1.0 加速 LoRA 横评

日期：2026-08-13

## 结论

- LightX2V 官方 ComfyUI LoRA 已在 DGX H3 `8193` 隔离实例成功运行；在当前 `FL2VA INT8 ConvRot` 基座上，4-step、124 帧任务耗时 `45.037s`。
- 同一任务、同一基座下，现有 Turbo 4-step DualClock 为 `45.129s`，LightX2V 仅快 `0.20%`，属于实测打平，暂不能仅凭速度替换现有 Turbo。
- 20-step 同模型对比中，TE-Speed 为最快的非蒸馏方案：`85.285s`，比 native `155.563s` 减少 `45.2%`；Triple 为 `90.224s`，Spectrum 为 `105.321s`。
- 画面抽样中，LightX2V 在提示词场景转换后保持一个红雨衣主体；旧 Turbo 和 20-step 组多出现两个红雨衣主体。该观察来自同一 seed 的首/中/尾帧抽样，不能替代多 seed 主观/自动质量评测。
- 当前测试使用 `INT8` 基座，而 LightX2V 权重元数据声明其训练基座为 Comfy-Org MiniMax-H3 `BF16`。因此本报告证明的是“在现有 INT8 H3 lane 上可运行、速度如何”，不是官方 BF16 基座上的最终质量结论。

## 严格对比条件

所有 profile 固定以下条件：

- DiT：`minimax_h3_fl2va_int8_convrot.safetensors`
- Text encoder：`qwen3vl_32b_minimax_h3_int8_convrot.safetensors`
- Video VAE：`minimax_h3_video_vae_fp16.safetensors`
- Audio VAE：`minimax_h3_audio_vae_fp32.safetensors`
- 任务：单首帧 FL2VA I2V；同一参考图 `codex-smoke/te_speed_smoke_ref_20260804.png`
- Prompt、seed `20260813`、宽高 `608×352`、124 帧、24fps、原生音频输出完全相同
- 20-step 组统一使用 `res_multistep`；4-step 组分别使用现有 DualClock Turbo 和 LightX2V 官方训练 Euler + video/audio shift `6/3`

当前实际 Ref2VA/NVFP4 workflow 没有直接混入主表：它们使用不同 DiT、text encoder 或参考素材路由，混跑会失去“模型一致、任务一致”的比较意义。Spectrum 本地生产 workflow 文件缺失，本次只在隔离 benchmark 图中使用已安装且已通过 `/object_info` 确认存在的 `SpectrumApplyMiniMaxH3` 节点。

## 124 帧长时序实测

| Profile | 类型 | Steps | Wall time | 相对 native | 结果 |
|---|---:|---:|---:|---:|---|
| native | matched | 20 | 155.563s | — | 成功 |
| TE-Speed | matched | 20 | 85.285s | -45.2% | 成功 |
| Spectrum | matched | 20 | 105.321s | -32.3% | 成功 |
| Triple（SageAttention3 + SolAttn + EasyCache） | matched | 20 | 90.224s | -42.0% | 成功 |
| 现有 Turbo DualClock | distilled | 4 | 45.129s | -71.0%* | 成功 |
| LightX2V v1.0 | distilled | 4 | 45.037s | -71.0%* | 成功 |

`*` 4-step 与 20-step 不是同一采样轨迹，只表示产品级端到端用时，不表示 4-step 质量等于 20-step。

媒体核验：6 组均为 `608×352`、`124` 帧、`24/1`、H.264 视频 + `32kHz` 双声道 AAC，容器时长 `5.167s`；音频均有非零内容，没有检测到超过 0.5 秒、低于 -60dB 的整段静音。

## LightX2V artifact

- Repository：[`lightx2v/Minimax-h3-Turbo`](https://huggingface.co/lightx2v/Minimax-h3-Turbo)
- ComfyUI file：[`minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors`](https://huggingface.co/lightx2v/Minimax-h3-Turbo/blob/main/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors)
- SHA256：`c396a9a06f58399e9df9754b18299818d84a2ddd371724ba48fe4a41221437dc`
- LoRA alpha：`128`
- 官方配置：video shift `6`、audio shift `3`、4-step、guidance-free
- 官方实现说明：[`ModelTC/LightX2V`](https://github.com/ModelTC/LightX2V)

## 可复现入口与边界

- 基准脚本：[scripts/benchmark_minimax_h3_lightx2v.py](../scripts/benchmark_minimax_h3_lightx2v.py)
- 长时序结果目录：`/private/tmp/h3-lightx2v-benchmark-20260813-608x352-124/`
- 校正后的短 smoke 结果目录：`/private/tmp/h3-lightx2v-corrected-608x352/`
- 本次没有修改生产 workflow/config/meta/SQLite，也没有把 LightX2V 注册为默认 workflow；只把已校验 LoRA 放入 DGX H3 lane 的共享 LoRA 目录供 benchmark 使用。

下一步若要做生产切换前结论，应补一轮 BF16 基座的同矩阵 A/B，并使用多个 seed、至少 5-10 秒时长和盲评/时序一致性指标；在此之前建议保留现有 Turbo 作为默认 4-step 路径，LightX2V 作为实验 sibling。
