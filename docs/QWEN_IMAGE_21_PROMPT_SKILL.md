# Qwen-Image 2.1 Prompt Skill

EZ ComfyUI 将 [iamyoki/qwen-image-2.1-skill](https://github.com/iamyoki/qwen-image-2.1-skill) 封装在 Web 端的提示词策略层，固定版本为 commit `32b8100e70299b56478a35a9f1d5703605cdba46`（Apache-2.0）。它不作为 ComfyUI 自定义节点运行，也不会在用户直接生成时暗中改写输入。

适用 workflow：

- `t2i_qwen_image_21_gguf.json`
- `i2i_qwen_image_21_gguf.json`
- `t2i_qwen_image_21_bf16.json`
- `i2i_qwen_image_21_bf16.json`

用户点击提示词框下方的“优化提示词”，或选择“优化后生成”时，前端直接调用 `qwen_image_21` 策略：

- T2I：描述正文改写为英文单段，需渲染的文字逐字保留在双引号内；宽高比只作为返回元数据，不写进提示词正文。
- Edit：参考图会作为视觉输入交给 VLM；按用户指令语言输出，只改点名属性，并明确保留未指定的身份、构图、姿态、背景和光影。单图模式不生成多图标签。
- Edit 未上传参考图或视觉分析失败时直接报错，不生成未经视觉确认的编辑提示词。

实现入口：`modules/qwen_image_21_prompt_skill.py`；策略注册和 API 路由位于 `app.py`；按钮路由位于 `static/js/modules/generate.js`。
