# Vision Lab 本地部署说明

## 适用场景

这个部署包用于在另一台电脑本地验证 Vision Lab 的产品流程、移动端 UI、API 合同和模型 Provider 接入。

部署包自身不 import ez-comfyui-showcase，不共享它的数据库、虚拟环境、启动脚本、会员系统、Cookie 或 Provider 配置。Vision Lab 的用户、会话、上传资产、历史记录和 Provider 体系都在自己的目录中。默认 Provider 直接调用 OpenAI-compatible VLM 服务，复用已验证的模型入口与提示词策略，但不调用 ez-comfyui API。

当前版本不需要 Node.js，也不需要安装 Python 第三方依赖。

## 环境要求

- Python 3.11 或更高版本
- 浏览器：Chrome、Edge、Safari、Firefox 均可

检查 Python：

```bash
python3 --version
```

Windows 如果没有 `python3`，使用：

```powershell
python --version
```

## 启动

解压部署包后进入目录：

```bash
cd vision-lab
python3 start_local.py
```

Windows 可以使用：

```powershell
cd vision-lab
python start_local.py
```

如果要让默认真实 Provider 直接可用，可在 `vision-lab/.env.local` 写入 Vision Lab 自己的模型配置：

```env
VISIONLAB_LLM_BASE_URL=https://imdjj.cn:8000/v1
VISIONLAB_VLM_MODEL=qwen38
VISIONLAB_LLM_API_KEY=your-api-key
VISIONLAB_COOKIE_PATH=/
```

`.env.local` 只属于 Vision Lab 部署包，不读取 ez-comfyui 配置。

启动成功后打开：

```text
http://127.0.0.1:19101
```

Mac mini 线上验证入口：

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

停止服务：在终端按 `Ctrl+C`。

## 验证

浏览器打开 Web 地址后，按这个流程检查：

1. 首屏进入注册页，填写用户名、邮箱、密码后注册。
2. 登录后进入 Studio，显示 `图片反推 / 提示词优化 / 视频脚本`。
3. 进入 `Settings → 模型与 API`，默认 Provider 应显示 `Vision Lab 默认 VLM`。
4. 如果模型服务要求鉴权，填写 API Key 并点击 `测试当前 Provider`。
5. 回到 Studio，切换到 `视频脚本`，输入一段画面描述。
6. 点击 `生成视频脚本`，页面出现结果卡片。
7. 点击 `更多选项` 可以打开结果详情。
8. 点击 `专业模式` 可以打开底部专业设置面板。
9. 底部导航可切换 `History / Templates / Settings`。

API 健康检查：

```bash
curl http://127.0.0.1:19100/api/v1/health
```

期望返回：

```json
{"ok": true, "service": "vision-lab-api", "provider": "visionlab-vlm", "version": "0.2"}
```

## 端口

默认端口：

- Web: `19101`
- API: `19100`

如果另一台电脑已有程序占用这两个端口，先关闭占用程序，或修改 `start_local.py` 顶部的 `API_PORT` / `WEB_PORT`。如果修改 API 端口，也需要同步修改 `apps/web/src/js/core/api.js` 中的 API 地址。

## 默认 Provider

默认 Provider：

```text
Vision Lab 默认 VLM
Base URL: https://imdjj.cn:8000/v1
Model: qwen38
```

API Key 有两种配置方式：

- 在 `设置 → 模型与 API` 中填写，浏览器只在本次会话保存。
- 在部署环境中设置 `VISIONLAB_LLM_API_KEY`，由 Vision Lab 后端默认读取。

注意：这里的 Provider 只属于 Vision Lab。Vision Lab 不读取、不转发、不覆盖 ez-comfyui 的 Provider 配置或登录态。

## 当前限制

- 默认真实生成依赖 OpenAI-compatible 模型服务可访问且 API Key 有效；缺少 Key 时会返回明确错误，不会静默伪装成真实结果。
- Mock Provider 仍保留，只用于无模型环境下验证产品流程和接口合同。
- 后续替换模型供应商时，应新增/替换 `services/api/src/vision_lab_api/provider_runtime.py` 中的 Provider Adapter，保持 `/api/v1/runs` 合同稳定。
