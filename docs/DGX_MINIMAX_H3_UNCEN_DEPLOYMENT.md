# DGX Spark MiniMax-H3 Uncen Deployment

无审查（uncensored）变体。它只替换 MiniMax-H3 的**文本编码器**，扩散模型、
视频 VAE、音频 VAE、采样与输出契约全部沿用
`docs/DGX_MINIMAX_H3_DEPLOYMENT.md` 已验证的官方链路。

> 状态：工作流与部署脚本已就绪，**尚未在 H3 实例上完成实机验证**。首次使用前
> 必须走完本文「上线验证」一节。

## 与基线的唯一差异

| 项 | 基线 | Uncen |
|---|---|---|
| 文本编码器 | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`（NVFP4/AWQ，14.61 GiB） | `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors`（INT8 ConvRot，24.55 GiB） |
| 扩散模型 | `minimax_h3_ref2va_int8_convrot.safetensors` | 同左 |
| 视频 / 音频 VAE | `minimax_h3_video_vae_fp16` / `minimax_h3_audio_vae_fp32` | 同左 |
| CLIPLoader `type` | `minimax` | `minimax` |
| 节点图 | UNETLoader → BasicGuider/BasicScheduler → SamplerCustomAdvanced → VAEDecode + VAEDecodeAudio → CreateVideo → SaveVideo | 同左 |

上游编码器由 `llmfan46/Qwen3-VL-32B-Instruct-ultra-uncensored-heretic` 构建，
保留 Qwen3-VL embedding、语言层 0–49 与完整 vision tower，刻意去掉 50–63 层、
final norm 与 LM head —— 这正是 H3 conditioning 所需的形状。Heretic v1.2.0 的
ARA 编辑作用在语言层 31–40 的 `attn.o_proj`，完全落在保留区间内，因此去审查
效果在该 checkpoint 中生效。上游报告：拒答 4/100（原版 99/100）、
KL 散度 0.0421、PIQA 92.87%、MMLU 79.87%。

## 工作流

| 文件 | 说明 | sort_order |
|---|---|---:|
| `data/workflows/DGX Spark/i2v_minimax_h3_uncen_int8_convrot.json` | Uncen 基线 | `-5` |
| `data/workflows/DGX Spark/i2v_minimax_h3_uncen_te_speed_int8_convrot.json` | Uncen + TE-Speed 缓存加速 | `-6` |

两者的表单配置在 `data/wf_configs/` 下同名文件中，字段布局与官方版一致，仅提示词
控件多一条合规提醒。工作流名包含 `minimax_h3`，`modules/instance_picker.py` 会
按既有规则严格路由到 `H3` 实例；`app.py` 的 `_sync_minimax_h3_dimensions` 按
`MiniMaxH3.*ToVideo` 类名匹配，分辨率吸附自动生效；两个文件名已加入
`modules/multi_reference_workflow.py` 的 `MINIMAX_H3_MULTI_REFERENCE_WORKFLOWS`，
支持最多 5 张参考图与可选参考视频 / 音频。

TE-Speed 变体依赖 `TESpeedMiniMaxH3` 自定义节点，并随隔离 H3 service 的
`--use-sage-attention` 全局后端运行，形成 SageAttention + TE-Speed 组合。前置条件
与基线 TE-Speed 完全相同，见 `docs/DGX_MINIMAX_H3_DEPLOYMENT.md`「TE-Speed
accelerated sibling」。

### 时长与音频控制
与官方版完全一致：UI 用「视频时长」秒数输入（5/10/15/自定义）自动换算为
`17k+5` 对齐帧数（官方 24fps）；「音频」控件可选 原生音频 / 仅环境音（无配乐）/
静音，后两者会向提示词注入官方结构化标记 `non_diegetic_music: N/A`（静音再叠加
`overall_soundscape: N/A`）。详见官方部署文档「Duration & audio control」。

## 模型契约

仓库：`ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot`，
revision `7ebbe3dcf9bc1cc2c1d08c344bd4390a6c7d261c`。

| 文件 | 字节 | SHA256 |
|---|---:|---|
| `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors` | 26,363,476,151 | `d84547412144b7c50a6ec77437a889b869d3ace88da77ef1775d3d2a4901c192` |
| `qwen3vl_32b_h3_ultra_uncensored_heretic_bf16.safetensors`（可选） | 51,506,295,440 | `bbcd92a732e911cfafd86960e0e26aacc6efe949e02f16a9641f201c62984860` |
| `qwen3vl_32b_h3_generation_tail_50_63_int8_convrot.safetensors`（可选） | 7,609,128,707 | `b5bb9bb8dc87cf11cbee241a2d95d6d42fe52cf695ed26c093ac321f31160b20` |

安装：

```bash
python deploy/dgx-comfyui-v030/download_minimax_h3_uncen_te.py
# 或
python deploy/dgx-comfyui-v030/download_minimax_h3_uncen_te.py --variant bf16
python deploy/dgx-comfyui-v030/download_minimax_h3_uncen_te.py --with-tail
```

脚本钉住 revision，先校验字节数与 SHA256 再原子安装到
`ComfyUI/models/text_encoders/`，与现有 MiniMax-H3 契约保持扁平目录。上游模型卡
建议放在 `text_encoders/H3/` 子目录；若改用子目录，工作流节点 `2` 的 `clip_name`
必须同步改成 `H3/qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors`。
本部署选择扁平目录，因为 H3 实例的 CLIPLoader 选项已按扁平路径验证过。

## 资源策略（重点）

模型文件合计从 `51.72 GiB` 上升到 `61.67 GiB`，文本编码器单项 **+9.94 GiB**。

基线记录的 H3 systemd cgroup 峰值是 `39.71 GiB`（`608x352`、39 帧、20 步的技术
冒烟），当时系统 `MemAvailable` 最低只剩约 `5.2 GiB`。直接叠加约 10 GiB 会击穿
这个余量。因此 Uncen 首跑必须：

1. 先释放两个 llama server 与 Voice Character worker 等常驻 GPU 服务；
2. 确认 `MemAvailable` 至少有 `20 GiB` 以上再入队；
3. 全程独占，不与任何其他大型生成任务并发；
4. 从缩水档位（`608x352`、39 帧、20 步）起步，逐步放大到默认
   `864x480x124`。

BF16 编码器合计约 `85.08 GiB`，在 128 GB 统一内存上留给运行时的余量过窄，
不建议在当前 DGX Spark 配置上使用。

## 兼容性风险（首跑前务必确认）

1. **CLIPLoader 是否支持 INT8 ConvRot 文本编码器。** 现有 H3 实例已经在跑
   INT8 ConvRot 的**扩散模型**，但官方文本编码器是 NVFP4/AWQ。ConvRot 反量化
   在 CLIP 加载路径上是否可用，必须实机确认。
2. **运行时版本差异。** 上游在 ComfyUI `14b05228…` + `comfy-kitchen==0.2.26` +
   `comfy-aimdo==0.4.11` + PyTorch 2.8.0/cu128 上验证；EZ 的 H3 实例是官方
   `v0.30.0`（`b1693ecba9f5b65f8c80ab36b195ab963ec92413`）。若加载失败，优先
   检查 `comfy-kitchen` 是否随 v0.30 一起安装、版本是否达标。
3. 若 1 或 2 不满足，回退顺序为：改用 BF16 编码器（需先解决内存余量）→ 升级
   v0.30 运行时的 `comfy-kitchen` → 放弃 uncen 编码器，退回官方 NVFP4 工作流。

## 上线验证

```bash
python scripts/validate_comfyui_workflow_contract.py \
  http://10.10.10.75:8193 \
  "data/workflows/DGX Spark/i2v_minimax_h3_uncen_int8_convrot.json"
```

live `/object_info` 必须包含：

- `MiniMaxH3ReferenceToVideo`、`VAEDecodeAudio`、`CreateVideo`、`SaveVideo`；
- TE-Speed 变体额外需要 `TESpeedMiniMaxH3`；
- CLIPLoader 的 `clip_name` 选项里出现
  `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors`。

契约通过后，跑一次缩水冒烟（`608x352`、39 帧、20 步），确认：

- conditioning 输出有限且形状为 `(1, N, 5120)`（与官方编码器同维）；
- 输出 MP4 为 H.264 + 32 kHz 立体声 AAC；
- 记录 cgroup 峰值内存，回填本文。

## 可选：H3 Prompt Enhancer / 独立文本生成

上游还提供 50–63 层的 generation tail，可配合
`ethanfel/ComfyUI-H3-Qwen3VL-TextGen` 做本地提示词增强或图文问答。这不是本次
工作流的一部分：它需要额外的自定义节点包，且会在生成期间临时再占用约 7 GiB。
若要启用，用 `--with-tail` 下载 tail，把仓库链接到
`ComfyUI-v0.30.0-staging/custom_nodes`，再在独立工作流里接
**H3 Qwen VL Generation Tail Loader** → **H3 Qwen VL Generate Text**。

## 合规提醒

去审查（abliteration）降低拒答率，但不保证移除全部安全行为，也可能损伤模型
质量。该链路仅供内部技术评估，产出内容的合规责任由使用方承担。

## 回滚

删除 `data/wf_meta.json` 中两条 `i2v_minimax_h3_uncen_*` 记录即可从前端下架；
模型文件与官方 MiniMax-H3 契约互不影响，删除
`text_encoders/qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors`
不会影响基线工作流。
