# 用户资源库与生成素材去重开发方案

**文档状态**：Draft / 开发前方案

**版本**：`user-asset-library.v0.2`

**日期**：2026-08-11

**适用项目**：`ez-comfyui-showcase`

**本轮边界**：定义资源库产品、界面、用户隔离、资产身份、EZ 主存储、DGX/云端副本、清理迁移、接口和验收规则；本轮不修改前端、后端、数据库或 DGX 文件。

---


## 1. 结论先行

需要建立独立的**用户资源库（Asset Library）**，并把现有“每个表单上传一次文件”的机制升级为“上传一次，生成稳定资产，后续任务只引用资产”。

真正需要解决的不是缩略图展示，而是四个问题：

1. 同一用户重复上传同一文件时，EZ 本地不能继续产生多个物理副本。
2. 同一资产重复用于 i2i、i2v、音色克隆或参考视频时，DGX 不能每个任务重新存一份。
3. 资产被多个任务、项目和历史引用时，删除必须安全，不能误删仍在使用的文件。
4. 用户必须能看见、分类、搜索、复用、下载和管理自己的全部参考素材。

最终链路：

```text
用户上传 / 从资源库选择
          ↓
用户资产 Asset（稳定 asset_id）
          ↓
EZ 原始文件 + 运行时变体（按内容去重）
          ↓
AssetRef 写入表单、任务、项目与历史
          ↓
执行前解析
  ├── 本机运行：读取 EZ 运行时变体
  ├── DGX ComfyUI：复用或创建远端 Replica
  └── 云端 API：复用或创建 Provider Replica
          ↓
任务结束只解除任务 pin，不重复保存参考原文件
```

首版默认决策：

- 用户侧入口名称固定为“资源库”。
- 资源库只展示当前用户自己的资产。
- 顶部工具栏提供稳定入口；参考输入框的 `＋` 同时提供“上传新文件”和“从资源库选择”。
- 管理模式与选择模式复用同一套资源库组件。
- 默认按上传时间倒序展示。
- 图片、视频、音频全部纳入统一资产模型，但保留各自元数据与预览方式。
- 文件夹和项目采用数据库中的虚拟集合，不复制物理文件。
- 同一用户完全相同的文件只保存一份原始 Blob。
- DGX 副本是可回收缓存，不是资源库真源。
- 删除历史任务不再自动删除资源库资产。
- 资源库删除先进入回收站；只有无引用、无运行任务 pin 时才能物理清理。

---

## 2. 当前根因

### 2.1 当前上传行为

现有接口：

- `POST /api/upload-image`
- `POST /api/upload-video`
- `POST /api/upload-audio`

每次上传都会生成新的时间戳 + 随机数文件名，并写入：

```text
COMFYUI_INPUT/{user_id}/{YYYY-MM-DD}/{random_filename}
```

影响：

- 同一个文件上传十次，会被当作十个不同文件。
- 系统没有稳定 `asset_id`，只能用相对文件名表达引用。
- 无法在用户界面中可靠合并重复素材。
- 文件名变化导致 DGX 无法识别“以前已经同步过”。

### 2.2 当前格式处理会丢失“原件”概念

- 图片上传可能转为 PNG 后直接保存，原始容器和原文件名不再是稳定真源。
- 音频上传会转成 16kHz、单声道 WAV 后保存，适合部分运行时，但不等于用户原始音频。
- 视频目前主要保存上传文件本身并探测元数据。

资源库必须同时区分：

```text
Original Blob   用户原始文件，用于下载、归档和重新生成变体
Runtime Variant 模型/节点实际使用的安全规范化版本
Preview Variant 缩略图、视频封面、音频波形等界面预览
```

不能继续把“运行时转换结果”当成用户唯一原件。

### 2.3 当前 DGX 同步行为

任务准备阶段的 `modules/comfyui_upload.py` 会扫描 workflow 中的：

- `LoadImage`
- `LoadVideo`
- `VHS_LoadVideo`
- `LoadAudio`
- `EZ_TTS_Service.reference_audio`
- Director timeline 媒体

随后通过 ComfyUI `/upload/image` 上传到目标实例，并设置 `overwrite=true`。

当前缺失：

- 资产身份。
- 远端副本登记。
- 远端存在性验证。
- 同一副本并发上传锁。
- 远端缓存保留与回收策略。
- 设备多个实例是否共享同一 input root 的明确配置。

所以根因不是 ComfyUI 本身，而是 EZ 每次只知道“本任务引用了一个文件名”，不知道“这个资产已经存在于该 DGX 存储范围”。

### 2.4 当前删除行为

当前永久删除历史记录时，如果某个上传源文件没有被其他历史引用，系统可能直接删除该源文件。

引入资源库后必须改变语义：

- 历史记录删除：只删除历史与资产之间的引用。
- 资源库删除：由用户在资源库中单独执行。
- 物理清理：只由统一生命周期服务在确认无引用、无 pin、超过回收期后执行。

否则用户删除一条历史记录，可能意外删除仍想保留在资源库里的参考素材。

### 2.5 Director 资产不能继续形成孤岛

Director Console 已有 session-scoped `director_assets` 与独立文件目录。新资源库不能再新增第三套互不相认的素材系统。

目标关系：

```text
核心资源库 Asset
    ├── 快速生成 AssetRef
    ├── Director Session Asset Link
    ├── Generation History Asset Link
    └── Cloud / DGX Replica
```

Director 首版可以保留兼容表，但新上传应逐步改为创建核心 `asset_id`，session 只保存引用、角色和保留策略。

---

## 3. 产品目标与非目标

### 3.1 产品目标

1. 用户可以按时间倒序查看自己的图片、视频和音频。
2. 用户可以预览、查看元数据、下载、改名、分类、移动、删除和恢复资产。
3. 用户可以从参考输入框直接打开资源库并选择兼容素材。
4. 用户可以在资源库管理模式中，把选中素材添加到当前打开的生成任务。
5. 同一用户重复上传完全相同的文件时，不产生新的物理原件。
6. 同一资产重复用于同一 DGX input 存储范围时，不重复上传远端副本。
7. 远端副本被清理或丢失后，系统可以检测并自愈一次。
8. 所有资产、集合、预览和下载都严格按用户隔离。
9. 大文件支持可观察上传进度；后续支持断点续传。
10. 存储占用、可回收空间和去重节省可被用户和管理员理解。

### 3.2 非目标

- 首版不做公开素材社区或跨用户市场。
- 首版不默认共享用户资产给其他账号或管理员。
- 首版不自动用 VLM 分析所有私人素材内容。
- 首版不通过感知哈希自动合并“看起来相同但字节不同”的文件。
- 首版不把生成结果全部自动塞进资源库，避免输入素材与作品历史混淆。
- 首版不把虚拟文件夹映射成真实磁盘目录。
- 首版不承诺 DGX 缓存永久存在；它是可重建副本。
- 首版不删除任何旧 DGX 文件，必须先完成盘点、映射和 dry-run。

---

## 4. 核心概念与边界

| 概念 | 含义 | 是否用户可见 |
|---|---|---|
| `Asset` | 用户拥有的逻辑资源，有稳定 `asset_id` | 是 |
| `Original Blob` | 用户上传的原始字节文件 | 通过下载使用 |
| `Variant` | 规范化、缩略图、封面、波形等派生文件 | 部分可见 |
| `AssetRef` | 表单、任务、历史、Director、项目对 Asset 的引用 | 间接可见 |
| `Collection` | 虚拟文件夹或项目集合，不复制文件 | 是 |
| `Replica` | DGX、对象存储或 Provider 中的远端副本 | 状态摘要可见 |
| `Pin` | 活跃任务对资产/副本的临时保护 | 否 |
| `Alias` | 旧相对文件名或再次上传时的原始文件名 | 否 |

### 4.1 资产与作品历史的关系

- 资源库主要管理**生成输入素材**。
- 任务列表/历史主要管理**生成输出作品**。
- 用户可以在历史中选择“保存到资源库”，将输出提升为新的输入资产。
- 不能默认把每个生成结果自动加入资源库，否则资源库会再次成为无法管理的垃圾场。

### 4.2 资产与项目的关系

项目/文件夹只是组织方式：

- 一个资产可以加入多个项目或集合。
- 加入集合不复制物理文件。
- 从集合移除不删除资产。
- 删除集合默认只删除集合关系，不删除其中资产。

---

## 5. 用户流程

### 5.1 第一次上传并生成

1. 用户在 i2i/i2v 参考输入框点击 `＋`。
2. 选择“上传新文件”。
3. 上传接口计算 SHA-256、验证格式并探测元数据。
4. 系统创建 Asset、Original Blob、Runtime Variant 和 Preview Variant。
5. 参考输入框保存 `asset_id`，立即显示缩略图。
6. 提交任务时，后端根据执行器解析对应 Variant。
7. DGX 没有 Replica 时只同步一次，并登记远端位置。
8. 任务和历史保存 `asset_id` 快照，不再以随机文件名作为唯一身份。

### 5.2 重复上传同一文件

1. 用户再次上传完全相同的文件。
2. 服务端按当前用户 + 原始 SHA-256 命中已有 Asset。
3. 不创建第二份 Original Blob。
4. 返回已有 `asset_id` 与 `deduplicated=true`。
5. 前端提示“资源库中已存在，已直接引用”。
6. 新文件名作为 Alias 保存，方便搜索，但不生成第二张默认资源卡。

### 5.3 从参考输入框选择资源

1. 用户点击 `＋ → 从资源库选择`。
2. 资源库进入 picker mode，只展示当前字段接受的媒体类型。
3. 多参考字段允许按模型上限多选。
4. 选中后点击“添加 N 项”。
5. 素材进入参考输入框并按选择顺序编号为 `@图1/@图2`、`@视频1`、`@音频1`。
6. 用户可继续拖动调整顺序；调整后 prompt 引用提示同步更新。

### 5.3.1 需要素材时自动出现资源库指示

资源库入口不能依赖用户先知道系统有这个能力。快速生成表单应根据当前 workflow 和动态选项的字段能力，自动判断此刻是否需要图片、视频或音频，并在对应输入位置显示就地资源库指示。

交互状态固定为：

| 当前状态 | 就地表现 | 用户动作 |
|---|---|---|
| 必填且为空 | 显示“此功能需要参考图片/视频/音频”，主按钮“从资源库选择”，次按钮“上传新文件” | 点击后进入已过滤的 picker |
| 可选且为空 | 显示轻量提示“可从资源库添加参考素材” | 不阻塞首次生成 |
| 已有素材 | 显示缩略图/封面/波形，末尾保留 `＋` 与资源库图标 | 继续添加或替换 |
| 数量已满 | 隐藏添加按钮，显示“已达到此模型上限” | 允许删除或排序 |
| 当前模式不使用素材 | 隐藏指示，已选素材在当前草稿中标记为 inactive，不进入本次提交 | 切回原模式时恢复 |

关键规则：

- **自动出现指示，不自动弹出窗口**。自动开弹窗会打断用户切换 workflow、音色模式或 H3 参考模式；只有用户点击指示后才打开资源库。
- 指示必须出现在实际需要素材的输入区内，不使用脱离上下文的全局 toast 或悬浮球。
- 文案和 icon 跟随字段类型变化，例如“从资源库选择图片”“从资源库选择视频”“从资源库选择参考音频”；混合参考字段统一显示“从资源库选择素材”。
- 点击时携带 `source_field_key`、`accept_kinds`、`min_items`、`max_items`、`per_kind_limits` 和当前已选 `asset_id`，资源库打开后直接进入相应选择上下文。
- 选择完成后返回原字段、恢复焦点，并在原位置展示结果；不能把用户留在独立资源库页面里重新寻找任务。
- 提交前仍由后端按同一字段能力契约校验；前端指示不是权限或数量校验的唯一真源。

### 5.4 从资源库添加到当前任务

1. 用户从顶部入口打开资源库管理模式。
2. 如果当前页面存在已打开的生成任务表单，资源卡提供“添加到当前任务”。
3. 系统根据当前 workflow schema 判断可用类型和剩余数量。
4. 不兼容资产禁用并解释原因。
5. 如果当前没有可接收素材的表单，该动作隐藏，不要求用户先选 workflow。

### 5.5 删除资产

1. 用户点击删除。
2. 系统展示资产引用摘要：项目数、草稿数、历史任务数、是否有活跃任务。
3. 有活跃任务 pin 时禁止删除。
4. 普通删除进入回收站，卡片从默认资源库消失。
5. 回收期内可以恢复。
6. 永久删除只有在无阻塞引用时执行；有历史引用时提示会失去“复刻/重试”能力。
7. 物理清理由后台生命周期服务完成，前端不直接操作磁盘路径。

---

## 6. 信息架构与入口

### 6.1 全局入口

在主站顶部工具栏增加稳定的“资源库”入口，图标使用照片堆叠/媒体库语义。

选择稳定菜单而不是常驻悬浮球，原因：

- 资源库是高频、跨 workflow 的正式能力，不是临时快捷动作。
- 悬浮球会遮挡手机输入和任务操作区。
- 顶部入口更容易表达存储异常、处理失败或待清理提醒。

PC：图标 + “资源库”文字。

手机：保留图标；若顶部空间不足，放入固定工具菜单，但参考输入框仍有直接入口。

### 6.2 两种打开模式

#### 管理模式

从顶部入口打开，用于：

- 浏览全部资产。
- 搜索、筛选、排序。
- 文件夹/项目管理。
- 查看详情和引用。
- 下载、删除、恢复。
- 查看存储用量。

#### 选择模式

从参考输入框打开，用于：

- 按当前字段过滤兼容媒体。
- 单选或多选。
- 保持顺序。
- 快速上传新素材。
- 把选择结果返回原输入框。
- 保留来源字段上下文，关闭或完成选择后返回触发它的输入位置。
- 根据动态表单当前状态过滤类型、数量、时长和大小；不让用户先选中再在提交阶段才发现不兼容。

两种模式共用列表、缩略图、筛选和预览组件，避免维护两套资源库。

### 6.3 资源库页面结构

```text
资源库
├── 顶部工具栏
│   ├── 搜索
│   ├── 上传
│   ├── 视图切换
│   └── 存储用量
├── 系统分类
│   ├── 全部
│   ├── 图片
│   ├── 视频
│   ├── 音频
│   ├── 最近使用
│   ├── 未归档
│   └── 回收站
├── 我的项目/文件夹
│   └── Collection Tree
├── 资源网格/列表
└── 详情栏
    ├── 预览
    ├── 元数据
    ├── 所属项目
    ├── 使用位置
    └── 下载/删除
```

### 6.4 默认排序与筛选

默认：`uploaded_at DESC`。

可选排序：

- 上传时间。
- 最近使用。
- 文件大小。
- 名称。
- 时长（视频/音频）。

筛选：

- 媒体类型。
- 文件格式。
- 项目/文件夹。
- 上传日期。
- 尺寸/方向。
- 时长区间。
- 是否正在使用。
- 是否已同步到当前执行器。

首版不把几十种技术筛选全部铺在首屏。高频媒体类型用页签，其余进入“筛选”弹层。

---

## 7. 资源卡与界面设计

### 7.1 资源卡共同信息

每张资源卡至少显示：

- 缩略图/视频封面/音频波形。
- 文件类型 icon。
- 用户可读名称。
- 文件大小。
- 上传时间。
- 选中状态。
- 更多操作。

文件扩展名不是唯一类型依据，类型以服务端验证后的 MIME + 媒体探测结果为准。

### 7.2 图片卡

显示：

```text
[缩略图]
IMAGE  1536 × 2720  4.8 MB
```

详情补充：

- 原始格式。
- 颜色模式。
- EXIF 方向是否已处理。
- Runtime Variant 尺寸与格式。
- 使用次数。

### 7.3 视频卡

显示：

```text
[视频封面 + 播放 icon]
VIDEO  1920 × 1080  00:08  18.2 MB
```

详情补充：

- fps。
- 视频 codec。
- 是否包含音轨。
- 音频 codec。
- 运行时兼容状态。

预览和下载必须支持 HTTP Range，不能为播放八秒视频一次性把完整文件读入内存。

### 7.4 音频卡

显示：

```text
[静态波形 + 播放 icon]
AUDIO  00:12  48 kHz stereo  2.3 MB
```

详情补充：

- 原始采样率、声道、codec。
- Runtime Variant，例如 `16kHz mono PCM WAV`。
- 是否有逐字稿或用户描述。
- 作为参考音色使用的次数。

音频预览复用现有 Web Audio 播放原则，不叠加浏览器原生 controls 与第二套播放按钮。

### 7.5 重复上传反馈

重复文件不能静默消失，也不能再生成第二张卡。

反馈：

> 资源库中已存在“原文件名”，已直接添加到当前参考素材。

如果新上传文件名不同：

- 保留新名称为搜索 Alias。
- 默认展示用户最近一次设置的资源名称。
- 不覆盖项目归类、标签和描述。

### 7.6 批量操作

选择多项后显示底部操作栏：

- 添加到当前任务（有兼容表单时）。
- 添加到项目/文件夹。
- 下载。
- 删除。
- 取消选择。

批量下载建议生成异步 ZIP；不能在请求线程里同步压缩大量视频。

### 7.7 PC 低保真线框

目标视口 `1440×960`：

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ 资源库   128 项                                  [搜索____] [上传资源] [×] │
├───────────────┬──────────────────────────────────────────────┬───────────────┤
│ 全部      128 │ [图片 86] [视频 24] [音频 18] [筛选] [最新] │ 资源详情      │
│ 图片       86 │                                              │               │
│ 视频       24 │ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ │ [大预览]      │
│ 音频       18 │ │缩略图  │ │视频封面│ │波形    │ │缩略图  │ │ portrait.png  │
│ 最近使用      │ │IMAGE   │ │VIDEO   │ │AUDIO   │ │IMAGE   │ │ 1536×2720    │
│ 未归档        │ │4.8 MB  │ │00:08   │ │00:12   │ │2.1 MB  │ │ 4.8 MB       │
│ 回收站        │ └────────┘ └────────┘ └────────┘ └────────┘ │ 项目 / 使用处 │
│               │                                              │ [下载] [删除] │
│ 我的项目      │ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐ │               │
│  产品海报     │ │        │ │        │ │        │ │        │ │               │
│  角色短片     │ └────────┘ └────────┘ └────────┘ └────────┘ │               │
├───────────────┴──────────────────────────────────────────────┴───────────────┤
│ 存储 12.4 GB / 50 GB · 去重节省 8.7 GB                                    │
└──────────────────────────────────────────────────────────────────────────────┘
```

管理模式使用全屏 `v4-overlay.page`；详情栏宽度约 `360–420px`，关闭详情后网格自动扩展。

### 7.8 手机低保真线框

目标视口 `390×844`：

```text
┌──────────────────────────────┐
│ 资源库              [上传][×]│
│ [搜索资源________________]   │
│ [全部] [图片] [视频] [音频]  │
│ [我的项目 ▾] [筛选] [最新 ▾]│
│                              │
│ ┌──────────┐ ┌──────────┐    │
│ │ 缩略图   │ │ 视频封面 │    │
│ │ IMAGE    │ │ VIDEO    │    │
│ │1536×2720 │ │00:08     │    │
│ │4.8 MB    │ │18.2 MB   │    │
│ └──────────┘ └──────────┘    │
│ ┌──────────┐ ┌──────────┐    │
│ │ 波形     │ │ 缩略图   │    │
│ │ AUDIO    │ │ IMAGE    │    │
│ │00:12     │ │1024×1024 │    │
│ └──────────┘ └──────────┘    │
│                              │
│ 存储 12.4 / 50 GB            │
└──────────────────────────────┘
```

手机详情使用全屏 sheet；选择模式底部固定“添加 N 项”，但必须为网格保留安全区，不能遮挡最后一行。

### 7.9 视觉方向

延续主站深色玻璃，但资源库要更接近“数字片库/接触表”：

- 缩略图是视觉主角，装饰弱于内容。
- 图片、视频、音频 icon 使用同一线性图标体系。
- 选中状态使用清晰边框、勾选和序号，不只改变颜色。
- 图片不裁切关键内容；网格缩略图可以 `cover`，详情预览必须 `contain`。
- 动画只用于上传进度、处理状态和选择反馈，不对整个网格持续漂浮。

---

## 8. 分类、文件夹与项目

### 8.1 自动分类

系统自动提供虚拟分类：

- 图片 / 视频 / 音频。
- 今天 / 本周 / 本月 / 更早。
- 最近使用。
- 未归档。
- 回收站。
- 上传来源：快速生成、Director、历史保存、API 导入。

这些分类由查询生成，不创建物理目录。

### 8.2 手动文件夹与项目

采用 `Collection`：

- 支持父子层级。
- 一个 Asset 可属于多个 Collection。
- Collection 可以标记为 `folder` 或 `project`，但底层结构一致。
- 移动/复制 UI 实际只改变关系表。
- 删除 Collection 默认保留 Asset。

### 8.3 标签与描述

用户可手动添加：

- 显示名称。
- 标签。
- 描述。
- 角色/场景/产品等用途标签。

首版不自动调用 VLM 识别隐私内容。后续若增加“智能整理”，必须由用户主动开启，并明确模型、传输位置和费用。

---

## 9. 本地存储与去重架构

### 9.1 用户范围去重

默认唯一约束：

```text
(user_id, original_sha256)
```

只在同一用户范围内去重，避免通过上传响应时间或命中状态泄露“其他用户是否拥有该文件”。

跨用户物理去重可作为管理员后续存储优化，但不能改变 API 语义、用户配额或隐私边界。

### 9.2 存储目录

建议：

```text
data/assets/
└── {opaque_user_storage_id}/
    └── objects/
        └── {sha256[0:2]}/
            └── {sha256}/
                ├── original.{ext}
                └── variants/
                    ├── runtime_image.png
                    ├── runtime_audio_16k_mono.wav
                    ├── thumbnail_512.webp
                    ├── video_poster_512.webp
                    └── audio_waveform.json
```

约束：

- 绝对路径不进入 API 返回。
- 用户原文件名只作为元数据，不作为物理路径。
- `opaque_user_storage_id` 不直接使用邮箱或可读账号。
- 临时上传先进入同文件系统 staging，完成校验后原子移动。
- 变体带 `variant_type + transform_version`，转换算法更新时可以重新生成。

### 9.3 原件与运行时变体

#### 图片

- Original：保留用户上传原件。
- Runtime：按当前安全规则处理 EXIF 方向、颜色模式和不兼容容器。
- Preview：WebP/JPEG 缩略图。

#### 视频

- Original：保留原文件。
- Runtime：首版优先直通；只有目标执行器不兼容时生成明确版本的转码变体。
- Preview：封面图 + 元数据。

#### 音频

- Original：保留原文件。
- Runtime：按 workflow/Provider 需要生成，例如 16kHz mono PCM WAV。
- Preview：低码率预览或原始可流式播放版本 + 波形数据。

不能为方便实现把所有音频永久只保存成 16k 单声道。

### 9.4 精确去重与近似重复

首版只做精确 SHA-256 去重。

以下文件不自动合并：

- 相同画面但 EXIF/编码不同的图片。
- 相同音频但封装或采样率不同的文件。
- 相同视频重新编码后的文件。

后续可以用 pHash/音频指纹提示“可能重复”，但只能让用户确认，不能自动删除。

### 9.5 上传幂等与并发

- 客户端生成 `client_upload_id`。
- 客户端可计算 hash 用于即时提示，但服务端 SHA-256 才是去重与安全真源。
- 服务端以 `(user_id, client_upload_id)` 防重复请求。
- SHA 计算完成后，以 `(user_id, sha256)` 获取数据库/文件锁。
- 两个并发上传命中同一 SHA 时，只允许一个写入；另一个等待并复用结果。
- 写数据库与发布文件之间必须有可恢复状态，避免进程中断留下“DB ready 但文件不存在”。
- 图片/视频/音频必须以流式方式写入 staging 并边写边计算 hash；不能沿用一次把整个大视频读入进程内存的实现。

资产状态：

```text
uploading → processing → ready
                     ├── failed
                     └── quarantined
ready → trashed → purged
```

---
## 10. DGX / ComfyUI 副本去重

### 10.1 Replica 不是 Asset

EZ 资源库是资产真源；DGX input 文件只是执行缓存。

每个副本由以下组合唯一识别：

```text
(asset_id, variant_id, target_type, target_storage_scope)
```

不能只用 ComfyUI instance URL 作为 target，因为 A/B/H3 可能共享或不共享实际 input 目录。

### 10.2 `input_storage_scope`

每个设备实例增加内部配置：

```json
{
  "device_id": "dgx-spark",
  "instance_id": "h3",
  "input_storage_scope": "dgx-main-comfy-input"
}
```

规则：

- 确认多个实例共享同一物理 input root 时，使用相同 scope。
- 无法确认时默认 instance-specific，宁可每个独立目录一份，也不能错误引用不存在的文件。
- scope 是存储边界，不是前端展示名称。

### 10.3 稳定远端路径

建议远端相对路径：

```text
ez-assets/{opaque_tenant_token}/{asset_id}/{variant_name}.{ext}
```

约束：

- 不使用用户原文件名。
- 不暴露邮箱、账号或原始 SHA。
- 同一 Asset + Variant 的远端文件名稳定。
- 只有资源库同步器写入 `ez-assets/` 命名空间。
- workflow 编译时把 `AssetRef` 替换为该远端相对路径。

### 10.4 副本解析流程

```text
任务需要 AssetRef
      ↓
查 asset_replicas
      ↓
ready 且验证未过期？ ── 是 ─→ 直接复用 remote_ref
      │
      否
      ↓
获取 replica lock
      ↓
再次检查 → 探测远端是否存在
      ↓
不存在则上传一次
      ↓
记录 size/hash/last_verified_at/last_used_at
      ↓
释放 lock，编译 workflow
```

### 10.5 远端存在性验证

按设备能力选择：

1. SSH 设备：在允许的 input root 内执行受限 `stat`/hash probe。
2. HTTP ComfyUI：通过安全的 `/view?type=input...` 或兼容探测验证存在与大小。
3. 无法探测：依赖 Replica registry + TTL；若任务返回明确 missing input，允许一次 repair sync 后重试提交。

不能在每个任务里重新下载整份视频来验证 hash。

### 10.6 上传规则

- 先查询/验证，命中副本时不调用 `/upload/image`。
- 新副本上传不使用无条件 `overwrite=true`。
- 如果 ComfyUI API 只能用 multipart `image` 字段承载视频/音频，Adapter 仍要按 MIME 与大小正确标记。
- 上传完成后验证远端文件存在，再把 Replica 标记为 `ready`。
- 失败副本保留错误与退避时间，不能无限高频重传大视频。
- 同一副本的并发任务共享一个上传 Future/锁。

### 10.7 副本状态

```text
missing
uploading
ready
stale
repairing
failed
evicting
evicted
```

任务只能使用 `ready`；`stale` 需要轻量验证，`evicted` 自动重建。

### 10.8 DGX 缓存回收

DGX 副本采用 LRU + TTL + 水位策略：

- 活跃任务 pin 的副本禁止清理。
- 最近使用时间默认 30 天内保留，具体由设备配置覆盖。
- 磁盘超过软水位时优先清理无 pin、最久未用的副本。
- 超过硬水位时暂停新的大文件同步并提示管理员，而不是继续挤爆磁盘。
- 删除 EZ Asset 后，将对应 Replica 标记 `eligible_for_eviction`，不在请求线程同步删远端。
- 清理只允许作用于受控 `ez-assets/` 命名空间；历史未知目录必须先迁移/隔离。

---

## 11. 云端 Provider 副本

资源库同时成为 API Provider 的素材桥接真源。

Provider Replica 类型：

- `provider_file_id`：服务商上传后返回的 file id。
- `signed_asset_url`：EZ 生成的短期签名地址。
- `object_storage_url`：受控对象存储地址。
- `inline_multipart`：小文件直接随请求发送。

规则：

- Provider file id 在未过期且权限一致时复用。
- 签名 URL 每个任务可以重新签名，但不复制原始文件。
- Replica 记录 provider、connection、variant、remote ref、expires_at 和最后验证时间。
- 不同用户连接不可共享 Provider file id。
- Provider 返回 file id 不代表永久有效，Adapter 必须声明 TTL/验证策略。
- 云端任务完成后不删除 EZ Asset；Provider 临时副本按服务商策略回收。

与《设备 / API 接入点与统一生成卡片策划方案》的关系：`AssetRef` 是本地 Device Executor 与 Cloud Provider Executor 的共同输入协议。

---

## 12. 表单、任务与历史集成

### 12.1 新 `AssetRef`

```json
{
  "asset_id": "asset_8e0f...",
  "kind": "image",
  "variant_preference": "runtime",
  "position": 1,
  "role": "reference_image",
  "display_name": "角色正面.png"
}
```

表单状态以 `asset_id` 为真源，不再以 `u1/date/random.png` 为真源。

### 12.2 与现有 field values 的兼容

过渡期任务 payload 同时包含：

```json
{
  "field_values": {
    "41::image": "legacy-or-compiled-relative-name.png"
  },
  "asset_refs": {
    "41::image": {
      "asset_id": "asset_8e0f...",
      "position": 1
    }
  }
}
```

新提交路径：

1. 校验 Asset 所有权和状态。
2. 根据 executor 选择 Variant。
3. 解析/创建 Replica。
4. 最后阶段才把 workflow `LoadImage/LoadVideo/LoadAudio` 字符串写成目标路径。
5. 任务快照保存 asset id、variant id、显示名称和元数据，不保存绝对路径。

旧 `/api/generate` 和历史复刻仍能接受 filename；后端通过 alias registry 尝试映射为 Asset。无法映射的旧文件保持 legacy path，不伪造 asset id。

### 12.3 多参考顺序

- 资源库选择顺序写入 `position`。
- 插入表单后可拖动排序。
- `@图N/@视频N/@音频N` 编号以最终表单顺序为准。
- 删除中间项后编号和 prompt mention 菜单重新计算。
- 重试/复刻必须保存原顺序，不能按上传时间重新排序。

### 12.4 字段能力约束

资源 picker 由 workflow field schema 提供：

```json
{
  "accept_kinds": ["image", "video", "audio"],
  "min_items": 1,
  "max_items": 7,
  "per_kind_limits": {"image": 5, "video": 1, "audio": 1},
  "max_bytes": 524288000,
  "max_duration_sec": 30
}
```

Picker 只负责用户选择体验；最终限制仍由服务端和 executor adapter 再校验。

### 12.5 历史与复刻

- Generation 保存 `asset_links`，用于复刻与引用计数。
- 删除历史只删除 generation link，不自动删除 Asset。
- Asset 在回收站但仍被历史引用时，历史预览可以显示“资源已在回收站”。
- Asset 物理清除后，旧输出作品仍可浏览，但依赖该输入的重试/复刻被明确阻止。
- “永久删除历史”不能绕过资源库生命周期服务。

### 12.6 Director 迁移

- Director session 中的角色、用途、保留策略仍由 session link 保存。
- 上传文件进入核心资源库，Director 不再默认复制一份独立 original。
- `director_assets` 过渡期增加 `core_asset_id`，或由兼容映射表关联。
- 已有 Director 资产按 session owner 导入资源库；不明确 owner 的文件进入迁移异常清单。
- Director version snapshot 继续引用稳定 asset id，删除规则沿用 tombstone 思路。

---

## 13. 数据模型

### 13.1 `assets`

```sql
CREATE TABLE assets (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    display_name TEXT NOT NULL,
    original_name TEXT NOT NULL,
    original_mime TEXT NOT NULL,
    original_ext TEXT NOT NULL,
    original_sha256 TEXT NOT NULL,
    original_size_bytes INTEGER NOT NULL,
    storage_key TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'processing',
    source_type TEXT NOT NULL DEFAULT 'upload',
    upload_count INTEGER NOT NULL DEFAULT 1,
    use_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_used_at TEXT DEFAULT '',
    trashed_at TEXT DEFAULT '',
    purge_after TEXT DEFAULT '',
    UNIQUE(user_id, original_sha256)
);
```

`storage_key` 是服务器内部 opaque key，不通过普通 API 返回。

### 13.2 `asset_variants`

```sql
CREATE TABLE asset_variants (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    variant_type TEXT NOT NULL,
    transform_version TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    ext TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    storage_key TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'processing',
    created_at TEXT NOT NULL,
    UNIQUE(asset_id, variant_type, transform_version)
);
```

### 13.3 `asset_aliases`

保存重复上传时出现的文件名和 legacy path：

```sql
CREATE TABLE asset_aliases (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    alias_type TEXT NOT NULL,
    alias_value TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(asset_id, alias_type, alias_value)
);
```

### 13.4 `asset_collections`

```sql
CREATE TABLE asset_collections (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    parent_id TEXT DEFAULT '',
    collection_type TEXT NOT NULL DEFAULT 'folder',
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE asset_collection_items (
    collection_id TEXT NOT NULL,
    asset_id TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    added_at TEXT NOT NULL,
    PRIMARY KEY(collection_id, asset_id)
);
```

### 13.5 `asset_links`

```sql
CREATE TABLE asset_links (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    owner_type TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    field_key TEXT DEFAULT '',
    role TEXT DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    pin_state TEXT NOT NULL DEFAULT 'none',
    created_at TEXT NOT NULL,
    released_at TEXT DEFAULT ''
);
```

`owner_type` 例子：`draft`、`generation`、`job`、`director_session`、`director_version`、`provider_task`。

### 13.6 `asset_replicas`

```sql
CREATE TABLE asset_replicas (
    id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL,
    variant_id TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    target_storage_scope TEXT NOT NULL,
    remote_ref TEXT NOT NULL,
    remote_size_bytes INTEGER DEFAULT 0,
    remote_hash TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'missing',
    error_code TEXT DEFAULT '',
    error_detail TEXT DEFAULT '',
    expires_at TEXT DEFAULT '',
    last_verified_at TEXT DEFAULT '',
    last_used_at TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(variant_id, target_type, target_id, target_storage_scope)
);
```

对 `target_type=comfy_input`，`target_id` 使用 device id，`target_storage_scope` 表达共享 input root；不能写 instance id 导致 A/B/H3 在同一物理目录仍创建多条副本。对 Provider Replica，`target_id` 使用用户自己的 provider connection id。

### 13.7 `asset_upload_sessions`

首版普通 multipart 也登记 upload session；大视频断点续传复用同表：

```text
id, user_id, client_upload_id, filename, expected_size,
received_size, temp_storage_key, status, expires_at, created_at, updated_at
```

上传中断的 staging 文件按短 TTL 清理。

---

## 14. API 设计

### 14.1 资源列表

```text
GET /api/assets
    ?kind=image|video|audio
    &collection_id=...
    &status=ready|trashed
    &q=...
    &sort=uploaded_desc|used_desc|size_desc|name_asc
    &cursor=...
    &limit=...

GET /api/assets/{asset_id}
GET /api/assets/storage-summary
```

列表使用 cursor pagination，不能一次返回用户全部视频元数据。

### 14.2 上传

```text
POST /api/assets
Content-Type: multipart/form-data

file
client_upload_id
collection_id (optional)
display_name (optional)
```

返回：

```json
{
  "ok": true,
  "asset": {"id": "asset_...", "kind": "image", "status": "ready"},
  "deduplicated": true,
  "variant_status": "ready"
}
```

大文件后续接口：

```text
POST   /api/asset-upload-sessions
PATCH  /api/asset-upload-sessions/{id}
POST   /api/asset-upload-sessions/{id}/complete
DELETE /api/asset-upload-sessions/{id}
```

### 14.3 预览与下载

```text
GET /api/assets/{asset_id}/preview
GET /api/assets/{asset_id}/content?variant=preview|runtime
GET /api/assets/{asset_id}/download?variant=original
```

- 每次请求检查 owner。
- 视频/音频支持 Range。
- 下载使用安全的原文件名 Content-Disposition。
- 不返回绝对磁盘路径。

### 14.4 编辑与删除

```text
PATCH  /api/assets/{asset_id}
DELETE /api/assets/{asset_id}                 # 移入回收站
POST   /api/assets/{asset_id}/restore
DELETE /api/assets/{asset_id}/purge           # 请求永久删除
GET    /api/assets/{asset_id}/references
```

永久删除返回阻塞引用摘要，不允许 `force=true` 绕过活跃 job pin。

### 14.5 Collection

```text
GET    /api/asset-collections
POST   /api/asset-collections
PATCH  /api/asset-collections/{id}
DELETE /api/asset-collections/{id}
POST   /api/asset-collections/{id}/assets
DELETE /api/asset-collections/{id}/assets/{asset_id}
```

### 14.6 兼容现有上传接口

现有 `/api/upload-image`、`/api/upload-video`、`/api/upload-audio` 暂不移除：

1. 内部改为调用 Asset ingest service。
2. 返回新增 `asset_id`、`deduplicated`、媒体元数据。
3. 继续返回旧 `filename`，该值是兼容 resolver alias，不再代表资产身份。
4. 新 API 不返回当前旧接口中的绝对 `path`。
5. 前端完成迁移后再评估废弃旧字段。

### 14.7 内部解析接口

Asset → Variant → Replica 解析应是后端 service，不开放给普通浏览器任意指定 target：

```text
AssetResolver.resolve_for_executor(user_id, asset_refs, executor)
ReplicaManager.ensure_ready(variant_id, target_storage_scope)
```

这样用户不能利用资源库接口向任意 URL/私网同步文件。

---

## 15. 生命周期、删除与配额

### 15.1 生命周期分层

| 层级 | 默认保留 | 谁能删除 | 删除条件 |
|---|---|---|---|
| Original Asset | 用户主动保留 | 用户 | 无活跃 pin，先回收站 |
| Runtime/Preview Variant | 跟随 Asset | 系统 | 可重建、无使用 |
| DGX Replica | 缓存 TTL/LRU | 系统/管理员 | 无 pin，受控命名空间 |
| Provider Replica | Provider TTL | Adapter | 无进行中任务 |
| Upload staging | 短 TTL | 系统 | 上传完成/失败超时 |
| Legacy orphan | 先隔离 | 管理员 | dry-run + quarantine 后 |

### 15.2 回收站

- 默认回收期建议 7 天，可配置。
- 回收站资产不进入普通 picker。
- 活跃任务继续允许完成。
- 恢复保留原 Collection 关系。
- 到期不代表立即物理删除；清理器仍需检查链接和 pin。

### 15.3 配额计算

用户配额按自己的唯一 Original Blob + 不可重建持久 Variant 计算：

- 同一 Asset 加入多个 Collection 不重复计费。
- 同一文件重复上传不重复计费。
- DGX Replica 不计入用户 EZ 配额，但进入管理员设备缓存统计。
- 回收站在物理清理前仍占配额。

界面显示：

```text
已使用 12.4 GB / 50 GB
图片 3.1 GB · 视频 8.9 GB · 音频 0.4 GB
去重节省 8.7 GB · 回收站 1.2 GB
```

### 15.4 水位保护

EZ 与 DGX 分别配置：

- soft watermark：触发 LRU 清理与警告。
- hard watermark：拒绝新的大文件上传/副本同步，但允许删除和下载。
- emergency reserve：为数据库、日志和任务完成下载保留空间。

不能等磁盘 100% 才开始清理。

---

## 16. 安全与用户隔离

### 16.1 所有权

- 每个 Asset 必须有 `user_id`。
- 列表、详情、预览、下载、编辑、删除、Collection、引用查询全部做 owner 检查。
- 不能只依赖文件路径中的用户目录做权限判断。
- 管理员默认只能看存储统计和异常，不默认浏览用户私人素材。

### 16.2 文件验证

- 扩展名、MIME 和 magic bytes 交叉验证。
- 图片设置像素总量、帧数和解压缩炸弹限制。
- 视频/音频通过 ffprobe/ffmpeg 安全探测并设置超时。
- 文件名清理路径分隔符、控制字符和超长名称。
- 不支持压缩包作为素材上传。
- 处理失败的文件进入 failed/quarantined，不进入 picker。

### 16.3 路径与响应

- 新 API 永远不返回绝对 `path`。
- storage key 不由用户提供。
- 预览/下载通过鉴权路由，不直接暴露 `data/assets` 静态目录。
- Provider signed URL 短期有效、绑定 asset/user/purpose。
- DGX remote path 只允许在受控 input namespace。

### 16.4 内容扫描

恶意文件扫描可作为部署选项：

- 上传完成后进入 `processing/quarantined`。
- 扫描成功再进入 ready。
- 扫描日志不保存用户文件内容。
- 不把合规/内容审核和恶意文件扫描混成同一概念。

---

## 17. 旧文件迁移与 DGX 清理

### 17.1 原则

迁移第一阶段只盘点和建立映射，不删除、不覆盖、不批量移动生产文件。

### 17.2 EZ 本地迁移

扫描范围仅限配置确认的：

```text
COMFYUI_INPUT/{user_id}/...
data/uploads/...（如仍存在 legacy）
Director asset root
```

流程：

1. 枚举文件并按路径推断 owner；无法确认 owner 的进入 orphan report。
2. 计算 SHA、探测媒体类型和元数据。
3. 同用户重复文件聚合为一个 Asset。
4. 每个旧相对路径写入 `asset_aliases`。
5. 现有 history field values 不立即重写。
6. 新 resolver 优先通过 alias 映射旧 filename。
7. 稳定运行后再把旧文件移动/硬链接到 canonical storage；动作必须可回滚。

### 17.3 Director 迁移

1. 以 session owner 作为 Asset owner。
2. 对 `director_assets.sha256` 做同用户去重。
3. session/reference/version 改为 core asset link。
4. 保留旧 storage_key alias，直到所有已部署版本可读取新路径。

### 17.4 DGX 盘点

对每个 `input_storage_scope` 生成 dry-run 报告：

- 总文件数与字节数。
- `ez-assets/` 受控副本。
- 可映射到本地 Asset 的 legacy 文件。
- 同 hash 重复文件组。
- 超过保留期且无已知引用的候选。
- 无法识别 owner/来源的 orphan。

### 17.5 DGX 清理执行

分三步：

1. `report-only`：只输出候选与预计释放空间。
2. `quarantine`：移动到同磁盘隔离目录，保留 7–14 天，避免复制占双倍空间。
3. `purge`：确认无任务失败、无恢复请求后删除 quarantine。

禁止：

- 按扩展名直接批量删除。
- 清理当前运行/排队任务引用。
- 对 `/`、home、项目根或未解析变量执行递归删除。
- 将 unknown 文件自动视为垃圾。

### 17.6 迁移期间兼容

- 老任务仍可通过 legacy path 运行。
- 新任务优先用 asset id + stable replica path。
- 同一资产一旦成功建立 stable replica，后续不再写新的随机远端文件。
- migration job 可暂停和续跑，并记录 cursor。

---

## 18. 观测、审计与管理

### 18.1 用户可见指标

- 资产总数和分类数量。
- 用户存储占用。
- 回收站占用。
- 去重节省空间。
- 上传/处理失败数量。

### 18.2 管理员指标

- EZ unique blob bytes / logical upload bytes。
- 每日重复上传命中率。
- DGX replica hit rate。
- 避免的上传次数和字节数。
- 每个 storage scope 的缓存占用。
- LRU/TTL 回收字节数。
- orphan/quarantine 数量与字节数。
- 远端 missing 后的 repair 次数。
- 资产处理失败分布。

### 18.3 审计事件

```text
asset.upload_started
asset.created
asset.deduplicated
asset.variant_created
asset.renamed
asset.collection_added
asset.trashed
asset.restored
asset.purge_requested
asset.purged
asset.replica_upload_started
asset.replica_ready
asset.replica_repaired
asset.replica_evicted
asset.downloaded
```

审计只记录 asset id、user id、类型、字节数和目标 scope，不记录文件内容或绝对路径。

---

## 19. 错误状态与用户文案

| 错误 | 用户文案 | 后续动作 |
|---|---|---|
| `asset_too_large` | 文件超过当前上传上限 | 查看限制/压缩文件 |
| `asset_type_invalid` | 无法识别或不支持此文件 | 选择其他格式 |
| `asset_processing_failed` | 资源处理失败 | 查看原因/重新上传 |
| `asset_quarantined` | 文件未通过安全检查 | 删除/联系管理员 |
| `asset_missing` | 资源原文件已丢失 | 从原文件恢复 |
| `asset_in_use` | 资源正在被任务使用，暂不能删除 | 查看任务 |
| `asset_has_references` | 删除后部分任务将无法复刻 | 查看引用/确认回收 |
| `storage_soft_limit` | 存储空间即将用满 | 清理资源/回收站 |
| `storage_hard_limit` | 存储空间不足，暂不能上传 | 删除资源/联系管理员 |
| `replica_sync_failed` | 参考素材同步到运行设备失败 | 重试/切换设备 |
| `replica_missing` | 运行设备中的缓存已丢失，正在重新同步 | 等待自愈 |

重复上传不是错误，使用成功反馈：

> 已复用资源库中的同一文件，未重复占用空间。

---

## 20. 分期开发计划

### Phase 0：契约与存储审计

交付：

- `Asset` / `Variant` / `AssetRef` / `Replica` schema。
- 当前 EZ input、Director asset、DGX input 的只读空间报告。
- 文件格式、大小、像素、时长与安全上限表。
- `input_storage_scope` 配置清单。
- 删除、pin、回收站和配额契约。
- PC/手机资源库 UI spec。

退出条件：确认迁移范围和真实 DGX input root，不执行删除。

### Phase 1：核心 Asset 服务与兼容上传

交付：

- 资产数据表与 user-scoped SHA 去重。
- Original/Runtime/Preview 三类存储。
- 图片、视频、音频 ingest 与元数据探测。
- 现有三类 upload endpoint 内部接入 Asset service。
- 新 `/api/assets` 列表、详情、预览、下载、删除、恢复。
- 历史删除与资源删除解耦。
- Director 新上传写入 core asset link。

退出条件：同一用户同文件重复上传十次只占一份 Original Blob。

### Phase 2：资源库 UI 与参考输入集成

交付：

- 顶部资源库入口与管理模式。
- 图片/视频/音频卡、筛选、搜索、倒序、详情。
- Collection/项目管理。
- 参考输入 `上传新文件 / 从资源库选择`。
- 动态表单进入图片/视频/音频必填或可选状态时，自动显示就地资源库指示，但不自动打开窗口。
- 单选、多选、顺序、类型/数量限制。
- 桌面 `1440×960` 与手机 `390×844` 验收。

退出条件：用户无需重新上传即可把旧资源加入 i2i/i2v/TTS 参考输入。

### Phase 3：DGX Replica 去重与回收

交付：

- `asset_replicas` registry。
- stable remote path。
- storage scope 感知。
- existence probe、并发锁、单次 repair。
- 任务 pin。
- LRU/TTL/watermark 清理器。
- DGX report-only 与 quarantine 工具。

退出条件：同一 Asset 在同一 storage scope 连续用于十个任务，只存在一个远端副本且只发生一次有效上传。

### Phase 4：迁移与云端 Provider

交付：

- legacy input alias 导入。
- Director 旧资产迁移。
- DGX legacy duplicate quarantine/purge。
- Provider file id / signed URL Replica。
- “历史输出保存到资源库”。
- 大视频断点续传。

退出条件：旧历史仍可查看和复刻，清理报告与实际释放空间一致，云端任务复用相同 AssetRef。

### Phase 5：增强整理（可选）

候选：

- 用户主动触发的 VLM 智能标签。
- 近似重复提示。
- 团队项目共享和权限。
- 外部对象存储后端。
- 批量归档/导出。

---

## 21. 验收标准

### 21.1 去重验收

- 同一用户完全相同文件重复上传，返回同一 asset id。
- 重复上传不增加 Original Blob 字节数。
- 不同 Collection 引用同一 Asset 不复制文件。
- 同用户并发上传相同文件只落一份。
- 不同用户上传相同文件时 API 不暴露跨用户命中信息。

### 21.2 DGX 验收

- 同一 Asset 在同一 `input_storage_scope` 连续运行十次只创建一个 Replica。
- A/B 共享 scope 时只保留一份；不同 scope 时各自一份。
- 两个并发任务不会并发重复上传同一大视频。
- 手动移除远端 Replica 后，下一任务可检测并只修复一次。
- 活跃任务 pin 的 Replica 不会被清理器删除。
- 磁盘到 soft watermark 时按 LRU 回收；到 hard watermark 时拒绝新大副本并保留任务完成空间。

### 21.3 用户隔离验收

- 修改 asset id、collection id、preview URL、download URL 不能访问他人资源。
- 管理员默认资源列表不能浏览用户文件内容。
- API 响应、日志和历史不包含绝对磁盘路径。
- 回收站和引用摘要只显示当前用户数据。

### 21.4 生命周期验收

- 删除一条历史记录不会删除资源库 Asset。
- 删除 Asset 时可以看到阻塞引用。
- 活跃任务中的 Asset 无法永久删除。
- 回收站恢复后 Collection 关系恢复。
- purge 后 Original/Variant/Replica registry 最终一致。
- orphan 清理先 report、再 quarantine、最后 purge。

### 21.5 表单验收

- 图片、视频、音频参考输入都能从资源库选择。
- 切换到需要参考素材的 workflow 或动态模式后，无需刷新页面就自动出现与类型匹配的资源库指示。
- 自动指示不会自行打开弹窗；用户点击后直接进入当前字段的 picker，并在完成后回到原输入位置。
- 切换到不使用素材的模式后，旧素材不进入提交；切回原模式时当前草稿能恢复这些选择。
- Picker 只显示当前字段接受的类型。
- 模型数量上限在 UI 和后端一致。
- 多参考素材顺序在生成、重试和复刻中保持一致。
- `@图N/@视频N/@音频N` 与最终顺序一致。
- 不兼容资源有明确禁用原因，不静默忽略。

### 21.6 浏览器验收

- PC `1440×960`：管理模式、详情栏、批量操作、Picker 无横向溢出。
- 手机 `390×844`：网格、筛选、上传进度、详情 sheet、多选底栏完整可操作。
- 视频/音频预览支持 seek，不要求完整下载后才播放。
- 1000 项资产使用 cursor pagination/虚拟化后仍可流畅滚动。
- 上传失败、处理失败、重复命中、空间不足都有就地反馈。

### 21.7 迁移验收

- 旧 `user/date/random` 路径能映射到 Asset alias。
- 无法确认 owner 的文件不会自动分配给错误用户。
- 老历史在未重写 field values 的情况下仍可预览。
- Director 旧 session/version 不因迁移丢失引用。
- DGX dry-run 统计、quarantine 数量和最终释放字节可以核对。

---

## 22. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| 只做资源库 UI | DGX 仍重复占盘 | Asset + Variant + Replica 三层一起落地 |
| 只按文件名去重 | 同文件随机名无法识别 | 服务端 SHA-256 真源 |
| 直接跨用户全局去重 | 产生隐私侧信道 | 首版 user-scoped 去重 |
| 原件与运行时文件混用 | 下载丢质量、模型不兼容 | Original/Runtime/Preview 分层 |
| 直接把目录当文件夹 | 移动/分类复制大文件 | Collection 虚拟关系 |
| 历史删除继续删源文件 | 用户资源意外丢失 | 历史 link 与 Asset 生命周期解耦 |
| 多实例是否共享 input 不明确 | 误复用不存在的路径 | 显式 `input_storage_scope` |
| Replica registry 与磁盘漂移 | 任务引用 missing file | TTL probe + 单次 repair |
| 并发任务重复同步 | 大视频瞬时占盘/带宽 | replica-scoped lock |
| 清理器误删运行素材 | 任务失败 | active pin + namespace + quarantine |
| 大视频上传中断 | 临时文件堆积 | upload session + staging TTL |
| 自动智能分类扫描隐私内容 | 用户不信任/外传风险 | 首版关闭；后续明确 opt-in |
| Director 再做独立资产库 | 数据与删除规则分裂 | core Asset + session link |
| Provider file id 过期 | 云端任务失败 | expires_at + adapter verify/reupload |

---

## 23. 默认决策

以下作为开发启动默认决策：

1. 产品入口名称为“资源库”。
2. 顶部工具栏提供全局入口，不使用常驻悬浮球。
3. 参考输入框提供“上传新文件 / 从资源库选择”。
4. 动态表单需要图片、视频或音频时自动显示就地资源库指示，但不自动弹窗。
5. 默认按上传时间倒序。
6. 图片、视频、音频统一管理。
7. 同一用户按原始 SHA-256 精确去重。
8. 原件、运行时变体和预览变体分开保存。
9. 文件夹/项目使用虚拟 Collection，不复制物理文件。
10. 表单和任务以 `asset_id` 为真源，filename 只作兼容。
11. DGX 使用 stable Replica path 和显式 `input_storage_scope`。
12. DGX Replica 是缓存，可按 LRU/TTL 回收。
13. 删除历史不删除 Asset。
14. Asset 删除先进入回收站；活跃 pin 不可删除。
15. 新 API 不返回绝对路径。
16. 首版不自动 VLM 分类、不做近似重复自动合并。
17. 旧文件先盘点和 alias，任何生产清理先 dry-run + quarantine。
18. Director 与 Cloud Provider 都复用核心 AssetRef，不再复制出新孤岛。

---

## 24. 开发前必须拆出的实现规格

进入编码前应从本方案拆出：

1. `Asset Storage Spec`：目录、Blob、Variant、原子写、hash、配额和恢复。
2. `Asset Security Spec`：owner、预览/下载、MIME、解压炸弹、扫描与审计。
3. `Asset Library UI Spec`：管理/选择模式、桌面/手机、卡片、详情、批量操作和空态。
4. `AssetRef Form Contract`：字段类型、数量、顺序、prompt mention、重试和复刻。
5. `Comfy Replica Spec`：storage scope、stable path、probe、lock、pin、repair、LRU 和 watermark。
6. `Legacy Asset Migration Runbook`：EZ/Director/DGX inventory、alias、quarantine、rollback 和 purge。
7. `Provider Asset Replica Contract`：file id、signed URL、expiry、download 和费用边界。

在 Asset/Variant/Replica 和删除引用契约冻结前，不应先在 `generate.js` 里简单增加一个“资源库弹窗”；否则界面能选旧文件，但 DGX 仍会重复上传，删除也会继续失控。

---
