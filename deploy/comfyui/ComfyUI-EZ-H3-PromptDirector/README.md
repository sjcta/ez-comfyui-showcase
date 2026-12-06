# ComfyUI-EZ-H3-PromptDirector

EZ 的 MiniMax-H3 提示词导演节点。它把 EZ 主站已经验证过的“视频脚本优化”边界带进 ComfyUI：先解析 T2VA / I2VA / FL2VA / L2VA / Ref2VA，再让 OpenAI-compatible VLM 读取真实参考图和参考视频抽帧，最后按 H3 官方字段顺序输出可直接连接原生 H3 节点的 prompt。

## 能力边界

- `image_1 ... image_9`：最多 9 张图片。
- `video_1 ... video_3`：最多 3 路视频帧序列。节点会抽取首帧、中帧、尾帧供 VLM 视觉分析；实际视频仍需同时连接到 H3 的 `ref_videos.ref_video_N` 与 `ref_video_audios.ref_video_audio_N`。
- `audio_1 ... audio_3`：最多 3 路音频引用。节点登记稳定的 `<Audio N>` 语义和引用角色，不把“音频已被 VLM 听懂”当成事实；实际音频仍需连接到 H3 的 `ref_audios.ref_audio_N`。
- 输出 `prompt_h3` 使用原生 `<Picture N>` / `<Video N>` / `<Audio N>` 标签；`prompt_user` 保留 EZ 侧的 `@图N` / `@视频N` / `@音频N` 标签。
- 有视觉参考时，VLM 不可用、超时、JSON 损坏或没有覆盖所有图片时直接失败，不降级为 text-only 编造脚本。
- Provider 因参考素材或请求内容拒绝处理时，会返回明确且可操作的拒绝原因；不会再误报为 JSON 损坏，也不会绕过 Provider 策略自动提交生成。
- 没有任何参考素材时可使用确定性本地 fallback；设置 `EZ_H3_DIRECTOR_TEXT_FALLBACK=0` 可关闭。

## MiniMax-H3 skills 融合

`creative_profile` 是可选输入，默认 `auto`。它会从 brief 自动选择上游 skill 的可执行约束，也可以显式选择：

- `h3_prompt_writing`
- `minimalist_product_ad_generator`
- `3d_animation_short_generator`
- `papercraft_stop_motion_explainer`
- `brand_promo_video_generator`
- `music_video_subtitle_generator`
- `co_op_game_intro_generator`
- `paper_collage_explainer_generator`
- `handdrawn_live_video_generator`

profile 会同时进入 VLM system contract、无模型 fallback 和 `vision_context.creative_skill_contract`。它只融合可执行的输入门槛、参考素材角色、镜头/节拍、文字/音频规则与验收门槛；上游 skill 的交互式确认卡、素材生成和人工观看验收仍不在单个 ComfyUI 节点内伪装实现。该输入保持 optional，因此旧 workflow 无需重新接线。

## 安装

把整个目录复制到目标 ComfyUI 的 `custom_nodes`：

```bash
cp -R deploy/comfyui/ComfyUI-EZ-H3-PromptDirector /path/to/ComfyUI/custom_nodes/
```

重启 ComfyUI 后，在 `EZ-ComfyUI / MiniMax H3` 分类中添加 `EZ H3 Multimodal Prompt Director (9/3/3)`。

## Provider 配置

节点使用 OpenAI-compatible `/v1/chat/completions`，默认沿用 EZ 的本地 LLM 环境变量：

```bash
export EZ_H3_DIRECTOR_BASE_URL=http://127.0.0.1:18080/v1
export EZ_H3_DIRECTOR_MODEL=qwen38
export EZ_H3_DIRECTOR_API_KEY=
export EZ_H3_DIRECTOR_TIMEOUT=300
```

也兼容 `EZ_LLM_BASE_URL`、`EZ_LLM_MODEL`、`EZ_LLM_API_KEY`。如果这些变量没有设置，节点会尝试读取同一 `custom_nodes` 目录下 `ComfyUI-MiniMax-H3-Promptor/config.json` 的 provider 配置；建议用 `EZ_H3_DIRECTOR_MODEL=qwen38` 覆盖旧 Promptor 配置中的模型名。节点不会把读取到的 key 写入日志或输出。Qwen3/3.8 请求会发送 `chat_template_kwargs.enable_thinking=false`，并在服务端不支持该参数时自动重试。

## 推荐连线

1. `LoadImage` 连接到 `image_N`。
2. `VHS_LoadVideo` 的图像帧输出连接到 `video_N`；同一视频源的原始视频组件仍连接到 H3 原生 Ref2VA 节点。
3. `LoadAudio` 连接到 `audio_N`，同时把同一音频连接到 H3 原生 `ref_audios.ref_audio_N`。
4. `prompt_h3` 连接到 `MiniMaxH3ReferenceToVideo.prompt`。
5. `vision_context` / `reference_manifest` 可连接到已有分析器或调试节点。

`Auto` 规则与 EZ 生产逻辑一致：无媒体为 T2VA；单图无其它媒体为 I2VA；其它带媒体请求为 Ref2VA。两张图不会静默解释为首尾帧，首尾帧必须显式选择 `FL2VA`。

## 当前未承诺的能力

视频抽帧只是给提示词 VLM 的视觉证据，不等于 VLM 读取了完整视频时间轴或原音轨；独立音频只作为 H3 的引用标签和合同元数据。视频/音频真正进入生成模型，仍由 H3 原生工作流负责。这是为了避免“提示词节点成功”被误报成“生成节点已经收到媒体”。
