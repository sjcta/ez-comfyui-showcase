# DGX MiniMax-H3 无审查文本编码器替换实施方案

> 目标：在不破坏现有 `MiniMaxH3ReferenceToVideo` 视频管线的前提下，把 H3 lane 的
> 文本/视觉编码器从官方 `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` 换成
> `ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot` 的 INT8 ConvRot 去审查版。
>
> 决策（已确认）：**INT8 ConvRot**（不用 BF16）、**不要 50–63 尾巴**（不用 Prompt Enhancer）、
> **探针优先**（先兼容性探测，再决定最小替换还是新建接线）。

---

## 0. 前置事实（来自代码与文档核实）

| 项 | 现状 |
|---|---|
| H3 lane 运行时 | ComfyUI `v0.30.0`，commit `b1693ecba9f5b65f8c80ab36b195ab963ec92413`，端口 `8193` |
| 系统服务 | `comfyui-h3.service`（`deploy/dgx-comfyui-v030/`），`MemoryHigh=100G` / `MemoryMax=115G` |
| 当前文本编码器 | `text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`（15.69GiB，NVFP4-AWQ），`CLIPLoader type="minimax"` |
| 当前工作流 | `i2v_minimax_h3_int8_nvfp4.json` + `i2v_minimax_h3_te_speed_int8_nvfp4.json`（同一编码器） |
| 参考图源 | `Comfy-Org/MiniMax-H3@0543966fbdce5ba05709a8f2031c94bdba629b4a` |
| 契约验证脚本 | `scripts/validate_comfyui_workflow_contract.py`（对 `/object_info` 校验节点与必填输入） |
| 注册机制 | `data/wf_configs/*.json`（前端字段）+ `data/wf_meta.json`（元数据，已迁移 SQLite） |
| 现有测试 | `tests/test_minimax_h3_dimensions.py` 等 |

> 注意：页面模型 README 验证用的是 `comfy-kitchen==0.2.26` + `comfy-aimdo==0.4.11`，
> 且说明“放置到 `text_encoders/H3/` 子目录”。这两点当前 H3 lane 是否具备，正是探针阶段要查的。

---

## 1. 目标模型清单（来自页面 README）

只引入一个文件，其他两个（BF16、尾巴）不下载。

| 文件 | 大小 | SHA-256 | 用途 |
|---|---|---:|---|---|
| `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors` | 26,363,476,151 B（24.55 GiB） | `d84547412144b7c50a6ec77437a889b869d3ace88da77ef1775d3d2a4901c192` | 0–49 层 H3 条件编码器（INT8 ConvRot） |

源仓库：`ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot`（分支 `main`）。
上游基座：`llmfan46/Qwen3-VL-32B-Instruct-ultra-uncensored-heretic@c44b949b30d111666a5ed9851c5cd633ed39b070`
（Heretic v1.2.0 ARA 去审查，拒答率 4/100，MMLU 79.87%）。

---

## 2. Phase 0：兼容性探针（先做，1 个下午）

探针目的：回答“现有 `MiniMaxH3ReferenceToVideo` 节点能否直接吃 H3 0–49 层 CLIP”，以及
“运行时是否具备加载 INT8 ConvRot 所需依赖”。探针全程不触碰生产配置，风险为零。

### P0.1 下载并校验 INT8 模型

参照 `deploy/dgx-comfyui-v030/download_minimax_h3.py` 的模式写一个下载脚本（放
`deploy/dgx-comfyui-v030/download_uncensored_te.py`）：

```bash
cd /home/sjcta/software/ComfyUI-Project
HF_HUB_DISABLE_XET=1 $base/venv/bin/python download_uncensored_te.py
```

要点：
- `hf_hub_download(repo_id="ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot",
  filename="qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors", revision="main")`
- 落盘到 `ComfyUI/models/text_encoders/`，先按 README 建议放 `text_encoders/H3/` 子目录，
  同时确认 `ComfyUI-v030-runtime/extra_model_paths.yaml` 是否递归扫描该子目录（P0.2 一起查）。
- 安装后必须比对 size 与 SHA-256（脚本内断言），不通过则失败并保留 `.installing` 文件。

### P0.2 检查运行时依赖

```bash
$base/venv/bin/python -m pip list 2>/dev/null | grep -iE "comfy-kitchen|comfy-aimdo"
```

- 有 `comfy-kitchen` / `comfy-aimdo` → 走路径 A 的概率大幅上升（INT8 ConvRot 反量化依赖它们）。
- 没有 → 记录缺失版本，路径 A 或 B 都需先补依赖，或确认 NVFP4 的加载路径不依赖它们。

同时检查 `extra_model_paths.yaml` 里 `text_encoders` 是否包含 `H3` 子目录、以及模型目录扫描策略。

### P0.3 探测 CLIPLoader 的 type 选项

```bash
curl -s http://10.10.10.75:8193/object_info/CLIPLoader | python3 -m json.tool
```

- `type` 的合法值里是否出现 `h3` 或 `minimax` 之外的 H3 类型。若页面 README 的“H3-compatible
  text-encoder type”依赖 `comfy-kitchen` 注册，此项能直接暴露。
- 同时看 `clip_name` 的选项列表是否已包含新下载的文件名（验证 P0.1 的目录扫描成功）。

### P0.4 探测 MiniMaxH3ReferenceToVideo 的 clip 输入要求

```bash
curl -s http://10.10.10.75:8193/object_info/MiniMaxH3ReferenceToVideo | python3 -m json.tool
```

- 确认 `clip` 输入是普通 CLIP 类型（则任何兼容 CLIP 都能接，路径 A 可行），
  还是要求特定 `MINIMAX_CLIP` / 完整模型（则只能路径 B）。
- 顺带确认 `ref_images.ref_image_N`、`width/height/length` 等必填输入与当前 `wf_configs` 一致。

### P0.5 判定树

| 探针结果 | 结论 |
|---|---|
| P0.2 有 comfy-kitchen，P0.3 有 h3 type，P0.4 的 clip 是通用 CLIP | **路径 A**：最小替换，只换 `clip_name` + `type` |
| P0.4 的 clip 要求特定类型，或加载 INT8 ConvRot 缺依赖 | **路径 B**：新建 H3 接线（`H3Guide` 等），补依赖 |
| 探针显示当前 v0.30 无法加载 INT8 ConvRot | 回退选项：改用 BF16 版（需先评估内存），或放弃本次替换 |

> 任何失败都只影响探针，不改生产 workflow，无回滚负担。

---

## 3. 路径 A：最小替换（探针若支持，推荐路径）

### A.1 新建 workflow（不覆盖现有）

复制 `i2v_minimax_h3_int8_nvfp4.json` 为 `i2v_minimax_h3_uncensored_int8_convrot.json`，
只改节点 2：

```json
"2": {
  "inputs": {
    "clip_name": "H3/qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors",
    "type": "h3",
    "device": "default"
  },
  "class_type": "CLIPLoader",
  "_meta": { "title": "Qwen3-VL 32B 无审查 H3 文本编码器" }
}
```

> `clip_name` 的前缀 `H3/` 与 `type` 的具体值以 P0.3 探测到的实际选项为准。
> 其余节点（diffusion、双 VAE、`MiniMaxH3ReferenceToVideo`、采样链、输出）全部保持不变。

### A.2 注册前端配置

复制 `data/wf_configs/i2v_minimax_h3_int8_nvfp4.json` 为
`i2v_minimax_h3_uncensored_int8_convrot.json`，同步修改：

- 隐藏字段 `2::clip_name` 的 `value` → `H3/qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors`
- 隐藏字段 `2::type` 的 `value` → 探针确认的 h3 类型
- 节点 1/2 的 `label`（INT8 ConvRot 扩散模型不变；文本编码器 label 加“无审查”）
- `43::filename_prefix` 建议改为 `video/MiniMax_H3_Uncensored_INT8_ConvRot`

### A.3 注册元数据

在 `data/wf_meta.json` 增加一条（启动时 `_migrate_wf_meta_json_to_db` 会同步进 SQLite，
与现有 H3 两条保持一致的结构）：

```json
"i2v_minimax_h3_uncensored_int8_convrot.json": {
  "name": "MiniMax-H3 多参考图生视频 · 无审查编码器（INT8 ConvRot）",
  "tags": ["图生视频", "视频", "MiniMax H3", "原生音频", "无审查"],
  "owner_id": "1ec621fd",
  "shared": true,
  "source": "ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot（0-49 层 INT8 ConvRot 条件编码器）+ Comfy-Org MiniMax-H3 Ref2VA 官方模型",
  "source_path": "/Users/ai/projects/ez-comfyui-showcase/data/workflows/DGX Spark/i2v_minimax_h3_uncensored_int8_convrot.json",
  "sort_order": -2,
  "is_new": true
}
```

### A.4 契约验证

```bash
python scripts/validate_comfyui_workflow_contract.py \
  http://10.10.10.75:8193 \
  "data/workflows/DGX Spark/i2v_minimax_h3_uncensored_int8_convrot.json"
```

通过标准：无 missing node / missing required input / invalid option。特别是 `clip_name`
必须出现在 `/object_info` 的选项里（否则说明目录扫描或命名不对）。

### A.5 冒烟测试

沿用已记录的 smoke 模式（`608x352`、`39` 帧、`20` steps）：

1. 通过 `/api/generate` 提交新 workflow（或直接 ComfyUI `/prompt`）。
2. 断言输出：H.264 24fps + 32kHz stereo AAC MP4，时长约 `1.625s`。
3. 对比同 seed 下官方编码器与新编码器的输出是否均为有限值、视频可播放。
4. 记录 H3 cgroup 峰值（参考：官方版 smoke 峰值 `42,637,164,544 B`，INT8 编码器应显著更低）。
5. 关注系统 `MemAvailable` 是否明显好于官方版（官方版最低约 5.2GiB）。

---

## 4. 路径 B：新建 H3 接线（探针若不支持 A）

仅在探针判定现有节点吃不下 0–49 层 CLIP 时启用。原则：**保留现有视频后半段不动，
只换编码段**。

### B.1 补齐运行时依赖

按页面 README 在 H3 lane 的 `ComfyUI-v030-runtime/python-overlay` 安装：
`comfy-kitchen==0.2.26`、`comfy-aimdo==0.4.11`（注意当前 PyTorch 为 cu128，
README 注明这些版本推荐 CUDA 13.0+，需实测降级路径是否可用）。

### B.2 改造节点拓扑

将节点 2 之后的编码段替换为：

```
CLIPLoader(type=h3, clip_name=H3/…uncensored…int8_convrot.safetensors)
  → H3Guide(clip=…)          ← 页面 README 的标准 H3 条件入口
  → MiniMaxH3ReferenceToVideo(clip=H3Guide 输出, …)  ← 后半段复用现有
```

不启用 `H3PromptEnhancer`（决策：不要尾巴）。若 `H3Guide` 节点在 `/object_info` 缺失，
则需先确认它来自哪个 custom node 包并安装，再跑契约验证。

### B.3 注册 + 验证 + 冒烟

同 A.2–A.5。另需同步更新 `modules/director/adapters/minimax_h3.py` 的 `capabilities()`：
`native_nodes` 增加 `H3Guide`（若走 H3 类型），并保持 `prompt_enhancer: False` 不变。

---

## 5. 测试与回归

- 扩展现有 `tests/test_minimax_h3_dimensions.py`：把新 workflow 文件名加入 `WORKFLOWS`
  元组，确保尺寸/质量档位同步、`multi_reference_images` 0–5 张等断言对新文件同样成立。
- 新增轻量测试（可并入该文件）：断言新 `wf_configs` 的隐藏字段 `2::clip_name` /
  `2::type` 指向无审查文件与 h3 类型，防止前端提交错误默认值。
- 全量跑 `tests/`（重点是 `test_minimax_h3_dimensions.py`、`test_multi_reference_workflow.py`、
  `test_minimax_h3_te_speed_workflow.py`）。
- 旧 workflow `i2v_minimax_h3_int8_nvfp4.json` 与 TE-Speed 版保持原样，不回归。

---

## 6. 回滚方案

| 层级 | 操作 |
|---|---|
| 配置 | 从 `wf_meta.json` / SQLite 删除新条目，恢复 `wf_configs` |
| 模型 | 从 `text_encoders/H3/` 删除新文件（保留下载脚本以便重试） |
| 服务 | `systemctl --user restart comfyui-h3.service` 后重跑官方契约验证确认无回归 |
| 极端情况 | `systemctl --user stop comfyui-h3.service` 不启用，H3 服务按需恢复 |

探针阶段本身不改任何生产文件，无需回滚。

---

## 7. 风险与注意

1. **INT8 ConvRot 加载依赖未知**：这是最大不确定性，探针 P0.2/P0.3 必须先于一切落地。
2. **`text_encoders/H3/` 子目录扫描**：若不扫描，`clip_name` 选项里看不到文件，需调整
   `extra_model_paths.yaml` 或改放平级目录。
3. **内存**：INT8 编码器 24.55GiB（官方 NVFP4 15.69GiB），更大，但远小于 BF16 的 48GiB。
   仍须遵守“H3 独占，不与大型 ComfyUI 并发”的既有资源策略。
4. **去审查不等于无安全边界**：源模型拒答率 4/100，可能影响内容合规；发布新卡片时应按
   现有 NSFW 策略评估，并把 `is_new` badge 与排序处理好。
5. **CUDA 13 依赖**：README 的 comfy-kitchen 推荐 CUDA 13.0+，当前 cu128 用 fallback 也能
   跑通（作者已在 RTX 5090 + cu128 验证过编码），但要做一次实测确认。
6. **版本纪律**：所有下载文件走 size+SHA-256 校验，落地模式照抄 `download_minimax_h3.py`。
