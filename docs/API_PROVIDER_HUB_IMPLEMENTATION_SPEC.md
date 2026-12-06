# API Provider Hub 多模态实施规格

## 范围

当前实现支持用户自带 MiniMax API Key 的 MiniMax-H3 多模态视频、Hailuo 2.3 图生视频、Image 01 图片生成、Speech 2.8 HD 语音合成和有历史权限的 Music 3.0 音乐生成。云端卡片独立于本地 ComfyUI workflow；不把本地模型或任意 URL 暴露成公共 API。

### Key 与卡片覆盖（2026-08-22）

| 卡片 | 普通 API（`sk-api`） | Token Plan / 原 Coding Plan（`sk-cp`） |
|---|---|---|
| MiniMax H3 | 支持 | 不支持；官方当前明确排除 H3，已购 Credits 也不扩展资源范围 |
| Hailuo 2.3 | 支持 | 仅账号额度接口实际返回 `video` 权益时支持 |
| Image 01 | 支持 | 支持 |
| Speech 2.8 HD | 支持 | 支持 |
| Music 3.0 | 仅 2026-08-20 前已有付费 Music API 权限的账号 | 同左；Key 类型和 `/v1/models` 均不能证明 entitlement，`2153` 为拒绝事实 |

M3 / M2.7 等文本模型在两种 Key 下均可通过文本 API 调用，但当前 Provider Hub 没有文本结果卡片，因此不把它们伪装成生成卡。`GET /v1/models` 当前对两种 Key 返回相同的文本模型列表，只用于鉴权和区域探测，不能据此开放媒体卡片。

## 运行组件

```text
浏览器
  ├─ API 接入点 / 卡片管理 ──> FastAPI app.py ──> auth.db
  └─ 云端卡片提交 ───────────> cloud_jobs(queued)
                                      │
                                      ▼
                           scripts/cloud_worker.py
                                      │ MiniMax async task
                                      ▼
                           generation.db + outputs/cloud/
```

Worker 必须独立于 Web 进程运行。最少配置：

```bash
export EZ_PROVIDER_SECRET_KEY='<32-byte hex or strong passphrase>'
python3 scripts/cloud_worker.py
```

本机通过 `./quick-start.sh` 使用 LaunchAgent 时，推荐把随机主密钥保存到用户目录的独立文件（默认
`~/.config/ez-comfyui-showcase/provider-secret`），然后执行 `./quick-start.sh restart`。启动脚本只把文件路径
注入服务，应用在加密/解密时读取文件，不会把主密钥写进 LaunchAgent plist。也可以通过
`EZ_PROVIDER_SECRET_FILE=/absolute/path/to/provider-secret` 指定其他路径；文件权限应设为 `0600`。

生产环境应将该命令配置为独立 systemd/launchd 服务，且不要把 Key 写入仓库、SQLite 明文列、日志或浏览器存储。

## API 合同

| 用途 | 路径 | 规则 |
|---|---|---|
| Provider 目录 | `GET /api/provider-catalog` | 返回已验证的 MiniMax manifest |
| 连接管理 | `/api/me/provider-connections` | 一个 API 接入点只保存一组加密 Key；只返回脱敏状态/hint；保存/测试时自动识别 Key 家族，并用 `GET /v1/models` 探测国内或海外 API host。旧版双 Key 行保留兼容读取 |
| 卡片管理 | `/api/me/generation-cards` | 分别启用 H3、Hailuo、图片、语音、音乐卡片 |
| 用量概览 | `/api/me/provider-connections/{id}/usage` | Token Plan 官方额度 + EZ 本地任务计数 |
| 额度提示 | `POST /api/me/generation-cards/{id}/estimate` | 失败或未知不阻止提交 |
| 任务提交 | `POST /api/generations` | 按卡片校验 H3 多模态、单图、文本或音乐参数；支持 client_request_id 幂等 |
| 云端任务 | `/api/me/cloud-jobs/{id}` | 返回远端状态、错误码和下载结果 |
| 云端任务暂停/恢复 | `POST /api/me/cloud-jobs/{id}/pause|resume` | 仅操作尚未被 Worker 接管、尚未产生 provider task id 的本地排队记录 |
| 云端任务取消/删除 | `DELETE /api/me/cloud-jobs/{id}` | queued/paused 直接删除本地记录；H3 已提交任务先调用官方 DELETE，再移除本地记录；其他运行中 Provider 保护记录 |

## 状态与错误

`queued → paused → queued` 是 Worker 尚未接管时的本地控制分支；正常执行为 `queued → submitting → generating → downloading → done`，异常进入 `error`。远端取消期间短暂进入内部 `cancelling`，只有 Provider 确认后才删除本地任务记录；Worker 不会领取 `paused`/`cancelling`。Worker 保存 provider task id 后只查询，不再次创建任务。MiniMax 的欠费/余额不足、鉴权、限流、内容拒绝分别映射为 `insufficient_balance`、`connection_invalid`、`rate_limited`、`content_rejected`，并在用户界面展示远端消息。

MiniMax API Key 前缀只用于识别 Key 家族：`sk-cp` 为 Token Plan（原 Coding Plan），`sk-api` 为普通按量计费；前缀不能可靠判断国内/海外区域。一个 API 卡片只填写一组 Key；需要两种 Key 时创建两张独立卡片。连接不要求用户填写 Base URL，后端会分别探测 `https://api.minimaxi.com` 和 `https://api.minimax.io`。任务路由规则为：MiniMax-H3 强制使用普通 API；Hailuo 在 Token Plan 额度返回 `video` 权益时优先使用 Token Plan，否则使用普通 API；图片和语音优先 Token Plan；音乐只为历史 entitlement 保留，并在 `2153` 后停用同一连接的卡片。两端均暂时不可达时连接仍保存为未验证，但未知额度不冒充已确认能力。

H3 走 V2 异步协议：创建响应保存 `task_id`，查询读取 `task.status`，成功后下载 `task.content.url`。首尾帧 role 与 reference role 不得混用；本地素材使用 Data URI，因此原始素材合计限制为 45MB，给 Base64 膨胀和 JSON 留出 64MB 请求体空间。Music 3.0 为同步接口，Worker 请求 hex MP3 并立即保存到 `outputs/cloud/`。MiniMax 自 2026-08-20 起不再向新用户开放付费 Music API；`2153` 必须记录为账号级 capability refusal，并阻止同一 Key 继续提交，不能用 `music-2.6` 绕过。

## 安全验收

- API Key 使用 AES-256-GCM；缺少 `EZ_PROVIDER_SECRET_KEY` 时创建连接失败，不降级明文。
- 每个 API 卡片的 Key 使用独立的 AES-256-GCM 密文、nonce、版本和探测元数据；接口响应不返回明文，旧版单 Key 与双 Key 记录均按原 `auth_mode` 兼容读取。
- 结果下载仅允许 HTTPS 且 hostname 在 MiniMax 白名单；重定向重新校验；临时文件完成后原子替换。
- 参考素材先进入用户资产库，Worker 仅允许解析到 `COMFYUI_INPUT` 内的路径。
- 所有连接、卡片和任务查询都按 `user_id` 过滤。

## 当前明确不做

- 不查询或承诺精确价格；余额接口不可用时显示“未知”并继续提交。
- H3 当前每种参考类型只支持 1 个素材，不开放同类型多素材、callback URL、再生成、Context IR、任意模型或任意 Provider 请求体。
- 不自动切换到云端，不自动重试可能产生计费的创建请求。
