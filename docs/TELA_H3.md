# MMX-H3 Tela INT8

v4.14.4 增加一张独立的 Tela 工作流：`mmx-h3-tela-int8.json`。它接受文字，也可以组合图片参考和音视频参考。生成直接调用 Tela，不进入 ComfyUI 或 FastH3 队列，包括 `:8188`、`:8193`、`:8201`。

目录里同时只保留两张原有 H3 卡：

- Comfy INT8：`mmx-h3-add-ez-fl2va-ref2va-ess-20step.json`（全能 20 步）
- FastH3：`mmx-h3-fasth3-v2-i2v-8step.json`（无图走文生，有一张图走首帧）

其余 H3 生成卡在 `data/wf_meta.json` 里停用，文件仍留在仓库。LTX2.5 放大和 Music3 不属于这次收敛，保持启用。

## 指向 Spark 上的 tela serve

DGX 上的 Tela 0.4.22 在 `/home/sjcta/tela-eval/`，二进制是 `prefix/bin/tela`，模型目录是 `TELA_MODELS=/home/sjcta/tela-eval/models`。INT8 FL2VA 和 Ref2VA 已经链好。不要改生产 ComfyUI `:8188`，也不要让 Tela 加载 Comfy 的 NVFP4 图模型。

纯文生用 FL2VA INT8，shift `6/3`。带参考图、参考视频或参考音频时用 Ref2VA INT8，shift `12/3`。未蒸馏 INT8 必须 `--sampler euler`、25 步 knots、`--lora none`。不要用 6 步 LCM，也不要假设 Pika LoRA 存在。

`tela serve` 的 multipart 表单只能把普通字段收成字符串，收不到 `options` 数组。本应用因此把参考文件先放到 Tela 主机，再发 JSON。JSON 里带 `lora=none`、25 步 knots、shift 和 `quant=dit=int8`。服务进程本身也要用同样的参数启动，避免热缓存落回默认 6 步：

```bash
export TELA_MODELS=/home/sjcta/tela-eval/models
/home/sjcta/tela-eval/prefix/bin/tela serve \
  --listen 0.0.0.0:8765 \
  --checkpoint minimax_h3_fl2va_pruned_int8_convrot.safetensors \
  --quant dit=int8 \
  --lora none \
  --sampler euler \
  --cfg 1.0 \
  --knots 1.0,0.986,0.972,0.957,0.940,0.923,0.905,0.885,0.864,0.842,0.818,0.792,0.765,0.735,0.702,0.667,0.628,0.585,0.538,0.486,0.429,0.364,0.290,0.207,0.111,0.0 \
  --shift 6/3
```

Ref2VA 的 shift 是 `12/3`。如果一台进程不能按请求改 shift，再起一份服务，并把地址写到 `EZ_TELA_REF2VA_URL`。应用会按路线选择地址，并拒绝把请求发到 Comfy 端口。

应用环境变量：

| 变量 | 作用 |
|---|---|
| `EZ_TELA_URL` | 默认 `http://10.10.10.75:8765` |
| `EZ_TELA_REF2VA_URL` | 可选，Ref2VA 专用 serve |
| `EZ_TELA_TRANSPORT` | `serve`（默认）或 `cli` |
| `EZ_TELA_SSH_TARGET` | 参考素材暂存，例如 `sjcta@10.10.10.75` |
| `EZ_TELA_SSH_PORT` | 可选 SSH 端口 |
| `EZ_TELA_BIN` | 默认 `/home/sjcta/tela-eval/prefix/bin/tela` |
| `EZ_TELA_MODELS` | 默认 `/home/sjcta/tela-eval/models` |
| `EZ_TELA_REMOTE_STAGE_DIR` | 默认 `/home/sjcta/tela-eval/ez-staging` |
| `EZ_TELA_REMOTE_INPUT_DIR` / `EZ_TELA_LOCAL_INPUT_DIR` | 两边已经挂载同一目录时跳过 scp |
| `EZ_TELA_FL2VA_CHECKPOINT` / `EZ_TELA_REF2VA_CHECKPOINT` | 覆盖默认 INT8 文件名 |
| `EZ_TELA_SPARK` | `on` 时附加 spark / tea cache |
| `EZ_TELA_EXTRA_OPTIONS` | 追加 options；出现 w4a8、w4a4、nvfp4、int4 会直接拒绝 |

`EZ_TELA_TRANSPORT=cli` 走 `tela render`，同样带 `--lora none`、euler 和 25 步 knots。CLI 任务没有可恢复的 video id。

自动模式没有素材时走 FL2VA 文生。有任意图片、视频或音频时走 Ref2VA。只有明确选择「单图首帧 / 首尾帧 / 末帧」才走 FL2VA 关键帧。参考视频和参考音频各最多 1 个，多出来的会被截断。前端 H3 合同里写死的 3 个视频/音频，会再被工作流配置的 max 钳住。

短提示词可能跟着参考视频走。六段式提示词仍然是 Ref2VA 的推荐写法，界面提示不会把这件事说成错误。

## 部署数据

把下面三个文件同步到运行中的应用数据目录：

- `data/workflows/DGX Spark/mmx-h3-tela-int8.json`
- `data/wf_configs/mmx-h3-tela-int8.json`
- `data/wf_meta.json`

然后重启应用进程（不要重启 `:8188`）。启动时会按 `modules/h3_catalog.py` 改写已有 SQLite `workflow_meta`：三张保留卡强制启用，其他 H3 生成卡强制停用。只改 JSON 不够，因为已有数据库行不会被缺行迁移覆盖。

取消、重试、恢复和卡住/GPU 看门狗遇到 `engine=tela` 时只调用 Tela 的 `DELETE /v1/videos/{id}`，不会向 ComfyUI 发 `/interrupt`，也不会改投 `:8188`。

## 可稍后清理的权重

本仓库不删除模型。在 DGX 上先看清单：

```bash
python3 scripts/list_unused_h3_weights.py --models /path/to/ComfyUI/models
```

脚本只打印 `du -shL` 和建议的 `rm` 注释。Tela 已经链接的 INT8 FL2VA / Ref2VA、INT8 VAE / 文本编码器，以及两张仍启用的 Comfy 卡所用权重，都会标成 KEEP。Pika LoRA 不在 `TELA_MODELS/loras`，不要下载。也不要下载 INT4 / W4A8，不要把 Tela 指到 Comfy 的 NVFP4 图权重。

在还没于 DGX 上执行脚本之前，体积未知。已知只被停用 H3 卡引用、且不是 Tela 链接目标的候选包括 Hybrid INT8、各类 turbo / realism LoRA、FastH3 VSA INT8、Ref2VA fp8、3D latent upscaler，以及 pruned Ref2VA INT8。FastH3 preview v1 是 Hugging Face 目录 `FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree`，不是单个 safetensors。停用的工作流 JSON 留在仓库里，方便以后对照，不要把 LTX2.5 或 Music3 算进去。
