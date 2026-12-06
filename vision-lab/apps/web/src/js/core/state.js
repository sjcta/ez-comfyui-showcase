import { defaultProSettings, defaultSettings, providerDefaults, sampleHistory, STORAGE_KEYS, workflowDefaults } from "./data.js";
import { readJson, writeJson } from "./storage.js";

const clone = (value) => (typeof structuredClone === "function" ? structuredClone(value) : JSON.parse(JSON.stringify(value)));
const HISTORY_LIMIT = 50;

function mergeProSettings(stored = {}) {
  return Object.fromEntries(
    Object.entries(defaultProSettings).map(([mode, defaults]) => {
      const modeSettings = stored?.[mode] || {};
      return [
        mode,
        {
          ...clone(defaults),
          ...modeSettings,
          outputs: {
            ...defaults.outputs,
            ...(modeSettings.outputs || {}),
          },
        },
      ];
    }),
  );
}

function apiRoot() {
  if (window.location.pathname.startsWith("/visionlab")) {
    return `${window.location.origin}/visionlab/api/v1`;
  }
  return "http://127.0.0.1:19100/api/v1";
}

export function assetImageUrl(imageId) {
  return imageId ? `${apiRoot()}/assets/images/${encodeURIComponent(imageId)}` : "";
}

function persistentHistoryImage(image, metadata = {}) {
  const imageId = metadata.source_image_id || metadata.image_id || "";
  if (imageId) return assetImageUrl(imageId);
  const value = String(image || "");
  if (value.startsWith("/api/v1/") && window.location.pathname.startsWith("/visionlab")) return `/visionlab${value}`;
  return value.startsWith("data:image/") ? "" : value;
}

function compactHistoryEntry(item) {
  const metadata = item?.metadata || {};
  return {
    ...item,
    image: persistentHistoryImage(item?.image, metadata),
    content: String(item?.content || "").slice(0, 5000),
    english: String(item?.english || "").slice(0, 5000),
    metadata,
  };
}

export const state = {
  view: "studio",
  user: null,
  authMode: "register",
  mode: "reverse",
  currentTask: "reverse_image",
  currentStep: "home",
  resultView: "prompt",
  depth: "standard",
  outputLanguage: "中文",
  optimizePipeline: "optimize_image",
  pro: false,
  imageData: "",
  imageAsset: null,
  imageUploading: false,
  imageUploadError: "",
  imageAspectRatio: 0,
  result: "",
  currentRun: null,
  history: [],
  hiddenSeeds: [],
  providers: clone(providerDefaults),
  workflows: clone(workflowDefaults),
  settings: clone(defaultSettings),
  proSettings: clone(defaultProSettings),
  historyFilter: "all",
  templateCategory: "全部",
  style: "自然",
  motion: "适中",
  duration: "8秒",
  videoResolution: "9:16",
  videoCamera: "",
  videoPace: "",
  imagePurpose: "",
  imageStyle: "",
  subjectKeep: "",
  lastRunInput: null,
  guestUsage: { date: "", count: 0 },
};

export function loadState() {
  const storedHistory = readJson(STORAGE_KEYS.history, []);
  state.history = (Array.isArray(storedHistory) ? storedHistory : []).map(compactHistoryEntry).slice(0, HISTORY_LIMIT);
  state.hiddenSeeds = readJson(STORAGE_KEYS.hiddenSeeds, []);
  const storedSettings = readJson(STORAGE_KEYS.settings, {});
  const storedConfigVersion = storedSettings.providerConfigVersion || 0;
  state.settings = {
    ...clone(defaultSettings),
    ...storedSettings,
  };
  const storedProviderId = storedSettings.provider?.id || "";
  if (storedConfigVersion < 4 && (!storedSettings.provider || ["mock", "ez-comfyui-vlm", "dgx-qwen"].includes(storedProviderId))) {
    state.settings.provider = clone(defaultSettings.provider);
  }
  state.settings.providerConfigVersion = defaultSettings.providerConfigVersion;
  state.settings.provider = {
    ...defaultSettings.provider,
    ...(state.settings.provider || {}),
  };
  if (state.settings.provider.model === "qwen36-gguf-q4-mtp") {
    state.settings.provider.model = "qwen38";
  }
  if (!["中文", "英文"].includes(state.settings.outputLanguage)) {
    state.settings.outputLanguage = "中文";
  }
  state.outputLanguage = state.settings.outputLanguage;
  state.depth = "standard";
  state.currentTask = "reverse_image";
  state.currentStep = "home";
  state.resultView = "prompt";
  state.optimizePipeline = "optimize_image";
  state.guestUsage = readJson(STORAGE_KEYS.guestUsage, { date: "", count: 0 });
  state.settings.provider.apiKey = sessionStorage.getItem(STORAGE_KEYS.providerSecret) || "";
  state.proSettings = mergeProSettings(storedConfigVersion < 5 ? {} : storedSettings.proSettings);
  state.settings.proSettings = state.proSettings;
  state.style = "自然";
  state.motion = "适中";
  state.duration = "8秒";
}

export function saveHistory() {
  state.history = state.history.map(compactHistoryEntry).slice(0, HISTORY_LIMIT);
  let persisted = writeJson(STORAGE_KEYS.history, state.history);
  if (!persisted) {
    state.history = state.history.slice(0, 20);
    persisted = writeJson(STORAGE_KEYS.history, state.history);
  }
  if (!persisted) {
    state.history = state.history.slice(0, 8).map((item) => ({
      ...item,
      image: "",
      content: String(item.content || "").slice(0, 1600),
      english: String(item.english || "").slice(0, 1600),
    }));
    writeJson(STORAGE_KEYS.history, state.history);
  }
  window.dispatchEvent(new CustomEvent("visionlab:history-updated"));
}

export function saveHiddenSeedHistory() {
  writeJson(STORAGE_KEYS.hiddenSeeds, state.hiddenSeeds);
  window.dispatchEvent(new CustomEvent("visionlab:history-updated"));
}

export function saveSettings() {
  const storedSettings = clone(state.settings);
  storedSettings.proSettings = clone(state.proSettings);
  const apiKey = storedSettings.provider?.apiKey || "";
  if (apiKey) sessionStorage.setItem(STORAGE_KEYS.providerSecret, apiKey);
  else sessionStorage.removeItem(STORAGE_KEYS.providerSecret);
  if (storedSettings.provider) storedSettings.provider.apiKey = "";
  writeJson(STORAGE_KEYS.settings, storedSettings);
}

export function setCurrentUser(user) {
  state.user = user || null;
}

export function applyTheme() {
  document.body.classList.toggle("theme-contrast", state.settings.theme === "高对比");
}

export function modeMeta(mode) {
  return (
    {
      reverse: "图像反推",
      optimize: "图片优化",
      video: "视频优化",
    }[mode] || "图像反推"
  );
}

export function operationForMode(mode) {
  return mode === "video" ? "write_video_script" : mode === "optimize" ? "optimize_prompt" : "reverse_image";
}

export function modeForOperation(operation) {
  return operation === "write_video_script" ? "video" : operation === "optimize_prompt" ? "optimize" : "reverse";
}

export function taskForMode(mode) {
  return mode === "video" ? "optimize_video" : mode === "optimize" ? "optimize_image" : "reverse_image";
}

export function modeForTask(task) {
  return task === "optimize_video" ? "video" : task === "optimize_image" ? "optimize" : "reverse";
}

export function nowLabel() {
  return `今天 ${new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date())}`;
}

export function allHistoryItems() {
  return [...state.history];
}

export function upsertHistory(run, markSaved = false) {
  const metadata = run.metadata || {};
  const entry = {
    id: run.id || `run_${Date.now()}`,
    title: run.title || "新结果",
    mode: run.mode || state.mode,
    pipeline: run.pipeline || metadata.pipeline || state.currentTask,
    time: run.time || nowLabel(),
    image: persistentHistoryImage(run.image || state.imageData || "", metadata),
    prompt: run.prompt || "",
    content: run.content || state.result,
    favorite: Boolean(run.favorite || markSaved),
    quality: run.quality || { score: 92, warnings: [] },
    english: run.english || "",
    metadata,
  };
  const existingIndex = state.history.findIndex((item) => item.id === entry.id);
  if (existingIndex >= 0) state.history.splice(existingIndex, 1, { ...state.history[existingIndex], ...entry });
  else state.history.unshift(entry);
  state.history = state.history.slice(0, HISTORY_LIMIT);
  saveHistory();
  return entry;
}

export function setHistoryItems(items = []) {
  state.history = (Array.isArray(items) ? items : []).map(compactHistoryEntry).slice(0, HISTORY_LIMIT);
  saveHistory();
}

export function mergeHistoryItems(items = []) {
  const incoming = (Array.isArray(items) ? items : []).map(compactHistoryEntry);
  for (const item of incoming) {
    const existingIndex = state.history.findIndex((entry) => entry.id === item.id);
    if (existingIndex >= 0) state.history.splice(existingIndex, 1, { ...state.history[existingIndex], ...item });
    else state.history.unshift(item);
  }
  state.history = state.history.slice(0, HISTORY_LIMIT);
  saveHistory();
}

export function todayKey() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

export function guestUsageToday() {
  const key = todayKey();
  if (!state.guestUsage || state.guestUsage.date !== key) {
    state.guestUsage = { date: key, count: 0 };
  }
  return state.guestUsage;
}

export function saveGuestUsage() {
  writeJson(STORAGE_KEYS.guestUsage, state.guestUsage);
}

export function clearAllHistory() {
  state.history = [];
  state.hiddenSeeds = sampleHistory.map((item) => item.id);
  saveHistory();
  saveHiddenSeedHistory();
}
