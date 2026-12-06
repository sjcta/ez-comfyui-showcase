# EZ ComfyUI 工作流 API 接口文档

> 文档状态：按当前 `ez-comfyui-showcase` 代码实现整理，更新时间：2026-08-07。
>
> 这是一套 EZ 的工作流执行接口，不是直接暴露 DGX/ComfyUI 的原始 `/prompt`、`/history` 接口。调用方只需要面向 EZ 的 `workflow`、`fields`、`job_id` 和结果文件 URL。

## 1. 基本信息

### 1.1 Base URL

所有路径都相对于部署地址：

```text
本地： http://localhost:18000
公网：以当前反向代理暴露的 EZ 地址为准，例如 https://imdjj.cn:1313/comfy
```

不要把 `/comfy` 重复拼接到已经包含该前缀的 `BASE_URL` 后面。最可靠的方式是先请求 `GET /api/interfaces`，使用响应中的 `base_url` 或 endpoint `url`。

### 1.2 请求和响应

- JSON 接口使用 `Content-Type: application/json`。
- 文件上传使用 `multipart/form-data`，字段名固定为 `file`。
- 成功响应通常为 HTTP 200。
- 失败响应遵循 FastAPI 形式：

```json
{
  "detail": "错误说明"
}
```

常见状态码：

| HTTP 状态码 | 含义 |
|---|---|
| `400` | 请求参数、工作流字段或工作流结构不合法 |
| `401` | 未登录、Token 缺失或失效 |
| `403` | 没有工作流/任务/媒体访问权限，或 Cookie 模式缺少 CSRF 校验 |
| `404` | 工作流、任务或结果文件不存在 |
| `409` | `Idempotency-Key` 与此前请求的请求体不一致 |
| `413` | 上传文件超过当前服务限制 |
| `429` | API key 的提交或上传频率超过限制 |
| `500` | EZ 内部错误 |
| `503` | 下游 ComfyUI、LLM 或 ASR 服务不可用 |

## 2. 推荐调用流程

```text
登录 / 创建父 API key / 点击“复制给 Agent”
  ↓
Agent 读取 Skill URL fragment 并兑换 ezk_agent_
  ↓
GET /api/interfaces
  ↓
GET /api/workflows
  ↓
GET /api/workflows/{name}/fields
  ↓
（需要参考素材时）POST /api/upload-image|video|audio
  ↓
POST /api/generate
  ↓ 得到 job_id
轮询 GET /api/jobs/{job_id}
  ↓ status=done
读取 /api/images/{filename} 或 /api/thumbs/{filename}
```

重要：`POST /api/generate` 只表示任务已经进入 EZ 队列，不表示已经完成生成。任务完成必须以任务详情中的 `status=done` 为准。

## 3. 鉴权

### 3.1 登录

`POST /auth/login`

请求：

```json
{
  "username": "your_username",
  "password": "your_password"
}
```

响应示例：

```json
{
  "id": "user-id",
  "username": "your_username",
  "role": "user",
  "token": "<JWT_TOKEN>"
}
```

登录同时会设置：

- `ez_comfyui_token`：HttpOnly 登录 Cookie。
- `ez_comfyui_csrf`：前端可读取的 CSRF Cookie。

### 3.2 推荐的 API 调用方式：Bearer Token

把登录响应中的 `token` 放到请求头，不要放进 URL：

```http
Authorization: Bearer <JWT_TOKEN>
```

示例：

```bash
BASE_URL="http://localhost:18000"
TOKEN="<JWT_TOKEN>"

curl -sS "$BASE_URL/api/workflows" \
  -H "Authorization: Bearer $TOKEN"
```

### 3.3 Cookie 模式和 CSRF

浏览器使用登录 Cookie 时，所有 `POST`、`PUT`、`PATCH`、`DELETE` 请求还必须发送：

```http
X-CSRF-Token: <ez_comfyui_csrf Cookie 的值>
```

服务端要求该 Header 与 `ez_comfyui_csrf` Cookie 完全一致。使用纯 Bearer Token 且不发送登录 Cookie 的服务间调用，可以不发送 CSRF Header。

`/auth/login` 和 `/auth/register` 是 CSRF 中间件的例外；登录成功后，后续使用 Cookie 的写请求仍需带上该 Header。

当前用户信息：

`GET /auth/me`

### 3.4 Agent 连接和 API key

Agent、OpenClaw 或其他自动化调用方不应使用账号密码登录，也不应把 JWT/Cookie 复制到 Agent 配置中。推荐流程是用户在 API 管理页点击某个父 API key 的“复制 Agent 连接说明”，将得到一段简短说明和连接 URL。邀请中的 URL 是一次性授权码入口，不是 API key，也不能直接作为 `Authorization: Bearer` 使用。URL 形如：

```text
https://example.com/agent#ezb_<one-time-token>
```

URL fragment 不会自动发送给服务器；Agent 必须本地读取 `#ezb_...`，然后调用一次交换接口：

```bash
curl -sS -X POST "$BASE_URL/api/agent/exchange" \
  -H "Content-Type: application/json" \
  -d '{"bootstrap_token":"ezb_<one-time-token>","agent_name":"openclaw"}'
```

交换响应中的 `agent_key` 是绑定到该用户、父 API key、scope 和 Agent connection 的长期凭证：

```http
Authorization: Bearer ezk_agent_<secret>
```

它的归属不是通过客户端传来的 `user_id` 判断，而是服务端通过 bootstrap hash / Agent key hash 查出对应的 `user_id`。因此用户 ID 不需要暴露在 URL 或 key 中，也不能被 Agent 伪造。`/api/generate`、任务状态、历史和结果文件都会使用该服务端身份，结果归属于创建连接的用户。

连接 URL 的 bootstrap token 只能兑换一次，默认 10 分钟过期；交换成功后只返回一次 `ezk_agent_`。用户删除或轮换父 `ezk_live_` key 时，其下所有 Agent connection 会一并永久删除并立即失效。

公共 `/agent` Skill URL 和 `/api/agent/exchange` 是引导阶段的明确例外；工作流、上传、任务、历史和结果接口都必须带有效 Bearer key。只复制不带 fragment 的公共 Skill URL 时，Agent 只能读取说明，不能提交任务。

#### 管理接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/keys/scopes` | 读取可用 scope 和默认值，无需登录 |
| `GET` | `/api/keys/agent-skill` | 登录后读取当前版本 Agent Skill 的 JSON 信息，不返回任何 key |
| `GET` | `/agent` | 读取当前版本 Agent Skill Markdown，无需登录 |
| `POST` | `/api/keys` | 交互式会话创建父 `ezk_live_` key，完整 key 只返回一次 |
| `GET` | `/api/keys` | 读取当前账号的父 key 元数据，不返回 secret |
| `POST` | `/api/agent/connections` | 交互式会话创建一次性 Agent 连接 URL，不返回主 key |
| `POST` | `/api/agent/exchange` | 用一次性 `ezb_` bootstrap 换取 `ezk_agent_`，无需已有 Bearer key |
| `GET` | `/api/agent/connections` | 读取当前账号的 Agent connection 元数据，不返回 secret |
| `DELETE` | `/api/agent/connections/{connection_id}` | 永久删除 Agent connection 并使 Agent key 失效 |
| `POST` | `/api/keys/{key_id}/rotate` | 永久删除父 key 及其 Agent connections，并返回新父 key 一次 |
| `DELETE` | `/api/keys/{key_id}` | 永久删除父 key 及其 Agent connections |

#### Scope

默认创建的 key 具备闭环所需的最小能力：

| Scope | 能力 |
|---|---|
| `workflow:read` | 工作流列表、字段契约和工作流只读信息 |
| `workflow:run` | `POST /api/generate` 提交任务 |
| `asset:upload` | 上传图片、视频和音频参考素材 |
| `job:read` | 读取任务列表和任务状态 |
| `result:read` | 读取历史和结果媒体 |
| `job:control` | 暂停、恢复、取消、重试和丢弃任务；默认不授予 |
| `system:read` | 读取 `/api/status` 的实例、队列和 GPU 状态；默认不授予 |

创建时可显式缩小 scope，例如只允许查询任务：

```json
{
  "name": "monitor-only",
  "scopes": ["job:read"],
  "expires_at": "2026-12-31T23:59:59Z"
}
```

Agent 使用交换得到的 key 时不需要登录：

```bash
AGENT_KEY="ezk_agent_<从 secret/vault 注入>"
curl -sS "$BASE_URL/api/workflows" \
  -H "Authorization: Bearer $AGENT_KEY"
```

`ezk_live_<secret>` 仍兼容已存在的直接自动化部署，但它应只保存在可信的 secret/vault 中，不要复制到 Skill、任务文本或普通日志。

## 4. 接口目录发现

### 4.1 获取接口列表

`GET /api/interfaces`

无需登录。支持按类型和鉴权级别过滤：

```text
GET /api/interfaces?kind=list,detail,submit,upload&auth=optional,user
```

响应示例：

```json
{
  "ok": true,
  "base_url": "http://localhost:18000",
  "version": "4.x.x",
  "viewer_role": "anonymous",
  "filters": {
    "kind": "list,detail,submit,upload",
    "auth": "optional,user"
  },
  "total": 8,
  "endpoints": [
    {
      "name": "工作流列表",
      "kind": "list",
      "method": "GET",
      "path": "/api/workflows",
      "auth": "optional",
      "description": "列出当前用户可见的工作流。",
      "request": "none",
      "response": "name,summary,model,field_count,dir,owner_id,shared",
      "url": "http://localhost:18000/api/workflows"
    }
  ]
}
```

`auth` 是接口权限分类，不是 HTTP 认证方式：

- `none`：无需登录。
- `optional`：匿名可调用，但登录后可看到自己的私有数据或更多工作流。
- `user`：必须登录。
- `admin`：必须管理员权限。

### 4.2 交互式 OpenAPI 文档

当前 FastAPI 应用还提供自动生成的接口文档：

```text
GET /docs
GET /redoc
GET /openapi.json
```

例如本地地址为 `http://localhost:18000/docs`。自动文档适合查看 Pydantic 请求模型和基础路由；工作流 `fields`、任务状态和结果文件的业务语义以本文档为准。

## 5. 工作流获取和字段契约

### 5.1 工作流列表

`GET /api/workflows`

鉴权：可选。匿名调用只能看到共享工作流；登录用户可看到自己拥有或共享的工作流；管理员可看到全部可管理工作流。

响应是数组，不是 `{ "data": [] }`：

```json
[
  {
    "name": "t2i_example.json",
    "summary": "Example Model",
    "model": "Example Model",
    "field_count": 6,
    "dir": "/path/to/data/workflows/...",
    "owner_id": "",
    "shared": true
  }
]
```

调用方应使用 `name` 作为后续接口的工作流标识。`dir` 是服务端路径，仅用于诊断，不要依赖或回传。

```bash
curl -sS "$BASE_URL/api/workflows" \
  -H "Authorization: Bearer $TOKEN"
```

### 5.2 获取字段说明

`GET /api/workflows/{name}/fields`

`name` 是工作流 JSON 文件名，例如 `t2i_example.json`；放入 URL 时应进行 URL 编码。

响应示例：

```json
{
  "summary": "Example Model",
  "model": "Example Model",
  "fields": [
    {
      "key": "6::text",
      "node_id": "6",
      "node_title": "正向提示词",
      "class_type": "CLIPTextEncode",
      "field": "text",
      "value": "",
      "type": "text",
      "label": "正向提示词",
      "zone": "user_input",
      "visible": true,
      "required": true
    },
    {
      "key": "3::seed",
      "node_id": "3",
      "node_title": "采样器",
      "class_type": "KSampler",
      "field": "seed",
      "value": 123,
      "type": "seed",
      "label": "种子",
      "zone": "advanced",
      "visible": true,
      "min": 0,
      "max": 9223372036854775807,
      "step": 1
    }
  ]
}
```

字段规则：

- 提交时 `fields` 的 key 使用返回的 `key`，格式通常是 `node_id::input_name`。
- 如果某个旧工作流字段没有 `key`，调用方可用 `node_id + "::" + field` 组装。
- 只提交实际存在于 `/fields` 的字段；不要把 UI 标签、`node_title` 或 `class_type` 当成字段 key。
- `visible=false` 的字段通常由服务端使用工作流默认值补齐；除非该工作流明确要求，否则不要自行猜隐藏字段。
- `type`、`options`、`min`、`max`、`step` 只代表当前工作流的字段约束，具体值以接口返回为准。
- 工作流的宽高、参考素材数量、视频帧数等可能在服务端提交时被归一化；最终应以任务结果为准。

```bash
WORKFLOW="t2i_example.json"
curl -sS "$BASE_URL/api/workflows/$(python3 -c 'import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1], safe=""))' "$WORKFLOW")/fields" \
  -H "Authorization: Bearer $TOKEN"
```

## 6. 上传参考素材

上传接口返回的 `filename` 是后续工作流字段应使用的值。不要把返回的绝对 `path` 回传给客户端工作流字段。

### 6.1 图片

`POST /api/upload-image`

鉴权：必须登录。请求：`multipart/form-data`，字段 `file`。

```bash
curl -sS -X POST "$BASE_URL/api/upload-image" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@./reference.png"
```

响应示例：

```json
{
  "ok": true,
  "filename": "user-id/2026-08-07/1750000000000_1234.png",
  "path": "/server/data/input/user-id/2026-08-07/1750000000000_1234.png"
}
```

图片可能被服务端转为 PNG（例如 TIFF、GIF、HEIC 或不匹配的图片扩展名）。始终使用响应中的 `filename`。

### 6.2 视频

`POST /api/upload-video`

当前允许的常见扩展名：`.mp4`、`.webm`、`.mov`、`.m4v`。

```bash
curl -sS -X POST "$BASE_URL/api/upload-video" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@./reference.mp4"
```

响应包含 `filename`、`path`，并可能包含：`width`、`height`、`duration`、`fps`、`frame_count`。

### 6.3 音频

`POST /api/upload-audio`

音频会被规范化为单声道 16 kHz WAV，返回的 `filename` 通常以 `.wav` 结尾。

```bash
curl -sS -X POST "$BASE_URL/api/upload-audio" \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@./reference.wav"
```

## 7. 提交工作流任务

### 7.1 请求

`POST /api/generate`

鉴权：必须登录；Agent 使用的 API key 至少需要 `workflow:run`。

推荐为每一次业务请求设置稳定的 `Idempotency-Key`。网络超时后使用同一个 key 重试，服务端会返回第一次提交的同一个 `job_id`，不会重复排队；同一个 key 如果对应不同请求体，会返回 `409`。

```http
Idempotency-Key: order-20260807-0001
```

```json
{
  "workflow": "t2i_example.json",
  "fields": {
    "6::text": "一只坐在窗边的橘猫，清晨自然光",
    "3::seed": 123456
  },
  "seed": 123456,
  "width": 1024,
  "height": 1024,
  "preferred_instance": "",
  "preferred_node_id": "",
  "prompt_strategy": "none"
}
```

字段说明：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `workflow` | string | 是 | `/api/workflows` 返回的 JSON 文件名 |
| `fields` | object | 是 | 按 `/fields` 返回的字段 key 组织的值 |
| `seed` | integer | 否 | 不传则由 EZ 生成随机种子；返回值会给出实际 seed |
| `width` | integer | 否 | 通用宽度提示，默认 `0`；部分工作流由字段或服务端规则决定 |
| `height` | integer | 否 | 通用高度提示，默认 `0` |
| `preferred_instance` | string | 否 | 指定已知的生成实例名；通常留空让 EZ 自动选择 |
| `preferred_node_id` | string | 否 | 指定已知的计算节点 ID；通常留空 |
| `prompt_strategy` | string | 否 | 默认 `none`；可按当前产品支持使用 `auto` 或工作流专用策略 |

如果工作流包含参考图、视频或音频，先上传素材，然后把上传结果的 `filename` 写入对应的 `fields`。字段名不能凭经验猜，必须先查 `/api/workflows/{name}/fields`。

### 7.2 响应

```json
{
  "job_id": "job_1750000000123_4821",
  "seed": 123456,
  "prompt_preview": "一只坐在窗边的橘猫，清晨自然光",
  "prompt_strategy": "none",
  "prompt_strategy_label": "",
  "prompt_strategy_engine": ""
}
```

`job_id` 是 EZ 侧任务 ID，也是后续查询、暂停、取消和重试的主键。它不是底层 ComfyUI 的 `prompt_id`。

### 7.3 curl 示例

```bash
curl -sS -X POST "$BASE_URL/api/generate" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: order-20260807-0001" \
  -H "Content-Type: application/json" \
  -d '{
    "workflow": "t2i_example.json",
    "fields": {
      "6::text": "一只坐在窗边的橘猫，清晨自然光"
    },
    "seed": 123456,
    "width": 1024,
    "height": 1024
  }'
```

## 8. 任务状态

### 8.1 查询任务列表

`GET /api/jobs`

鉴权：必须登录。普通用户只返回自己的任务，管理员可以看到全部可访问任务。

```bash
curl -sS "$BASE_URL/api/jobs" \
  -H "Authorization: Bearer $TOKEN"
```

### 8.2 查询单个任务

`GET /api/jobs/{job_id}`

```bash
curl -sS "$BASE_URL/api/jobs/$JOB_ID" \
  -H "Authorization: Bearer $TOKEN"
```

状态通常会经历以下阶段：

| `status` | 含义 |
|---|---|
| `queued` | 已进入 EZ 队列，等待调度 |
| `paused` | 尚未提交到 ComfyUI 的任务被暂停 |
| `dispatching` | 正在选择实例和准备调度 |
| `starting_comfyui` / `preparing` | 正在启动实例或准备模型/资源 |
| `submitting` | 正在向底层 ComfyUI 提交工作流 |
| `generating` | 底层任务正在执行 |
| `downloading` | 已完成远端执行，EZ 正在下载并保存结果 |
| `checking` | 结果已保存，正在做内容校验 |
| `done` | 任务完成，可读取结果文件 |
| `error` | 任务失败，查看 `message`，可对失败任务调用重试 |
| `cancelled` | 任务已取消；取消接口完成后任务记录可能被删除 |
| `retrying` | 内部重试或等待重试处理 |

### 8.3 任务响应中的通用字段

任务详情会返回任务原始字段以及运行时字段。调用方重点使用：

```json
{
  "id": "job_1750000000123_4821",
  "status": "generating",
  "message": "采样中",
  "workflow": "t2i_example.json",
  "seed": "123456",
  "progress": {
    "pct": 42,
    "current_node": "3",
    "sampler_cur": 21,
    "sampler_total": 50
  },
  "progress_known": true,
  "instance": "A",
  "prompt_id": "<ComfyUI prompt id>",
  "estimated_duration_sec": 60,
  "estimated_duration_label": "预计1分钟"
}
```

`progress.pct` 只有在 `progress_known=true` 或 `remote_tracking.progress_source=websocket` 时才适合当作实时采样进度。网络断开后，EZ 可能只能确认远端任务仍在运行，此时不要把旧百分比当作当前真实进度。

推荐轮询策略：

- `queued`、`preparing`、`generating`：每 2–5 秒查询一次。
- `downloading`、`checking`：继续查询，不要提前判定失败。
- `done`、`error`、`cancelled`：停止轮询。
- 连接短暂失败时保留本地任务状态，下一次重试；不要因为单次 502/超时立即取消任务。

## 9. 结果获取

### 9.1 从任务详情读取结果

当任务 `status=done` 时，任务中通常包含：

```json
{
  "status": "done",
  "message": "完成 (12.3s)",
  "image": "user-id/2026-08-07/t2i_example_0001.png",
  "media_type": "image",
  "thumb": "user-id/2026-08-07/t2i_example_0001_thumb.jpg",
  "images": [
    "user-id/2026-08-07/t2i_example_0001.png"
  ],
  "media_types": ["image"],
  "thumbs": [
    "user-id/2026-08-07/t2i_example_0001_thumb.jpg"
  ],
  "batch_count": 1,
  "batch_items": [
    {
      "id": "job_1750000000123_4821",
      "filename": "user-id/2026-08-07/t2i_example_0001.png",
      "media_type": "image",
      "batch_index": 0,
      "batch_count": 1
    }
  ],
  "elapsed": 12.3,
  "progress": {"pct": 100}
}
```

兼容图片、视频和音频：

- `image`：首个结果文件的相对路径，字段名因历史兼容保留。
- `images`：批量结果的相对路径数组。
- `media_type` / `media_types`：`image`、`video` 或 `audio`。
- `thumb` / `thumbs`：图片或视频缩略图的相对路径；音频通常没有缩略图。
- `batch_items`：更完整的每个结果记录；批量任务优先使用它逐项处理。

### 9.2 下载原始结果

`GET /api/images/{filename:path}`

鉴权：可选，但私有结果只有拥有者或管理员可读取；公开历史记录可以匿名读取。

```bash
RESULT="user-id/2026-08-07/t2i_example_0001.png"
curl -L "$BASE_URL/api/images/$RESULT" \
  -H "Authorization: Bearer $TOKEN" \
  -o ./result.png
```

该接口会按实际扩展名返回图片、视频或音频媒体类型，`download=1` 可提示浏览器按附件下载：

```text
GET /api/images/{filename}?download=1
```

路径中有空格或特殊字符时，请对每个路径段做 URL 编码，但保留目录分隔符 `/`。

### 9.3 获取缩略图

`GET /api/thumbs/{filename:path}`

```bash
THUMB="user-id/2026-08-07/t2i_example_0001_thumb.jpg"
curl -L "$BASE_URL/api/thumbs/$THUMB" \
  -H "Authorization: Bearer $TOKEN" \
  -o ./result-thumb.jpg
```

### 9.4 从历史记录读取持久化结果

任务完成后，结果也会进入生成历史。任务记录不再方便查询时使用：

`GET /api/history/{item_id}`

响应结构：

```json
{
  "ok": true,
  "data": {
    "id": "job_1750000000123_4821",
    "filename": "user-id/2026-08-07/t2i_example_0001.png",
    "thumb": "user-id/2026-08-07/t2i_example_0001_thumb.jpg",
    "media_type": "image",
    "workflow": "t2i_example.json",
    "seed": "123456",
    "width": 1024,
    "height": 1024,
    "status": "done"
  }
}
```

历史列表：

`GET /api/history?scope=mine&limit=50&offset=0`

常用查询参数：`limit`、`offset`、`after_id`、`status`、`scope`、`workflow_type`、`compact`。

## 10. 任务控制接口（可选）

这些接口不是生成闭环的必需步骤，但适合做任务中心：

Agent API key 需要同时具备 `job:control`；`retry` 还需要 `workflow:run`。默认 key 不包含 `job:control`，自动化调用方只有在明确需要控制任务时才应创建额外 scope。

| 方法 | 路径 | 作用 |
|---|---|---|
| `POST` | `/api/jobs/{job_id}/pause` | 仅暂停尚未提交到 ComfyUI 的排队任务 |
| `POST` | `/api/jobs/{job_id}/resume` | 恢复 `paused` 任务 |
| `DELETE` | `/api/jobs/{job_id}` | 取消任务，并尝试中断底层 ComfyUI prompt |
| `POST` | `/api/jobs/{job_id}/retry` | 仅重试 `error` 任务，返回新的 `job_id` |
| `DELETE` | `/api/jobs/{job_id}/dismiss` | 丢弃失败或重试中的任务记录 |

取消示例：

```bash
curl -sS -X DELETE "$BASE_URL/api/jobs/$JOB_ID" \
  -H "Authorization: Bearer $TOKEN"
```

重试示例：

```bash
curl -sS -X POST "$BASE_URL/api/jobs/$JOB_ID/retry" \
  -H "Authorization: Bearer $TOKEN"
```

重试接口返回的新 `job_id` 才是后续轮询对象；旧任务会被替换或清理，不能继续假定旧 ID 会更新。

## 11. 系统和实例状态

### 11.1 EZ 资源状态

`GET /api/status`

鉴权：匿名可读取基础状态；API key 需要 `system:read`。默认 Agent key 不包含该 scope。

该接口用于展示 EZ 当前实例、队列和资源区状态，不替代某个任务的最终状态查询。重点字段包括：

- `comfyui`：是否至少有一个生成实例可访问。
- `instances[]`：实例名称、端口、`up`、队列数量、当前工作流和 `progress_known`。
- `resource_zones[]`：面向产品的 `LLM`、`P`（图片）、`A`（音频）、`V`（视频）资源状态。
- `gpu`：当前可获取的 GPU 状态。

```bash
curl -sS "$BASE_URL/api/status" \
  -H "Authorization: Bearer $TOKEN"
```

不要只用 `comfyui=true` 判断一次生成一定可用；提交接口的真实结果仍以 `/api/generate` 和任务状态为准。

## 12. 实时进度（可选）

EZ 还提供：

```text
WebSocket /ws
```

连接成功后会收到类似消息：

```json
{
  "type": "job_update",
  "job": {
    "id": "job_...",
    "status": "generating",
    "progress": {"pct": 42},
    "message": "采样中"
  }
}
```

浏览器优先使用登录 Cookie 建立 WebSocket；服务间调用如必须使用 `?token=<JWT_TOKEN>`，应避免把连接 URL 写入日志。WebSocket 只用于降低 UI 延迟，断线后仍应回退到 `GET /api/jobs` 或 `GET /api/jobs/{job_id}` 轮询。

## 13. 一个完整的最小客户端示例

下面示例展示调用顺序；`fields` 中的 `6::text` 只是示例，实际必须替换成目标工作流 `/fields` 返回的 key。

```bash
set -e

BASE_URL="http://localhost:18000"
USERNAME="your_username"
PASSWORD="your_password"
WORKFLOW="t2i_example.json"
export USERNAME PASSWORD

LOGIN_JSON="$(curl -sS -X POST "$BASE_URL/auth/login" \
  -H "Content-Type: application/json" \
  -d "$(python3 -c 'import json,os; print(json.dumps({"username": os.environ["USERNAME"], "password": os.environ["PASSWORD"]}))')")"

TOKEN="$(printf '%s' "$LOGIN_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')"

curl -sS "$BASE_URL/api/workflows" \
  -H "Authorization: Bearer $TOKEN"

curl -sS "$BASE_URL/api/workflows/$WORKFLOW/fields" \
  -H "Authorization: Bearer $TOKEN"

JOB_JSON="$(curl -sS -X POST "$BASE_URL/api/generate" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "workflow": "t2i_example.json",
    "fields": {"6::text": "一只坐在窗边的橘猫，清晨自然光"},
    "seed": 123456
  }')"

JOB_ID="$(printf '%s' "$JOB_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["job_id"])')"
echo "queued: $JOB_ID"

curl -sS "$BASE_URL/api/jobs/$JOB_ID" \
  -H "Authorization: Bearer $TOKEN"
```

生产客户端应在最后一步加入轮询和终态处理：`done` 下载 `image/images`，`error` 展示 `message`，`cancelled` 停止等待，网络错误进行有限重试。提交重试必须复用同一个 `Idempotency-Key`。

## 14. 调用边界和安全注意事项

- 不要把底层 ComfyUI 的 `prompt_id` 当作 EZ 的 `job_id` 使用。
- 不要直接修改或猜测工作流 JSON 节点结构；先取 `/fields`，再提交 `fields`。
- 不要把 API Token、密码或上传响应中的绝对 `path` 写入日志、前端 URL 或任务描述。
- Agent 只保存 API key，不保存账号密码；key 创建后只在创建/轮换响应中出现一次，丢失时直接轮换。
- 不要为了查询任务而授予 `job:control` 或 `system:read`；scope 应按 Agent 的实际职责最小化。
- 收到 `429` 时遵守 `Retry-After`，收到 `403` 的 `insufficient_scope` 时调整 key scope，不要盲目重试。
- 私有任务、历史记录和媒体 URL 受用户权限隔离；不要用匿名请求缓存私有结果。
- 不要把 `GET /api/status` 的在线状态当作单次生成成功证明。
- 不要因为一次 WebSocket 断开、一次 HTTP 502 或进度暂时不变就取消任务；以任务详情和远端追踪状态为准。
- `dir`、`path`、`prompt_id`、`trace` 等字段属于诊断/兼容信息，外部客户端不应把它们作为长期稳定契约。
