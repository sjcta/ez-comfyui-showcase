# 设备 / API 接入点与统一生成卡片策划方案

**文档状态**：Draft / 开发前策划

**版本**：`access-point-hub.v0.3`

**日期**：2026-08-06

**适用项目**：`ez-comfyui-showcase`

**当前落地边界**：MiniMax BYOK 已支持 H3 多模态视频、Hailuo 2.3 图生视频、图片、语音与有历史权限的音乐生成卡片；卡片是否可开启按普通 API / Token Plan 能力与账号真实 entitlement 过滤。

---

## 1. 结论先行

EZ ComfyUI 应从“只展示 ComfyUI workflow 的生成面板”升级为“统一管理生成接入点、统一展示本地与云端生成能力的创作中心”。

产品入口不再新增独立“API 接口专区”，而是扩展现有“设备管理”窗口。用户管理的本质是任务可以在哪里执行：本机、局域网设备、远程 ComfyUI 或云端 API 都属于**生成接入点（Generation Access Point）**。

API 在用户界面上可以被理解为一种无需管理主机的远程实例，但内部不能伪装成 ComfyUI instance：设备实例使用 ComfyUI/SSH/HTTP 生命周期，API 接入点使用 Provider Adapter、凭据、限流、计费和异步 task id。两者只在接入点聚合层统一。

核心产品规则：

1. 复用现有“设备管理”全屏窗口，统一管理“计算设备”和“API 服务”，不再增加新的一级入口。
2. 本地 ComfyUI workflow 与云端 API 都以“生成卡片”进入同一列表。
3. 云端采用 BYOK（Bring Your Own Key）：用户必须添加并验证自己的 API 接入点，才能启用对应云端卡片。
4. 用户的 API Key、账单和任务相互隔离；平台不默认使用管理员 Key 代付。一个 API 接入点只代表一组凭证。
5. 卡片代表“用户能完成的生成任务”，执行器才决定任务走哪个设备实例或 API 接入点。
6. 同一能力同时存在本地和云端实现时，合并为一张卡片，在卡片内选择运行方式；只有云端实现时，生成独立 API 卡片。
7. 云端任务继续进入现有任务列表、历史、预览、下载和收藏体系，不能另建一套割裂的云端作品页。
8. 普通用户不能配置任意 URL、Header 和请求 JSON；首版只开放经过验证的 Provider Adapter，防止密钥泄露、SSRF、重复扣费和结果协议失控。
9. 添加 API 接入点后不自动铺满所有模型卡片；用户必须主动勾选要启用的模型与能力。
10. 统一窗口不等于统一权限：普通用户只能编辑自己的 API 接入点；计算设备仍按现有管理员/共享设备权限管理。

这项能力不是“给 workflow 增加一个 API 字段”，而是新增一层稳定抽象：

```text
设备管理 Device Manager
        ↓
生成接入点 Access Point
  ├── Device Access Point
  │     └── Comfy Instance(s)
  └── API Access Point
        └── Provider Capability Endpoint(s)
        ↓
生成卡片 Generation Card
        ↓
执行器 Executor
  ├── Local / Remote Comfy Executor
  └── Cloud Provider Executor
        ↓
统一任务、结果、历史和费用记录
```

---

## 2. 问题与机会

### 2.1 当前问题

当前项目的卡片、字段解析和提交契约都以 workflow 文件为中心：

- 现有“设备管理”已经用设备卡 + 实例行表达本机、SSH 和远程 HTTP ComfyUI，是承载新接入方式的最佳现成入口。
- 卡片来源是 `/api/workflows` 与 workflow metadata。
- 表单来源是 `/api/workflows/{name}/fields`。
- `/api/generate` 必须接收 `workflow` 并解析 ComfyUI JSON。
- 任务记录以 `workflow`、`instance`、`prompt_id` 表达执行来源。
- 取消、重试、进度和资源状态默认假设任务运行在 ComfyUI。

这些能力已能稳定支持本地生成，但无法自然表达：

- 用户自己的 MiniMax、OpenAI、阿里云、Google、火山等账号。
- 云端异步 `task_id` 与轮询/callback。
- 不同服务商的计费、限流、素材上传和取消限制。
- 同一模型的“本地质量版 / 本地加速版 / 云端版”。
- 云端连接失效后卡片仍需保留但不可提交。

### 2.2 用户价值

| 用户问题 | 新能力带来的影响 |
|---|---|
| 本地 GPU 忙或模型未部署 | 可以主动选择自己的云端账号继续生成 |
| 设备和 API 分成两个管理入口 | 在现有设备管理中统一查看所有生成接入点 |
| 云端平台入口分散 | 在 EZ 中统一填写参数、查看任务和管理结果 |
| 不知道任务跑在哪里 | 卡片和任务明确显示本地/云端、服务商和账号别名 |
| 担心平台偷用账号或代扣 | 只有用户本人连接、启用和确认后才能调用 |
| 多家平台参数完全不同 | 由 Provider Adapter 转换为统一但不虚假的表单 |
| 云端 URL 可能过期 | 成功后自动下载到 EZ 本地资产库 |

### 2.3 商业与产品边界

首版产品不是 API 转售平台，也不做平台余额充值、统一开票或管理员 Key 共享。

首版是：

- 用户自带账号。
- 费用由服务商直接向用户账号收取。
- EZ 负责安全保存连接、编译参数、提交任务、跟踪状态和保存结果。
- EZ 展示预估费用与服务商 usage，但不承诺账单绝对一致。

---

## 3. 产品目标与非目标

### 3.1 目标

1. 扩展现有“设备管理”为统一接入点中心，让用户在一个窗口管理计算设备与自己的 API 服务。
2. 建立统一 `GenerationCard`，同时承载本地 workflow 和云端 provider model。
3. 建立统一 `Executor`，让任务系统不再把 ComfyUI 当成唯一执行方式。
4. 用户只看到真实可用的字段，不展示服务商不支持或当前连接未开放的能力。
5. 所有密钥默认加密保存、不可回显、不可进入日志与历史。
6. 云端任务支持提交、轮询、恢复、结果下载、失败处理和能力允许范围内的取消。
7. 费用在提交前可见，重复提交和重试不能静默造成二次扣费。
8. 首个 MiniMax H3 适配完成后，新增服务商主要通过 Adapter + Manifest 扩展。

### 3.2 非目标

- 不允许普通用户编写任意 HTTP 请求模板。
- 不承诺所有服务商都能自动列出完整模型能力。
- 不把不同模型硬压成完全相同的参数表单。
- 不把云端 API 状态伪装成 ComfyUI 节点进度。
- 不默认自动切云端并产生费用。
- 不在首版实现平台代理充值、套餐售卖、利润分成或统一结算。
- 不在首版开放组织共享 Key；连接默认仅创建者本人可用。
- 不因增加 API 卡片而重命名或迁移所有现有 workflow 文件。

---

## 4. 用户与核心场景

### 4.1 用户类型

| 用户 | 需求 | 默认策略 |
|---|---|---|
| 本地优先创作者 | 尽量使用自己的 DGX | 默认本地，云端手动选择 |
| 云端账号持有者 | 在一个界面使用多家平台 | 启用自己需要的 API 卡片 |
| 高级用户 | 控制 region、workspace、model version | 在连接和卡片设置中开放高级项 |
| 管理员 | 维护 Provider Manifest、安全策略和平台健康 | 不能查看用户明文密钥 |

### 4.2 核心场景

#### 场景 A：首次添加 MiniMax API 接入点

1. 用户进入现有“设备管理”。
2. 点击“添加接入点”，选择“API 服务”。
3. 在服务商目录中选择 MiniMax。
4. 输入连接名称和一组 API Key；普通 API 与 Token Plan 需要分别添加两个接入点。
5. 后端完成连接测试。
6. 系统展示 MiniMax 当前支持的能力模板。
7. 用户勾选 `MiniMax-H3 · 多模态参考视频`。
8. 系统生成一张用户私有 API 卡片。
9. 用户回到生成列表即可使用。

#### 场景 B：同一 H3 卡片选择本地或云端

1. 用户打开 `MiniMax-H3` 卡片。
2. 运行方式显示：本地标准、本地加速、MiniMax 云端。
3. 选择本地时显示本地官方 0.4MP 尺寸和本地已部署能力。
4. 选择云端时显示云端分辨率、时长、素材上限和费用预估。
5. 公共字段如 prompt 和已上传参考图尽量保留。
6. 不兼容字段折叠并说明原因，不能静默丢弃。

#### 场景 C：连接失效

1. Provider 返回 401/403 或连接健康检查失败。
2. 连接状态变为 `needs_attention`。
3. 已生成的卡片继续留在列表，但显示“连接失效”。
4. 提交按钮禁用，并提供“修复连接”入口。
5. 历史作品和旧任务不受影响。

#### 场景 D：云端任务运行时服务重启

1. EZ 已保存内部 job id 与 provider task id。
2. 服务重启后恢复未完成任务。
3. 通过 Provider Adapter 查询真实状态。
4. 成功后下载结果；失败则保存服务商错误。
5. 不因本地任务进程消失而重复创建计费任务。

#### 场景 E：同一窗口管理设备与 API

1. 普通用户打开“设备管理”，顶部摘要显示可用计算设备、自己的 API 接入点和需要处理的异常。
2. “计算设备”页签展示有权限使用的本机/SSH/HTTP 设备与其 ComfyUI 实例；共享设备为只读。
3. “API 服务”页签只展示当前用户自己的 API 接入点，不显示其他用户连接。
4. 管理员可以新增、扫描和维护计算设备，但仍不能查看其他用户 API Key 明文。
5. 点击任一实例或 API 能力的“查看卡片”，直接带筛选返回生成列表。

---

## 5. 整体信息架构与界面规划

### 5.1 入口策略：复用“设备管理”

保留现有顶部“设备管理”入口和全屏覆盖层，不再新增“API 接口专区”。窗口标题仍使用用户已经理解的“设备管理”，副标题解释范围：

> 管理本地、远程设备与云端 API 接入点

入口的用户影响：

- 老用户仍从原位置管理 DGX/ComfyUI，不需要重新学习导航。
- 新用户在同一位置完成“我可以在哪里生成”的全部配置。
- 主导航不增加低频入口，手机端也不会继续拥挤。
- 生成卡片遇到未配置云端能力时，可深链到 `设备管理 > API 服务 > 添加`，完成后返回原卡片。

### 5.2 统一接入点模型

设备管理窗口展示两类接入点：

| 接入点类型 | 用户理解 | 子级对象 | 主要操作 |
|---|---|---|---|
| 计算设备 | 一台可以运行 ComfyUI 的机器 | ComfyUI 实例 | 连接、扫描、启动、停止、打开、编辑 |
| API 服务 | 一个云端账号或 Project | 模型能力端点 | 测试、启用能力、预算、停用、编辑 |

这里的“统一”只发生在导航、状态摘要、卡片视觉和生成路由选择上。数据和执行协议保持分离：

- 计算设备继续使用现有 `/api/nodes`、device、instance 和 ComfyUI runtime。
- API 服务继续使用 Provider Connection、Manifest、Adapter 和 Cloud Dispatcher。
- 新增只读聚合层 `AccessPointView`，不强制把既有 device 数据迁移进 provider 表，也不把 API 伪造成带端口的 ComfyUI instance。

### 5.3 设备管理窗口结构

```text
设备管理
├── 顶部摘要
│   ├── 可用接入点
│   ├── 运行中任务
│   ├── 需要处理
│   └── 添加接入点
├── 筛选页签
│   ├── 全部
│   ├── 计算设备
│   └── API 服务
├── 接入点卡片区
│   ├── 设备卡
│   │   └── ComfyUI 实例行
│   └── API 卡
│       └── 已启用模型能力行
└── 上下文侧栏 / 手机底部抽屉
    ├── 接入点详情
    ├── 连接与安全
    ├── 能力与生成卡片
    └── 用量与预算（仅 API）
```

首屏不做传统后台的多层左侧菜单。现有窗口本身已是全屏覆盖层，最直接的结构是“摘要 + 页签 + 卡片网格 + 按需详情”，保持当前设备卡的空间效率。

### 5.4 顶部工具栏

PC 端建议结构：

```text
[设备管理]  管理本地、远程设备与云端 API 接入点

[全部 5] [计算设备 2] [API 服务 3]      [搜索] [刷新] [＋ 添加接入点 ▾]
```

“添加接入点”打开二选一选择器：

1. **添加计算设备**：本机、SSH 设备或远程 HTTP ComfyUI，继续进入现有设备表单。
2. **添加 API 服务**：MiniMax、阿里云百炼、OpenAI 等，进入 Provider 连接向导。

不要把“添加设备”和“添加 API”做成两个长期并排的强按钮；接入方越多，工具栏越容易失控。一个主按钮表达统一概念，选择器负责分流。对老用户可在计算设备页签下将按钮文案动态显示为“添加设备”，在 API 页签下显示为“添加 API”。

“刷新”只刷新当前页签：计算设备刷新节点与实例；API 服务刷新连接健康摘要。连接测试可能产生请求时必须由用户主动点击，不能把刷新等同于对所有服务商执行付费测试。

### 5.5 顶部摘要

摘要只显示三项可行动信息，避免做成数据看板：

| 摘要 | 内容 | 点击行为 |
|---|---|---|
| 可用接入点 | 可用设备数 + 可用 API 数 | 切到“全部”并过滤可用 |
| 运行中任务 | 本地任务数 + 云端任务数 | 返回任务列表并筛选运行中 |
| 需要处理 | 离线设备、失效 Key、预算阻止数 | 只显示异常接入点 |

顶部现有 `LLM / P / A / V` 圆点仍只表示本地资源区，不新增 `CLOUD` 圆点。云端异常通过“设备管理”按钮上的小型提醒点和窗口内“需要处理”摘要表达，避免把外部服务健康误解为本地硬件占用。

### 5.6 计算设备卡

现有设备卡结构保留并轻量调整：

- 卡头：设备图标、名称、`本机 / 本地网络 / 远端` 类型、连接状态。
- 摘要：主机地址、私有/共享、实例数量、可用能力数量。
- 实例表：实例名称、端口、状态、队列、当前任务、操作。
- 卡尾：测试、扫描实例、编辑、删除；共享只读设备隐藏破坏性操作。
- 新增“生成卡片”快捷入口，展示该设备当前可执行的卡片数量，点击后带 `access_point_id` 筛选回生成列表。

设备卡状态以机器连接和实例状态为准，不显示 API 费用、Key 或 Provider 文案。

### 5.7 API 服务卡

API 卡沿用设备卡的视觉骨架，但不伪造主机端口：

- 卡头：Provider 图标、用户连接别名、`API` badge、连接状态。
- 摘要：Provider、region/workspace/project 摘要、密钥 hint、最近成功测试时间。
- 能力表：模型/能力名称、媒体类型、启用状态、价格摘要、对应生成卡片、操作。
- 卡尾：测试连接、管理能力、预算与用量、编辑、停用、删除。

状态定义：

```text
可用        绿色静态点   最近测试成功，可提交
测试中      黄色脉冲点   正在进行显式连接测试
需要修复    红色静态点   401/403、配置缺失或凭据已撤销
受限        黄色静态点   余额、预算、配额或 region 限制
已停用      灰色静态点   用户主动停用
未知        灰色空心点   尚未测试或健康信息已过期
```

不能仅凭上次测试成功永久显示绿色。卡片同时展示“最后验证于”，超过 Provider Manifest 的健康 TTL 后降为“未知”，但不应为保持绿灯而在后台高频调用服务商。

### 5.8 添加 API 向导

添加 API 使用四步向导，不把所有字段一次塞进现有设备编辑表单：

```text
1 选择服务商 → 2 填写凭据 → 3 测试连接 → 4 启用能力
```

#### 第一步：选择服务商

- 按“视频 / 图片 / 音频 / 综合”筛选官方 Adapter。
- 卡片显示支持能力、是否异步、是否需要 region/project。
- 首版 MiniMax 置顶并标记“已验证”，未完成 Adapter 的厂商显示“计划中”且不可点击。

#### 第二步：填写凭据

- 连接名称为必填，例如“MiniMax 主账号”。
- API Key 使用 password 输入，保存后只展示 hint；系统自动识别普通 API/Token Plan，不要求用户手动选择类型。
- 同一 MiniMax 账号需要两种 Key 时，使用两张 API 卡片；每张卡只展示与该 Key 类型匹配或兼容的可启用任务，模型列表不重复。
- region/workspace/project 根据 Manifest 动态出现。
- 高级配置折叠；普通用户看不到任意 Base URL、Header 或 JSON。Key 前缀只做家族初判，连接探测和远端任务响应才是最终依据。

#### 第三步：测试连接

- 明确列出认证、账号/项目、模型访问三项结果。
- 若测试端点可能计费，执行前必须展示风险并再次确认。
- 失败保留已填写的非敏感字段，Key 仍留在当前内存表单中供修正；关闭向导后不持久化明文。

#### 第四步：启用能力

- 默认全不选，由用户主动选择需要出现在生成列表中的模型能力。
- 每项显示能力类型、主要素材限制、价格单位和“生成卡片名称预览”。
- 完成按钮显示“保存接入点并启用 N 张卡片”。

### 5.9 接入点详情交互

点击接入点卡片主体打开右侧详情栏，移动端改为底部全屏抽屉。详情不是第二套管理页面，只承载低频配置：

```text
概览 ｜ 实例/能力 ｜ 连接与安全 ｜ 用量与预算
```

- 计算设备没有“用量与预算”页签。
- API 服务没有端口、SSH、启动/停止等设备字段。
- Key 更新使用“替换凭据”，永远不回填旧明文。
- 删除连接需要说明受影响的云端执行器和卡片数量，不删除历史作品。
- 详情栏关闭后保持当前页签、筛选和滚动位置。

### 5.10 角色与权限界面

| 内容 | 普通用户 | 管理员 |
|---|---|---|
| 查看有权使用的计算设备 | 允许，只读或按授权操作 | 允许 |
| 新增/编辑/删除计算设备 | 禁止 | 允许 |
| 查看自己的 API 接入点 | 允许 | 允许 |
| 新增/编辑/删除自己的 API 接入点 | 允许 | 允许 |
| 查看其他用户 API 接入点 | 禁止 | 默认禁止 |
| 查看任何 API Key 明文 | 禁止 | 禁止 |
| 安装 Provider Manifest/Adapter | 禁止 | 允许 |

统一窗口必须避免误导：普通用户看到共享设备时显示“由管理员管理”；管理员切换设备页签不意味着获得用户私有 API 连接的浏览权。

### 5.11 生成列表与卡片来源

现有卡片列表增加两个维度：

```text
运行来源：全部 ｜ 设备 ｜ API
接入点：全部 ｜ DGX Spark ｜ Mac 本机 ｜ MiniMax 主账号 …
能力：文生图 ｜ 图生图 ｜ 文生视频 ｜ 图生视频 ｜ 文生音频 ｜ 音频驱动视频 ｜ 放大/编辑
```

卡片 badge 使用：

- 只有设备执行器：`DEVICE`。
- 只有 API 执行器：`API`。
- 同时包含两类执行器：`DEVICE + API`，不使用含糊的 `HYBRID`。
- 新卡片继续使用独立 `NEW`。

`DEVICE`、`API`、`NEW` 都是状态标识，不写入 tags。

卡片必须显示可用执行器数量；打开卡片后，运行方式选择器使用接入点名称而不是内部实例名：

```text
运行方式
● DGX Spark · H3 加速       设备 · 可用
○ DGX Spark · H3 质量版     设备 · 待机，预计需启动
○ MiniMax 主账号 · H3 API   API · 预计 ¥x.xx
```

用户切换执行器时：

- 公共 prompt 和兼容素材继续保留。
- 字段区只重绘差异部分，不整张表单闪烁重置。
- 不兼容素材留在暂存区并标记“当前运行方式不会提交”，用户确认前不能静默丢弃。
- 切到 API 时固定展示付费账号、费用预估和预算状态。

### 5.12 桌面布局

目标视口 `1440×960`：

- 全屏覆盖层沿用现有深色玻璃体系，不新造白色 SaaS 后台。
- 内容最大宽度与当前 workflow/device manager 对齐，顶部工具栏 sticky。
- 卡片网格默认两列；窄于约 `1080px` 时单列。
- 接入点详情使用右侧 `420–480px` 抽屉，打开时主列表仍可辨认。
- 实例/能力行维持表格对齐，但在窄列中允许隐藏低优先级“最近测试”列。
- 破坏性删除放进更多菜单，不与“测试/管理能力”主操作并排抢权重。

视觉方向采用“基础设施控制台”而非营销面板：深色中性底、设备使用冷青强调、API 使用暖金强调，红色只用于真实错误或破坏性动作。颜色不能作为唯一状态表达，必须同时有文字和图标。

### 5.13 手机布局

目标视口 `390×844`：

- 标题缩为“设备与 API”，副标题隐藏但保留无障碍文本。
- 摘要改为横向可滑动的三张紧凑卡，不挤压首屏。
- `全部 / 设备 / API` 页签 sticky，数量保留。
- 工具栏只保留搜索图标和圆形 `＋`；点击 `＋` 打开底部选择 sheet。
- 接入点卡单列，实例/能力表改为纵向行：名称与状态在第一行，价格/队列在第二行，操作进入行尾菜单。
- 详情与添加向导使用全屏 sheet，每步只有一个主要动作，返回不清空已填字段。
- Key 输入、测试结果和能力选择必须在软键盘弹起时仍可滚动到提交按钮。
- 费用确认使用底部固定操作区，但不得遮住最后一个表单字段。

### 5.14 空状态、异常状态与反馈

| 状态 | 界面反馈 | 主动作 |
|---|---|---|
| 没有任何设备/API | 解释两类接入点，不展示空白表格 | 添加接入点 |
| 有设备、无 API | 保留设备列表；API 页展示 BYOK 说明 | 添加 API 服务 |
| API 凭据失效 | 卡片保留，能力行禁用，生成卡片仍可见但不可提交 | 替换凭据 |
| Provider 临时故障 | 不把 Key 标为失效；显示服务商暂时不可用 | 稍后重试 |
| 预算阻止 | 连接仍为可用，单独显示预算受限 | 调整预算 |
| 设备离线 | 实例行保留；管理员可启动/测试，普通用户看说明 | 联系管理员/启动 |
| 接入点被删除 | 对应执行器失效，历史不变 | 选择其他运行方式 |

所有保存、测试、停用、删除动作都在卡片原位置反馈，避免只发一个无法定位来源的全局 toast。

### 5.15 可访问性与交互细节

- 页签、卡片、行操作和向导全程支持键盘操作。
- 状态点包含 `aria-label`，不依赖颜色判断。
- 密钥 hint 不进入可复制普通文本区域。
- 连接测试使用 live region 报告进度与结果。
- 抽屉打开时锁定背景焦点，关闭后焦点回到原卡片。
- 不使用持续大面积动画；只有“测试中”和真实忙碌状态使用轻量脉冲。
- 删除、可能计费的测试、云端提交分别使用与风险匹配的确认文案，不能共用一句“确认？”。

### 5.16 低保真线框

#### PC `1440×960`

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ 设备管理  管理本地、远程设备与云端 API 接入点                         [×] │
├──────────────────────────────────────────────────────────────────────────────┤
│ [可用 4]             [运行中 2]             [需要处理 1]                    │
│                                                                              │
│ [全部 5] [计算设备 2] [API 服务 3]      [搜索____] [刷新] [＋添加接入点 ▾] │
│                                                                              │
│ ┌─ DGX Spark ───────── 设备 · 已连接 ─────────────────────────────────────┐ │
│ │ 10.10.10.75 · 3 个实例 · 共享设备                     [查看生成卡片]  │ │
│ │ H3 视频       待机     队列 0                         [启动] [打开]    │ │
│ │ A 图片/音频   忙碌     当前任务 1                     [查看任务]       │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ ┌─ MiniMax 主账号 ───── API · 可用 ──────────────────────────────────────┐ │
│ │ MiniMax · Key ****8A2F · 5 分钟前验证                [测试连接]       │ │
│ │ H3 参考生视频  已启用  约 ¥x.xx/次                    [查看卡片]       │ │
│ │ Hailuo T2V     未启用  按时长计费                     [启用]           │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
```

#### 手机 `390×844`

```text
┌──────────────────────────────┐
│ 设备与 API               [×] │
│ [可用 4] [运行 2] [异常 1]  │
│ [全部 5] [设备 2] [API 3]   │
│                              │
│ DGX Spark        设备  已连接│
│ 3 个实例 · 共享设备          │
│ H3 视频 · 待机        [···] │
│ A 图片 · 忙碌         [···] │
│                              │
│ MiniMax 主账号    API  可用  │
│ Key ****8A2F · 5分钟前验证   │
│ H3 参考视频 · 已启用   [···] │
│ Hailuo T2V · 未启用    [启用]│
│                              │
│                         [＋] │
└──────────────────────────────┘
```

线框只冻结信息层级与操作权重，不要求照搬字符布局。实际视觉继续复用现有 `v4-overlay.page`、设备卡、深色玻璃、按钮和状态变量，避免设备管理变成与主站不一致的新产品。

---

## 6. 卡片生成与合并规则

### 6.1 核心对象

`GenerationCard` 表达用户看到和选择的能力；`Executor` 表达任务实际如何运行。

```json
{
  "id": "card_minimax_h3_ref2va_user_123",
  "owner_id": "user_123",
  "display_name": "MiniMax-H3 多模态参考视频",
  "capability": "reference_to_video",
  "media_type": "video",
  "tags": ["图生视频", "有声视频"],
  "executors": [
    {
      "id": "local_h3_te_speed",
      "type": "local_comfy",
      "access_point_id": "device_dgx_spark",
      "instance_id": "h3",
      "workflow": "i2v_minimax_h3_te_speed_int8_nvfp4.json"
    },
    {
      "id": "minimax_h3_cloud_user_123",
      "type": "cloud_api",
      "access_point_id": "api_conn_123",
      "connection_id": "conn_123",
      "provider": "minimax",
      "model": "MiniMax-H3"
    }
  ]
}
```

### 6.2 自动生成条件

只有同时满足以下条件才创建云端卡片：

1. 用户已登录。
2. API Access Point / Provider Connection 属于当前用户。
3. 连接测试成功。
4. Provider Manifest 声明该模型与能力受支持。
5. 用户明确点击“启用卡片”。
6. 必填的 region/workspace/project 等配置完整。

连接成功本身不自动启用所有模型。

### 6.3 本地与云端合并条件

只有满足以下条件才合并为同一卡片的多个执行器：

- `capability` 相同。
- 输出媒体类型相同。
- 产品语义相同，例如都是 Ref2VA，而不是把首帧 I2V 与参考图 R2V 混为一谈。
- 至少存在一组稳定公共字段。
- 切换执行器后可以明确解释差异。

如果语义不同，必须拆卡。例如：

- `MiniMax-H3 首尾帧视频` 与 `MiniMax-H3 多模态参考视频` 分开。
- `文本转语音` 与 `声音克隆` 分开。
- `图像编辑` 与 `文生图` 分开。

### 6.4 删除与停用

- 停用 API 接入点：卡片保留、禁止提交。
- 删除 API 接入点：对应云端执行器失效；纯云端卡片进入已停用状态。
- 删除设备：沿用现有管理员权限；对应设备执行器失效，但不自动删除 workflow 真源。
- 删除卡片：只删除用户启用关系，不删除接入点或 Provider Connection。
- 历史任务永久保留 provider/model/connection alias 快照，但不保留密钥。

---

## 7. Provider Catalog 与 Adapter

### 7.1 Provider Manifest

每家服务商由平台维护静态、可版本化的 Manifest：

```json
{
  "provider": "minimax",
  "display_name": "MiniMax",
  "manifest_version": "2026-08-06",
  "allowed_hosts": ["api.minimaxi.com"],
  "auth_schema": {
    "type": "bearer_api_key",
    "fields": ["api_key"]
  },
  "connection_fields": [],
  "capabilities": [
    "text_to_video",
    "image_to_video",
    "reference_to_video"
  ]
}
```

Manifest 负责：

- 连接字段定义。
- 官方 host 白名单。
- 模型与能力目录。
- 字段 schema。
- 定价估算规则。
- 素材限制。
- 任务状态映射。
- 取消、回调和结果有效期说明。

### 7.2 Provider Adapter 契约

所有 Adapter 至少实现：

```text
validate_connection()
list_models_or_templates()
get_capability_schema()
validate_inputs()
estimate_cost()
prepare_assets()
create_task()
query_task()
cancel_task()
normalize_error()
download_results()
parse_usage()
```

Adapter 不允许直接修改前端 DOM 或历史表；只返回统一领域对象。

### 7.3 首批服务商顺序

| 阶段 | 服务商 | 首批能力 | 选择原因 |
|---|---|---|---|
| P0 | MiniMax | H3 文生/图生/参考生视频 | 与当前本地 H3 可形成双执行器；异步任务、费用、素材与取消边界完整 |
| P1 | 阿里云百炼 | 万相图片/视频、语音 | 可验证 region、workspace、异步任务和多种素材协议 |
| P1 | OpenAI | 图片生成/编辑、视频、TTS | 三类媒体 API，可验证同步与异步执行器并存 |
| P2 | Google Vertex AI | Imagen、Veo | 可验证 project、region、service account 类认证 |
| P2 | 火山方舟 | Seedream、Seedance | 补充国内主流图片与视频能力 |
| P3 | 聚合平台 | Replicate、fal 等 | 模型变化快，必须在基础 Manifest/版本机制稳定后接入 |

首版只落地 MiniMax。其他服务商只保留 Manifest/Adapter 扩展位，不做假卡片。

### 7.4 自定义接口策略

首版不向普通用户开放任意自定义 HTTP Provider。

后续可开放两种受限形态：

1. `Custom OpenAI-compatible Image`：只允许已定义的标准图片生成/编辑协议。
2. 管理员安装 Provider Plugin：包含 Manifest、Adapter、测试和允许域名。

视频、音乐、异步音频不能以“OpenAI-compatible”名义强行统一。

---

## 8. 连接与密钥安全

### 8.1 存储原则

- 密钥只提交给 EZ 后端。
- 浏览器不写入 `localStorage`、`sessionStorage` 或 URL。
- SQLite 不保存明文。
- 服务端主加密密钥来自环境变量/系统密钥管理，不写入数据库或仓库。
- 每条凭据使用独立 nonce 和认证加密。
- API 响应永远只返回 masked hint，例如 `sk-****abcd`。
- 日志、job fields、history params、异常堆栈和导出文件全部脱敏。

建议配置：

```text
EZ_PROVIDER_SECRET_KEY=<32-byte master key>
EZ_PROVIDER_SECRET_VERSION=1
```

建议使用 AES-256-GCM，并保留 `secret_version` 以支持轮换。

### 8.2 权限模型

| 操作 | 当前用户 | 管理员 |
|---|---:|---:|
| 查看自己的连接摘要 | 允许 | 不默认代看 |
| 使用自己的连接 | 允许 | 禁止冒用 |
| 查看明文密钥 | 永远禁止 | 永远禁止 |
| 测试自己的连接 | 允许 | 仅平台诊断模式且需审计 |
| 维护 Provider Manifest | 禁止 | 允许 |
| 查看用户任务元数据 | 按现有权限 | 允许审计，但不含密钥 |

### 8.3 SSRF 与网络边界

- 已知 Provider 只允许 Manifest 中的 HTTPS host。
- 禁止用户提交 localhost、私网 IP、链路本地地址和云元数据地址。
- 每次重定向都重新校验目标 host/IP。
- DNS 解析后再次检查 IP 类型，防止 DNS rebinding。
- 连接测试、素材下载和结果下载设置大小、时长、MIME 与重定向上限。
- Provider 返回的结果 URL 不能直接信任为安全媒体。

### 8.4 密钥生命周期

- 新增：保存后立即测试，成功才可启用卡片。
- 更新：新密钥验证成功后替换旧密钥。
- 失效：401/403 连续触发后标记 `needs_attention`。
- 删除：删除密文；任务只保留 provider/model/alias 快照。
- 轮换：按 `secret_version` 逐条重新加密。
- 备份：恢复数据库时必须同时恢复对应主密钥，否则连接不可解密。

---

## 9. 素材桥接

### 9.1 问题

当前用户上传的图片、视频和音频主要位于 EZ 本地；云端服务商通常需要公网 URL、文件 ID、对象存储地址或 multipart 上传。

不能把需要登录 Cookie 的本地 URL 直接交给 Provider，也不能公开永久无鉴权素材链接。

### 9.2 统一 AssetRef

`AssetRef` 的长期真源由 [用户资源库与生成素材去重开发方案](USER_ASSET_LIBRARY_DEVELOPMENT_PLAN.md) 定义。设备 Executor 与云端 Provider Executor 必须消费同一个稳定 `asset_id`，不能各自重新上传并创建互不相认的素材副本。

```json
{
  "asset_id": "asset_123",
  "owner_id": "user_123",
  "media_type": "image",
  "local_path": "data/input/abc.png",
  "sha256": "...",
  "size_bytes": 12345,
  "mime_type": "image/png",
  "width": 1024,
  "height": 1024,
  "duration_sec": 0
}
```

### 9.3 Provider Asset Strategy

每个 Adapter 声明其策略：

- `signed_public_url`：生成短期签名 HTTPS URL。
- `provider_file_upload`：先上传并取得 file ID。
- `object_storage_url`：上传到受控对象存储并生成短期 URL。
- `multipart_inline`：仅服务商明确支持且文件大小允许时使用。

签名 URL 必须：

- 绑定 asset、owner、provider task purpose。
- 设短有效期。
- 不依赖 Cookie。
- 防路径遍历。
- 支持单次或有限次数访问。
- 记录访问审计但不记录密钥。

### 9.4 结果落盘

Provider 成功后必须：

1. 校验结果 URL。
2. 下载到临时文件。
3. 校验 MIME、扩展名、大小和媒体可读性。
4. 原子移动到 `data/outputs`。
5. 生成缩略图。
6. 写入统一历史。
7. 保存 provider usage 与远程 URL 快照。

远程 URL 只用于追踪，不作为永久作品地址。

---

## 10. 统一任务与状态机

### 10.1 新提交契约

保留旧 `/api/generate`，新增统一入口：

```http
POST /api/generations
```

```json
{
  "card_id": "card_minimax_h3_user_123",
  "executor_id": "minimax_h3_cloud_user_123",
  "inputs": {
    "prompt": "...",
    "reference_assets": ["asset_1"],
    "resolution": "2K",
    "duration": 5,
    "ratio": "16:9"
  },
  "client_request_id": "uuid",
  "cost_confirmation": {
    "estimate_id": "estimate_123",
    "accepted_max_amount": 5.0,
    "currency": "CNY"
  }
}
```

### 10.2 内部状态

统一使用现有用户可理解阶段：

| EZ 状态 | 本地 ComfyUI | 云端 API |
|---|---|---|
| `queued` | 本地队列等待 | 云端提交队列/限流等待 |
| `preparing` | 启动实例、上传素材 | 编译 payload、准备云端素材 |
| `submitting` | 调用 ComfyUI `/prompt` | 创建 provider task |
| `generating` | WS/HTTP 跟踪执行 | provider queued/running |
| `downloading` | 下载远端 ComfyUI 输出 | 下载 provider result |
| `checking` | 缩略图/保护检查 | 媒体校验/缩略图/保护检查 |
| `done` | 完成 | 完成 |
| `error` | 失败 | 失败 |
| `cancelled` | 已取消 | Provider 确认取消后才成立 |

### 10.3 Provider 状态不能伪装百分比

- Provider 只返回 queued/running 时，任务卡使用不确定进度动画。
- 只有 Provider 返回真实 progress 才展示百分比。
- 不能用本地 ComfyUI 节点权重估算云端任务。
- 任务卡明确显示 `MiniMax 云端运行中`，不显示虚构节点名。

### 10.4 取消

- 取消能力由 Adapter 声明。
- Provider 只允许取消 queued 时，running 阶段隐藏或禁用取消按钮，并解释原因。
- 只有 Provider 返回取消成功后才能将 job 标记为 `cancelled`。
- 不能像当前本地取消一样先从任务列表删除再假定远程已停止。
- 本地尚未提交的云端 `queued` 任务支持暂停、恢复和删除；暂停必须在 Worker lease 之前以事务方式完成。
- H3 已有 `provider_task_id` 时调用官方 `DELETE /v2/video_generation/{task_id}`；返回 `cancelled`/`deleted` 后才移除本地记录，失败则恢复原状态并保留追踪。
- UI 必须按 `executor_type=cloud_api` 分流，不能把云端任务按钮继续指向 `/api/jobs/{job_id}` 本地控制接口。

### 10.5 重试与幂等

- 每次提交生成唯一 `client_request_id`。
- 同一用户、连接、卡片、`client_request_id` 只允许创建一个 Provider task。
- 网络超时后先查询本地保存的 provider task id/请求记录。
- 无法确认是否创建成功时进入 `submission_unknown` 内部状态并人工/自动恢复，不能直接重发。
- 云端失败任务点击重试前重新估价并再次确认可能扣费。

### 10.6 服务重启恢复

所有云端 active job 必须持久化：

- provider。
- connection id。
- provider task id。
- submit attempt id。
- last provider status。
- last poll time。
- asset references。
- result download state。

重启后由 Cloud Job Reconciler 恢复，不进入本地 ComfyUI `_job_queue`。

---

## 11. 费用与防误扣

### 11.1 费用展示

云端提交前显示：

```text
运行位置：MiniMax 云端
连接账号：我的主账号
预计费用：约 ¥4.00
费用由你的 MiniMax 账号承担
```

预估费用必须带：

- Provider pricing manifest 版本。
- 估价生成时间。
- 输入参数摘要。
- 币种。
- 最低/最高或单值估价。
- “以服务商最终账单为准”。

### 11.2 预算控制

用户设置：

- 单任务最高允许金额。
- 每日/每月提醒阈值。
- 单 Provider 并发上限。
- 是否允许“自动选择”使用云端。
- 自动云端单任务最高金额。

默认值：

- 自动选择不允许产生云端费用。
- 云端必须手动选择并确认。
- 重试必须重新确认。

### 11.3 自动选择规则

只有用户主动开启且设置金额上限后，`自动` 才能选择云端。

路由优先级：

1. 判断能力是否只有云端支持。
2. 判断本地是否可用及预计等待。
3. 获取云端估价。
4. 检查用户自动预算。
5. 显示最终选择和原因。
6. 用户提交后锁定 executor，不在任务中途切换。

### 11.4 实际费用

- Provider 返回 usage/cost 时保存实际值。
- 只返回 usage 时按任务当时的 pricing manifest 估算并标记 `estimated_from_usage`。
- 不返回 usage 时保存提交前估价并标记 `estimate_only`。
- 不把 EZ 估值称为正式账单。

---

## 12. 数据模型

### 12.1 `AccessPointView` 聚合对象

首版不新增必须双写的 `access_points` 表。后端从现有 device/node 数据和 `provider_connections` 动态生成统一只读视图：

```json
{
  "id": "api:conn_123",
  "kind": "api",
  "display_name": "MiniMax 主账号",
  "status": "available",
  "owner_scope": "private",
  "editable": true,
  "child_type": "capability",
  "child_count": 1,
  "attention_reason": "",
  "source_id": "conn_123"
}
```

设备使用稳定 ID 前缀 `device:{node_id}`，API 使用 `api:{connection_id}`。聚合对象只做列表、筛选、权限后的展示和深链；创建、编辑、删除仍调用各自的领域 API，避免一个万能 endpoint 同时处理 SSH 密码与 API Key。

### 12.2 `provider_connections`

```sql
CREATE TABLE provider_connections (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    provider_type TEXT NOT NULL,
    display_name TEXT NOT NULL,
    region TEXT DEFAULT '',
    base_url TEXT DEFAULT '',
    workspace_id TEXT DEFAULT '',
    project_id TEXT DEFAULT '',
    secret_ciphertext BLOB NOT NULL,
    secret_nonce BLOB NOT NULL,
    secret_version INTEGER NOT NULL DEFAULT 1,
    secret_hint TEXT DEFAULT '',
    payg_secret_ciphertext BLOB DEFAULT '',
    payg_secret_nonce BLOB DEFAULT '',
    payg_secret_version INTEGER DEFAULT 1,
    payg_secret_hint TEXT DEFAULT '',
    payg_base_url TEXT DEFAULT '',
    payg_region TEXT DEFAULT '',
    payg_status TEXT DEFAULT 'unverified',
    payg_last_tested_at TEXT DEFAULT '',
    payg_last_error_code TEXT DEFAULT '',
    payg_last_error_message TEXT DEFAULT '',
    token_plan_secret_ciphertext BLOB DEFAULT '',
    token_plan_secret_nonce BLOB DEFAULT '',
    token_plan_secret_version INTEGER DEFAULT 1,
    token_plan_secret_hint TEXT DEFAULT '',
    token_plan_base_url TEXT DEFAULT '',
    token_plan_region TEXT DEFAULT '',
    token_plan_status TEXT DEFAULT 'unverified',
    token_plan_last_tested_at TEXT DEFAULT '',
    token_plan_last_error_code TEXT DEFAULT '',
    token_plan_last_error_message TEXT DEFAULT '',
    config_json TEXT DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'unverified',
    last_tested_at TEXT DEFAULT '',
    last_error_code TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

唯一约束不应强制一个用户每家只能有一个账号；同一 Provider 可以添加多个连接。

该表是 API 接入点的持久化真源。现有 device/node 配置仍保持自己的真源，不迁入此表。

### 12.3 `generation_cards`

```sql
CREATE TABLE generation_cards (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    access_point_id TEXT DEFAULT '',
    connection_id TEXT DEFAULT '',
    provider_type TEXT DEFAULT '',
    model TEXT DEFAULT '',
    capability TEXT NOT NULL,
    media_type TEXT NOT NULL,
    display_name TEXT NOT NULL,
    manifest_version TEXT DEFAULT '',
    schema_json TEXT DEFAULT '{}',
    executor_json TEXT DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_new INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

长期可把本地 workflow 也映射进该表；首版可通过读取 workflow metadata 动态构建 local card，避免一次性迁移。

### 12.4 现有 `generations` 扩展

建议新增：

```text
card_id
executor_id
executor_type
access_point_id
provider_type
provider_model
connection_alias
provider_task_id
estimated_cost
actual_cost
cost_currency
usage_json
remote_result_url
```

不把 `connection_id` 或 secret 写入面向普通用户的历史导出。

---

## 13. API 设计

### 13.1 接入点聚合

```text
GET /api/access-points?kind=all|device|api&status=...
GET /api/access-points/summary
GET /api/access-points/{access_point_id}
```

聚合接口必须先完成权限过滤：普通用户只能看到获准使用的设备和自己的 API 接入点。它不返回 SSH 密码、API Key、secret ciphertext 或可被反推的完整凭据。

设备写操作继续使用现有 `/api/nodes`；API 接入点写操作使用 `/api/me/provider-connections`。前端根据 `kind` 分流到专用表单，不提供万能保存 payload。

### 13.2 Provider Catalog

```text
GET /api/provider-catalog
GET /api/provider-catalog/{provider}
```

返回公开 Manifest，不返回任何用户密钥。

### 13.3 我的 API 接入点

```text
GET    /api/me/provider-connections
POST   /api/me/provider-connections
GET    /api/me/provider-connections/{id}
PATCH  /api/me/provider-connections/{id}
DELETE /api/me/provider-connections/{id}
POST   /api/me/provider-connections/{id}/test
GET    /api/me/provider-connections/{id}/capabilities
```

### 13.4 我的云端卡片

```text
GET    /api/me/generation-cards
POST   /api/me/generation-cards
PATCH  /api/me/generation-cards/{id}
DELETE /api/me/generation-cards/{id}
POST   /api/me/generation-cards/{id}/estimate
```

### 13.5 统一生成

```text
GET  /api/generation-cards
GET  /api/generation-cards/{id}/fields?executor_id=...
POST /api/generations
```

现有接口继续兼容：

- `/api/workflows`
- `/api/workflows/{name}/fields`
- `/api/generate`
- `/api/jobs`
- `/api/jobs/{job_id}`

`/api/jobs` 返回统一任务对象，前端不需要分别轮询本地和云端列表。

云端控制接口：

```text
POST   /api/me/cloud-jobs/{id}/pause
POST   /api/me/cloud-jobs/{id}/resume
DELETE /api/me/cloud-jobs/{id}
```

这些接口只对当前用户生效；活动远端任务不得通过删除本地记录隐藏，H3 的取消必须先得到 MiniMax 远端确认。

---

## 14. 错误与用户文案

错误分层：

| 错误 | 用户文案 | 后续动作 |
|---|---|---|
| `connection_invalid` | API 连接已失效 | 修复连接 |
| `insufficient_balance` | 服务商账号余额不足 | 前往服务商充值 |
| `rate_limited` | 云端请求过多，正在等待 | 自动退避/稍后重试 |
| `unsupported_input` | 当前模型不支持这组素材 | 修改素材/切换执行器 |
| `content_rejected` | 服务商拒绝了当前内容 | 查看安全提示、修改内容 |
| `submission_unknown` | 暂时无法确认任务是否已创建 | 系统继续核对，禁止重复提交 |
| `provider_failed` | 云端生成失败 | 查看服务商错误、重新估价后重试 |
| `result_download_failed` | 云端已生成，保存到 EZ 失败 | 继续重试下载，不重新生成 |
| `cost_limit_exceeded` | 预计费用超过你的上限 | 调整参数或预算 |

错误详情必须保留 provider request id，但对普通用户隐藏敏感 payload。

---

## 15. 运营、观测与审计

### 15.1 指标

- Provider 连接测试成功率。
- 各 Provider 创建任务成功率。
- queued/running 平均时长。
- 状态查询失败率。
- 结果下载成功率。
- 重复提交拦截次数。
- 估价与实际费用偏差。
- 每用户/Provider 并发。
- 401、402、429、内容拒绝和服务端错误分布。

### 15.2 审计事件

```text
provider_connection.created
provider_connection.tested
provider_connection.updated
provider_connection.disabled
provider_connection.deleted
generation_card.enabled
generation_card.disabled
cloud_job.estimated
cloud_job.submitted
cloud_job.cancel_requested
cloud_job.completed
cloud_job.failed
cloud_job.result_downloaded
```

审计事件只保存连接 ID/别名、provider、model、user id 和 request id，不保存密钥。

### 15.3 健康状态

云端任务不占用本地 `P/A/V` 资源圆点。

建议：

- 本地资源指示器继续只表达本地运行时。
- 云端任务状态显示在任务卡。
- 设备管理的“API 服务”页签显示每个连接的独立健康状态与最后验证时间。
- 不增加第五个始终闪烁的 `CLOUD` 顶部资源圆点，避免混淆“资源占用”和“外部任务状态”。

---

## 16. 兼容与迁移

### 16.1 第一阶段兼容策略

- 现有 workflow 卡片继续由当前接口生成。
- 新 `/api/generation-cards` 聚合现有 workflow 卡片与用户 API 卡片。
- 前端逐步切换到新接口，旧 `/api/workflows` 保留给管理器和外部调用方。
- 本地提交可由新入口转发到现有 `/api/generate` 或内部服务函数。
- 不修改 workflow JSON 和 `workflow_editor_config` 的现有真源关系。

### 16.2 名称策略

- 用户主界面逐步把“workflow 卡片”称为“生成卡片”或“生成能力”。
- 管理后台继续保留“Workflow 管理”，因为那里管理的是实际 ComfyUI 文件。
- 设备管理窗口统一展示计算设备与 API 接入点；Workflow 管理仍只管理 ComfyUI workflow 文件与元数据。
- “设备管理”是用户入口名称；代码和接口使用 `AccessPoint` 避免把 API 误建模为 ComfyUI device。

### 16.3 排序与 NEW

- 用户新启用的 API 卡片默认排在当前个人卡片前方。
- 使用独立 `NEW` badge，不写入 tags。
- 本地 workflow 与 API card 分别有稳定 ID，排序不能只依赖文件名。
- 接入点 ID 使用 `device:` / `api:` 前缀，不能把 node id、connection id 和卡片 id 混用。

---

## 17. 分期计划

### Phase 0：冻结契约与安全基线

交付：

- `GenerationCard` schema。
- `Executor` interface。
- `AccessPointView` schema 与设备/API 权限矩阵。
- `ProviderManifest` schema。
- 设备管理 PC/手机交互规格与深链返回协议。
- 数据库迁移设计。
- 密钥加密与 SSRF 策略测试。
- MiniMax H3 字段/状态/费用映射表。

退出条件：安全评审通过，确认不会把密钥写入日志、历史和浏览器。

### Phase 1：MiniMax 最小闭环

交付：

- 现有设备管理窗口新增“全部 / 计算设备 / API 服务”页签、接入点摘要和添加接入点分流。
- MiniMax 连接新增、测试、编辑、删除。
- MiniMax H3 能力启用与卡片生成。
- 云端字段表单、提交前估价。
- 创建任务、轮询、状态恢复。
- 结果下载、缩略图、历史入库。
- queued 取消与 running 不可取消语义。
- 单用户连接隔离。

建议第一条真实能力：`MiniMax-H3 多模态参考视频`，先开放 prompt + 1-5 张参考图，与当前本地 H3 形成可对照的双执行器；随后再开放云端 T2V、首尾帧、视频/音频参考和更高素材上限。

### Phase 2：统一卡片与本地/云端选择

交付：

- `/api/generation-cards` 聚合接口。
- 主卡片列表来源筛选。
- H3 卡片内本地标准/本地加速/云端切换。
- 动态字段差异展示。
- 自动选择开关与预算上限。

### Phase 3：第二批 Provider

依次接入：

1. 阿里云百炼。
2. OpenAI。
3. Google Vertex AI。
4. 火山方舟。

每家必须完成连接、能力卡、真实提交、恢复、下载、费用和错误验证，不以“配置页能保存 Key”冒充接入完成。

### Phase 4：Provider Plugin 与共享策略

候选能力：

- 管理员安装 Provider Plugin。
- 团队共享连接与角色权限。
- 组织预算。
- Provider 价格清单自动更新与人工确认。
- 跨 Provider 智能路由。

---

## 18. 验收标准

### 18.1 产品验收

- 无 API 连接的用户不能选择或提交云端执行器。
- 用户不离开设备管理窗口即可添加设备或 API 接入点，并能清楚区分两类对象。
- 普通用户不能编辑共享设备，也不能看到其他用户 API 接入点；管理员仍不能查看 API Key 明文。
- 用户连接成功后，只生成其主动启用的卡片。
- 用户只能看到和使用自己的连接与卡片。
- 卡片明确显示本地/API、Provider、Model 和账号别名。
- 切换执行器时不兼容字段有明确提示，不静默丢失。
- 云端提交前显示费用预估和付费账号。
- 云端作品进入现有任务列表与历史。

### 18.2 安全验收

- 浏览器存储、API 返回、日志、SQLite 普通字段和历史中均找不到明文 Key。
- 修改 user id、connection id、card id 不能访问他人连接。
- 任意 URL、localhost、私网、云元数据地址和恶意重定向被阻止。
- 删除连接后密文消失，历史作品仍可访问。
- 主密钥缺失时系统拒绝解密并清晰报错，不把密文当 Key 调用。

### 18.3 任务验收

- 创建任务只发生一次，双击不能重复扣费。
- 服务重启后能恢复 provider task 查询。
- Provider running 阶段不能取消时，EZ 不显示假取消成功。
- 云端成功但本地下载失败时只重试下载，不重新生成。
- 结果 URL 过期前已落盘到 `data/outputs`。
- 任务卡不显示虚假节点进度或随机百分比。

### 18.4 MiniMax 真实验收

- 测试无效 Key、余额不足、限流、内容拒绝和服务端错误。
- 跑通至少一次文生视频或参考生视频真实任务。
- 保存 provider task id、usage、估价、实际状态和本地输出。
- 验证 queued 取消。
- 验证 running 不可取消的 UI 与错误文案。
- 服务重启后继续查询并完成下载。
- 同一用户本地 H3 与云端 H3 任务来源展示正确。

### 18.5 浏览器验收

- PC 1440×960：设备管理的全部/设备/API 页签、接入点详情、连接向导、卡片启用和生成提交无横向溢出。
- 手机 390×844：添加接入点分流、密钥输入、连接测试、模型勾选、费用确认和任务卡可完整操作。
- 从云端锁定卡片深链到设备管理添加 API，完成或取消后都能回到原卡片上下文。
- 密钥字段关闭页面再返回时不回填明文。
- 连接失效卡片保留并显示修复入口。

---

## 19. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| Provider API 经常变化 | 卡片失效、参数错误 | Manifest 版本化；Adapter contract test；连接健康检查 |
| 密钥泄露 | 用户资金与账号风险 | 服务端认证加密、全链路脱敏、不可回显 |
| 任意 Base URL | SSRF/内网攻击 | 官方 host 白名单；自定义连接后置且受限 |
| 重复提交 | 重复扣费 | client request id、幂等记录、submission unknown 恢复 |
| 价格变化 | 预估不准 | pricing manifest 版本与时间；明确“以账单为准” |
| Provider URL 过期 | 历史作品失效 | 成功后立即下载本地 |
| 卡片数量爆炸 | 用户找不到常用能力 | 用户主动启用；按来源/能力筛选；合并等价执行器 |
| 强行统一参数 | 用户误以为能力相同 | executor-specific schema；差异提示；语义不同则拆卡 |
| 云端任务占用本地队列 | 本地吞吐被错误限制 | 独立 Cloud Dispatcher 与 Provider semaphore |
| 连接测试产生费用 | 用户投诉 | 优先无计费 endpoint；可能计费时提前提示 |
| 统一窗口造成权限误解 | 用户误以为能编辑共享设备或管理员能看私钥 | 卡片标注所有者/管理范围；服务端权限过滤；分类型表单 |
| 把 API 强塞进 device/instance 表 | 生命周期、端口和状态语义混乱 | 只统一 `AccessPointView`；底层领域模型与执行器保持分离 |

---

## 20. 默认决策

以下作为开发启动时的默认决策，不再等待额外确认：

1. 不新增“API 接口专区”；复用现有“设备管理”，内部统一称为“生成接入点”。
2. 云端采用用户自带 Key，不使用平台统一 Key。
3. 连接默认仅本人可见、本人可用。
4. 密钥服务端 AES-256-GCM 加密，不在浏览器持久化。
5. 首版只支持官方 Provider Adapter，不支持任意请求 JSON。
6. 首个 Provider 是 MiniMax，首个闭环模型是 MiniMax-H3。
7. 用户连接成功后仍需主动启用模型卡片。
8. 云端任务独立调度，不进入本地 ComfyUI 全局队列。
9. 自动选择默认不允许产生费用。
10. 云端结果必须下载到本地后才算 EZ 任务完成。
11. 本地与云端只有产品语义一致时才合并为同一卡片。
12. DEVICE、API、NEW 使用独立 badge，不写入 tags。
13. API 在界面上按远程接入点管理，但底层不伪装成 ComfyUI instance。
14. 普通用户可管理自己的 API 接入点；计算设备继续沿用现有管理员与共享权限。

---

## 21. 开发启动前必须产出的配套规格

进入编码前，还需从本策划拆出五份实现规格：

1. `Access Point UI Spec`：设备管理信息架构、桌面/手机布局、状态、权限、空态、深链和焦点行为。
2. `Provider Security Spec`：加密、密钥轮换、SSRF、日志脱敏、权限测试。
3. `Generation Card Schema Spec`：字段类型、卡片合并、executor-specific UI、版本迁移。
4. `Cloud Job Runtime Spec`：幂等、状态恢复、轮询、callback、取消、下载。
5. `MiniMax Adapter Contract`：每个能力的 payload、素材限制、状态、错误、费用和真实 smoke。

在这四份规格与测试清单完成前，不应直接把 API Key 表单和 MiniMax 请求代码塞进当前 `app.py`；否则首家能跑，第二家开始就会重构。

---

## 22. 官方参考资料

以下链接用于后续 Provider Adapter 实现时核对实时契约；模型、价格、字段和限制可能变化，开发与上线前必须重新验证。

### MiniMax

- 创建视频任务：<https://platform.minimaxi.com/docs/api-reference/video-generation-v2-create>
- 查询视频任务：<https://platform.minimaxi.com/docs/api-reference/video-generation-v2-query>
- 取消或删除任务：<https://platform.minimaxi.com/docs/api-reference/video-generation-v2-delete>
- 按量计费：<https://platform.minimaxi.com/docs/guides/pricing-paygo>

### OpenAI

- 图片生成与编辑：<https://developers.openai.com/api/docs/guides/image-generation>
- 视频生成：<https://developers.openai.com/api/docs/guides/video-generation>
- 语音生成：<https://developers.openai.com/api/docs/guides/text-to-speech>

### 阿里云百炼

- 图生视频 API：<https://help.aliyun.com/en/model-studio/image-to-video-general-api-reference>
- 视频生成能力：<https://help.aliyun.com/en/model-studio/use-video-generation>

### Google Vertex AI

- Generative AI on Vertex AI：<https://docs.cloud.google.com/vertex-ai/generative-ai/docs>

### 火山方舟

- 方舟产品与模型入口：<https://www.volcengine.com/product/ark>

---

## 23. Phase 1 决策记录（2026-08-11）

本节覆盖已确认的实现边界，优先级高于本文前面对 MiniMax H3 的假设：

1. **首期 Provider**：公开 MiniMax API 的 `MiniMax-Hailuo-2.3` 图生视频，不宣称 H3 公共 API 能力；本地 H3 继续走现有 ComfyUI 工作流。
2. **首期输入**：只接受 1 张参考图片、提示词、6/10 秒、768P/1080P。多图、参考视频、首尾帧和 H3 专用字段不进入首期卡片。
3. **额度与扣费**：额度/费用查询是 best-effort 提示，不是提交前置条件。查询失败、余额为 0 或无法读取时仍允许提交；MiniMax 返回的欠费、积分不足、鉴权失败和内容审核错误原样映射给用户。
4. **连接归属**：API 接入点默认仅创建者可见、可编辑和可使用，不共享其他用户的 Key。
5. **素材同意**：首次使用每个 Provider 时明确提示素材会发送到远端；连接级记住同意，Key 和图片均不写入浏览器本地存储。
6. **密钥保护**：后端使用 `EZ_PROVIDER_SECRET_KEY` 派生的 AES-256-GCM 加密保存，日志、历史和接口响应不返回明文。
7. **执行隔离**：云端任务由 `scripts/cloud_worker.py` 独立进程负责提交、轮询和下载，App 重启不应重新创建已有 `provider_task_id` 的任务。
8. **卡片策略**：Phase 1 云端卡片与本地工作流卡片独立展示；待 executor 与字段契约稳定后再讨论同能力合并。

## 24. 多模态接入决策记录（2026-08-12）

本节替代第 23 节中“只开放图生视频”的首期能力边界；安全、幂等、素材同意和“不因额度查询阻止提交”的规则继续有效。

1. **视频卡片**：`MiniMax-Hailuo-2.3` 图生视频，1 张必填参考图，6/10 秒，768P/1080P，异步创建、轮询并下载结果。
2. **图片卡片**：`Image 01` 图片生成，支持纯文生图和 1 张可选人物参考图，结果同步返回并保存进 EZ 历史。
3. **语音卡片**：`Speech 2.8 HD` 同步语音合成，支持音色、情绪和 0.5–2.0 倍语速，结果保存为 MP3。
4. **用量信息**：Token Plan Key 调用官方 `/v1/token_plan/remains` 并按模型显示当期剩余/总次数；按量付费因没有已验证的公开余额 API，只展示 MiniMax 账单入口和 EZ 本地提交/完成/处理中/失败次数。
5. **费用边界**：查询失败、返回 0 或套餐不覆盖当前模型均不阻止提交；远端的余额不足、套餐次数耗尽、鉴权或内容审核信息映射回用户。
6. **H3 边界更新**：MiniMax 官方接口概览现已公开 H3 能力，但本轮不在未完成端点与素材契约验证前替换稳定的 Hailuo 2.3 卡片；H3 作为后续独立 Adapter 适配，不与本地 DGX H3 容器混为同一执行器。

实现与验收以 `docs/API_PROVIDER_HUB_IMPLEMENTATION_SPEC.md`、Provider Adapter 实际返回和官方 API 文档为准。

## 25. H3 V2 与音乐接入决策记录（2026-08-12）

本节替代第 24 节第 6 项的暂缓边界。官方 H3 V2 与音乐生成契约已经逐字段核验，旧 Hailuo 2.3 卡继续保留兼容既有任务。

1. **H3 独立卡片**：`MiniMax-H3` 使用 `/v2/video_generation`，支持纯文本、首帧、首尾帧和多模态参考四种模式；任务通过 `/v2/query/video_generation/{task_id}` 查询并从 `task.content.url` 下载。
2. **H3 素材边界**：首尾帧模式与多模态参考模式互斥；当前 EZ 表单每种参考类型接入 1 个素材（参考图片、参考视频、参考音频），覆盖全部官方输入类型，但暂不开放官方同类型多素材上限。
3. **H3 参数**：时长 4–15 秒，分辨率 768P/2K；文生视频必须选择明确比例，首帧/首尾帧跟随图片，多模态参考可选择固定比例或 adaptive。
4. **本地直传限制**：参考素材通过用户资产库转为 Data URI。为确保 Base64 后的总请求体不超过官方 64MB 限制，EZ 将本地素材原始字节合计限制为 45MB；单音频仍限制为 15MB。
5. **音乐卡片**：`music-3.0` 使用 `/v1/music_generation`，提供自填歌词、自动作词和纯音乐三种创作路径，非流式返回 hex MP3 并进入统一任务历史。MiniMax 自 2026-08-20 起不再向新用户开放付费音乐/歌词 API，只有此前已有付费 Music API 权限的账号可继续调用；Token Plan Key 本身不证明该账号有 Music entitlement，`2153` 后卡片必须标记为不可提交。
6. **执行器隔离**：云端 H3 与 DGX 本地 H3 是两套独立 executor。设备实例名、容器状态和本地画质档不进入云端 API 请求。

## 26. 普通 API 与 Token Plan 能力收敛（2026-08-22）

本节替代此前“非 H3 卡片统一 Token Plan 优先”的粗粒度判断：

1. **普通 API**：可开启 H3、Hailuo、Image 01、Speech 2.8 HD；Music 3.0 仅对 2026-08-20 前已有付费 Music API 权限的账号保留。
2. **Token Plan（原 Coding Plan）**：Image 01 与 Speech 2.8 HD 属于当前明确覆盖；Hailuo 仅在 `/v1/token_plan/remains` 实际返回 `video` 权益时可开启；H3 被官方当前套餐说明明确排除；Music 同样需要历史 entitlement。
3. **文本模型**：M3 / M2.7 等属于文本 API 能力，当前没有文本结果生成卡，不因 `/v1/models` 返回这些模型就在创作区制造卡片。
4. **事实优先级**：`/v1/models` 只证明 Key 鉴权与区域，不能证明媒体 entitlement；Token Plan 额度项可证明 Hailuo 视频权益；Provider `2153` 可证明 Music 拒绝。已被拒绝的卡片原位停用，保留连接与历史任务。
