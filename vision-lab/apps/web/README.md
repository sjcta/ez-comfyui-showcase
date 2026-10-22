# Vision Lab Web

Vision Lab 的静态移动端优先 Web 原型。

Run:

```text
npm run dev
```

Then open:

```text
http://127.0.0.1:19101
```

Web UI 默认调用 `http://127.0.0.1:19100/api/v1/runs`。默认 Provider 是 `Vision Lab 默认 VLM`，直接调用 OpenAI-compatible VLM 服务；它不读取、不转发、不覆盖 ez-comfyui API、会员系统、Cookie、数据库或 Provider 配置。如果真实 Provider 失败，页面会显示错误，不会静默伪装成真实结果。

默认状态会显示注册/登录界面；注册或登录后才能使用 Studio、History、Templates、Settings 和模型调用。

只有用户在 `Settings → 模型与 API` 中主动切换到 `Vision Lab Mock` 时，前端才允许使用本地 mock 结果验证纯交互流程。
