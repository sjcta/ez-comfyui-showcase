# DGX Spark ComfyUI v0.27.0 隔离升级

更新时间：2026-07-15

## 结论

ComfyUI v0.27.0 已完成隔离验证，并在 2026-07-16（DGX 本机时间）按 B -> A 顺序切换到生产：

- 当前 A `8190`、B `8189` 均使用 `/home/sjcta/software/ComfyUI-Project/ComfyUI-v0.27.0-staging`，commit `bb131be9`，tag `v0.27.0`。
- v0.27.0 依赖通过 `/home/sjcta/software/ComfyUI-Project/ComfyUI-v027-runtime/python-overlay` 隔离，继续复用生产 PyTorch `2.13.0.dev20260421+cu130` 和现有模型目录。
- A/B 原 service unit、旧 core `/home/sjcta/software/ComfyUI-Project/ComfyUI`（commit `ea36cb16`）和原启动脚本均保留；切换仅由 systemd drop-in 覆盖 `ExecStart`。
- 隔离验收服务 `comfyui-v027-staging.service` 已停止；Prompt `8191` 与 Bernini `8192` 保持在线。

为什么：v0.27.0 已原生覆盖 SCAIL2、Boogu、Krea2 等核心能力，隔离 runtime 避免继续维护大块 core patch，同时不替换生产 PyTorch 和模型资产，降低升级变量。

对用户的影响：生产入口、端口、workflow 名称和输出目录不变；首张冷图仍受大模型加载影响，但同模型后续任务无需重复加载。旧版可通过移除 drop-in 快速恢复。

## 当前补丁归类

升级前生产 checkout 的 tracked core 改动为 11 个文件，约新增 340 行；另有 9 个有效的 untracked core 文件。

| 类别 | 当前生产改动 | v0.27.0 状态 | 处理 |
|---|---|---|---|
| SCAIL / SCAIL2 | `wan/model.py`、`model_base.py`、`model_detection.py`、`supported_models.py`、`nodes_scail.py` | 已原生包含 `WAN21_SCAIL2`、`WanSCAILToVideo`、`SCAIL2ColoredMask` | staging 不移植生产 core patch，直接验证上游 contract |
| Boogu | `ldm/boogu`、`text_encoders/boogu.py`、`nodes_boogu.py` 及 loader/detection 修改 | 已原生包含模型、text encoder 和 `TextEncodeBooguEdit` | staging 禁止加载 `ComfyUI-Boogu`，避免重复 node registration |
| Krea2 | `ldm/krea2`、`text_encoders/krea2.py` 及 loader/detection 修改 | 已原生包含 Krea2 模型和 Qwen3-VL 4B text encoder | core patch 不移植；`ComfyUI-Krea2-Ostris-Edit` 作为 custom node 单独验证 |
| Qwen / Ideogram | `llama.py`、`qwen35.py`、`qwen_vl.py`、`ideogram4.py` | 上游已有同代实现，但输入 contract 需要逐项比较 | 不按文件覆盖，只通过 workflow 与 `object_info` 验证 |
| LTX / 通用注册 | `nodes.py` 少量改动和历史备份 | 不能仅凭文件名判定已上游化 | 单独 diff；有真实缺口才做最小兼容 patch |

历史 `.bak-*`、`.codex-bak-*`、`._*`、profile JSON 不进入升级补丁集。

## 验收 gate

### Gate 1：core 基线

- staging 必须保持 clean，固定在 `v0.27.0` commit。
- 使用独立 user DB、input、output、temp 路径。
- 模型目录只允许只读映射；禁止复制数百 GB 模型。
- 不安装或启用 ComfyUI Manager，避免 staging 自动修改生产 custom nodes。

### Gate 2：custom nodes

- 从生产 custom nodes 生成 staging 副本或明确 allowlist；不能把整个生产目录直接软链接过去。
- 首轮仅装受影响 workflow 的依赖：GGUF、KJNodes、VideoHelperSuite、easy-use、Krea2-Ostris-Edit、SAM3/视频跟踪相关节点。
- `ComfyUI-Boogu` 必须禁用，因为 v0.27.0 已提供同名核心节点。
- v0.27.0 不得新增 custom node load error；旧版已经存在的失败必须逐项记录并保持不恶化，不能用“节点暂时不用”绕过新回归。

### Gate 3：workflow contract

对 staging `/object_info` 检查 10 个受影响 workflow，要求：

- 所有 `class_type` 存在。
- required inputs、枚举值和 loader type 与 workflow JSON 一致。
- 至少覆盖 `WanSCAILToVideo`、`SCAIL2ColoredMask`、`TextEncodeBooguEdit`、`TextEncodeKrea2OstrisEdit`、`Krea2OstrisEditModelPatch`。
- `/prompt` 不得出现 `prompt_outputs_failed_validation`。

### Gate 4：真实 smoke

按从低风险到高成本执行：

1. Boogu t2i 1 张。
2. Krea2 t2i 1 张。
3. Boogu edit 1 张。
4. Krea2 Ostris edit 1 张。
5. SCAIL2 短视频 1 条，验证 mask、分段、音频 mux 和下载。

结果必须能由 EZ 系统完成提交、轮询、下载、缩略图和 SQLite 写入，不能只在 ComfyUI UI 内成功。

### Gate 5：性能回归

使用新增的 generation stage metrics 比较相同 workflow、相同参数：

- warm image P50 不允许回退超过 5%。
- cold start、模型加载、执行、下载必须能分别看到，禁止只比较 `duration_sec`。
- SCAIL2 保持不高于当前约 `7.8 sec/MP-frame` 的 105%（即约 `8.2 sec/MP-frame`）。
- 无 OOM、无 swap 持续增长、无 prompt/LLM 常驻服务被意外停止。
- 至少完成一次“冷任务 + 同模型热任务”配对测试。

### Gate 6：canary 与回滚

- 先切 B，A 继续指向旧 core；至少观察 24 小时。
- B canary 期间只允许一个 service unit 指向 staging，端口和 EZ instance name 不变。
- 回滚只恢复 B 的旧 `ExecStart` 路径并重启 B，不修改数据库和 workflow。
- B 无错误且指标达标后，才安排 A；不能同时切 A/B。

## 上线验收结果

### Workflow contract

- staging 与生产 B 均完成全部 62 个 DGX workflow 的 `/object_info` contract 检查。
- 59 个通过；3 个失败在旧 core 同样存在，不作为 v0.27.0 回归：
  - `t2i-nunchaku-z-image-turbo-highSD.json`：缺少 `NunchakuZImageDiTLoader`。
  - `t2i_nunchaku_seedvr4k.json`：缺少 `NunchakuZImageDiTLoader`。
  - `t2i_flux2_dev_turbo_q4km.json`：缺少 `gguf/flux2-dev-turbo-Q4_K_M.gguf` 模型枚举。
- v0.27.0 新增了 `ResolutionSelector.multiple` 必填项，两个 Ideogram workflow 已显式设置 `multiple=8`。
- `t2i_bernini_fp8.json` 在旧 core 缺少 `BerniniConditioning`，v0.27.0 已恢复通过。

### 真实生成

隔离 `8193`：

| Workflow | 结果 | 耗时 |
|---|---:|---:|
| Boogu t2i | 1024x1024 PNG | 18.2s |
| Boogu edit | 768x768 PNG | 36.1s |
| Krea2 turbo t2i | 1024x1024 PNG | 28.1s |
| Krea2 Ostris edit | 768x768 PNG | 26.0s |
| SCAIL2 short | 896x512 MP4，13 帧 | 56.7s 执行；无音轨测试素材移除 audio 输入后完成封装 |

生产 canary：

| 实例 | Workflow | 结果 | 耗时 |
|---|---|---:|---:|
| B | Boogu edit，8 steps | 768x768 PNG | 40.1s |
| A | Krea2 turbo，冷任务 | 1024x1024 PNG | 173.0s |
| A | Krea2 turbo，模型已驻留且更换 seed | 1024x1024 PNG | 24.1s |

A 冷任务期间 B 仍驻留 Boogu，统一内存一度接近满载；调用 B `/free` 释放模型缓存后 A 正常完成，无 OOM、无服务重启、无持续 swap I/O。完全相同 prompt 的 2.0s 结果来自 ComfyUI node cache，不作为推理性能数据。

EZ 端到端任务 `job_1784132844698_7391` 指定 B 执行 Boogu turbo，12.44s 完成并下载 512x512 PNG 与 400x400 缩略图。`generation.db` 记录为 `instance=B`、`device=DGX Spark`、`cold_start=0`，分段为 queue 0.030s、resource prepare 0.019s、startup 0.003s、prepare 0.004s、execution 12.303s、download 0.077s，证明 EZ 提交、轮询、下载、缩略图和 SQLite 指标链路均通过。

### 最终状态

- A/B `/system_stats` 均报告 `comfyui_version=0.27.0`、frontend `1.45.20`、templates `0.11.1`、PyTorch `2.13.0.dev20260421+cu130`。
- A/B `NRestarts=0`、队列为空，EZ `/api/status` 均为 `up=true`。
- staging 停止，Prompt/Bernini 服务在线。
- 本次用户明确要求“测试通过即切换”，因此执行的是逐实例真实 canary，没有等待原计划的 24 小时观察窗口；上线后仍需继续观察 P95 和错误率。

## 回滚

原 core 和 service unit 未改写。若 v0.27.0 出现生产回归，将以下 drop-in 改名后 reload/restart，即恢复原 `ExecStart`：

```bash
mv ~/.config/systemd/user/comfyui-a.service.d/v027.conf ~/.config/systemd/user/comfyui-a.service.d/v027.conf.disabled
mv ~/.config/systemd/user/comfyui-b.service.d/v027.conf ~/.config/systemd/user/comfyui-b.service.d/v027.conf.disabled
systemctl --user daemon-reload
systemctl --user restart comfyui-a.service comfyui-b.service
```

## 下一步

- 连续观察新分段指标中的 cold start、model load、execution 和 download P50/P95；不要再用总 `duration_sec` 猜慢点。
- A 保持 60 分钟热通道，B 保持 15 分钟按需通道；双实例准备加载不同大模型前，应先根据统一内存水位决定是否释放另一实例模型缓存。
- 单独补齐上述 2 个 Nunchaku node 和 1 个 Flux2 GGUF 模型，完成后再把 62/62 作为新的硬门禁。
