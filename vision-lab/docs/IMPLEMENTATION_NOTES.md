# Vision Lab 实现说明

## 原型目标

- 匹配附件中的移动端 UI 方向。
- 设计稿里的手机外壳、圆角设备边框、时间、Wi-Fi、信号、电量只属于展示背景，不进入应用页面。
- Studio 默认界面保持简单，不暴露过多专业选项。
- Studio 默认以“上传一张参考图片”为入口，再选择反推提示词、提示词优化或故事脚本。
- 首次生成固定为标准自然语言结果；高级/专家改为结果卡片后的加强动作，分别输出 JSON 语义结构和专家维度结果。
- 图片反推高级/专家 JSON 对齐 ez-comfyui 已验证的图片反推模板，运行时仍完全独立，不 import ez-comfyui 代码。
- 图片反推高级 JSON 固定输出 `visual_spec`、`visual_evidence`、`keyword_prompt`、`negative_prompt`。`visual_spec` 是结构化视觉规格书，不再输出 `易错点与禁止项` / `不确定项`；`visual_evidence` 只记录正向可见证据，无证据字段省略或使用空数组 / 空对象，不写 `无`、`不可见`、`不适用`；`keyword_prompt` 只输出生成前选择的一种语言。
- 图片反推专家 JSON 固定输出 `visual_spec`、`visual_evidence`、`expert_plan`、`fact_cards`、`expert_observations`、`expert_review`、`keyword_prompt`、`negative_prompt`。`visual_spec` 只允许 `基本概述`、`主体`、`前景`、`背景`、`整体画面` 五个一级键；`expert_observations` 必须是一维中文观点对象；`fact_cards` 是专家观点的唯一事实来源。
- 图片反推 `negative_prompt` 只允许通用品质 / 结构瑕疵短语，例如 `低质量`、`过曝`、`欠曝`、`多余肢体`、`畸形手部`、`错误文字`、`水印`；不得写与 `keyword_prompt` 对立的图像语义，例如 `睁眼`、`微笑`、`明亮暖光`、`清晰背景`、`现代数码感`、`高饱和度`。
- 图片反推禁止输出 `professional_angles`、`angle`、`content`、`prompt_zh`、`prompt_en`、`semantic_structure`、`画面判断`、`复刻结构`、`图片概述`、`专业视角`、`专家补充` 等旧字段。
- 图片反推可以在生成前选择输出语言，但只保留 `中文 / 英文`；不要在同一次反推结果中同时塞入两种语言的提示词。
- 提示词优化只显示文案风格；故事脚本只显示镜头语言和视频长度；不在默认界面显示比例、目标模型、动作强度或 JSON 复选项。
- Vision Lab 运行时不 import ez-comfyui-showcase，不共享它的数据库、上传目录、虚拟环境、启动脚本或 Provider 配置。
- 通过 `/api/v1/*` 暴露独立 API 合同。
- Vision Lab Provider 体系独立于 ez-comfyui；默认 `Vision Lab 默认 VLM` 直接调用 OpenAI-compatible VLM 服务，复用已验证的模型入口与提示词策略，但不调用 ez-comfyui API、会员系统、Cookie 或数据库。
- 默认状态显示注册/登录，注册后才能使用 Studio、History、Templates、Settings 和模型调用。
- Qwen3/3.8 OpenAI-compatible Provider 需要在请求中加入 `/no_think` 与 `chat_template_kwargs.enable_thinking=false`，否则服务可能只返回 `reasoning_content`，导致 UI 拿不到最终 `content`。
- 生成结果必须来自 `/api/v1/runs`；前端不能在接口失败时本地伪造真实结果。
- mock 只允许 `provider.id == "mock"` 触发，不能因为客户端传 `type=local` 就进入 mock。
- 图片反推如果用户选择了图片，必须先完成 Vision Lab 自己的图片资产上传；上传失败时阻止生成并提示重传。
- 上传预览不等于上传成功。只有后端返回 `image_id` 后才能显示“已上传”并启用“反推提示词”；本地预览阶段必须显示“上传中”。
- 提示词优化和故事脚本同样要携带 Vision Lab 图片资产；三种主任务都使用同一张参考图作为多模态上下文。
- 上传图片预览必须完整显示，使用 `object-fit: contain`；不能为了填满预览区域而裁切图片内容。
- 上传资产可以保留 WebP / GIF 原文件用于预览和历史，但发送给 OpenAI-compatible VLM 时必须转成模型更稳定支持的 JPEG / PNG data URL；当前 macOS 部署使用系统 `sips` 将非 JPEG/PNG 转为 PNG，避免 Qwen VLM 返回 `Failed to load image or audio file`。
- 个人中心只能展示 Vision Lab 自己账号数据；未接入的项目/额度入口不展示。

## 设计 Token

- 背景：近黑深蓝。
- 主强调色：青色。
- 次强调色：紫色 / 品红。
- 主按钮渐变：青色到紫色，或蓝色到品红。
- 卡片：半透明深色面板，带轻量描边。
- 圆角：应用主表面 10-16px，紧凑控件 8px。

## 当前限制

- 默认真实模型调用依赖 OpenAI-compatible 模型服务可访问且 API Key 有效；Key 可在 API 管理面板临时填写，或由 `VISIONLAB_LLM_API_KEY` 注入。
- Mock Provider 仍保留，只用于无模型环境验证交互和合同。
- API 存储仍为轻量本地文件/浏览器存储，未接入生产数据库。
- 当前阶段不包含 iOS / Android / HarmonyOS 原生客户端。
