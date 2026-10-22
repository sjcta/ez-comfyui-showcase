# DGX Spark：MiniMax H3 → Fast SR PoC

测试日期：2026-09-09（Asia/Shanghai）。独立目录 `/home/sjcta/benchmarks/dgx-fast-sr/20260909/`；本地证据 `artifacts/dgx_fast_sr/20260909/`。初始化前已读取根 `AGENTS.md` 和完整 `MEMORY.md`；二者存在，无需创建。保留工作树原有改动，未更新生产驱动、CUDA、PyTorch、ComfyUI 或注册新卡。

## 决策与验收边界

**当前不建议将“低分辨率 H3＋本地 SR”设为 ez-comfy 默认路径。** GPU SR 可以运行，轻量 Real-ESRGAN 是可选快速后处理候选；目前没有同条件 H3 原生高分辨率/Regenerate 成片与端到端成本对照，不能宣称已经胜过它们。输出像素增加不等于真实细节恢复。没有建立对齐的真实 HR ground truth，不用 VMAF/LPIPS 伪造画质排名。

本次正式基准使用一个缓存 H3 输出的前 107 帧，不计为新 H3 推理。首先进行过另一个素材的预跑，后因技术展示适用性更换，预跑时间单独存放 `prerun/`，不进入正式排名；预跑 SeedVR2 被主动停止，不是后端失败。

## Phase 1：环境与 NVIDIA 路线

| 项目 | 实机证据 |
|---|---|
| OS | Ubuntu 24.04.4 LTS；DGX OTA 7.5.0（安装基底字段仍为 7.2.3，不能混用） |
| Kernel / architecture | 6.17.0-1032-nvidia / aarch64 |
| GPU | NVIDIA GB10，Compute Capability 12.1 |
| Driver | 580.173.02 |
| CUDA toolkit | 13.0.88，`/usr/local/cuda/bin/nvcc` |
| Python / torch | 3.12.3 / 2.13.0.dev20260421+cu130，torch CUDA 13.0 |
| CUDA architectures | sm_80/90/100/110/120、compute_120；真实 CUDA 推理另由 SR 证明 |
| Unified memory | 约 119 GiB；开始时 MemAvailable 约 50 GiB，Swap 已使用约 37 GiB |
| NVENC | 1920×1080、24 帧 H.264 实编码 PASS；64×64 探针报低于最小尺寸，不能据此判不支持 |
| Python modules | spandrel、TensorRT、onnxruntime 存在；nvvfx、PyNvVideoCodec、cupy 不存在。模块存在不等于 TensorRT SR 引擎已经可用 |

`environment.log` 保存环境；`nvenc-probe.log` 和 `nvenc-1080p.log` 保留两次原始编码结果。

| NVIDIA 分支 | 状态 | 实际操作与结论 |
|---|---|---|
| nvidia-vfx Python VSR | **UNSUPPORTED（当前发行包/平台组合）** | 新建独立 venv，实际执行官方索引安装；0.1.0.1 wheel-stub 仅枚举 x86_64/Windows 候选，报 `Didn't find wheel for nvidia-vfx 0.1.0.1`。不是“缺 JSON 节点”。 |
| 官方 Python sample | **BLOCKED** | 下载官方样例，生产 CUDA Python 只读调用 `--help` 即报 `ModuleNotFoundError: No module named 'nvvfx'`；干净 venv 另有缺 `av` 的错误。没有图像运行成功。 |
| Linux native SDK / SuperRes | **BLOCKED** | 官方 C++ sample 的 CMake 配置实际报缺 `NVVideoEffects_INCLUDE_DIR` / VFXSDK。NGC 公开资源探针返回 404，未取得 SDK Core/feature 二进制，未伪装成 ARM64 native sample 已运行。官方 feature 安装列表没有 GB10。无法由 Python wheel 结论证明所有私有 native SDK 都不存在 ARM64 包。 |
| NVIDIA 总体 | **BLOCKED** | 当前无法在 GB10/ARM64 建立已验证的 NVIDIA VSR 执行路径；不要绑定 DLSS，也不改系统去强行加载 x86_64 库。 |

官方 Python sample commit `d16251161eeacb8e43b1a5496e511899a879fac8`；C++ sample commit `bbb3f84ce303f8e2034060dd2c4c516ccf7405f1`，均在远端 PoC 目录。运行日志为 `nvidia-vfx-install.log`、`official-sample*.log`、`official-cpp-sample-build.log`。NGC 的 404 仅证明该次资源查询未取得包，不能当作不存在 ARM64 SDK 的充分证据。

依据：[NVIDIA Linux requirements](https://docs.nvidia.com/maxine/vfx/latest/LinuxVFXSDK/GetStartedonLinux.html)、[安装和 GPU 列表](https://docs.nvidia.com/maxine/vfx/latest/LinuxVFXSDK/InstalltheVFXSDK.html)、[官方 Python sample](https://github.com/NVIDIA-Maxine/nvidia-vfx-python-samples)、[SDK Core 入口](https://catalog.ngc.nvidia.com/orgs/nvidia/maxine/resources/vfx_sdk_core/-)。文档泛称支持 Blackwell，不代表 GB10 的 CPU ABI/feature 包已支持。

## Phase 2：同源 Benchmark

正式输入为 `input.mp4`，来自现有 `mmx-h3-add-ez-uncen-kijai-ex3-vsa-realism-8step_0007.mp4` 的前 107 帧：768×1376、24fps、4.458333 秒，有音轨。截取时视频使用 H.264 CRF0，无尺寸变化；音频转 AAC 192k，所有对照统一从这一份输入开始。完整原视频的历史生成时间不能按片段比例冒充本次生成时间。原路径、来源 workflow、seed、SHA256、ffprobe 在 `input-manifest.json`。

**尺寸约定：**本 PoC 的“2K 档”为保持原比例的精确 1.5×，1152×2064；“4K 档”为精确 3×，2304×4128。它们是约 2K/4K 长边档，不是 DCI 2K、UHD 2160×3840，也不等于 MiniMax API 的 `2K` 桶。比较时必须看实际宽高。统一接口支持显式合法偶数尺寸，但下一轮跨云端比较应先统一精确输出桶。

执行顺序：Lanczos → Real-ESRGAN x2plus → 轻量 Real-ESRGAN general-x4v3 → SeedVR2 → 4K canary。每个 GPU 任务串行；系统其它已有常驻服务保留，所以内存/耗时不是空机实验。监视器每 0.5 秒采样，MemAvailable 低于 20 GiB 只停止本次 PoC 进程组。采样峰值是下界；系统 used=MemTotal−MemAvailable，包含其它服务，不能称为 SR 独占分配。

正式结果由原始 JSON 汇总为 `benchmark.csv` / `benchmark.json`（见报告末尾结果段）。总耗时包含本地 SR 程序启动、模型加载、解码、推理、编码与写文件；不包含原 H3 历史生成和网络复制。FPS=107/总耗时。PyTorch allocated/reserved 与 nvidia-smi 进程内存分开列，不相加。

### 后端配置

- **A 原始：**无 SR，不把文件读取时间当生成耗时。
- **B Lanczos：**FFmpeg CPU Lanczos；末端 NVENC H.264 p4/constqp18/yuv420p，原音轨 copy。
- **C NVIDIA：**Phase 1 未通过，不产生虚假时间/输出。
- **D Real-ESRGAN：**spandrel 加载现有官方 `RealESRGAN_x2plus.pth`，CUDA FP16，256px tile＋32px halo，模型 2×后 GPU bicubic 到目标尺寸。该配置是确定性逐帧模型，无显式时序状态。
- **D-fast：**增加同家族轻量 `realesr-general-x4v3.pth` 对照；4×模型后缩到目标，编码和 tile 配置与 D 相同。不能把它记成 x4plus 或 x2plus。
- **E SeedVR2：**现有 v2.5.24 upstream CLI，3B FP16、SDPA、batch 5、uniform batch、temporal overlap 1、lab、seed42。首轮 DiT/VAE offload CPU、无 VAE tiling，在 392.08 秒的首批 VAE decode 触发内存保护，最低 MemAvailable 17.44 GiB，未出片。随后用 chunk17、VAE tile768/overlap128、模型缓存重试。实测 upstream 开启 cache 时把 `offload=none` 解释为 CPU 缓存，**没有实现 GPU 驻留**；最终 JSON 显式写 CPU，复现有效行为。文件名中的 `resident` 仅是实验命名，不是能力声明。CLI 原编码为 libx264 CRF12；路由随后统一尺寸、NVENC 输出并 copy 原输入音轨，额外中间文件/二次编码耗时也计入 E。这个限制使 E 不能称为零拷贝或纯 SR kernel 对比。
- **F Regenerate：BLOCKED_INPUT_SPEC。**官方要求像素面积 ≤768×1344，而本输入 768×1376 已超出；且它是完整生成的截取片段，不是原始完整输出。没有为绕过门槛篡改来源，也未提交无效计费任务。API 存在，不代表此输入或账户已通过运行验收。[官方 Regenerate 合同](https://platform.minimax.io/docs/api-reference/video-generation-v2-regeneration)

### 画质与成本解释

`analyze_sr.py` 在统一 384×688 分析尺度计算逐帧差分，以及相对原图残差的时间差分；后者可以观察 SR 引入的额外变化，但也受运动、锐化、降噪影响，**不是光流补偿闪烁指标、时序一致性真值或 MOS**。所有原始逐帧数列和音频 PCM hash 保留。VMAF/LPIPS 因无对齐真实 HR 参考记 N/A；用 Lanczos 当真值会系统性奖励模糊，不能据此判学习超分更差。

抽帧检查脸部/头发/衣料/手部和规则网格，记录观察而不编造 0–100 人工评分。持续闪烁与观感最终仍需完整播放盲评。手部随运动离开固定 crop 时不得对空区域打分。

相对成本只比较本次本地处理时间、内存和输出文件大小。没有测插座功耗、电价、设备折旧或 MiniMax 账户实际账单；不编造人民币成本。默认路径的真实判据应为 `T(H3 768p)+T(SR)+T(交付) < T(H3 高分辨率)+T(交付)`，同时通过画质门槛；Regenerate 则另比较它的新增费用和等待时间。

## Phase 3：最小 workflow

[`fast-sr-workflow.json`](fast-sr-workflow.json) 与 [`fast-sr-workflow-4k.json`](fast-sr-workflow-4k.json) 是独立 runner 合同，**不是可导入 ComfyUI 的节点图**。source stage 接收已有 H3 输出；新 H3 生成和生产队列租约未集成。

```text
已有 H3 输出 → Fast SR Router → 一个选中的 SR backend → NVENC → MP4
                           ├─ NVIDIA VSR：不可用时明确报错
                           ├─ Real-ESRGAN CUDA：fast / balanced
                           └─ SeedVR2：quality，upstream CLI bridge
```

后端是替代分支，不是把 NVIDIA→TensorRT→Real-ESRGAN→SeedVR2 连跑四遍。TensorRT 保留为后续 adapter；当前没有已构建/验证的 SR engine。`auto` 的 fast 用 general-x4v3，balanced 用 x2plus，quality 用 SeedVR2；这些是路由意图，不保证 quality 观感一定更优。显式 NVIDIA 不静默降级。`artifact_reduction` 已在接口中保留，当前仅接受 0，非零明确拒绝，避免假控件。

统一字段：`input / target_width / target_height / scale / quality / backend / artifact_reduction`。目标尺寸和 scale 冲突拒绝执行；检查输出尺寸、帧数和 FPS；禁止覆盖已有结果。JSON 的 runtime 路径是本 DGX 实际位置，换机器需要显式调整。

## Phase 4：集成门禁与低拷贝研究

**暂不开发/注册 FastSuperResolution Node，不变更 ez-comfy 默认视频路径。** 运行成功只通过技术门槛，目前没有足够证据证明值得默认启用。

可复用的后续路径：H3 Video VAE 解码后的 PyTorch CUDA tensor → 布局/色彩转换 CUDA kernel → SR adapter → GPU RGB/NV12 buffer → NVENC。Real-ESRGAN 当前核心使用 NCHW RGB CUDA FP16；应把它抽为独立 tensor adapter，再从 ComfyUI IMAGE 的实际 device/布局做桥接。不能假定所有 ComfyUI IMAGE 都仍在 CUDA。

NVIDIA VSR native 合同要求 RGBA/BGRA uint8 GPU buffer，而 H3/Comfy tensor 通常是 RGB float；需要 GPU 转换并明确 stride、dtype、buffer 生命周期、CUDA stream/event 同步。官方 Python sample 的解码仍先 `frame.to_ndarray()` 再 `.to(cuda)`，所以官方 sample 本身也不是端到端零拷贝。[VSR buffer 合同](https://docs.nvidia.com/maxine/vfx/latest/Filters/VideoSuperResolution.html)

GB10 物理统一内存不能替代 API 互操作证明；CPU tensor→CUDA tensor、float→uint8、NCHW→RGBA 都可能分配/复制。当前系统没有 PyNvVideoCodec；FFmpeg NVENC 编码成功并不证明 Python GPU buffer 能直接喂入编码器。下一步需要独立验证 encoder CUDA 输入、音画 PTS、stream 同步和有界 batch/backpressure，不能一次把 240 帧 4K float32 全驻留。

**实测色彩限制：**原输入与 Lanczos 保留 `tv / bt709 / iec61966-2-1 / bt709` 的 range/matrix/transfer/primaries；当前 Real-ESRGAN RGB pipe 输出的这些字段为空。尚未把 RGB↔YUV 矩阵、范围与 metadata 作为统一合同验证，因此全帧差异也包含色彩往返的影响，不能只归因于 SR。下一轮必须固定实际转换矩阵并用色条验证，再保留 metadata；只补标签不等于修复转换。本次不据此发布色彩保真或生产画质通过的结论。

## 复现

使用已安装 CUDA Python，NVIDIA 安装仅在独立 venv。不要对生产 venv 执行 pip install/升级。

```bash
ssh djjspark 'mkdir -p /home/sjcta/benchmarks/dgx-fast-sr/20260909/neutral'
scp artifacts/dgx_fast_sr/20260909/input.mp4 djjspark:/home/sjcta/benchmarks/dgx-fast-sr/20260909/neutral/input.mp4
scp scripts/poc/*.py docs/poc/fast-sr-workflow*.json djjspark:/home/sjcta/benchmarks/dgx-fast-sr/20260909/
ssh djjspark
cd /home/sjcta/benchmarks/dgx-fast-sr/20260909
python3 measure.py --result neutral/replay.measure.json -- \
  /home/sjcta/software/ComfyUI-Project/venv/bin/python \
  run_fast_sr_workflow.py fast-sr-workflow.json --output neutral/replay.mp4
```

用 `--quality balanced` 重跑 x2plus；`--backend seedvr2 --quality quality` 运行 E；4K 使用第二份 JSON。每次使用新 output 和 result 路径。B 的完整命令、各后端实际 argv 在各 `*.measure.json` / `*.workflow.json`，包括所有模型和参数。`analyze_sr.py --input INPUT --output-dir ANALYSIS OUTPUT...` 生成逐帧指标与抽帧对照。

NVIDIA 前置探针可在 DGX 执行 `bash probe_nvidia.sh NEW_ABSOLUTE_POC_DIRECTORY`；脚本固定本次样例 commit，安装只进入新建 venv。`model-runtime-manifest.log` 保存四个权重 SHA256 和依赖版本；`seedvr2-source-snapshot.tgz` 保存本次实际 CLI、src、3B config、text embeddings 和许可证，避免把父 ComfyUI 仓库 commit 误当 SeedVR2 revision。源权重来自 [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) 和 [SeedVR2 集成](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler)，实际文件位置见 manifest。

## 已知限制与下一阶段

1. 目前只有一段短片正式样本，不能覆盖高速运动、复杂背景、字幕、极暗场景和长镜头接缝；没有同条件新生成的 768p/高分辨率 H3 A/B。
2. 需要新增符合 Regenerate 像素面积/帧数约束的原始 H3 测试夹具，保存**最终采样 prompt**及全部参考媒体，再验证账户权限、直接 2K/Regenerate 的实际费用与质量。不能复用不兼容旧桶。
3. 补至少三类素材、三次热态重复、一次冷态；视频完整播放盲评脸、手、纹理、幻觉、闪烁，另保留失败样本。
4. 若轻量 Real-ESRGAN 的观感增益被确认，再实测 batch/更大 tile、TensorRT engine；速度优化必须保持同输入/编码与相同模型。
5. SeedVR2 专门比较 batch/overlap 与速度、显存、接缝，随后抽离 upstream tensor API，移除 MP4 中间文件和双编码。
6. NVIDIA 路线等供应方提供 ARM64 SDK/wheel 和 GB10 feature 支持证据后，先重跑官方 sample；不先创建 Node 卡片。
7. 通过速度、质量、成本三重门槛后再接 ez-comfy 队列租约、资源 admission、取消/恢复、音轨/帧率保持与管理员灰度。

## 最终实测结果

Phase 1 **BLOCKED**（Python发行包组合UNSUPPORTED）；Phase 2 **部分完成**（B/D/E成片通过，C/F有明确阻塞）；Phase 3 **PASS：独立2K H.264与4K HEVC路由**；Phase 4 **DEFERRED：价值门禁未通过，不注册Node**。

| 分支 | 状态 | 总耗时 s | FPS | GPU进程峰值 MiB | Torch allocated MiB | 全系统 used峰值 GiB | 最低可用 GiB |
|---|---|---:|---:|---:|---:|---:|---:|
| A original | BASELINE | — | — | — | — | — | — |
| B lanczos | PASS | 1.57 | 68.18 | — | — | 70.82 | 48.87 |
| C nvidia_vsr | UNSUPPORTED_ARM64_WHEEL | — | — | — | — | — | — |
| D realesrgan_x2plus | PASS | 106.46 | 1.01 | 778.00 | 265.88 | 72.88 | 46.81 |
| D-fast realesr_general_x4v3 | PASS | 28.81 | 3.71 | — | 331.26 | 72.53 | 47.16 |
| E-failed seedvr2_untiled | BLOCKED_MEMORY | 392.08 | — | 22591.00 | — | 102.25 | 17.44 |
| E seedvr2_cpu_cached_stream_tiled | PASS | 950.66 | 0.11 | 10785.00 | — | 94.77 | 24.92 |
| F h3_regenerate_2k | BLOCKED_INPUT_SPEC | — | — | — | — | — | — |
| 4K-failed realesr_general_x4v3_h264 | FAILED | 4.29 | — | 849.00 | — | 72.13 | 47.56 |
| 4K realesr_general_x4v3_hevc | PASS | 31.88 | 3.36 | 1776.00 | 412.10 | 73.36 | 46.33 |

D-fast旧监视器没有子进程组GPU归属字段，所以该列为缺测，不能记0；Torch峰值只覆盖PyTorch分配。E缓存重试进程GPU峰值10785MiB并不包含所有CPU缓存，必须同时看统一内存。首次E失败392.08s与重试950.66s分开，重试时间不含前次失败。以上是每配置一次启动、共享主机、可能已有磁盘缓存的测量，不是多次稳定性统计。

**4K编码实测：**2304×4128的H.264 NVENC报`No capable devices found`，4.29s失败；保留完整日志。相同几何改HEVC NVENC p4/constqp18/yuv420p/hvc1后107帧成功，31.88s。这里只能判当前FFmpeg/驱动组合下该尺寸H.264失败，不能从泛化的Blackwell规格推断所有编码器可用。4K与2K编码器不同，不把两者耗时差归因于SR本身。

所有5份成功SR输出均完整解码107帧，24fps，音轨解码PCM SHA256与输入一致。输入＋5份输出的音频hash唯一值数量为1。2K实际1152×2064，4K实际2304×4128；VMAF/LPIPS均N/A。主观观察基于抽帧，未完成用户完整播放盲评。

### 画质观察与选择

- 原始与Lanczos保留原有柔软细节；Lanczos最快，但没有学习式重建。
- x2plus与general-x4v3在所查头发、服装边缘和脸部轮廓上更锐；general-x4v3有平滑与强化边缘的倾向，不能把更锐的脸和发丝称为恢复了真实细节。抽帧未见明显规则tile网格。手部有手套、运动和固定crop偏离，不作手指正确率结论。
- SeedVR2抽帧主体布局保留、脸部细节更清楚，但分块边界50→51、84→85附近可观察到清晰度变化；其源残差时间差分均值0.006051，高于轻量Real-ESRGAN的0.004083。边界51/85分别为0.013487/0.011832，应作为闪烁/分块连续性的复查点，不能用这个非光流指标直接宣判闪烁或感知排名。`analysis/chunk-boundary-review.jpg`保留三列原始/轻量/SeedVR2对照。
- 没有HR真值，因此细节真实性、hallucination无法定量确认；未见抽样主体新增不代表全片无幻觉。背景原有淡纹不能归咎于SR新增。RGB/YUV色彩合同尚未通过，见Phase4限制。

**推荐：**下一阶段优先评估`realesr-general-x4v3`作为用户主动选择的快速后处理；本样本2K耗时28.81s，约比x2plus快3.70倍、比本次SeedVR2快33.00倍，但仅3.71fps，仍非24fps实时。x2plus作为可比较的更重模型；SeedVR2仅作为离线质量实验，不设为fast；NVIDIA分支继续阻塞。仅需改尺寸时Lanczos最省时，但用户应知道其不生成真实新细节。

**是否比直接高分辨率生成/H3 Regenerate更值得默认？当前答案：尚未证明，不建议设为默认。**已经证明GB10可执行CUDA SR并输出NVENC MP4；尚未证明同条件质量与端到端成本优势，且有色彩合同与SeedVR2分块连续性问题。保留现有默认路径，先补合规H3/Regenerate同源对照和色彩修复，再按真实用户盲评决定灰度。

## 交付索引

- 原始数据：[benchmark.csv](../../artifacts/dgx_fast_sr/20260909/benchmark.csv)、[benchmark.json](../../artifacts/dgx_fast_sr/20260909/benchmark.json)；完整失败日志、环境和模型manifest均在同目录。
- 脚本：[scripts/poc](../../scripts/poc)；`python3 scripts/poc/review_boundaries.py artifacts/dgx_fast_sr/20260909`重建边界对照。
- 工作流：[2K](fast-sr-workflow.json)、[4K HEVC](fast-sr-workflow-4k.json)。
- 媒体：[输入](../../artifacts/dgx_fast_sr/20260909/input.mp4)、[轻量2K](../../artifacts/dgx_fast_sr/20260909/router_2k.mp4)、[轻量4K HEVC](../../artifacts/dgx_fast_sr/20260909/router_4k_hevc.mp4)、[SeedVR2 2K](../../artifacts/dgx_fast_sr/20260909/seedvr2_resident_2k.mp4)。

结束检查：PoC进程已退出，DGX MemAvailable恢复约49GiB；未重启或卸载其它服务。脚本语法、JSON与拒绝无效参数检查通过；完整媒体解码和音频hash通过。没有生产集成测试或默认路径变更，因为本次没有改生产代码。
