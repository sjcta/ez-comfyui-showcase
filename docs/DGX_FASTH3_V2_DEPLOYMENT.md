# FastH3 8-Step V2：调查与 DGX 部署（2026-09-21）

FastH3 V2 是 MiniMax-H3 的 DMD2 蒸馏模型，以 8 次 transformer forward 生成同步视频与音频。新增独立文生视频和单图首帧 I2V + EZ 提示词优化入口，已有 H3、FastH3 V1、VSA/Sol 和 AddGuide 工作流不替换。

## 来源与能力边界

- 原始模型：[FastVideo/FastVideo-FastH3-8-Step-V2](https://huggingface.co/FastVideo/FastVideo-FastH3-8-Step-V2)。作者明确 VSA 80% sparsity、video/audio shift 10/3；FL2VA 和 Ref2VA 未蒸馏，复杂动作、细节与部分音频可能低于原始 H3。
- ComfyUI 权重：[FastVideo/FastVideo-FastH3-Comfy](https://huggingface.co/FastVideo/FastVideo-FastH3-Comfy)，原 Comfy-Org 地址已重定向至此。
- [FastVideo 采样文档](https://haoailab.com/FastVideo/inference/fasth3-distilled/)：训练时间点 `[999,874,749,624,500,375,250,125]`，64-token tiles。
- [ComfyUI 模板](https://github.com/Comfy-Org/workflow_templates/blob/371a7b7171bbd11e9cc92ef615ba5ad223d7e5b4/templates/video_fastvideo_fasth3_t2v.json) 的有效节点作为接线参考，原件保存在 `artifacts/fasth3_v2/20260921/upstream_t2v.json`。

模板当前含 `res_multistep/simple`、VSA keep 10%、start 0.2、min_tokens 12288，与模型作者公开的 V2 训练配方不完全一致。本部署使用作者明确的 Euler 8-forward 时序、keep 20%、从首步启用 VSA、min_tokens=0，避免小尺寸变成 dense attention；不叠加 Turbo/Realism LoRA、Sol 或缓存。文生视频与图生视频均在生成前使用 EZ 提示词优化，分别固定为 T2VA/I2VA。ComfyUI 的 VSA 后端是其自身实现，不宣称与 FastVideo 数值逐位相同。

模型卡的“FL2VA 未蒸馏”描述训练范围，不能据此判断 I2V 不可用。用户指出的 [官方 I2V 模板](https://github.com/Comfy-Org/workflow_templates/blob/371a7b7171bbd11e9cc92ef615ba5ad223d7e5b4/templates/video_fastvideo_fasth3_i2v.json) 已提供 `MiniMaxH3ImageToVideo.first_frame` 链路，因此追加独立 I2V 入口并实际验证；不据此宣称多参考图 Ref2VA 已支持。模型沿用 MiniMax-H3 Community License，具体条款以模型仓库为准。

## 固定部署

- 模型 revision：`ec1e3aa374a91c57b0b94a1623b7e657c0498cf2`。
- 文件：`fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors`，`22128378696` bytes。
- SHA256：`0922785978dc9bfe1adf27d8b291b0ca763f9f165f882e6cb297c72fbb6deda8`，下载后已完整校验。
- 复用官方 `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`、`minimax_h3_video_vae_fp16.safetensors`、`minimax_h3_audio_vae_fp32.safetensors`。
- ComfyUI：`c194dd00cd42aa18d9dbf27d977bf6b85d9ea565`，独立 `ComfyUI-fasth3-v2-core`；沿用已安装 `venv-qwen21`，无依赖升级。
- 独立 runtime：`/home/sjcta/software/ComfyUI-Project/ComfyUI-fasth3-v2-runtime`。
- 实例 `FastH3V2`，端口 `8201`，用户级 systemd `comfyui-fasth3-v2.service`，按需启动，未 enable 开机启动。
- custom nodes 仅白名单加载已有 `ComfyUI-EZ-H3-PromptDirector` 包，供 `EZ_H3_FinalPromptCapture` 记录最终 prompt，以及两条 V2 图中的 `EZ_H3_MultimodalPromptDirector` 优化；I2V 额外读取首帧。
- 工作流 `mmx-h3-fasth3-v2-8step.json`，页面名 `FastH3 8-Step V2 · 文生视频 · EZ`，管理员可见，NEW、前置排序。
- 输入：提示词、宽高、时长、seed；8 步和训练参数隐藏固定。默认 864×480、5 秒档、24fps；H3 的 17k+5 帧规则使 5 秒档实际生成 124 帧（约 5.167 秒）。
- API 使用新版 flat dynamic-combo 字段：`selection.keep_percent`、`format.codec`、`format.codec.encoding`；不能用嵌套 dict 替代。

## 验证记录

- SHA256/大小通过；运行中 `/object_info` 精确枚举 V2 权重。
- 静态 API graph 与远端节点/输入合同通过。
- 严格实例路由、时长/音频、提示词捕获相关 52 项测试通过。
- 更宽旧回归存在已退役 Spectrum workflow 文件缺失、旧 FastH3 测试未包含新增 Director 节点的既有失败；没有修改这些无关资产。
- 首次 EZ 提交在预校验阶段发现缺 `EZ_H3_FinalPromptCapture`，未开始采样；补充白名单后重跑。
- 首条正式任务 `job_1789977688443_3133` / prompt `ca641f12-4839-43ef-86cf-0bc2f670ab19`：执行 137.918 秒、总计 140.042 秒，864×480、124 帧、24fps H.264 + 32kHz 双声道 AAC，音视频均约 5.167 秒；完整解码通过，狐狸主体/动作抽帧符合描述。环境声平均 -52.6dB、峰值 -31.7dB，明显偏轻，不能作为高质量音频通过证据。
- 成片验证结果在同目录 `artifacts/fasth3_v2/20260921/canary_result.json` 与后续检查记录。接口完成、媒体完整性和人工质量判断须分别报告。

## 复现与回滚

部署文件位于 `deploy/dgx-fasth3-v2/`。`download_model.py` 固定源 revision、大小和哈希，校验成功后才原子移动到模型目录。新 core 可从同机固定 commit 建立本地隔离 clone；须软链接已有 PromptDirector 包至其 custom_nodes。

停用时只需禁用新 workflow/实例并停止 `comfyui-fasth3-v2.service`；无需回退其它 H3 服务或删除共享编码器/VAE。

## 第二条样片与当前状态

中文对白样片：`job_1789977934260_2921` / `3f162072-f04f-48db-ae32-02a86f21f5db`，执行 114.637 秒、总计 115.132 秒，同样输出 864×480、124 帧、24fps、H.264/AAC。完整解码通过；抽帧人物、服装和场景稳定，可见嘴部动作。平均音量 -34.5dB、峰值 -18.5dB，仍偏轻；现有 FunASR 服务返回 HTTP 500，因此未声称中文逐字准确或嘴型同步已验收。最终听感、完整运动与更多场景的质量需人工复核。

工作流保持 enabled=true/shared=false，管理员可见；52 项定向回归通过。新版表单 API 返回提示词、宽高、时长、seed，提示词字段无 prefill，前端按既有规则默认空白；浏览器缺少当前管理员登录态，未冒充登录后点击验收。未修改前端资源，无须更新缓存版本。


## 单图首帧与 EZ 提示词优化

- 新入口 `mmx-h3-fasth3-v2-i2v-8step.json` / `FastH3 8-Step V2 · 图生视频 · EZ`，管理员可见，与 T2VA 共用隔离 `FastH3V2/8201`。
- `LoadImage → ImageScale(lanczos, center crop)` 的同一张结果同时接入 `MiniMaxH3ImageToVideo.first_frame` 和 `EZ_H3_MultimodalPromptDirector.image_1`；EZ 输出 0 接入 H3 prompt。提示词节点固定 I2VA，结合上传首帧与用户文字，时长跟随页面的 5/10/15 秒选择；不进入现有 Ref2VA 动态建图器。
- 页面只需一张首帧、创作描述、画幅、时长与种子；没有多参考图入口。图像比例不同时居中裁剪，避免主体被拉伸。首帧识别可穿过缩放节点，并防止循环链接。
- 保留自动最终提示词捕获，允许从生成记录查看实际送给模型的内容。视觉模型调用沿用已有 EZ Director 的 provider 配置，不把凭据写进图或文档。
- 54 项定向回归通过，线上字段 API 和实际 `/object_info` 节点契约通过。更宽的 `test_prompt_strategy` 有 1 个失败、4 个错误（旧假图片路径不可读），在内存替换回修改前的 first-frame helper 后完全复现，证据 `i2v_prompt_strategy_baseline.txt`；未改无关测试。

- 完整 EZ 上传→生成 canary：`job_1789979910664_8130` / `97bd4dc3-c6f5-4357-a6ba-0b268e730e2c`，执行 `128.4` 秒、总计 `128.881` 秒；输出 `data/outputs/1ec621fd/2026-09-21/mmx-h3-fasth3-v2-i2v-8step_0001.mp4`，864×480、124帧、24fps、H.264 + 32kHz双声道AAC，视频5.166667秒、音频5.167秒，完整解码通过。
- 已读取实际捕获的最终提示词，包含 `<Picture 1>` 首帧对齐、0–5秒动作、雪地脚步与风声、`non_diegetic_music: N/A`。抽帧可见参考狐狸和雪林保持，狐狸向前移动后转头面向镜头；首帧与上传图像 RGB MAE 为4.614/255（经过VAE与视频编码，非逐像素复制）。抽帧拼图最后一个黑格是5张抽帧未填满6格，并非影片黑帧。音轨完整性通过，未作本次音频听感验收。
- `i2v_fields.json`、`i2v_submitted_contract.json`、`i2v_final_prompt.txt`、`i2v_result.json`、`i2v_probe.json` 和参考图/拼图均保存在证据目录。

- 统一输入框修复：原生单图 H3 在没有 multi_image_refs 时使用现有通用素材编辑框，上传字段继续为 `17::image`，提示词为 `600::creative_brief`；图本身不变。配置新增仅有 I2V 的模式选项。25项定向回归通过；使用实际静态模块与线上字段的本机 fixture 验证统一框、单图上限、模式标签与文字输入，文件选择器自动填入本地文件受浏览器工具限制。


## 两条 V2 统一使用 EZ Director

按用户要求，T2VA 原工作流原位接入节点600（EZ Director），输出0连接H3的prompt；不改工作流文件名与实例路由。页面文案更新为“FastH3 8-Step V2 · 文生视频 · EZ”，输入为 `600::creative_brief`，模式只允许文生视频，时长同步到Director与H3帧数。I2VA保持已有首帧看图优化。

已打开的旧T2VA页面及历史任务仍可能提交 `7::prompt`；提交前转换为Director创作要求并恢复输出链接，不能绕过优化。若同时存在新旧字段，以最新 `600::creative_brief` 为准。两条均记录最终采样提示词。线上表单与节点契约通过，56项定向检查通过。

T2VA + EZ 正式实测 `job_1789983230278_6783` / `7addd71f-8077-40ce-b94a-dbea9c3cebfa` 完成，执行 119.7 秒、总计 120.12 秒。实际提交图H3 prompt连接600输出，生成记录捕获非空优化结果；输出 `data/outputs/1ec621fd/2026-09-21/mmx-h3-fasth3-v2-8step_0003.mp4`。探针与全片解码通过，未重新宣称主观视频/音频质量验收。证据为 `t2v_ez_*`。
