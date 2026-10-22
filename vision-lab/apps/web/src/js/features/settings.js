import { $, escapeHtml } from "../core/dom.js";
import { fetchProviders, fetchWorkflows, testProvider } from "../core/api.js";
import { providerDefaults, workflowDefaults } from "../core/data.js";
import { applyTheme, saveSettings, state } from "../core/state.js";
import { openInfo, showToast } from "../ui/sheets.js";

export function renderSettings() {
  $("#settingLanguage").textContent = state.settings.language;
  $("#settingTheme").textContent = state.settings.theme;
  $("#settingOutputLanguage").textContent = state.settings.outputLanguage;
  $("#settingOutputFormat").textContent = state.settings.outputFormat;
  $("#settingCache").textContent = `${Number(state.settings.cacheMb).toFixed(1)} MB`;
  $("#settingProvider").textContent = state.settings.provider.label || "系统内置";
  $("#autosaveSwitch").classList.toggle("is-on", state.settings.autosave);
  applyTheme();
}

export async function loadProviderData() {
  try {
    const data = await fetchProviders();
    if (Array.isArray(data.providers)) {
      state.providers = data.providers.map(normalizeProvider);
    }
  } catch {
    state.providers = providerDefaults;
  }

  try {
    const data = await fetchWorkflows();
    if (Array.isArray(data.workflows)) {
      state.workflows = data.workflows;
    }
  } catch {
    state.workflows = workflowDefaults;
  }
}

function normalizeProvider(provider) {
  return {
    ...provider,
    baseUrl: provider.base_url || provider.baseUrl || "",
    models: provider.models || [],
    note: provider.note || "",
  };
}

function cycleValue(current, values) {
  const index = values.indexOf(current);
  return values[(index + 1) % values.length] || values[0];
}

export function handleSetting(key) {
  if (key === "api") {
    openApiManager();
    return;
  }
  if (key === "language") state.settings.language = cycleValue(state.settings.language, ["简体中文", "English"]);
  if (key === "theme") state.settings.theme = cycleValue(state.settings.theme, ["暗色模式", "高对比"]);
  if (key === "outputLanguage") state.settings.outputLanguage = cycleValue(state.settings.outputLanguage, ["中文", "英文"]);
  if (key === "outputFormat") state.settings.outputFormat = cycleValue(state.settings.outputFormat, ["MP4", "Prompt", "JSON"]);
  if (key === "autosave") state.settings.autosave = !state.settings.autosave;
  if (key === "cache") {
    state.settings.cacheMb = 0;
    showToast("缓存已清理");
  } else {
    showToast("设置已保存");
  }
  saveSettings();
  renderSettings();
}

function providerCards() {
  const configuredCustom = {
    id: "custom",
    label: "自定义 OpenAI-compatible",
    status: state.settings.provider.id === "custom" ? "saved" : "manual",
    type: "openai-compatible",
    baseUrl: state.settings.provider.baseUrl,
    models: state.settings.provider.model ? [state.settings.provider.model] : [],
    note: "Base URL/Model 保存在本机浏览器；API Key 只保存在本次会话。",
  };
  const providers = [...state.providers.filter((provider) => provider.id !== "custom"), configuredCustom];
  return providers.map(providerCard).join("");
}

function providerCard(provider) {
  return `
    <button class="provider-card ${state.settings.provider.id === provider.id ? "is-active" : ""}" type="button" data-provider-select="${escapeHtml(provider.id)}">
      <strong>${escapeHtml(provider.label)}</strong>
      <span>${escapeHtml(provider.status || "unknown")}</span>
      <small>${escapeHtml(provider.baseUrl || provider.base_url || "内置")}</small>
      <em>${escapeHtml((provider.models || []).join(", ") || provider.note || "未配置模型")}</em>
    </button>
  `;
}

function workflowCards() {
  return state.workflows
    .map(
      (workflow) => `
        <article class="workflow-card">
          <strong>${escapeHtml(workflow.label || workflow.id)}</strong>
          <span>${escapeHtml(workflow.status || "unknown")}</span>
          <small>${escapeHtml(workflow.output || workflow.provider || "")}</small>
        </article>
      `,
    )
    .join("");
}

export function openApiManager() {
  openInfo(
    "模型与 API",
    `
      <p class="sheet-muted">这里管理的是 Vision Lab 自己的 Provider。默认 Provider 直接调用 OpenAI-compatible VLM 服务，不依赖 ez-comfyui API、会员系统、Cookie 或数据库。</p>
      <h3 class="sheet-section-title">Provider</h3>
      <div class="provider-list">${providerCards()}</div>
      <label class="form-field">
        <span>Base URL</span>
        <input id="apiBaseInput" type="url" value="${escapeHtml(state.settings.provider.baseUrl || "https://imdjj.cn:8000/v1")}" placeholder="https://example.com/v1" />
      </label>
      <label class="form-field">
        <span>Model</span>
        <input id="apiModelInput" type="text" value="${escapeHtml(state.settings.provider.model || "qwen38")}" placeholder="model id" />
      </label>
      <label class="form-field">
        <span>API Key（模型服务要求时必填）</span>
        <input id="apiKeyInput" type="password" value="${escapeHtml(state.settings.provider.apiKey || "")}" placeholder="仅本次浏览器会话保存；也可用 VISIONLAB_LLM_API_KEY" />
      </label>
      <div class="sheet-actions">
        <button class="sheet-apply" type="button" data-info-action="save-api">保存配置</button>
        <button class="secondary-action" type="button" data-info-action="test-api">测试当前 Provider</button>
      </div>
      <h3 class="sheet-section-title">本地工作流</h3>
      <div class="workflow-list">${workflowCards()}</div>
      <p class="sheet-muted">普通模式只露出“图片反推 / 提示词优化 / 视频脚本”三条创作路径；专业设置只在这里展开。图片会上传到 Vision Lab 自己的资产目录，再由当前 Provider 直接读取图片内容进行 VLM 调用。</p>
    `,
  );
}

export function selectProvider(id) {
  const provider = state.providers.find((item) => item.id === id) || providerDefaults.find((item) => item.id === id);
  if (id === "custom") {
    state.settings.provider = {
      id: "custom",
      label: "自定义",
      type: "openai-compatible",
      baseUrl: $("#apiBaseInput")?.value.trim() || state.settings.provider.baseUrl || "",
      model: $("#apiModelInput")?.value.trim() || state.settings.provider.model || "",
      apiKey: $("#apiKeyInput")?.value || state.settings.provider.apiKey || "",
    };
  } else if (provider) {
    state.settings.provider = {
      id: provider.id,
      label: provider.label,
      type: provider.type || "",
      baseUrl: provider.baseUrl || provider.base_url || "",
      model: provider.models?.[0] || provider.model || provider.id,
      apiKey: state.settings.provider.apiKey || "",
    };
  }
  saveSettings();
  renderSettings();
  openApiManager();
  showToast(`已选择 ${state.settings.provider.label}`);
}

export async function testVisionLabApi() {
  const provider = {
    ...state.settings.provider,
    baseUrl: $("#apiBaseInput")?.value.trim() || state.settings.provider.baseUrl,
    model: $("#apiModelInput")?.value.trim() || state.settings.provider.model,
    apiKey: $("#apiKeyInput")?.value || state.settings.provider.apiKey,
  };
  try {
    const data = await testProvider(provider);
    showToast(data.ok ? "当前 Provider 可用" : "Provider 返回异常");
  } catch (error) {
    showToast(`Provider 测试失败：${error.message.slice(0, 34)}`);
  }
}

export function saveApiForm() {
  const currentId = state.settings.provider.id || "custom";
  const knownProvider = state.providers.find((item) => item.id === currentId) || providerDefaults.find((item) => item.id === currentId);
  const keepCurrentProvider = currentId !== "custom" && Boolean(knownProvider);
  state.settings.provider = {
    id: keepCurrentProvider ? currentId : "custom",
    label: keepCurrentProvider ? knownProvider.label : "自定义",
    type: keepCurrentProvider ? knownProvider.type || "" : "openai-compatible",
    baseUrl: $("#apiBaseInput").value.trim(),
    model: $("#apiModelInput").value.trim(),
    apiKey: $("#apiKeyInput").value,
  };
  saveSettings();
  renderSettings();
  openApiManager();
  showToast("API 配置已保存");
}
