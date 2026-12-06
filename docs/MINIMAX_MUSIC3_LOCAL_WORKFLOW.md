# MiniMax-Music3 ComfyUI 工作流卡片

## 结论

`minimax_music3_local.json` 现在是基于 Comfy-Org 官方 `audio_minimax_music_3.json` 的 API-format workflow，由 EZ 的标准 ComfyUI JobRunner 提交、追踪并保存结果。旧的 audio.cpp BF16 worker 文件保留在 `deploy/minimax-music3/` 作为回滚资产，不再由这张卡自动启动。

官方图的核心节点为：`UNETLoader` → `MiniMaxMusic3TextEncode` → `EmptyMiniMaxMusic3LatentAudio` → `KSampler` → `VAEDecodeAudio` → `SaveAudioAdvanced`，并保留官方的 tiled decode 分支。

## ComfyUI 模型资产

这张卡使用 ComfyUI 官方模型包，而不是 `audio-cpp/MiniMax-Music3-GGUF`：

- `diffusion_models/minimax_music3_dit_fp16.safetensors`
- `text_encoders/minimax_music3_text_encoder_pruned_int8_convrot.safetensors`
- `vae/minimax_music3_dav.safetensors`

运行实例必须提供 `MiniMaxMusic3TextEncode`、`EmptyMiniMaxMusic3LatentAudio`、`VAEDecodeAudio`、`VAEDecodeAudioTiled` 和 `SaveAudioAdvanced`。ComfyUI 版本不足或模型文件缺失时，任务应在提交前失败并提示运行时缺口，不能回退成 text-only 或独立服务。

## 卡片字段映射

- `music_description` → Music3 `caption`
- `lyrics` → Music3 `lyrics`
- `duration_seconds` → Music3 `max_duration`，同时决定 latent 秒数
- `seed` → TextEncode 与 KSampler 的共同 seed
- `output_format` → ComfyUI 先保存 FLAC/MP3 中间结果，再由 EZ 导出 WAV、MP3 或 OGG

纯音乐模式会丢弃残留歌词，生成足量独立一行的 `[instrumental]` 标签，并把“no vocals / no singing / no spoken words”写入 caption。有人声模式仍要求歌词。

## 时长和格式

官方 `max_duration` 是最大时长，AR 模型可能提前结束；所以下载结果后，EZ 用 ffmpeg 先按用户时长截断，再检测并移除末尾连续静音（约 0.7 秒、-45 dB 阈值），不再用静音补齐短结果。最后按 WAV、MP3 320 kbps 或 OGG Vorbis 输出，让文件结尾落在实际音乐内容上。

## 来源

- 官方 workflow：`https://github.com/Comfy-Org/workflow_templates/blob/main/templates/audio_minimax_music_3.json`
- 官方模型包：`https://huggingface.co/Comfy-Org/MiniMax-Music-3`
- 旧 GGUF 回滚包：`https://huggingface.co/audio-cpp/MiniMax-Music3-GGUF`
