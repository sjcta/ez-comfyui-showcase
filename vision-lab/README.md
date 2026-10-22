# Vision Lab

Vision Lab 是一个独立的移动端优先 Web/Python 原型，用于图片反推、提示词优化和 Seedance 风格视频脚本生成。

项目保持独立运行：不 import ez-comfyui-showcase 的 Python 模块，不共享 SQLite、上传目录、虚拟环境、启动脚本、会员系统、Cookie 或 Provider 配置。Vision Lab 拥有自己的用户表、会话、资产目录、Provider 体系和 `/api/v1/*` 接口；默认 Provider 直接调用 OpenAI-compatible VLM 服务，复用已验证的模型入口与提示词策略，但不调用 ez-comfyui API。

## 目录结构

```text
vision-lab/
  apps/web/             Static mobile-first UI prototype
  services/api/         Independent API service
  packages/vision-core/ Prompt and script contracts / mock pipeline
  docs/                 Product and UI notes
```

## 快速启动

推荐本地启动：

```bash
cd vision-lab
python3 start_local.py
```

启动后打开：

```text
http://127.0.0.1:19101
```

Mac mini 线上入口：

```text
https://imdjj.cn:1313/visionlab/
```

API 地址：

```text
http://127.0.0.1:19100
```

线上 API 代理：

```text
https://imdjj.cn:1313/visionlab/api/v1/
```

本地部署细节见 `DEPLOY_LOCAL.md`。

首次打开默认进入注册页；注册或登录后才能上传图片、调用模型、查看历史、模板和设置。

默认 Provider 为 `Vision Lab 默认 VLM`：

```text
Base URL: https://imdjj.cn:8000/v1
Model: qwen38
```

如果模型服务要求鉴权，需要在 `Settings → 模型与 API` 填写 API Key，或在部署环境中配置 `VISIONLAB_LLM_API_KEY`。`Vision Lab Mock` 只用于无模型环境下验证产品流程。

部署环境变量可参考 `.env.example`，复制为 `.env.local` 后填写 Vision Lab 自己的模型 Key。
