---
name: ez-comfyui-agent-api
description: Use when an Agent, OpenClaw agent, or other automation client must connect to EZ ComfyUI through a one-time Skill bootstrap, obtain a user-bound Agent key, discover workflows, submit an idempotent generation job, poll its status, and retrieve results.
---

# EZ ComfyUI Agent API

Use this skill for the complete HTTP task lifecycle. The API is an EZ job layer;
do not call the underlying ComfyUI `/prompt` or `/history` endpoints directly.
The current detailed contract is in `docs/EZ_COMFYUI_WORKFLOW_API.md`.

## Authorization and configuration

If the user message is labeled `EZ ComfyUI Agent 连接邀请（不是 API key）`, treat the
following URL as a one-time authorization-code entry point. It is not a parent
`ezk_live_` key and must never be copied into `Authorization: Bearer`. Do not
ask the user for the parent key. Read the URL fragment locally, exchange it as
described below, and keep the returned Agent credential only in the Agent's
secret store.

The API management page may prepend a short explanation before the connection
URL. The URL is the Skill installation/authorization entry point; do not treat
the surrounding explanation as an API key or replace it with the parent key.

1. Resolve `BASE_URL` from the caller's configuration or environment. If it is
   unknown, call `GET /api/interfaces` first and use its `base_url`; do not
   guess a public hostname or duplicate a reverse-proxy prefix.
2. When this Skill was provided as a connection URL or connection invitation,
   read its URL fragment
   locally. A fragment looks like `#ezb_<one-time-token>` and is not sent by
   HTTP clients to the server. Remove the `#` and POST it to:

   ```http
   POST /api/agent/exchange
   Content-Type: application/json

   {"bootstrap_token":"ezb_<one-time-token>","agent_name":"<optional>"}
   ```

   This is the only bootstrap exception that does not require an existing
   Bearer key. Store the returned `agent_key` in the Agent's secret store.
   The bootstrap token is single-use and expires shortly; never retry it as a
   new credential after a successful exchange.
3. Use the returned `ezk_agent_<secret>` as the Bearer credential on every
   workflow, upload, job, history, and result request:

   ```http
   Authorization: Bearer ezk_agent_<secret>
   ```

   This Agent key is bound server-side to the user account, parent API key,
   scopes, and Agent connection. The URL does not need to contain a user ID.
   Deleting or rotating the parent API key invalidates its Agent connections.
4. If there is no bootstrap fragment, use an existing `ezk_agent_` key from
   the secret store. A directly provisioned `ezk_live_<secret>` remains a
   trusted automation fallback, but it must also be kept in a secret store.
   If neither is available, ask the human to copy a fresh connection URL from
   EZ ComfyUI's API management page. Do not ask for the account password.
5. Never print, persist in task text, commit, or include a raw key in a URL.
   Redact bootstrap tokens and `Authorization` headers from logs and tool
   output. Do not call `/api/agent/exchange` again after an Agent key has been
   received.

The public Skill Markdown URL and `POST /api/agent/exchange` are intentional
bootstrap exceptions. All operational workflow APIs require a valid Bearer
key and the corresponding scope; a missing key is not an anonymous Agent
session.

The default key scopes are `workflow:read`, `workflow:run`, `asset:upload`,
`job:read`, and `result:read`. `job:control` is required for pause/resume,
cancel, dismiss, or retry; retry also requires `workflow:run`. `system:read`
is required for `/api/status`. Do not ask for broader scopes when a narrower
key is sufficient.

## Required workflow

### 1. Discover the exact workflow contract

- Call `GET /api/workflows` with the key and choose an exact `name` returned by
  the API.
- Call `GET /api/workflows/{name}/fields` before constructing `fields`.
- Use each returned field `key` exactly, including its `node_id::field` form and
  its declared type/choices. Never invent node IDs, field names, or filenames.

### 2. Upload reference media when needed

Use `multipart/form-data` with field `file`:

- `POST /api/upload-image`
- `POST /api/upload-video`
- `POST /api/upload-audio`

Pass the response `filename` into the matching workflow field. Never pass the
response's server-side absolute `path`, and do not upload the same asset again
after a request timeout unless the caller's own upload idempotency strategy
requires it.

### 3. Submit one job

Call `POST /api/generate` with JSON containing `workflow` and `fields`; include
`seed`, `width`, `height`, `preferred_instance`, `preferred_node_id`, or
`prompt_strategy` only when needed.

Always send a stable `Idempotency-Key` generated from the caller's business
request (for example, an order/task ID). If the HTTP response times out, retry
the same request with the same key. A reused key returns the original `job_id`;
using the same key for a different request body is an error (`409`). Save the
returned `job_id` and actual `seed` immediately.

### 4. Poll and interpret status

Poll `GET /api/jobs/{job_id}` with a 2–5 second interval and a bounded overall
timeout. Use the API's `status`, `progress`, `message`, `error`, and output
fields; do not infer completion from queue submission or from `/api/status`.

Treat `done`, `error`, and `cancelled` as terminal. `paused` is non-terminal;
resume it only when the caller explicitly requested task control. On transient
network/5xx failures, retry the status request with backoff; do not create a
new generation job.

### 5. Retrieve and report results

When status is `done`, prefer `batch_items` when present. Otherwise use `image`
or `images` and `thumb`/`thumbs` from the job response. Fetch media through:

- `GET /api/images/{filename:path}` for the original result;
- `GET /api/thumbs/{filename:path}` for a thumbnail;
- `GET /api/history/{item_id}` or `GET /api/history` when the job record is no
  longer in the active-job map.

Keep the same Bearer key on private result requests. URL-encode path segments
while preserving `/` separators. Report only facts returned by EZ: `job_id`,
status, seed, media type, filenames/URLs, and error message. Do not claim that
an output exists until the media request succeeds.

## Error handling

- `401`: key is missing, invalid, expired, or revoked. Stop and request key
  provisioning/rotation; never request the account password.
- `403` with `insufficient_scope`: report the `required_scopes` and stop;
  do not retry the same request.
- `403` with a visibility/ownership error: keep the job ID tied to its creating
  account and do not try another user's key.
- `404`: re-check the exact workflow name, job ID, or result filename returned
  by EZ.
- `409` on submit: keep the original idempotency key and resolve the request
  mismatch; do not generate a second key silently.
- `429`: honor `Retry-After` and use backoff. Do not busy-loop.
- `5xx`/network errors: retry boundedly for discovery, polling, and result
  download. For submission, reuse the same `Idempotency-Key` on every retry.

For the full endpoint schema, response examples, task status details, and
scope/key-management contract, read `docs/EZ_COMFYUI_WORKFLOW_API.md` before
handling an unfamiliar workflow or media type.
