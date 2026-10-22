# DGX 未使用模型清理记录（2026-08-13）

## 保留边界

- 保留生产 LLM `/home/sjcta/models/qwen36-gguf/model`：Qwen3.6 Q4_K_M trunk、BF16 mmproj 和 README，共约 22GiB。
- 保留所有被当前 EZ/DGX workflow 引用的 ComfyUI 模型。
- 旧 ComfyUI 清单只用于生成候选；删除前重新扫描 101 份 DGX workflow，并与当前仓库 `data/workflows`、`data/wf_configs`、`modules`、`deploy` 交叉检查。
- 保留旧清单中现在已有引用的 `qwen_3_8b.safetensors`、`Flux2-Klein-9B-True-v2-fp8mixed.safetensors` 和 `gemma4_e4b_it_fp8_scaled.safetensors`。
- 不清理 `/home/sjcta/.cache` 整体：该目录仍被 ASR/TTS 容器挂载，包含当前 FunASR、VoxCPM2、Higgs 和 Qwen3-TTS 资产。

## 删除的 LLM 横评资产

以下目录合计 369,703,211,251 bytes（约 344.3GiB），只被已停止的横评容器引用，生产端口 8000 不使用它们：

- `/home/sjcta/models/Qwen`
- `/home/sjcta/models/hf`
- `/home/sjcta/models/llama`
- `/home/sjcta/models/qwen36`（不包含 sibling `qwen36-gguf`）
- `/home/sjcta/models/vllm`
- `/home/sjcta/software/llm-api/models`

同步移除停止的横评容器 `bench-llamacpp-nvfp4`、`ez-gemma4-llm`、`qwen36-nvfp4-llm-failed-20260811`、`vllm_qwen3-6-27b_8002`，以及只由失败测试使用的 AEON vLLM 与 NGC vLLM 镜像。`voice-character-llm` 未删除，因为它不是本次 EZ 横评容器且复用生产 GGUF。

## 删除的零引用 ComfyUI 大模型

下列 25 个文件在删除前均存在、`nlink=1`，当前引用数为 0，合计 409,794,437,522 bytes（381.7GiB）：

- `checkpoints/ltx/sulphur_distil_bf16.safetensors`
- `diffusion_models/flux2_dev_fp8mixed.safetensors`
- `diffusion_models/hidream_e1_1_bf16.safetensors`
- `unet/FluxFusionDS_v0_F16.gguf`
- `unet/gguf/10Eros_v1-Q8_0.gguf`
- `unet/gguf/qwen-rapid-nsfw-v9.0-Q8_0.gguf`
- `diffusion_models/Z-Image-Base-8steps-White_Marble-AIO_v2-bf16.safetensors`
- `diffusion_models/qwen_image_nvfp4.safetensors`
- `SEEDVR2/seedvr2_ema_7b_sharp_fp16.safetensors`
- `unet/gguf/ltx-2.3-22b-dev-Q5_K_M.gguf`
- `diffusion_models/ernie-image-turbo-BF16.gguf`
- `unet/gguf/ltx-2.3-22b-dev-UD-Q4_K_M.gguf`
- `unet/gguf/10Eros_v1-Q4_K_M.gguf`
- `checkpoints/qwen-image-edit-2511-Q4_K_M.gguf`
- `diffusion_models/flux-2-klein-9b-kv-fp8.safetensors`
- `LLM/Qwen3.5/Qwen3.5-9B-ultra-uncensored-heretic-v2-Q8_0.gguf`
- `GGUF/sulphur_prompt_enhancer_model-q8_0.gguf`
- `text_encoders/llama_3.1_8b_instruct_fp8_scaled.safetensors`
- `diffusion_models/z-image-base-nvfp4_ultra.safetensors`
- `SEEDVR2/seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors`
- `SEEDVR2/seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors`
- `SEEDVR2/seedvr2_ema_7b_sharp_fp8_e4m3fn.safetensors`
- `text_encoders/qwen2.5-vl-7b-instruct-q8_0.gguf`
- `diffusion_models/svdq-fp4_r32-flux.1-kontext-dev.safetensors`
- `diffusion_models/svdq-int4_r32-flux.1-kontext-dev.safetensors`

## 验证

- 删除前：生产 `qwen36-gguf-llm` 为 healthy，真实鉴权聊天返回 `Pong.`；8190/8193 队列为空。
- 删除后：DGX 根盘可用空间从 158GiB 增至 907GiB，使用率从 95% 降至 71%，本轮实际回收约 749GiB。
- 25 个零引用 ComfyUI 候选全部不存在；上述 3 个现用模型仍存在并保留原 workflow 引用。
- 生产 `qwen36-gguf-llm` 现运行 `qwen38`，删除后真实鉴权聊天再次返回 `Pong.`。
- `comfyui-a.service` / `comfyui-h3.service` 均为 active，8190/8193 队列为空；H3 `/object_info` 返回 1099 个节点且包含 `TESpeedMiniMaxH3`。
- 两个失败测试镜像与 4 个停止的横评容器均已移除。另有一个 root-owned 空目录 `/home/sjcta/models/Qwen/Qwen3.6-35B-A3B-PRISM-NVFP4`（连同父目录共 8KiB）因无 sudo 密码未删除；它没有模型文件，也不影响磁盘回收或运行时。

## EZ 媒体与远端输出清理

- 本地以 `generation.db`、`auth.db` 和 workflow/config 媒体引用为事实源；永久清除 67 条已软删除的图片/视频任务、1 条已软删除的图片资产及其独占文件，并删除所有不再关联 EZ 的本地 output。非近期上传采用 30 天阈值，仍被有效任务或资产引用的文件不受年龄影响。
- 本地共删除 3,021 个图片/视频文件、7,488,021,773 bytes（约 6.97GiB）。数据库与历史文件备份在 `data/codex_backups/media_cleanup_20260813_014111`，逐文件清单在 `data/cleanup_manifests/media_cleanup_20260813_014111.json`。
- DGX 不能按文件名与 EZ 对齐，因为下载落盘会改名；因此用 SHA-256 与 1,018 个有效本地结果逐字节核对。保留 493 个匹配远端输出，删除 811 个无匹配输出；远端输入保留 416 个仍有关联的文件，只删除 342 个超过 30 天且无引用的文件。
- DGX 共删除 1,153 个文件、3,196,965,756 bytes（约 2.98GiB），远端清单为 `/home/sjcta/software/ComfyUI-Project/output_cleanup_manifests/ez_media_cleanup_20260813_014157.json`。远端媒体没有副本，清单保留删除前路径、大小和 SHA-256。
- 清理后复核：本地无 orphan output、无已删除图片/视频任务和已删除图片/视频资产残留；仅保留 53 个未满 30 天的无引用上传。DGX 无未匹配 output，仅保留 20 个未满 30 天的无引用 input。A/H3 队列为空，本地 `/api/status` 正常，DGX 根盘可用空间为 910GiB、使用率 71%。

## 三个月以上 Git 备份清理

- 将 Git 备份限定为名称明确的 backup/before/snapshot 分支或标签、Git bundle、备份仓库及废弃 worktree；正常版本标签、当前 `.git`、reflog 和仍有未提交修改的 worktree 不作为垃圾处理。
- 删除仅存在本机的保护标签 `v3.9-before-refactor`（提交日期 2026-05-12）；该提交仍是当前 `HEAD` 的祖先，也仍被主分支、后续分支和版本标签覆盖，代码历史未丢失。远端没有该标签，无需远端删除。
- 保留正式版本标签 `v3.10`。三条 2026-05-15 stash 尚未超过三个日历月且包含恢复前的本地修改，继续保留；两个现存 worktree 均未超过三个月并且有未提交修改，也未清理。
- 本机常用项目目录与 DGX `/home/sjcta` 未发现其他超过三个月的 Git bundle、明确备份仓库或备份 worktree。本项主要是引用整理，磁盘回收可忽略。
