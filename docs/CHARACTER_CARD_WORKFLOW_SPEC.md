# 角色卡 Workflow 当前规格

## 用户结果

用户输入角色描述或上传角色图，得到一张固定顺序的角色卡：

1. 头像：正面、侧面 45°、侧面 90°。
2. 全身：正面、侧面 45°、侧面 90°。
3. 道具细节：道具细节 1、2、3、4；后续可扩展槽位，但当前生成合同固定四格。
4. 角色色表：从生成图主体区域抽取主要颜色，并附带四张材质参考卡。

45°定义为三分之四侧面，朝向画面左侧；90°定义为严格侧面，朝向画面左侧。当前没有同时生成左右镜像两套侧面。

正式一键路径使用 `deploy/comfyui/ComfyUI-EZ-Character-Card/ez_character_card/character_card_layout_base_2k.json`：2048×2960 起步画布，头像三格、全身三格、道具四格和完整色材质板；Composer 会按色材质板实际绘制内容自动增高整张 sheet。Fast/兼容路径使用同一模板的 4096×5900 起步版本。头像 slot 使用 `face_closeup` 二次安全构图，人物图仍使用 `subject_contain`；Composer 只负责主体感知缩放、头部安全裁切、标签、排版和报告，不重绘角色。

正式文字路径的 Hero 模型选择器覆盖当前 DGX 运行时已有且能通过 `/object_info` 合同校验的 T2I 分支：Qwen Image 2512、Flux2 Klein、Flux2 Dev Q4/Q5/Q6、Boogu Base/Turbo、Krea2 Base/Turbo、ERNIE Base/Turbo、Z-Image Turbo、Z-Image Engineer、Ideogram4 和 Bernini。所有 Hero 分支都只负责生成正面身份锚点；后续视图统一交给 Qwen Image Edit 2511 的多角度一致性链路。这样模型兼容与角色一致性职责分离，切换 Hero 不会改变最终卡片的字段合同。

当前 DGX 8190/8189 的 `/object_info` 没有 `NunchakuZImageDiTLoader`，因此 Nunchaku Z-Image 没有伪装成可用选项；待节点实际部署并通过远端 prompt validation 后再加入，不把缺节点的分支写进正式 workflow。

## Qwen 正式路径

文生模式先生成 Hero，图片模式直接把上传图作为 Hero。之后按下列生成顺序执行：

1. `body_45`：全身三分之四视角。
2. `body_90`：全身严格侧面视角。
3. `face_front`：头像正面。
4. `face_45`：头像三分之四视角，使用 `body_45` 的上半身裁切作为结构参考。
5. `face_90`：头像严格侧面，使用 `body_90` 的上半身裁切作为结构参考。
6. `prop_grid`：2×2 非人物道具/材质细节图，固定要求首饰/配件、手持道具、鞋子/鞋材、服装扣件/饰边/面料等孤立细节，明确排除脸、头、人物、躯干和全身；拆成 `prop_1` 至 `prop_4`。

Hero 是最终的 `hero`/全身正面槽位；最终 Composer 的命名输入为 `hero`、`body_45`、`body_90`、`face_front`、`face_45`、`face_90`、`prop_1..4`。几何门禁检查三张全身图、三张头像和四张道具图后才允许 Composer 输出。

正式路径的最终顺序是：`Hero → Qwen 一致性视图 → EZ_CharacterGeometryGate → EZ_CharacterCardComposer → SeedVR2VideoUpscaler → SaveImage`。SeedVR2 使用 sharp DiT 与 VAE，最终保存的是高清细化结果，不是 Composer 的低分辨率中间图。

## Fast 路径

`character_card_fast_3shot_text.json` 和 `character_card_fast_3shot_image.json` 保留三阶段入口，但三阶段现在对应：

1. 横向三格全身条带：正面、45°、90°。
2. 横向三格头像条带：正面、45°、90°。
3. 2×2 道具/材质细节网格。

条带在进入 Composer 前由 `EZ_CharacterStripSplitter` 拆分，2×2 网格由远端已有的内置 `ImageCrop` 拆分；最终使用与正式路径完全相同的角色卡模板。Fast 名称表示采样阶段数，不表示已完成性能或视觉质量验收。

## 纯提示词单次生成实验路径

`character_card_prompt_sheet_qwen.json` 是独立的实验入口，保留上述正式/Fast workflow 不变。它使用 Qwen Image 2512 进行一次文生图采样，固定 1536×2048 画布和稳定 20 步模式；没有角色卡 Composer、裁切、分割、几何门禁或 SeedVR2 后处理。

提示词要求模型直接在一张图中完成三段布局：上部为正面/45°/90°脸部特写，中部为正面/45°/90°全身，下部为五个横向局部、配饰、鞋服材质和色卡/材质卡细节面板。该路径的稳定性以真实远端出图为准，后续只迭代提示词、负向提示词、seed 和采样参数，不回写或替换正式角色卡路径。

该实验入口现在默认启用专用的 `character_card_sheet` 提示词策略：用户只需输入角色描述，API 会先让 LLM 将角色意图编译成最终生图提示词，再提交给 Qwen；LLM 超时或不可用时，仍会使用同一套三段布局和画质保底提示词。页面已有的“超写实”“写实摄影”“动漫”“3D”等风格预设会作为渲染风格约束传入，但不能覆盖角色身份、三段布局、视角顺序或细节格合同。纯提示词 Qwen 收到的是展开后的文本，不是前端风格 JSON。

## 节点合同

- `EZ_CharacterQwenAnglePromptBuilder`：6 个 STRING 输出，顺序是 `body_45`、`body_90`、`face_front`、`face_45`、`face_90`、`prop_grid`。
- `EZ_CharacterGeometryGate`：10 个 IMAGE 输入（Hero、2 张全身、3 张头像、4 张道具）和 1 个 JSON 报告输出；`strict=true` 时有警告即 fail closed。
- `EZ_CharacterCardComposer`：接收上述 10 个命名图像输入、标题、备注和 layout JSON，输出整卡与 `layout_report`。
- Composer 的色板从主体颜色抽样，材质板以当前角色颜色生成视觉材质参考卡，不声称理解“金属、皮革、木材”等语义材质；板面高度会随 2K/4K 字体和材质卡实际绘制尺寸自动调整，避免下半截被裁切。

## 验证边界

已完成本地验证：

- workflow builder 可编译并生成文字、图片、Fast 文字、Fast 图片四份 JSON/config。
- 角色卡 workflow 定向测试通过：链接、采样顺序、匹配身体参考、道具四格、几何门禁、15 个 Hero 分支、SeedVR2 最终顺序和布局尺寸均覆盖。
- 文字/图片正式 workflow 的 config 已同步写入 `data/generation.db` 的 `workflow_editor_config`。
- 当前 Python 环境没有 `torch`，因此 `tests/test_character_card_nodes.py` 无法导入；这不是节点行为通过证明。

尚未宣称完成：

- 15 个 Hero 分支尚未逐一完成真实远端出图 smoke；当前完成的是生成图结构、节点枚举和 prompt 合同校验。
- 新的 SeedVR2 角色卡链路尚未完成一次真实 `/api/generate` smoke；应先确认队列为空，再按模型逐个做小样本验证。
- 正式 Composer 模板实际生成图的头像/全身/道具一致性与色表视觉验收。

纯提示词实验路径已完成一次 DGX B 真实 smoke：输出正确包含三段结构、三张脸部特写、三张全身视图和下部局部/配饰/色材质细节，没有裁切或后处理节点。
