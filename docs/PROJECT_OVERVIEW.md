# EZ ComfyUI Showcase — 项目介绍（项目经理版）

> 项目快照：2026-08-07
>
> 当前工作区版本：`v4.9.0`（以根目录 `VERSION` 为准）
>
> 本文用于快速理解项目定位、产品边界、当前能力、技术架构、验收证据和下一步决策，不替代开发规格或部署手册。

## 1. 一页结论

EZ ComfyUI Showcase 不是一个单独的 AI 模型，也不是 ComfyUI 原生界面的换皮。它是一个面向创作者和小团队的**生成任务控制平台**：把多个 ComfyUI workflow、提示词智能工具、GPU 资源调度、任务追踪和作品历史，封装成一个统一的 Web 产品。

项目真正解决的问题是：用户不需要理解节点图、模型文件、实例端口、远程上传和队列恢复，也能完成“选择能力 → 准备素材 → 生成 → 查看结果 → 复用”的完整流程。

当前判断：

- 核心平台已经具备可运行的产品形态，主线是本地/远程 ComfyUI 的统一管理与生成。
- 当前最有价值的壁垒是“复杂 workflow 的产品化与可靠执行”，不是单纯增加模型数量。
- MiniMax-H3、Vision Lab 是不同成熟度的扩展线，不能和核心主站能力混为一谈。
- 项目仍受单机统一内存、workflow 版本、远程 custom node 和模型冷启动影响，不应按高并发云服务来承诺。
- 云端 Provider Hub 和用户资源库目前是产品方案/开发计划，不应在对外介绍中写成已经完成的能力。

## 2. 项目定位与目标用户

### 2.1 产品定位

> 把复杂的 AI 生成基础设施，变成可理解、可复用、可观测的创作任务。

平台在 ComfyUI 之上提供四层价值：

1. **体验层**：用统一表单、参考素材区、历史卡片和移动端界面替代原始节点操作。
2. **协议层**：把不同 workflow 的节点输入转换为稳定的 `workflow + fields + job_id` 接口。
3. **执行层**：管理实例启动、模型亲和、队列、WebSocket 进度、失败恢复和结果下载。
4. **智能层**：提供提示词优化、翻译、图片反推、视觉预填和视频导演编排。

### 2.2 目标用户

| 用户 | 主要诉求 | 项目提供的价值 |
|---|---|---|
| 内容创作者 | 快速做图、修图、放大、做视频和音频 | 不需要学习 ComfyUI 节点图 |
| 视觉设计/运营人员 | 重复使用稳定的模型能力和参数 | 工作流卡片化、参数可复用、历史可追溯 |
| 高级用户 | 调整 workflow、模型、seed 和高级参数 | 保留字段编辑、版本管理和工作流下载 |
| 项目管理员 | 管理设备、实例、权限和运行状态 | 统一查看资源、任务、日志和用户权限 |
| 外部系统调用方 | 用 API 调用已登记的生成能力 | 先发现接口，再读取字段契约并提交任务 |

## 3. 产品范围

### 3.1 核心主站：已落地

- 账号注册、登录、Cookie/Bearer 鉴权、CSRF 保护和用户隔离。
- 工作流目录、同步、上传、排序、缩略图、字段配置和版本管理。
- 文生图、图生图、图生视频/文生视频、图片/视频放大、TTS 等生成入口。
- 统一任务列表：排队、暂停、恢复、取消、失败重试、状态轮询和实时进度。
- 生成结果保存、缩略图、历史画廊、收藏、分享/隐藏、回收站和媒体预览。
- GPU/实例状态、资源区状态、日志和任务阶段耗时。
- 图片内容保护：生成后进入安全检查流程，支持本地检测、视觉模型审查和管理员人工处理。

### 3.2 产品增强线：已实现但有明确边界

- **多参考素材**：部分图生图 workflow 支持 2-3 张参考图；MiniMax-H3 快速卡支持混合图片、视频和音频输入，并用 `@图N`、`@视频1`、`@音频1` 表达引用。
- **提示词智能层**：标准优化、中英切换、图片反推、策略优化；MiniMax-H3 另有专用的六块结构编排和端点提示。
- **语音输入**：FunASR 将短录音转换为提示词文本；当前是录音结束后转写，不是流式 partial transcript。
- **多模型 TTS**：Qwen3-TTS、VoxCPM2、IndexTTS2、Higgs Audio v3 通过独立服务按任务启动，避免大模型依赖互相污染。
- **MiniMax-H3**：使用隔离的 ComfyUI v0.30 H3 lane；原生 baseline、TE-Speed 和 Spectrum 为并行 sibling，保留 baseline 作为质量基线。

### 3.3 并行子项目：独立运行

- **Vision Lab**：移动端优先的独立 Python/Web 原型，提供图片反推、提示词优化和视频脚本。它不共享主站数据库、Cookie、上传目录、Provider 配置或 Python 模块。
- **iOS Companion**：轻量原生 `WKWebView` 客户端，复用主站 Web UI，提供原生返回、刷新、服务器地址设置和设备权限桥接。

### 3.4 当前不应误写成已完成

- 任意云端 Provider、BYOK、统一 API 服务和自动计费链路：目前是 `API_PROVIDER_HUB_PRODUCT_PLAN`，还不是主站运行时能力。
- 完整用户资源库、跨任务资产去重、DGX Replica、Pin 和 LRU/TTL 回收：目前是 `USER_ASSET_LIBRARY_DEVELOPMENT_PLAN`。
- H3 的精确首帧/末帧、视频参考、独立音频参考、T2VA/I2VA/FL2VA/L2VA 和 H3 Tail：当前必须按快速卡字段契约校验，不能伪装成已部署能力。
- H3 Turbo 4-step Dual-Clock、RFMSR、部分 Krea/Boogu/Ideogram 测试 workflow：属于实验或待完成远端验收，不等于默认生产路径。

## 4. 用户主流程

```mermaid
flowchart LR
    A[登录/注册] --> B[选择工作流]
    B --> C[读取 fields 契约]
    C --> D[输入提示词与参考素材]
    D --> E[可选：优化/翻译/图片反推/语音转写]
    E --> F[提交 /api/generate]
    F --> G[EZ 统一队列]
    G --> H[准备资源与 ComfyUI 实例]
    H --> I[ComfyUI HTTP + WebSocket 执行]
    I --> J[下载结果/安全检查/写入历史]
    J --> K[预览、收藏、复用、重试]
```

| 阶段 | 用户看到的事情 | 系统实际做的事情 |
|---|---|---|
| 1. 选择能力 | 选择“文生图/图生图/视频/音频/放大”等卡片 | 根据 workflow metadata 生成卡片和表单 |
| 2. 准备输入 | 填 Prompt、尺寸、时长、参考图/视频/音频 | 根据字段类型校验输入，并按需要上传到目标 ComfyUI |
| 3. 智能辅助 | 点击优化、翻译、图片反推或录音输入 | 调用配置的 OpenAI-compatible LLM/ASR；LLM 不可用时按能力选择明确降级或报错 |
| 4. 提交任务 | 点击开始生成 | 先规范化隐藏字段、尺寸、seed、多参考路由，再做 workflow contract 校验 |
| 5. 执行任务 | 查看排队、节点、进度、实例和资源状态 | 启动/选择实例，串行调度，提交 ComfyUI，跟踪 WebSocket 与远端 history |
| 6. 交付结果 | 看到图片、视频或音频卡片 | 下载远端产物、识别媒体类型、生成缩略图、写入 SQLite/历史并执行安全检查 |
| 7. 继续创作 | 复刻、重试、收藏、分享或进入导演模式 | 使用历史字段恢复用户意图，同时刷新当前 workflow 的隐藏默认值 |

一个关键产品原则是：**“已编译”或“已排队”不等于“已生成”**。只有任务进入完成态、结果文件下载并写入历史，才算生成成功。

## 5. 核心能力地图

| 能力域 | 当前状态 | 产品说明 | 主要事实源 |
|---|---|---|---|
| 工作流管理 | 已落地 | 以 workflow JSON 为模型能力单元，支持共享/私有、排序、字段编辑、版本和缩略图 | `data/workflows/`、`data/wf_configs/`、`data/wf_meta.json` |
| 文生图 | 主线可用 | 覆盖 Z-Image、Flux、Qwen、Boogu、Krea 等不同模型族；具体可用性按 workflow contract 判定 | `data/wf_configs/` |
| 图生图 | 主线可用 | Qwen Edit/Rapid、FireRed、Flux2、Boogu 等；多参考数量按各 workflow 限制 | `modules/multi_reference_workflow.py` |
| 视频 | 已接入、资源敏感 | LTX、SCAIL2、MiniMax-H3 等；视频任务通常需要独占 V 区资源 | `modules/job_runner.py`、H3 deployment docs |
| 图片/视频放大 | 已接入 | SeedVR2、FlashVSR、Klein/TTP、RFMSR 等；新模型需单独做远端 smoke | `data/wf_configs/`、`deploy/comfyui/` |
| TTS/音频 | 已接入 | 四个 TTS workflow 走独立 bridge；大模型服务按任务拉起、健康检查后使用、空闲回收 | `deploy/services/`、`app.py` |
| ASR 语音输入 | 已接入 | FunASR 短录音转写为 Prompt；不承诺实时流式对话 | `deploy/systemd/`、`/api/speech/transcribe` |
| Prompt/视觉智能 | 已落地 | 文字优化、翻译、图片反推、H3 专用编排；LLM 是辅助层，不应替代 workflow 校验 | `modules/llm_client.py`、`modules/prompt_interrogator.py` |
| 任务与历史 | 已落地 | 排队、暂停、恢复、取消、重试、结果保存、收藏、分享、回收站、媒体预览 | `app.py`、`generation.db` |
| 内容保护 | 已落地 | 生成后异步/分层检查，避免把普通图片误判为敏感内容，同时支持人工处理 | `modules/image_protection.py` |
| Vision Lab | 独立原型 | 自有账号、资产、历史和 Provider；不依赖主站运行时 | `vision-lab/` |

## 6. 系统架构

```mermaid
flowchart TB
    U[浏览器 / iOS WKWebView] --> N[Nginx /comfy 路由]
    N --> E[FastAPI 主服务 app.py]

    E --> W[Workflow Catalog + fields API]
    E --> P[Prompt/视觉/ASR 辅助]
    E --> Q[JobRunner + Queue + WebSocket tracker]
    E --> S[SQLite / JSON / 输出文件]
    E --> R[资源区状态与设备管理]

    Q --> A[ComfyUI A :8190\n生产 v0.27 图像/部分任务]
    Q --> B[ComfyUI B :8189\n生产 v0.27 图生图/视频偏好]
    Q --> H[ComfyUI H3 :8193\n隔离 v0.30，按需启动]

    P --> L[OpenAI-compatible LLM]
    P --> ASR[FunASR :18211]
    P --> TTS[按需 TTS bridges\n18210/18212/18213/18214]

    A --> G[DGX Spark GB10\n128GB unified memory]
    B --> G
    H --> G
    L --> G
    ASR --> G
    TTS --> G
```

### 6.1 主要组件职责

| 组件 | 职责 | 对项目经理的意义 |
|---|---|---|
| `app.py` | FastAPI 路由、鉴权、workflow/任务/历史 API、生命周期装配 | 系统主编排边界，仍然是最大的技术复杂度集中点 |
| `modules/instance_manager.py` | 健康检查、冷启动、死实例恢复、空闲回收 | 让“设备不可用”尽量转化为可恢复状态 |
| `modules/instance_picker.py` | 按任务类型、模型亲和和队列选择实例 | 避免每个任务都重新加载大模型 |
| `modules/job_runner.py` | 任务准备、上传、提交、追踪、下载和入库 | 生成链路的核心执行器 |
| `modules/ws_tracker.py` / `remote_prompt_status.py` | WebSocket 进度与远端 history/queue 终态确认 | 区分“实时进度”和“任务是否真的结束” |
| `static/js/modules/generate.js` | 快速表单、素材、参数、提交和恢复 | 用户输入体验的主要实现面 |
| `static/js/modules/history.js` | 任务列表、历史画廊、媒体预览和局部更新 | 结果交付和复用闭环 |
| `data/wf_configs/` | 将 workflow 节点输入翻译成用户表单 | 决定用户实际能看到和提交什么 |
| SQLite + JSON + 文件目录 | 保存用户、workflow metadata、任务、历史、输出和配置 | 当前是多源事实系统，需要同步治理 |

### 6.2 Workflow 的真实交付链

一个 workflow 不能只复制一个 JSON 就算完成。当前可运行能力至少涉及：

```text
Workflow JSON
   + 用户字段配置 data/wf_configs
   + 展示/权限/排序 metadata data/wf_meta.json
   + SQLite workflow_meta / workflow_editor_config
   + 远端 ComfyUI /object_info 与模型资产
   + EZ /fields、/generate、retry、history 兼容
   + 真实远端 smoke 与浏览器路径
```

这也是项目后续最需要产品化治理的地方：模型能力、节点能力和用户可用能力不是同一个概念。

## 7. 资源与运行策略

产品层统一显示 `LLM / P / A / V` 四类资源区；A、B、H3 是当前内部实例名，不应直接当作用户产品概念。

| 资源区 | 覆盖任务 | 当前策略 |
|---|---|---|
| LLM | 提示词优化、翻译、图片反推、视觉预填 | 通过 OpenAI-compatible API 调用，模型配置随部署环境变化 |
| P | 主要图片生成、图片编辑、图片放大 | 生产 A/B v0.27，按模型亲和和队列选择 |
| A | TTS、音频相关任务 | bridge 按任务启动，默认空闲回收，避免多个音频模型长期占内存 |
| V | 文生视频、图生视频、主要输出为视频的任务 | MiniMax-H3 使用独立 v0.30/8193 lane；大视频任务保持独占 |

当前运行约束：

- 生成任务由全局队列串行化，A/B 不同时进行大规模生成。
- A/B 生产 ComfyUI 使用 v0.27；MiniMax-H3 不能直接塞入 A/B，必须严格路由到 H3 lane。
- 实例可以冷启动和空闲回收，但首次加载模型会产生明显等待。
- H3 模型文件约 51.72 GiB；文件大小不等于运行峰值，采样、VAE、latent 和其他 GPU 服务都会消耗统一内存。
- H3 baseline、TE-Speed、Spectrum 是独立选择的 sibling；加速样本不能直接推导为所有分辨率、时长和 prompt 的 SLA。

## 8. H3 视频工作流的真实边界

这是当前最容易产生产品误解的部分，应在需求、UI 和对外文案中固定使用以下口径。

### 已验证范围

- H3 隔离服务：ComfyUI v0.30、端口 `8193`、`comfyui-h3.service`、按需启动。
- 主站快速卡已支持混合参考素材和无参考的 T2VA 路由；不同输入类型必须以当前 workflow 的字段契约为准，不能混用能力口径。
- H3 快速卡的参考视频/独立音频属于主站快速生成契约，提交前必须由字段和 workflow contract 校验。
- 原生 H3 音频随视频生成；默认 24fps，帧数遵循 `17k+5` 网格。
- 2026-08-04 的技术 smoke 已证明小尺寸、短帧数、音视频输出链路可执行；TE-Speed/Spectrum 也有独立 A/B 记录。

### 必须阻止或标记 unavailable 的范围

- 参考图片不是自动的精确首帧；Ref2VA 与 I2VA/FL2VA 语义不能混写。
- 精确首帧/末帧、参考视频、独立参考音频、T2VA/I2VA/FL2VA/L2VA、H3 Tail 当前不能伪装成已部署能力。
- Director “已编译”“已进入队列”不等于已经拿到视频；必须以真实 H3 history、下载产物和完成态为准。

## 9. 数据、权限与安全边界

- 主站用户、workflow、任务和历史按用户权限隔离；管理员可以管理共享设备和系统配置。
- 浏览器写请求在 Cookie 模式下需要 CSRF 校验；服务间调用可使用 Bearer Token。
- 输入素材和生成结果分开管理；当前上传机制仍以任务输入文件为主，完整统一资源库尚未完成。
- API Key 只能记录配置位置和状态，不应进入日志、JSON、SQLite 历史或项目文档。
- 当前云端 Provider 方案采用用户自带 Key、私有连接和受控 Adapter，但该方案仍处于策划阶段；在它落地前，不应承诺平台代付、统一账单或任意 API 接入。
- 公开接口要先经过 `/api/interfaces` 发现，再读取 workflow fields；不建议外部调用方直接依赖 ComfyUI 原始 `/prompt`。

## 10. 当前规模与验收证据

以下是本地工作区的规模快照，不代表所有条目都对所有用户开放：

| 指标 | 快照 |
|---|---:|
| workflow metadata 条目 | 73 |
| workflow 字段配置文件 | 84 |
| workflow JSON 文件 | 89 |
| 前端功能模块 | 12 |
| Python 测试模块 | 108 |
| 主后端入口规模 | `app.py` 约 16,000 行，业务已部分拆到 `modules/` |

已记录的关键验收证据：

- DGX v0.27 已按 B → A 完成切换；62 个 workflow contract 中 59 个通过，其余为既有缺节点/模型缺失问题，不应被描述为新版本回归。
- H3 baseline 已完成端到端技术 smoke，输出包含 24fps H.264 视频和 32kHz stereo AAC；这证明节点、模型和下载链路，不证明默认大尺寸长视频的并发能力。
- H3 TE-Speed 和 Spectrum 已以独立 sibling 方式做过同输入 A/B；baseline 仍保留为质量基线，不能把小样本加速结果直接写成全场景收益。
- Director 定向测试和桌面/390×844 移动端路径已覆盖 session、compile、Preflight、真实入口和边界提示；当前只对 1-5 图 Ref2VA 做产品承诺。
- 四个 TTS workflow 已通过独立服务/ComfyUI smoke；后续排障必须检查服务 `/health` 和真实端口，不能只看容器是否 `Up`。

## 11. 主要风险与项目管理关注点

### P0：产品能力边界容易被误解

模型官方支持、workflow JSON 存在、ComfyUI 节点可加载、EZ API 能提交、真实结果稳定可用，是五个不同层次。每次新增能力都必须在卡片、Preflight、API 和发布说明中同步表达。

### P0：统一内存和串行队列限制吞吐

长视频、放大和大模型冷启动会显著拉长用户等待。当前优先级应是可观察、可恢复、可预测，而不是直接去掉全局锁做并发。

### P1：Workflow 多源同步成本高

JSON、字段配置、metadata、SQLite、远端 `/object_info` 和模型目录必须一起验证。任一层不同步，都可能出现“卡片可见但提交失败”或“任务成功但结果错误”。

### P1：运行指标还需要持续产品化

系统已经开始记录排队、资源准备、启动、执行和下载等阶段，但需要持续积累按 workflow、冷/热状态、实例和质量档位划分的 P50/P95/P99，才能真正管理用户等待时间。

### P1：主编排文件仍偏重

虽然业务已经拆到 `modules/`，`app.py` 仍是超大入口，功能边界和变更回归成本较高。后续重构应围绕领域边界进行，不能只做机械拆文件。

### P2：并行产品线可能稀释主线

Vision Lab、Director、iOS、云端 Provider、资源库和多个实验 workflow 都有价值，但成熟度不同。需要单独的 release track、验收门槛和负责人，不能把所有内容用一个“已完成”标签管理。

## 12. 建议路线图

### 近期：把“可用”定义清楚

1. 建立 workflow capability registry：明确每个 workflow 的输入、输出、支持的参考素材、目标资源区、远端 contract、真实 smoke 状态和已知限制。
2. 统一发布状态：`生产可用`、`已接入待验收`、`实验`、`规划` 四档，前端 NEW badge 不能替代能力状态。
3. 补齐用户等待指标：队列等待、冷启动、模型加载、执行、下载、失败原因、内存水位和重试结果。
4. 把 H3/Director 当前已验证的 Ref2VA 作为明确产品包，其他路由继续 Preflight 阻断，避免能力口径漂移。

### 中期：降低重复上传和运维成本

1. 落地用户资源库：`Asset / Variant / AssetRef / Replica / Pin`，按用户原始 SHA-256 去重。
2. 让 DGX/Provider 只保存可回收副本，任务结束释放 pin，避免每次生成重新上传同一素材。
3. 将 Director 素材逐步接入统一 Asset，而不是继续形成独立的 session 文件孤岛。

### 后续：扩展执行来源，而不是复制产品

1. 在安全、权限、费用和下载闭环明确后，再落地统一 Access Point/Provider Adapter。
2. 云端任务复用现有任务列表、历史、预览、下载和收藏，不创建第二套作品系统。
3. 只有在内存预算和任务优先级明确后，才评估轻量图片任务并发；视频、超分和大模型任务继续保持资源独占。

## 13. 项目经理应持续追踪的指标

| 指标 | 目的 |
|---|---|
| 任务成功率 / 可重试率 | 判断问题是在用户输入、workflow contract、资源启动还是远端执行 |
| 点击到结果总耗时 | 代表真实用户体验，不能只看 ComfyUI execution time |
| 冷启动与热任务 P50/P95 | 衡量模型驻留、空闲回收和资源策略 |
| workflow contract 通过率 | 识别“卡片可见但实际不可用”的技术债 |
| 失败任务按阶段分布 | 区分上传、实例、模型、节点、下载和安全检查问题 |
| 结果复用率 | 衡量历史画廊、参数恢复和素材复用是否有价值 |
| 资源区峰值与最低余量 | 保障 H3、视频、TTS 等大任务不互相挤压 |
| 移动端关键流程完成率 | 确认 390px/真实手机浏览器不是桌面体验的副产品 |

## 14. 关键接口与文档入口

### 主站接口

| 目的 | 接口 |
|---|---|
| 接口发现 | `GET /api/interfaces` |
| 工作流列表 | `GET /api/workflows` |
| 工作流字段 | `GET /api/workflows/{name}/fields` |
| 上传参考素材 | `POST /api/upload-image`、`/api/upload-video`、`/api/upload-audio` |
| 提交生成 | `POST /api/generate` |
| 任务状态 | `GET /api/jobs/{job_id}` |
| Prompt 智能工具 | `/api/prompt/optimize`、`/api/prompt/translate`、`/api/prompt/interrogate`、`/api/prompt/strategy-optimize` |
| 状态与资源 | `GET /api/status`、`GET /api/comfyui/status` |
| 历史作品 | `GET /api/history` |

### 主要文档

| 文档 | 用途 |
|---|---|
| [`README.md`](../README.md) | 开发者入口、启动方式和技术栈概览 |
| [`docs/EZ_COMFYUI_WORKFLOW_API.md`](EZ_COMFYUI_WORKFLOW_API.md) | 当前工作流 API、鉴权、fields、提交和任务语义 |
| [`docs/DGX_COMFYUI_V027_UPGRADE.md`](DGX_COMFYUI_V027_UPGRADE.md) | 生产 A/B v0.27 运行时、升级门禁和回滚 |
| [`docs/DGX_MINIMAX_H3_DEPLOYMENT.md`](DGX_MINIMAX_H3_DEPLOYMENT.md) | H3 v0.30 lane、模型、资源和 smoke 证据 |
| [`docs/API_PROVIDER_HUB_PRODUCT_PLAN.md`](API_PROVIDER_HUB_PRODUCT_PLAN.md) | 云端 Provider/Access Point 规划，尚未作为运行时完成 |
| [`docs/USER_ASSET_LIBRARY_DEVELOPMENT_PLAN.md`](USER_ASSET_LIBRARY_DEVELOPMENT_PLAN.md) | 用户资源库和远端副本规划，尚未作为完整运行时完成 |
| [`vision-lab/README.md`](../vision-lab/README.md) | Vision Lab 的独立运行方式和边界 |
| [`CHANGELOG.md`](../CHANGELOG.md) | 版本变化和用户可见更新 |

## 15. 最终项目判断

EZ ComfyUI Showcase 的核心方向是正确的，但产品价值不在“仓库里有多少模型”，而在于能否持续把模型能力变成真实用户可完成的任务。

下一阶段最直接的工作不是继续堆叠入口，而是建立三条硬约束：

1. **能力必须真实可执行**：以真实 API、远端 contract 和结果产物验收。
2. **资源必须可管理**：以用户等待、统一内存和任务阶段指标管理容量。
3. **扩展必须可复用**：新模型、新 Provider 和 Director 能力都进入统一任务、历史和资源抽象。

做到这三点，项目才会从“个人 GPU 上的复杂工作流集合”稳定成长为“可持续扩展的 AI 创作平台”。
