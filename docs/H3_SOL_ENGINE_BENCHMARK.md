# MiniMax-H3 Sol Engine 横向评测

## 边界

- 现有 `comfyui-h3.service` / `8193` 保留为 ComfyUI 基线。
- Sol Engine 测试时安装在 `/home/sjcta/software/Sol-Engine-H3`，使用独立 Python 环境和权重目录；
  2026-08-13 横评完成后该测试 lane 已整体移除，后续复测需重新执行安装脚本。
- 两个运行时不得同时驻留。运行 Sol 前必须确认 ComfyUI `/queue` 为空，再停止 `comfyui-h3.service`。
- 不把 Sol Engine 节点或依赖写入生产 ComfyUI v0.30 runtime。
- 清理前隔离目录占 103GiB（其中 weights 98GiB）；整体移除后 DGX 根盘可用空间从
  56GiB 回升到 158GiB，使用率从 99% 降到 95%。生产 ComfyUI 权重未删除。

## 固定版本

- Sol Engine: `NVlabs/Sana@5dd502af9938d924be206c332ad1e911b4a925a1`
- Diffusers MiniMax-H3 source: `abc5e9bf71fd38f53cd471bc3acaa84bc5ecbfdc`
- MiniMax-H3 configs/VAE: `MiniMaxAI/MiniMax-H3@939557dc319dd91227e30195a763f272ba7f8765`
- FP8 DiT: `Comfy-Org/MiniMax-H3@014cd40f7e177756c6b2473c0d93b1c89a790dd2`
- FP8 conditioner: `Qwen/Qwen3-VL-32B-Instruct-FP8@4bf2c2f39c37c0fede78bede4056e1f18cdf8109`
- ComfyUI FP8 conditioner conversion: `rzgar/qwen3-vl-32b-minimax-h3-fp8-comfyui@a6891eba58d399ec4b6c6bacc37365dd7c068d95`

Python 环境固定为 PyTorch `2.11.0+cu130`、torchvision `0.26.0+cu130`、Triton `3.6.0`、Transformers
`4.57.1`、PyAV `16.1.0`。该 Diffusers source commit 的声明依赖与 Transformers 4.57 对
`huggingface-hub` 的约束冲突，因此按上游 GB10 快照采用 source `--no-deps`，
显式固定 `huggingface-hub==0.36.2`；运行前必须通过实际 import smoke。

## 评测矩阵

`matched` 固定为 `832x480 / 124 frames / seed 0 / 20 steps`。三个
ComfyUI 档位和 Sol 使用同一个 `fl2va_pruned_fp8_scaled` DiT 文件；文本编码器
均为 FP8，但 Sol 使用 HF 分片格式，ComfyUI 使用固定 revision 的单文件转换版：

- 原生 ComfyUI FP8-scaled
- FP8-scaled + SageAttention + TE-Speed，强制 20 steps
- FP8-scaled + ComfyUI triple acceleration，20 steps
- Sol Engine 使用相同 prompt/seed/canvas/frames/20 steps，单独运行

安装结束会运行 `compare_fp8_encoders.py`，对两种封装中可匹配的语言模型张量
逐个检查 shape、dtype 和 `torch.equal`。只有公共张量全部逐字节一致时，报告才可
写“同 text encoder 权重”；否则只能写“同 FP8 量化等级”。

本次固定权重核验结果：

- 两边 DiT 是同一个文件，SHA256 均为
  `12944c1f7791637e7de12208aef04da82bd26b95271b1b47d817364315ade993`。
- Sol 的 HF FP8 encoder 有 1506 个张量，ComfyUI 单文件转换版有 1836 个张量；
  公共名称 902 个，其中 785 个 shape/dtype 相同、435 个逐字节相同。
- 因此本次只能称为“相同 DiT + 同 FP8-E4M3 量化等级的 text encoder”，不能称为
  端到端完全相同权重。这个转换差异是仍未消除的质量变量。

`product` 保留各产品档位：

- 原生 20 steps
- TE-Speed 30 steps
- triple acceleration 20 steps
- Turbo LoRA 4 steps
- Sol Engine 官方 full-opt 50 steps

`product` 是现状体验参考，不和 `matched` 混排。特别是当前线上
INT8 ConvRot + NVFP4/AWQ 与 Sol FP8 不是同一量化口径。

性能结果必须同时记录：冷启动、模型加载、请求 wall time、端到端时间、峰值统一内存和 swap。质量验收必须覆盖画面、运动、主体一致性、原生音频和 A/V 时长。

## 2026-08-13 GB10 实测

固定输入为官方 demo prompt，`832x480 / 124 frames / 24fps / seed 0 / 20 steps`。
下表比较模型已加载后的单请求耗时；ComfyUI 为提交到 history 完成的 wall time，Sol
为其 `request_s`。Sol 另有约 269-275 秒加载时间，因此不能把表内数字当冷启动总耗时。

| 运行档位 | 近似计算 | 热态请求 | 相对 Comfy Native | 峰值 |
| --- | --- | ---: | ---: | ---: |
| ComfyUI FP8 Native | 无 | 215.311s | 基线 | 进程 VmHWM 约 50.1GiB |
| ComfyUI FP8 TE-Speed | TE-Speed | 125.303s | 快 41.8% | 同一隔离实例 |
| ComfyUI FP8 Triple | SageAttention3 + Sol-Attn + EasyCache 0.3 | 140.267s | 快 34.9% | 同一隔离实例 |
| Sol GB10 kernel | 无损 kernel fusion | 229.259s | 慢 6.5% | 73,676MiB |
| Sol GB10 cache | FirstBlockCache 0.08 | 152.559s | 快 29.1% | 74,161MiB |

结论：在本机 GB10 和这一个固定 prompt 上，Sol 的无损 kernel 档没有超过 ComfyUI
Native；Sol cache 明显加速，但仍比 ComfyUI TE-Speed 慢 21.7%（TE-Speed 相对 Sol
cache 少用 17.9% 时间）。这是单 prompt、单次热态测量，不外推为 p50/p95 或普遍质量结论。

Sol 官方 `gb10_fullopt` 在同规格 20 steps 下运行到最后一个循环时稳定触发
`ValueError: sink_tokens must be in [0, T]`，没有生成有效结果，因此不进入排名。不能把
steps 改为 21 来绕过后再与 20-step ComfyUI 混排。

五份成功输出均通过媒体 smoke：`832x480`、24fps、约 5.17 秒、H.264 视频和
32kHz 双声道 AAC，音轨非静音；首/中/末三点抽帧均非黑屏，主体和场景语义一致。
这只证明输出完整和没有显著崩坏，不等价于人工盲评、VBench 或逐帧质量等价。

## 本地生成 ComfyUI API prompt

```bash
python3 scripts/benchmark_minimax_h3.py \
  --suite matched \
  --prompt-file /path/to/prompt.json \
  --output-dir /tmp/h3-benchmark \
  --dry-run
```

移除 `--dry-run` 后，脚本会在每个任务前检查 `/queue`，串行提交，并保存 workflow、history、输出文件和 `REPORT.md`。
ComfyUI 小规格加载/解码 smoke 可显式传
`--width 448 --height 256 --frames 22 --steps 2`。Sol Modular Pipeline 强制最短 5 秒，
其 smoke 必须至少使用 `--set H3_NUM_FRAMES=124`；两者都只验证兼容性，不进入性能排名。

## DGX 安装与运行

```bash
bash deploy/sol-engine-h3/setup_gb10.sh
# 先检查 A/H3/LTX25 队列；Sol 需要独占统一内存。
systemctl --user stop comfyui-a.service comfyui-h3.service
bash deploy/sol-engine-h3/run_comfy_fp8_control.sh
# 另一个终端访问临时 8195 并运行 matched suite；完成后 Ctrl-C 并确认 8195 消失。
bash deploy/sol-engine-h3/run_gb10.sh gb10_fullopt \
  --set H3_PROMPT_FILE=/path/to/prompt.json \
  --set H3_STEPS=20
systemctl --user start comfyui-a.service comfyui-h3.service
```

若任一相关 `/queue` 中存在 running 或 pending prompt，禁止停止服务。测试结束必须同时
验证 systemd active、8190/8193 listener、两边 `/queue` 和 H3 `/object_info`，不能只看
进程状态。本次恢复后两边队列为空，H3 `/object_info` 返回 1099 个节点，其中包含
`TESpeedMiniMaxH3`、`MiniMaxH3MemoryEfficientSageAttentionPatch` 等 H3 节点。
