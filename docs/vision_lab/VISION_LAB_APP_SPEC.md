# Vision Lab App 规格文档

日期：2026-06-18
项目：Vision Lab 独立产品
状态：独立 Web/Python 原型草案

## 1. 目标

建设一个面向创作者的独立应用，把图片、粗略想法和参考素材转化为可直接用于图像生成、视频生成和创意复刻的高质量提示词与视频脚本。

第一阶段不直接开发 iOS、Android 或 HarmonyOS 原生应用。第一阶段先做独立 Web/Python 原型，用来验证完整流程、交互方式、输出质量、后端合同和用户是否真的愿意这样使用。

重要约束：核心架构、核心功能、API、数据存储、运行环境和依赖管理必须完全独立。Ez ComfyUI Showcase 只能作为能力参考和迁移来源，不能成为运行时依赖、接口依赖、数据库依赖或环境变量依赖。

核心闭环：

```text
打开应用
  -> 注册或登录
  -> 上传一张参考图片
  -> 选择提示词优化 / 反推提示词 / 反推故事脚本
  -> 应用结合图片可见事实和用户补充意图
  -> 中间编排层选择正确的提示词管线
  -> 用户先得到一个标准自然语言结果
  -> 复制、保存、对比、导出，或在结果后升级为高级 / 专家版本
```

## 2. 产品定位

产品名称：Vision Lab。

定位：AI 视觉创作的前期导演工具，用于图片生成、视频生成、图像复刻和视频脚本准备。

它应该像一个紧凑的创作控制台，而不是通用聊天机器人，也不是 ComfyUI 工作流仪表盘。用户需要面对的是参考图、提示词、视频脚本、版本对比和导出结果，而不是 workflow 文件、节点图、GPU 队列或模型底层配置。

## 3. 目标用户

### 3.1 普通创作者

需求：

- 从参考图中反推出可复用提示词。
- 把一句粗略想法改写成可用提示词。
- 把静态图片转成图生视频脚本。
- 将结果复制到 Seedance、ComfyUI、豆包、GPT Image、Qwen Image 等工具中。

成功标准：

- 一分钟内得到一个可用提示词或视频脚本。
- 不学习提示词工程，也能调整文案风格、镜头语言、视频长度和细节密度。

### 3.2 高阶提示词用户

需求：

- 结构化 JSON 提示词。
- 专家级图片分析。
- 针对不同模型的提示词变体。
- 版本对比和 prompt diff。

成功标准：

- 能看清提示词为什么有效。
- 能保存风格、模板和高成功率配方。
- 能精确复跑某个版本。

### 3.3 小型内容团队

需求：

- 可复用的广告、短剧、产品图、社媒内容模板。
- 项目文件夹和共享历史。
- 可控、安全、可审阅的导出流程。

成功标准：

- 团队成员可以复用已验证的提示词方案。
- 非技术成员不需要接触后端设置或 ComfyUI 节点。

## 4. 范围

### 4.1 原型范围

包含：

- Web/Python UI。
- 图片上传。
- 文本输入。
- 标准图片反推。
- 结果后高级 / 专家图片反推增强。
- 提示词优化。
- 反推故事脚本，结合参考图和用户补充生成视频分镜。
- 结果卡片，支持复制、保存、编辑、对比。
- 本地历史记录。
- API-first 后端合同。

暂不包含：

- iOS / Android / HarmonyOS 原生客户端。
- App Store / Google Play / 华为账号集成。
- 支付。
- 公开模板市场。
- 多用户团队空间。
- 直接云端视频生成，除非验证流程必须使用。

### 4.2 V1 App 范围

原型验证通过后再进入 V1。

包含：

- 用户账号。
- 云端同步项目。
- 提示词版本历史。
- 模板库。
- 手机相机和相册导入。
- 系统分享、剪贴板导出。
- 可选的直接生成适配器。

V1 暂缓：

- 完整社交发布。
- 公开社区信息流。
- 开放式自主 Agent 聊天。
- ComfyUI 节点级编辑。

## 5. 产品原则

- 这是创作工作台，不是工作流编辑器。
- 从第一版原型开始就是独立产品，不作为 Ez ComfyUI Showcase 的子页面。
- 不 import 当前项目模块，不调用当前项目内部 API，不共用当前项目数据库。
- 可以迁移规则书、提示词模板和解析思路，但迁移后必须归属 `vision-core`。
- 所有 AI 输出都必须可编辑后再导出。
- 图片反推必须先基于可见事实，再生成提示词。
- 模型参数和提示词文本分离。
- 每次操作最多问一个澄清问题。
- 用户应该能对比优化前后版本。
- 高级结构要可见，但不要强迫普通用户阅读 JSON。
- 后端负责路由、校验和回退；前端负责清晰、信心和可控。

## 6. 系统架构

```text
用户界面
  Web 原型，未来扩展到 iOS / Android / HarmonyOS
    |
    v
中间编排层
  会话状态、意图路由、管线选择、结果归一化
    |
    +--> 图片反推管线
    +--> 提示词优化管线
    +--> 视频脚本管线
    +--> 安全与质量校验器
    |
    v
后端服务
  FastAPI、模型适配器、存储、鉴权、历史、导出
    |
    +--> 本地或远端 OpenAI-compatible LLM
    +--> 视觉 LLM
    +--> 独立 vision-core
    +--> 可选生成平台适配器
```

独立边界：

- UI 独立：独立 Web 应用，不复用 `static/`、`module_loader.js`、现有 CSS 或现有页面壳。
- API 独立：使用 `/api/v1/*`，不暴露或转发 Ez ComfyUI 的 `/api/prompt/*`。
- 后端独立：独立 FastAPI app、独立路由、独立服务层、独立 provider 适配器。
- 数据独立：独立数据库、上传目录、运行记录、模板库、用户表。
- 环境独立：独立 `.env`、独立 Dockerfile、独立依赖锁文件。
- 部署独立：可以部署在与 Ez ComfyUI 不同的机器、域名、端口和网络中。

## 7. 用户层

### 7.1 核心页面

原型建议使用四个页面或标签：

| 页面 | 用途 |
| --- | --- |
| Studio | 主创作界面，承载上传、输入、模式选择和结果 |
| History | 保存过的提示词、脚本运行记录和源素材 |
| Templates | 可复用的提示词模板和视频脚本模板 |
| Settings | 模型供应商、导出格式、隐私、默认风格 |

### 7.2 Studio 布局

Studio 以手机端为主设计基准。桌面端只是把手机主流程展开，不改变默认信息层级。

手机端默认界面：

```text
┌────────────────────────┐
│ Vision Lab             │
│ 上传图片开始创作       │
├────────────────────────┤
│ 参考图片（必需）       │
│ 文本补充（按任务可选） │
├────────────────────────┤
│ 选择任务               │
│ 反推 / 优化 / 故事脚本 │
│ 模式相关轻量选项       │
│ 主操作按钮             │
├────────────────────────┤
│ 推荐结果               │
│ 复制 保存 继续优化     │
│ 高级加强 / 专家加强    │
└────────────────────────┘
```

桌面端展开：

```text
┌────────────────────────────────────────────────────────────┐
│ Vision Lab                         History Templates User  │
├──────────────────────────────┬─────────────────────────────┤
│ 图片 / 文本 / 任务控件        │ 推荐结果                    │
│ 模式相关轻量选项              │ 可编辑文本                  │
│ 主按钮                       │ 复制 保存 继续优化 更多      │
└──────────────────────────────┴─────────────────────────────┘
```

默认界面不展示 provider、模型列表、评分、负面提示词、seed、分辨率、帧率、workflow、node 信息、手动 JSON 复选项或前置专家菜单。首次生成固定走标准自然语言结果；结果卡片出现后，再提供 `高级加强 / 专家加强` 两个升级动作：高级输出 JSON 语义结构，专家输出 JSON 专业维度拆解。

### 7.3 交互模型

UI 应该是图片优先，而不是聊天优先，也不是模型参数优先。

模式：

- 反推提示词：上传图片是必需输入，文本补充可选。
- 提示词优化：上传图片是必需输入，文本提示词是必需输入。
- 反推故事脚本：上传图片是必需输入，文本补充可指定表演、场景、视频秒数或镜头语言。
- 对比：多个结果版本是主要对象。

主操作按钮：

- 反推提示词
- 优化提示词
- 生成故事脚本
- 继续优化

默认次级操作：

- 复制
- 保存
- 继续优化
- 高级加强
- 专家加强
- 更多

## 8. UX 流程规格

### 8.1 图片反推流程

```text
用户上传图片
  -> UI 完整显示图片预览，等待资产上传完成
  -> 用户点击反推提示词
  -> 后端预处理图片
  -> 视觉管线提取结构化可见事实
  -> 校验器检查几何、裁切、姿态、可见文字和安全标签
  -> UI 默认展示一个标准自然语言推荐提示词
  -> 用户复制、继续优化，或将当前结果升级为高级 / 专家版本
```

UX 要求：

- 展示结果时不要隐藏源图片。
- 进度状态要短而明确：准备图片、读取画面、组织提示词、检查质量。
- 如果模型输出过于稀疏，用自然语言提示用户可以继续优化或点击高级 / 专家加强。
- 高级和专家是结果后的升级动作；JSON 不作为普通用户生成前需要理解的独立复选项。
- 可见事实警告和生成提示词分开显示，不能混入提示词正文。

### 8.2 提示词优化流程

```text
用户上传图片
  -> 用户输入粗略提示词
  -> 用户选择文案风格
  -> 优化器清理表达并保留意图
  -> UI 默认返回标准自然语言优化结果
  -> 用户需要时再升级为高级 / 专家 JSON 版本
  -> UI 展示原文和优化后结果
```

UX 要求：

- 原始文本固定保留，不能被覆盖。
- 优化结果用可编辑文本区展示。
- 默认不要求用户选择模型或目标模型族。
- 文案风格指描述文本的走向，例如自然、电影感、广告感、写实。
- 不把时长、画幅比例、seed、分辨率写进正向提示词。

### 8.3 反推故事脚本流程

```text
用户上传图片
  -> 用户可选输入表演、场景、秒数、镜头语言
  -> 用户选择镜头语言和视频长度
  -> 脚本优化器生成带时间感的视频分镜
  -> UI 默认展示标准脚本
  -> 用户需要时再升级为高级 / 专家镜头拆解
```

UX 要求：

- 默认只显示镜头语言和视频长度，不显示比例、帧率、reference type 或目标模型。
- 视频长度用于组织分镜密度；用户在文本框里写明秒数时，以用户输入优先。
- 用户提供的 0-3s、帧号等时间轴标签要保留。
- 脚本和负面约束分离。
- 图生视频场景中，自然描述上传图片作为参考，不发明占位符。
- 镜头语言选项表达镜头风格，不表达动作强度。

### 8.4 继续优化流程

```text
用户编辑结果或点击继续优化
  -> UI 打开优化抽屉
  -> 用户选择更详细、更短、更电影感、更忠实原图，或输入自定义要求
  -> 用户也可以直接点击高级加强 / 专家加强
  -> 后端用原结果和编辑意图重新运行对应管线
  -> UI 创建一个新版本
```

UX 要求：

- 每次继续优化都生成新版本。
- 上一个结果仍然可见。
- 用户可以恢复任意历史版本。

## 9. UI/UX 方向

主要界面低保真草图见 [`VISION_LAB_LAYOUT_SKETCH.md`](VISION_LAB_LAYOUT_SKETCH.md)。

### 9.1 视觉气质

推荐气质：克制、专业、有创作感的工具界面。

主界面必须手机端优先、普通用户优先。默认状态只展示参考图片、任务、模式相关轻量选项、主操作和推荐结果；模型、provider、比例、帧率、seed、详细程度、JSON 等专业选项不直接堆在生成前。

手机端优先指真实手机浏览器或真实原生 App 页面优先，不是制作一个手机模型。设计稿中的设备外壳、圆角边框、时间、Wi-Fi、信号、电量等系统状态栏元素只作为设计展示背景，不能进入页面 DOM、Web 样式或原生业务界面。

避免：

- 泛 SaaS 落地页布局。
- 过度使用紫色渐变的 AI 品牌感。
- 模拟手机壳、模拟状态栏、模拟系统 Wi-Fi/电量。
- 大量装饰性卡片挤占工作密度。
- 只用聊天界面隐藏模式和输出结构。
- 在默认主界面展示过多模型、provider、JSON、评分、seed、分辨率、帧率等专业选项。

使用：

- 安静的深色或中性色界面。
- 围绕来源、操作、结果建立强层级。
- 手机端优先的单列主流程。
- 紧凑但克制的工具栏。
- 模式使用 segmented control。
- 复制、保存、对比、导出、展开等操作使用图标按钮加 tooltip。
- 固定面板尺寸，避免结果卡片跳动。

### 9.2 信息层级

优先级：

1. 来源参考。
2. 模式和主操作。
3. 最终可用输出。
4. 质量警告和结构化细节。
5. 历史和元数据。

### 9.3 核心组件

核心组件：

- SourcePanel
- ModeSegmentedControl
- ModeOptionChips
- ResultCard
- ResultEnhanceActions
- StructuredJsonPanel
- QualityScorePanel
- VersionTimeline
- ExportMenu
- RefinementDrawer
- ToastStatus

### 9.4 结果卡片设计

每张结果卡片包含：

- 结果类型：提示词、脚本、JSON、负面提示词、备注。
- provider 和 pipeline badge。
- 复制按钮。
- 保存按钮。
- 展开按钮。
- 可编辑文本区。
- 版本标签。

结果卡片不使用过大的标题。用户在这里工作，不是阅读宣传页。

### 9.5 空状态

好的空状态：

- 图片反推：上传或粘贴一张图片来提取提示词。
- 提示词优化：先上传图片，再粘贴粗略提示词或想法。
- 故事脚本：先上传图片，再补充镜头、表演、秒数或场景要求。

避免大段教学文字。用一句话提示加明显控件即可。

### 9.6 可访问性

要求：

- 所有主操作支持键盘访问。
- 焦点状态清晰可见。
- 对比度足够。
- 复制成功需要有状态反馈。
- 进度状态不能只依赖颜色。
- 上传图片要明确区分“上传中、已上传、上传失败”，只有拿到 `image_id` 后才能启用生成。

## 10. 中间编排层

中间层是 UI 与后端模型调用之间的产品大脑。

职责：

- 归一化输入。
- 判断操作模式。
- 选择管线。
- 附加上下文。
- 校验模型输出结构。
- 把后端结果转换为 UI 结果卡片。
- 创建版本记录。
- 决定重试或回退行为。

建议模块：

```text
modules/vision_lab/
  orchestrator.py
  contracts.py
  pipeline_router.py
  result_normalizer.py
  quality_gate.py
  export_formats.py
```

### 10.1 操作合同

```json
{
  "operation": "reverse_image",
  "image_id": "img_123",
  "text": "可选：补充用途、风格或画面重点",
  "options": {
    "advanced": {
      "depth": "advanced",
      "depth_label": "高级",
      "outputs": { "json": true }
    },
    "output_language": "中文",
    "style": "自然",
    "duration": "8秒",
    "provider": {
      "id": "visionlab-vlm",
      "type": "openai-compatible"
    }
  }
}
```

操作规则：

- 首次生成请求必须使用 `advanced.depth = "standard"`、`pro = false`；只有用户在结果卡片点击高级加强或专家加强时，才发送 `advanced.depth = "advanced" | "expert"`。
- `reverse_image`：`image_id` 必填，`text` 可选。
- `optimize_prompt`：`image_id` 必填，`text` 必填，`style` 表示文案风格。
- `write_video_script`：`image_id` 必填，`text` 可选，`style` 表示镜头语言，`duration` 表示视频长度。
- 图片反推可在生成前选择 `output_language = "中文" | "英文"`；该选项只决定反推提示词使用一种语言输出，不生成中英双语混合结果。
- 不在运行合同中暴露目标模型族、手动画幅比例、动作强度、seed、分辨率或 workflow 信息。

当前原型已实现的 operation：

- `reverse_image`
- `optimize_prompt`
- `write_video_script`

后续规划的 operation：

- `translate_prompt`
- `refine_result`

### 10.2 结果合同

```json
{
  "ok": true,
  "run_id": "run_123",
  "operation": "write_video_script",
  "cards": [
    {
      "type": "prompt",
      "title": "中文提示词",
      "content": "..."
    },
    {
      "type": "video_script",
      "title": "故事脚本",
      "content": "..."
    }
  ],
  "quality": {
    "score": 92,
    "warnings": ["裁切边界需要复核"]
  },
  "metadata": {
    "provider": "llm-gemma-4-e2b",
    "elapsed_ms": 4200,
    "template_version": "reverse-v1"
  }
}
```

规则：

- UI 只读取归一化后的 `cards`、`quality` 和 `metadata`。
- 原始模型输出用于诊断和调试，默认不展示。
- 高级 / 专家 JSON 必须是用户可读的图片反推工作文档，不能是后端技术字段清单。

图片反推高级 JSON 对齐 ez-comfyui 图片反推高级模板：

```json
{
  "visual_spec": {
    "画面总体概述": "用完整自然句概括图像类型、主体、场景、风格和复刻重点",
    "构图与镜头": "写画幅比例、主体占比、景别、视角、裁切线、镜头倾斜、景深和前中后景",
    "主体拆解": {
      "主体外观": "写主体身份、外观、位置、朝向和可见属性",
      "肢体动作": "人物主体写可见骨架链、支撑点、接触和遮挡；非人物主体写结构、数量和材质",
      "表情脸部": "有人脸时写表情、视线、头部朝向、发型发色和遮挡"
    },
    "空间关系与层次": "写主体、前景、背景、道具、地面或墙面的相对关系",
    "重要物体细节": "只写影响复刻的关键道具、文字、Logo 或 UI 字样",
    "人物高精度分析（如有）": "有人物时写头颈、躯干、肩肘腕、髋膝踝、手脚端点和遮挡关系",
    "服装与材质（如有）": "写服装版型、领口、袖口、腰头、褶皱、贴合度、材质和纹理",
    "光线": "写光源方向、软硬、入射角、阴影投射、高光落点和氛围光",
    "颜色与色调": "按对象绑定颜色，关键色可写近似 HEX",
    "风格与质感": "写媒介类型、成像质感、视觉语言、后期痕迹和情绪基调",
    "关键保留点": ["用于复刻时必须锁定的高影响视觉事实"],
    "复刻注意点": ["只写正向锁定句，例如保持闭眼神情、保持低饱和冷绿色调、保持背景虚化"]
  },
  "visual_evidence": {
    "primary_subject": "主主体",
    "subject_type": "person | object | animal | scene | vehicle | building | food | text | abstract",
    "aspect_ratio": "跟随上传图片本身",
    "visible_body_range": "人物可见范围；非人物可省略",
    "support_points": ["可见支撑点"],
    "hand_endpoints": ["可见手部端点；无证据则省略或空数组"],
    "foot_or_shoe_contact": ["可见脚/鞋接触关系；无证据则省略或空数组"],
    "clothing_materials": ["可见服装材质；无证据则省略或空数组"],
    "visible_text_confidence": "有可见文字、Logo、编号或 UI 字样时才写可信度",
    "nsfw_visible_evidence": "只写可见事实；无证据则省略或空对象",
    "foreground_background_regions": "前景、中景、背景区域关系"
  },
  "keyword_prompt": "只输出一种语言的正向复刻短段，跟随生成前的中文 / 英文选择",
  "negative_prompt": ["低质量", "过曝", "欠曝", "多余肢体", "畸形手部", "错误文字", "水印"]
}
```

高级反推必须输出 `visual_spec`、`visual_evidence`、`keyword_prompt`、`negative_prompt` 四个顶层键。`visual_spec` 是结构化视觉规格书，按图片内容自适应组织；`visual_evidence` 只记录正向可见证据，无证据字段省略或使用空数组 / 空对象，不写 `无`、`不可见`、`不适用`；`keyword_prompt` 是最终正向复刻短段。`negative_prompt` 只允许通用品质 / 结构瑕疵短语，不写与 `keyword_prompt` 对立的图像语义，例如 `睁眼`、`微笑`、`明亮暖光`、`清晰背景`、`现代数码感`、`高饱和度`。禁止输出 `professional_angles`、`angle`、`content`、`prompt_zh`、`prompt_en`、`semantic_structure`、`画面判断`、`复刻结构`、`图片维度数据`、`易错点与禁止项`、`不确定项` 等旧字段。同一事实不能换词重复写入多个字段。

图片反推专家 JSON 对齐 ez-comfyui 图片反推专家团模板：

```json
{
  "visual_spec": {
    "基本概述": "一句话定位图像类型、主体、风格和重点",
    "主体": {
      "主体身份与外观": "对象 + 画面位置/方向 + 可见属性",
      "空间支撑": "支撑点、接触点和承重关系",
      "躯干链": "人物主体才写胸腔、腰线、骨盆、脊柱和重心；非人物主体按结构关系改写",
      "头部表情": "头部 yaw/pitch/roll、视线、表情、头发和遮挡",
      "画面左侧手臂链": "肩-上臂-肘-前臂-腕-掌-指链路；不可见则写遮挡或裁切",
      "画面右侧手臂链": "肩-上臂-肘-前臂-腕-掌-指链路；不可见则写遮挡或裁切",
      "腿脚链": "髋-大腿-膝-小腿-踝-脚链路、脚尖、承重点和接触",
      "服装材质": "版型、领口、袖口、腰头、裤脚、褶皱、贴合度和材质",
      "遮挡接触": "主体与道具、衣物、前景、背景之间的遮挡和接触"
    },
    "前景": "非主体近景道具、地面和遮挡物",
    "背景": "墙面、环境、远景、文字或 Logo",
    "整体画面": "构图、镜头、光线、颜色、风格和后期痕迹"
  },
  "visual_evidence": {
    "primary_subject": "主主体",
    "subject_type": "person | object | animal | scene | vehicle | building | food | text | abstract",
    "aspect_ratio": "跟随上传图片本身",
    "visible_body_range": "人物可见范围；非人物可省略",
    "support_points": ["可见支撑点"],
    "hand_endpoints": ["可见手部端点"],
    "foot_or_shoe_contact": ["脚/鞋接触关系"],
    "clothing_materials": ["可见服装材质"],
    "visible_text_confidence": "有可见文字时才写可信度；无证据则省略或空对象",
    "nsfw_visible_evidence": "只写可见事实；无证据则省略或空对象",
    "foreground_background_regions": "前景、中景、背景区域关系"
  },
  "expert_plan": "总观察员对主体、非主体区域、复杂度和专家维度的分工计划",
  "fact_cards": [
    {
      "dimension": "事实维度",
      "visible_content": "可见内容",
      "location": "九宫格或自然位置",
      "evidence": "支持该事实的图像证据",
      "confidence": "high | medium | low",
      "allow_positive": true
    }
  ],
  "expert_observations": {
    "构图": "一句高密度观点，只写新信息",
    "摄影": "一句高密度观点，只写新信息",
    "色彩": "一句高密度观点，只写新信息",
    "肢体": "有人物时写骨架链和端点关系",
    "服装": "有人物时写版型、材质和遮挡边界"
  },
  "expert_review": {
    "summary": "内部复核总结",
    "passed_experts": ["通过的专家维度"],
    "weak_experts": ["证据不足或弱化的维度"],
    "unsupported_claims": ["发现并移除的无证据内容"]
  },
  "keyword_prompt": "只输出一种语言的正向复刻短段，跟随生成前的中文 / 英文选择",
  "negative_prompt": ["低质量", "过曝", "欠曝", "多余肢体", "畸形手部", "错误文字", "水印"]
}
```

专家反推必须输出 `visual_spec`、`visual_evidence`、`expert_plan`、`fact_cards`、`expert_observations`、`expert_review`、`keyword_prompt`、`negative_prompt` 八个顶层键。`visual_spec` 只允许 `基本概述`、`主体`、`前景`、`背景`、`整体画面` 五个一级键；`visual_evidence` 只记录正向可见证据；`expert_observations` 必须是一维中文观点对象，不能嵌套 JSON 或数组；`fact_cards` 是专家观点的唯一事实来源。`negative_prompt` 只允许通用品质 / 结构瑕疵短语，不能写与正向提示词对立的图像语义。禁止出现 `professional_angles`、`angle`、`content`、`expert_name`、`prompt_zh`、`prompt_en`、`semantic_structure`、`图片概述`、`专业视角`、`专家补充` 等旧字段。
- 模型返回无效 JSON 时，必须修复或降级为纯文本卡片。

## 11. 后端服务

### 11.1 独立核心能力

Vision Lab 后端必须拥有自己的核心能力模块。可以参考 Ez ComfyUI Showcase 的反推、优化和视频脚本经验，但不能通过 Python import、数据库共享、上传目录共享或启动脚本共享来依赖当前项目。

当前实现将 Ez ComfyUI 已验证过的提示词策略、VLM 模型选择和结果归一化经验复用到 Vision Lab 代码中，但运行时不再调用 Ez ComfyUI 的 HTTP API、Cookie、会员系统或数据库。默认 Provider 是 Vision Lab 自己的 OpenAI-compatible VLM 入口；真实生成需要通过 Vision Lab 的 API 管理界面填写 API Key，或在部署环境中配置 `VISIONLAB_LLM_API_KEY`。

独立模块：

- `packages/vision-core/src/vision_core/image_reverse/`：图片反推模板、规则、解析器、质量校验。
- `packages/vision-core/src/vision_core/prompt_optimize/`：图像提示词优化、模型族适配、翻译。
- `packages/vision-core/src/vision_core/video_script/`：故事脚本优化、镜头语言、时间轴和连续性规则。
- `packages/vision-core/src/vision_core/contracts/`：操作合同、结果合同、卡片结构、错误结构。
- `services/api/src/vision_lab_api/`：HTTP API、鉴权、存储、任务编排、provider 适配。
- `apps/web/`：独立 Web UI。

禁止项：

- 禁止 `import modules.prompt_interrogator`。
- 禁止 `import modules.prompt_optimizer`。
- 禁止在 Vision Lab 核心层直接绑定 Ez ComfyUI 的模块、SQLite、上传目录、静态资源、虚拟环境或启动脚本。
- 禁止把 Ez ComfyUI 的原始响应直接暴露给 UI；必须归一化成 Vision Lab 的结果合同。
- 禁止把 Ez ComfyUI 的 HTTP API、登录态 Cookie 或会员状态作为 Vision Lab 默认运行路径。

### 11.2 独立后端接口面

独立服务使用版本化 API。

当前 Web/Python 原型已实现：

```text
POST /api/v1/assets/images
POST /api/v1/runs
GET  /api/v1/providers
GET  /api/v1/workflows
POST /api/v1/provider-test
GET  /api/v1/health
```

后续完整产品规划：

```text
POST /api/v1/assets/images
GET  /api/v1/assets/images/{image_id}
POST /api/v1/runs
GET  /api/v1/runs
GET  /api/v1/runs/{run_id}
POST /api/v1/runs/{run_id}/refinements
GET  /api/v1/runs/{run_id}/versions
POST /api/v1/exports
GET  /api/v1/templates
POST /api/v1/templates
GET  /api/v1/providers
POST /api/v1/provider-test
GET  /api/v1/workflows
GET  /api/v1/health
```

API 规则：

- 所有移动端和 Web 端都只接入 `/api/v1/*`。
- 不做 Ez ComfyUI API 代理。
- 不返回 ComfyUI workflow、node id、prompt graph 等内部概念。
- 所有响应都使用 Vision Lab 自己的 `run_id`、`image_id`、`version_id`。
- provider 错误统一归一化，不能把底层模型错误原样暴露给 UI。

### 11.3 存储

原型存储：

- SQLite 保存运行元数据。
- 本地文件系统保存上传图片。
- JSON 字段或 sidecar 文件保存归一化结果。

数据表：

```text
vision_lab_runs
  id
  user_id
  operation
  source_image_path
  source_text
  options_json
  result_json
  raw_output_json
  quality_json
  created_at
  updated_at

vision_lab_versions
  id
  run_id
  parent_version_id
  version_index
  edit_instruction
  result_json
  created_at
```

### 11.4 模型适配器

适配器需要隔离：

```text
services/api/src/vision_lab_api/providers/
  openai_compatible.py
  local_llm.py
  seedance.py
  comfyui_remote.py
```

Provider 接口：

```text
generate_text(messages, options) -> TextResult
analyze_image(image_path, prompt, options) -> VisionResult
write_video_script(context, options) -> ScriptResult
```

说明：

- `comfyui_remote.py` 只作为可选第三方生成适配器存在，不依赖 Ez ComfyUI Showcase。
- 如果未来支持 ComfyUI，也应使用标准 ComfyUI HTTP/WebSocket 协议，而不是调用当前项目封装。
- Seedance 适配器独立管理鉴权、请求结构、重试和错误映射。

### 11.5 质量和安全

质量检查：

- JSON 有效。
- 必填字段存在。
- 提示词非空。
- 图片反推可见事实密度足够。
- 裁切和身体可见范围一致。
- 正向提示词中没有混入 UI 控制参数。
- 没有生成虚假的参考素材占位符。
- 视频脚本具有镜头和主体连续性。

安全检查：

- 在可能时保存源图片来源信息。
- 对敏感输出打内部标签。
- 如果进入公开产品，成人或显式内容分析需要放在设置和年龄门槛之后。
- 未经用户明确操作，不把用户内容发布到模板库。

## 12. API 细节

### 12.1 上传

```text
POST /api/v1/assets/images
Content-Type: multipart/form-data
```

响应：

```json
{
  "ok": true,
  "image_id": "img_123",
  "filename": "reference.png",
  "mime": "image/png",
  "size": 123456,
  "preview_url": ""
}
```

### 12.2 运行

```text
POST /api/v1/runs
```

请求：

```json
{
  "operation": "write_video_script",
  "image_id": "img_123",
  "text": "希望 10 秒，人物缓慢转身，镜头从中景推近到特写。",
  "options": {
    "style": "电影镜头",
    "duration": "10秒",
    "output_language": "中文",
    "advanced": {
      "depth": "expert",
      "depth_label": "专家",
      "outputs": { "json": true }
    },
    "provider": {
      "id": "visionlab-vlm",
      "type": "openai-compatible"
    }
  }
}
```

响应使用第 10.2 节的归一化结果合同。

### 12.3 继续优化

```text
POST /api/v1/runs/{run_id}/refinements
```

请求：

```json
{
  "version_id": "ver_2",
  "instruction": "更像商业广告片，镜头运动更克制，保留人物身份"
}
```

## 13. 独立环境依赖

Vision Lab 必须拥有独立运行环境。开发、测试、部署都不依赖 Ez ComfyUI Showcase 的虚拟环境、启动脚本、数据库、本地配置、HTTP API、Cookie、会员系统或 Provider 配置。默认真实模型 Provider 是 Vision Lab 自己管理的 OpenAI-compatible VLM 入口；模型地址、模型名和密钥由 Vision Lab 设置页或 `VISIONLAB_*` 环境变量管理。

### 13.1 目录和依赖文件

建议独立仓库结构：

```text
vision-lab/
  apps/
    web/
      package.json
      pnpm-lock.yaml
      vite.config.ts
      src/
  services/
    api/
      pyproject.toml
      uv.lock
      src/
      tests/
  packages/
    vision-core/
      pyproject.toml
      src/
      tests/
  infra/
    Dockerfile.api
    Dockerfile.web
    compose.yaml
  docs/
  .env.example
```

### 13.2 后端依赖

建议后端基线：

```text
Python 3.12+
FastAPI
Uvicorn
Pydantic
SQLAlchemy 或 SQLModel
Alembic
httpx
Pillow
python-multipart
orjson
pytest
ruff
```

依赖管理：

- `services/api/pyproject.toml` 管理 API 服务依赖。
- `packages/vision-core/pyproject.toml` 管理核心算法和规则依赖。
- 使用独立 lock 文件，例如 `uv.lock`。
- 不复用当前项目 `.venv`。
- 不从当前项目相对路径 import 代码。

### 13.3 前端依赖

建议前端基线：

```text
Node.js LTS
pnpm
Vite
React
TypeScript
TanStack Query
Zustand 或轻量状态管理
Playwright
```

依赖管理：

- `apps/web/package.json` 独立管理 Web 依赖。
- `apps/web/pnpm-lock.yaml` 独立锁定前端依赖。
- UI 组件和样式在 `packages/ui-kit/` 或 `apps/web/src/` 内维护。
- 不复用 Ez ComfyUI 的 `static/css/style.css`、`static/js/modules/*` 或 `module_loader.js`。

### 13.4 环境变量

所有环境变量使用 `VISION_LAB_` 前缀。

示例：

```env
VISION_LAB_ENV=development
VISIONLAB_LLM_BASE_URL=https://imdjj.cn:8000/v1
VISIONLAB_LLM_API_KEY=
VISIONLAB_VLM_MODEL=qwen38
VISIONLAB_TEXT_MODEL=qwen38
VISIONLAB_MAX_UPLOAD_MB=25
VISIONLAB_ALLOWED_ORIGINS=http://127.0.0.1:19101
```

禁止使用：

- `EZ_COMFYUI_PORT`
- `COMFYUI_A_PORT`
- `COMFYUI_B_PORT`
- 当前项目的数据库路径。
- 当前项目的上传目录。
- 当前项目的认证 token 或 localStorage key。

### 13.5 本地启动

建议启动方式：

```text
pnpm --dir apps/web dev
uv run --project services/api uvicorn vision_lab_api.main:app --reload --port 19100
```

也可以用独立 compose：

```text
docker compose -f infra/compose.yaml up
```

端口建议：

- API：`19100`
- Web：`19101` 或 Vite 默认开发端口。
- 不使用当前 Ez ComfyUI 的 `18000`。

## 14. 故事脚本要求

脚本生成器应该输出一个可编辑的中文视频脚本提示词。

推荐结构：

- 主体。
- 场景。
- 氛围。
- 分镜时间线。
- 表情。
- 镜头运动。
- 光线和色彩。
- 连续性锁定。

规则：

- 视频长度保留在 UI 选项中，画幅比例跟随上传图片或目标平台默认值，不在图片反推中手动选择。
- 当时间轴标签描述内容时，可以保留。
- 音频说明只在目标工作流支持音频，或用户明确要求时出现。
- 参考素材应该自然描述，不发明占位符。
- 一个短镜头保持动作一致，不在几秒视频里塞入互相冲突的动作。

## 15. 原型路线图

### Phase 0：规格和设计

交付物：

- 本规格文档。
- 低保真线框图。
- API 合同示例。
- 10-20 个评测样例。

### Phase 1：Web/Python Lab

交付物：

- 独立仓库和本地开发环境。
- 独立 Web 页面。
- 上传和文本输入。
- 模式切换。
- 独立 `vision-core` 的最小图片反推、提示词优化和视频脚本能力。
- 结果卡片。
- 本地运行历史。

技术选项：

- FastAPI + Vite/React：推荐路线，最接近后续 Web 和移动端 API 形态。
- FastAPI + static JS：更轻，但后续组件化和移动端体验验证较弱。
- Gradio / Streamlit：只适合一次性算法实验，不进入产品主线。

建议：Phase 1 直接使用独立仓库、独立 FastAPI 服务和独立 Web 前端。即使只是原型，也不放进当前仓库的页面壳和启动链路。

### Phase 2：产品原型

交付物：

- 打磨后的 Studio 页面。
- 版本管理。
- 继续优化抽屉。
- 导出菜单。
- 移动端响应式布局。
- Playwright UI 检查。

### Phase 3：移动端规划

交付物：

- 锁定共享 API spec。
- 移动端导航图。
- iOS / Android 跨平台策略。
- HarmonyOS 原生壳策略。
- 应用商店政策审查。

## 16. 评估计划

建立样例集：

- 产品图。
- 人像照片。
- 时装或编辑类图片。
- 动漫或插画。
- 电影截图。
- UI 或海报图。
- 图生视频首帧参考图。
- 粗略中文提示词。
- 粗略英文提示词。
- Seedance 风格短剧情景。

指标：

- 获得第一个可用结果的时间。
- 复制或导出率。
- 用户接受前的编辑次数。
- 图片反推细节评分。
- 脚本连续性评分。
- JSON 有效率。
- 不同 provider 的失败率。

人工复核问题：

- 用户是否知道该选哪个模式。
- 结果是否能立刻使用。
- 高级模式是否真的增加价值。
- UI 是隐藏过多，还是暴露过多。
- 脚本是否保留了用户意图。

## 17. 待决策项

- 产品名称：Vision Lab。
- 独立仓库名称、包名、域名和端口。
- Phase 1 使用 Vite/React，还是更轻的 static JS。
- 原型默认本地 LLM provider。
- 是否把直接调用 Seedance API 生成视频放进 V1。
- 面向公开发布时，成人或敏感图片分析的内容策略要多严格。

## 18. 仓库策略

建议：立即单独开项目。核心架构、核心功能、API、数据、环境依赖和部署从第一天开始独立。

采用独立优先策略：

```text
Stage A：创建 vision-lab 独立仓库
  建立 apps/web、services/api、packages/vision-core、infra、docs。

Stage B：迁移能力而不是迁移依赖
  从 Ez ComfyUI Showcase 审阅反推规则、提示词模板、解析策略和测试思路。
  迁移后代码归属 vision-core，不保留对原项目的 import 或 API 调用。

Stage C：独立原型验证
  使用独立 API、独立数据库、独立上传目录、独立环境变量跑通 Web/Python 原型。

Stage D：移动端规划
  在独立 API 稳定后，再规划 iOS、Android、HarmonyOS 客户端。
```

独立项目必须满足：

- 独立 Git 仓库。
- 独立 Python 虚拟环境和 lock 文件。
- 独立 Node 依赖和 lock 文件。
- 独立 `.env.example`。
- 独立 Dockerfile 和 compose。
- 独立数据库 schema。
- 独立上传和缓存目录。
- 独立 API 文档和 OpenAPI schema。
- 独立测试集和评估样例。
- 独立 UI 设计系统。

Ez ComfyUI Showcase 的角色：

- 只作为参考实现。
- 只提供迁移前的行为样例。
- 可以人工复制规则思想、提示词结构和测试案例。
- 不能作为运行时依赖。
- 不能作为 API 上游。
- 不能作为共享数据库或文件存储。

建议仓库结构：

```text
vision-lab/
  apps/
    web/
    mobile/
    harmony/
  services/
    api/
  packages/
    vision-core/
    ui-kit/
  evaluations/
  docs/
```

两个项目之间不建立代码级运行时合同。Vision Lab 稳定后，如果 Ez ComfyUI Showcase 想使用它，也应该通过公开 API 或发布后的 `vision-core` 包接入，而不是反向让 Vision Lab import Ez ComfyUI。Vision Lab 可以复用 Ez ComfyUI 已验证的提示词策略和模型参数经验，但运行时边界必须保持独立。

## 19. 推荐下一步

新建独立项目骨架：

```text
vision-lab/
  apps/web
  services/api
  packages/vision-core
  infra
  docs
```

第一步只做骨架、环境、API 合同和空 UI。第二步再从 Ez ComfyUI Showcase 中人工迁移图片反推、提示词优化和故事脚本能力，迁移过程中同步建立独立测试。
