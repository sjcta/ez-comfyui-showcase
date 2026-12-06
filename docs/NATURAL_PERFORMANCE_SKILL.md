# 视频自然表演 skill

2026-09-07：已接入默认视频脚本优化、主站 MiniMax-H3 优化器，以及 EZ H3 Multimodal / Multishot Director 的 LLM 改写合同。

## 决策顺序

情景与已发生事件 → 当事人实际知道什么、在意什么、想达到什么目的 → 当前合理的行动反应 → 视线、呼吸、面部张力、眼睑、下颌与嘴唇的配合 → 与后续动作连续衔接。

“震惊”不再应被当成固定表情模板。迎接久别朋友、想隐瞒坏消息带来的失态、核实模糊信息、避让眼前危险，需要不同反应。肌肉与呼吸的描述用于表现这个人的反应；不能先选一张“震惊脸”再倒推剧情。不同当事人的知识与目标也不能混用。

保持用户给出的剧情、强度、风格、对白、镜头和时长；上下文不足时保守细化，不补造创伤或事件，不把犹豫自动改成坚定。默认自然克制，但明确要求的喜剧夸张或强烈反应仍保留。无人场景、商品和无脸主体不增加人物表演。

## 文件与接入

- Skill：`deploy/comfyui/ComfyUI-EZ-H3-PromptDirector/skills/natural-performance/SKILL.md`
- `references/performance.md`：共用表演规则与情境示例。
- `references/request.md`：本次改写目标，强调实际行动、部位配合与当事人视角。
- `references/h3.md`：H3 官方三段/六段、对白标签、静音、关键帧、阶段局部时间轴适配。
- `references/research.md`：论文、官方资料、证据范围及作者自定规则的区分。
- `modules/prompt_optimizer.py`：仅视频优化加载共用规则；图像优化和翻译入口不加载。
- `skill_profiles.py`：为所有现有 H3 创作 profile 叠加规则，并将 `performance_skill.id=natural-performance-v1` 和 `rewrite_task` 放入合同。主站与两种 Director 复用同一文件。

规则进入 LLM 的任务合同，最后仅保留场景专属动作；整份 skill、AU 编码、情绪目录和研究说明不追加到 H3 生成文本。无需用户另选一个表演 profile。纯确定性 fallback 仍保留用户原文，不假装已完成语义表演改写。

已扫描当前 `mmx-h3*` / `mmx_h3*` 基础工作流：17 份含 `EZ_H3_MultimodalPromptDirector`，没有仅走 `EZ_H3_OfficialRef2VAComposer` 而不含 Director 的相关基础图；现有生成/分段契约不改动。

## 实证与限制

- Skill 格式校验通过，106 项定向测试通过，Python compile 与 diff check 通过。
- 更大的既有策略测试有 4 个错误、1 个失败，均涉及参考文件/绝对路径解析；在替换回旧 profile guidance 后仍逐项复现。没有修改这些已有失败和用户的其他未提交改动。
- 最终规则：8 个真实 LLM 节点函数用例涵盖三种情境下的震惊、无措、悲伤、痛苦、无人场景和明确夸张喜剧；关闭文本 fallback，8 个均完成。输出详见 `artifacts/natural_performance/2026-09-07/live.json`。
- 主站函数通过真实活动 provider `qwen36` 验证普通视频无措、无人场景、带对白悲伤与 H3 策略无措，共 4 项，详见 `app-live.json`。这是实际函数/LLM 调用，不冒充浏览器端验收。
- 初轮模型仍出现标签式“无措”，因此增加了当前任务改写目标；最终主站 H3 输出包含“试图回答时下颌松开，嘴唇随吸气微张，话停住后嘴唇合拢，目光回到同事”的连续反应，仍保留 5 秒、单镜、静音。早期输出存为 `first-pass.json`，仅供追溯，不能当成最终规则结果。
- 部分模型输出仍会有泛化情绪词、重复细节或未完全选择的措辞；skill 是改写引导，不是逐字约束解码器。没有做 H3 成片 A/B，不能据此宣称肌肉细节已经在生成视频中稳定复现或观感已通过。
- 最初尝试本机 CPU provider 的长请求因等待过久主动取消；未计入成功样本。上述最终用例使用主站活动 provider。

## 部署

已仅同步 `skill_profiles.py` 与新 skill 资源至 DGX 共用节点目录：
`/home/sjcta/software/ComfyUI-Project/ComfyUI-v0.30.0-staging/custom_nodes/ComfyUI-EZ-H3-PromptDirector`。

原 profile 文件备份为 `skill_profiles.py.pre-natural-performance-20260907`。H3、AddGuide、FastH3 使用该目录或其软链接；已在空队列时重载当前活动 `comfyui-fasth3-vsa.service`，其他停用实例下次启动加载。主站 `com.ez-comfyui-showcase` 已重载，18000 状态响应正常。

最终真实 ComfyUI 节点图：`Director → FinalPromptCapture`，另一路捕获 `vision_context`；prompt id 为 `0f0e6ff3-51ca-4a29-86b0-4fc4d1b678fe`，状态 success。输出保留嘴巴全程闭合、无对白、5 秒单镜和静音，呈现核实消息时的视线集中、眉间收紧与抑制反应；捕获合同确认最新当事人视角任务已加载。证据为 `remote-node.json`。此图只运行提示词处理，没有启动视频采样。

后续观感验收应固定参考、seed、模型、采样器和时长，只改变表演规则；完整观看人物反应的起落及与其他角色的衔接，避免仅凭抽帧或任务 success 判断表演真实。
