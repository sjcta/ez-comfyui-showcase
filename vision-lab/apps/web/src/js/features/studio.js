import { $, $$ } from "../core/dom.js";
import { createRun, patchHistoryItem, uploadImageAsset } from "../core/api.js";
import {
  assetImageUrl,
  guestUsageToday,
  modeForTask,
  nowLabel,
  operationForMode,
  saveGuestUsage,
  saveSettings,
  state,
  upsertHistory,
} from "../core/state.js";
import { closeSheets, copyText, showToast } from "../ui/sheets.js";
import { renderStudioHome } from "./studio_home.js";
import { renderResultPage, setResultError, setResultPending, showResultStep, titleForTask } from "./studio_result.js";


const depthLabels = {
  standard: "标准",
  advanced: "高级",
  expert: "专家",
};

const taskCopy = {
  reverse_image: {
    title: "图像反推",
    subtitle: "上传一张图片，选择语言和颗粒度。",
    imageRequired: true,
    imageLabel: "必需",
    textLabel: "补充说明",
    placeholder: "可选：补充用途、风格或画面重点...",
    button: "开始反推",
    pending: "正在读取图片细节并反推提示词...",
  },
  optimize_image: {
    title: "提示词优化",
    subtitle: "输入原始提示词，可选参考图片。",
    imageRequired: false,
    imageLabel: "可选",
    textLabel: "原始提示词",
    placeholder: "输入需要优化的提示词，例如主体、场景、光线、风格...",
    button: "优化图片提示词",
    pending: "正在优化图片生成提示词...",
  },
  optimize_video: {
    title: "视频提示词优化",
    subtitle: "输入画面意图，补充视频长度、分辨率和镜头风格。",
    imageRequired: false,
    imageLabel: "可选",
    textLabel: "原始提示词",
    placeholder: "输入视频画面、主体、动作、镜头或情绪要求...",
    button: "优化视频提示词",
    pending: "正在生成视频提示词与镜头描述...",
  },
};


export function renderStudio() {
  if (state.currentStep === "home") showHomeStep();
  if (state.currentStep === "input") showInputStep();
  if (state.currentStep === "result") {
    showResultStep();
    renderResultPage();
  }
}


export function openTask(task) {
  state.currentTask = task === "optimize_video" ? "optimize_video" : task === "optimize_image" ? "optimize_image" : "reverse_image";
  state.optimizePipeline = state.currentTask === "optimize_video" ? "optimize_video" : "optimize_image";
  state.mode = modeForTask(state.currentTask);
  state.currentStep = "input";
  state.resultView = "prompt";
  showInputStep();
}


export function goStudioHome() {
  state.currentStep = "home";
  showHomeStep();
}


export function goInputStep() {
  state.currentStep = "input";
  showInputStep();
}


function showHomeStep() {
  $("#studioHome").hidden = false;
  $("#studioHome").classList.add("is-active");
  $("#taskInput").hidden = true;
  $("#taskInput").classList.remove("is-active");
  $("#taskResult").hidden = true;
  $("#taskResult").classList.remove("is-active");
  renderStudioHome();
}


function showInputStep() {
  $("#studioHome").hidden = true;
  $("#studioHome").classList.remove("is-active");
  $("#taskInput").hidden = false;
  $("#taskInput").classList.add("is-active");
  $("#taskResult").hidden = true;
  $("#taskResult").classList.remove("is-active");
  renderInputControls();
  syncUploadPreview();
  updateSourceCount();
}


function renderInputControls() {
  const copy = taskCopy[state.currentTask] || taskCopy.reverse_image;
  $("#taskTitle").textContent = copy.title;
  $("#taskSubtitle").textContent = copy.subtitle;
  $("#imageInputTitle").textContent = state.currentTask === "reverse_image" ? "图片与说明" : "提示词与参考图";
  $("#imageRequirementLabel").textContent = copy.imageLabel;
  $("#sourceTextLabel").textContent = copy.textLabel;
  $("#sourceText").placeholder = copy.placeholder;
  $("#runButton").textContent = copy.button;
  $("#optimizeTypeGroup").hidden = state.currentTask === "reverse_image";
  $("#imageOptimizeOptions").hidden = state.currentTask !== "optimize_image";
  $("#videoOptimizeOptions").hidden = state.currentTask !== "optimize_video";
  syncChoiceRows();
  syncComposerHint();
  updateRunButtonState();
}


function syncChoiceRows() {
  $$('[data-choice="outputLanguage"] .chip').forEach((button) => {
    button.classList.toggle("is-active", button.dataset.value === state.outputLanguage);
  });
  $$('[data-choice="depth"] .chip').forEach((button) => {
    button.classList.toggle("is-active", button.dataset.value === state.depth);
  });
  $$('[data-choice="optimizePipeline"] .chip').forEach((button) => {
    button.classList.toggle("is-active", button.dataset.value === state.optimizePipeline);
  });
}


export function setMode(mode) {
  state.mode = mode === "video" ? "video" : mode === "optimize" ? "optimize" : "reverse";
  state.currentTask = state.mode === "video" ? "optimize_video" : state.mode === "optimize" ? "optimize_image" : "reverse_image";
  state.optimizePipeline = state.currentTask === "optimize_video" ? "optimize_video" : "optimize_image";
  state.currentStep = "input";
  showInputStep();
}


export function setChoice(choice, value) {
  if (choice === "outputLanguage") {
    state.outputLanguage = value === "英文" ? "英文" : "中文";
    state.settings.outputLanguage = state.outputLanguage;
    saveSettings();
  }
  if (choice === "depth") state.depth = ["standard", "advanced", "expert"].includes(value) ? value : "standard";
  if (choice === "optimizePipeline") {
    state.optimizePipeline = value === "optimize_video" ? "optimize_video" : "optimize_image";
    state.currentTask = state.optimizePipeline;
    state.mode = modeForTask(state.currentTask);
  }
  if (choice === "style") state.imageStyle = value || "";
  if (choice === "motion") state.videoPace = value || "";
  syncChoiceRows();
  renderInputControls();
}


export function updateSourceCount() {
  const text = $("#sourceText")?.value || "";
  if ($("#charCount")) $("#charCount").textContent = String(text.length);
  updateRunButtonState();
}


function runBlockReason() {
  const copy = taskCopy[state.currentTask] || taskCopy.reverse_image;
  if (copy.imageRequired && !state.imageData) return "请先上传一张图片";
  if (state.imageUploading) return "图片仍在上传，请稍后再试";
  if (state.imageData && !state.imageAsset?.image_id) return state.imageUploadError || "图片上传失败，请重新上传";
  if (state.currentTask !== "reverse_image" && !$("#sourceText").value.trim()) return "请输入原始提示词";
  return "";
}


function updateRunButtonState() {
  const button = $("#runButton");
  if (!button || button.classList.contains("is-busy")) return;
  const reason = runBlockReason();
  const copy = taskCopy[state.currentTask] || taskCopy.reverse_image;
  button.disabled = Boolean(reason);
  button.classList.toggle("is-disabled", Boolean(reason));
  if (!reason) button.textContent = copy.button;
  else if (state.imageUploading) button.textContent = "图片上传中...";
  else if (state.currentTask !== "reverse_image" && !$("#sourceText").value.trim()) button.textContent = "输入提示词后继续";
  else if (copy.imageRequired) button.textContent = "先上传图片";
  else button.textContent = "重新上传图片";
}


export async function handleImageFile(file) {
  if (!file) return;
  if (!file.type?.startsWith("image/")) {
    showToast("请选择图片文件");
    return;
  }
  state.imageUploading = true;
  state.imageUploadError = "";
  state.imageAsset = null;
  try {
    const dataUrl = await fileToDataUrl(file);
    state.imageData = dataUrl;
    state.imageAspectRatio = await readImageAspectRatio(dataUrl);
    syncUploadPreview();
    const asset = await uploadImageAsset(file, dataUrl);
    state.imageAsset = asset;
    state.imageUploadError = "";
    showToast("图片已上传");
  } catch (error) {
    state.imageUploadError = error.message || "图片上传失败";
    showToast(`图片上传失败：${state.imageUploadError.slice(0, 36)}`);
  } finally {
    state.imageUploading = false;
    syncUploadPreview();
  }
}


export function clearImage(event) {
  event?.preventDefault?.();
  event?.stopPropagation?.();
  state.imageData = "";
  state.imageAsset = null;
  state.imageUploading = false;
  state.imageUploadError = "";
  state.imageAspectRatio = 0;
  syncUploadPreview();
}


function syncUploadPreview() {
  const uploadZone = $("#uploadZone");
  const preview = $(".upload-preview");
  const empty = $(".upload-empty");
  const badge = $("#uploadStatusBadge");
  if (!uploadZone || !preview || !empty) return;
  if (state.imageData) {
    $("#previewImage").src = state.imageData;
    uploadZone.hidden = false;
    empty.hidden = true;
    preview.hidden = false;
    uploadZone.classList.add("has-image");
    uploadZone.classList.toggle("is-uploading", state.imageUploading);
    uploadZone.classList.toggle("is-uploaded", Boolean(state.imageAsset?.image_id));
    uploadZone.classList.toggle("is-upload-failed", Boolean(state.imageUploadError && !state.imageUploading));
    if (badge) badge.textContent = state.imageUploading ? "上传中" : state.imageAsset?.image_id ? "已上传" : "上传失败";
    applyUploadPreviewHeight(uploadZone);
  } else {
    $("#previewImage").removeAttribute("src");
    $("#imageInput").value = "";
    uploadZone.hidden = true;
    empty.hidden = false;
    preview.hidden = true;
    uploadZone.classList.remove("has-image", "is-uploading", "is-uploaded", "is-upload-failed");
    uploadZone.style.removeProperty("min-height");
  }
  syncComposerHint();
  updateRunButtonState();
}


function applyUploadPreviewHeight(uploadZone) {
  const ratio = Number(state.imageAspectRatio || 0);
  const isComposer = uploadZone.classList.contains("composer-attachment");
  const minHeight = isComposer ? 126 : state.currentTask === "reverse_image" ? 210 : 162;
  const maxHeight = isComposer ? 240 : 360;
  if (!ratio) {
    uploadZone.style.minHeight = `${minHeight}px`;
    return;
  }
  const width = uploadZone.clientWidth || uploadZone.getBoundingClientRect().width || 360;
  const height = Math.min(maxHeight, Math.max(minHeight, Math.round(width / ratio)));
  uploadZone.style.minHeight = `${height}px`;
}


function syncComposerHint() {
  const hint = $("#uploadHint");
  if (!hint) return;
  if (state.imageUploading) {
    hint.textContent = "图片上传中...";
    return;
  }
  if (state.imageAsset?.image_id) {
    hint.textContent = "图片已作为参考图";
    return;
  }
  if (state.imageUploadError) {
    hint.textContent = "上传失败，点击 + 重新选择";
    return;
  }
  hint.textContent = state.currentTask === "reverse_image" ? "点击 + 上传图片，文字可选" : "点击 + 添加参考图，可选";
}


function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("无法读取图片"));
    reader.readAsDataURL(file);
  });
}


function readImageAspectRatio(dataUrl) {
  return new Promise((resolve) => {
    const image = new Image();
    image.onload = () => {
      const width = Number(image.naturalWidth || 0);
      const height = Number(image.naturalHeight || 0);
      resolve(width > 0 && height > 0 ? width / height : 0);
    };
    image.onerror = () => resolve(0);
    image.src = dataUrl;
  });
}


export async function runOperation(options = {}) {
  const reason = options.reuseInput ? "" : runBlockReason();
  if (reason) {
    showToast(reason);
    return;
  }
  if (!state.user) {
    const usage = guestUsageToday();
    if (usage.count >= 3) {
      showToast("游客今日 3 次试用已用完，请登录后继续");
      return;
    }
  }

  const snapshot = options.reuseInput ? state.lastRunInput : readInputSnapshot();
  if (!snapshot) {
    showToast("没有可复用的输入");
    return;
  }
  state.lastRunInput = snapshot;
  state.currentTask = snapshot.task;
  state.mode = modeForTask(state.currentTask);
  state.depth = options.depth || state.depth;
  state.outputLanguage = options.outputLanguage || state.outputLanguage;

  const copy = taskCopy[state.currentTask] || taskCopy.reverse_image;
  setResultPending(copy.pending);
  const button = $("#runButton");
  button?.classList.add("is-busy");
  if (button) button.disabled = true;
  try {
    const data = await createRun(buildRunPayload(snapshot, options));
    acceptRunResult(data, snapshot);
    if (!state.user) {
      const usage = guestUsageToday();
      usage.count += 1;
      saveGuestUsage();
    }
    if (!state.user) showToast(`游客试用剩余 ${Math.max(0, 3 - guestUsageToday().count)} 次`);
  } catch (error) {
    setResultError(`本次生成没有返回结果。\n${error.message || error}`);
    showToast("生成失败");
  } finally {
    $("#resultCard")?.classList.remove("is-pending");
    button?.classList.remove("is-busy");
    updateRunButtonState();
  }
}


function readInputSnapshot() {
  const task = state.currentTask;
  const imageId = state.imageAsset?.image_id || "";
  const sourceText = $("#sourceText").value.trim();
  return {
    task,
    mode: modeForTask(task),
    text: sourceText,
    image_id: imageId,
    image: imageId ? assetImageUrl(imageId) : state.imageData,
    purpose: $("#imagePurposeInput")?.value.trim() || state.imagePurpose,
    image_style: $("#imageStyleInput")?.value.trim() || state.imageStyle,
    subject_keep: $("#subjectKeepInput")?.value.trim() || state.subjectKeep,
    duration: $("#videoDurationInput")?.value.trim() || state.duration,
    resolution: $("#videoResolutionInput")?.value.trim() || state.videoResolution,
    camera: $("#videoCameraInput")?.value.trim() || state.videoCamera,
    pace: $("#videoPaceInput")?.value.trim() || state.videoPace,
  };
}


function buildRunPayload(snapshot, options = {}) {
  const mode = modeForTask(snapshot.task);
  const operation = operationForMode(mode);
  const text = composedText(snapshot);
  return {
    operation,
    pipeline: snapshot.task,
    text,
    image_id: snapshot.image_id || null,
    depth: options.depth || state.depth,
    output_language: options.outputLanguage || state.outputLanguage,
    show_json: Boolean(options.showJson),
    source_run_id: state.currentRun?.run_id || "",
    options: {
      pipeline: snapshot.task,
      provider: state.settings.provider,
      output_language: options.outputLanguage || state.outputLanguage,
      duration: snapshot.duration,
      style: snapshot.task === "optimize_video" ? snapshot.camera || "自然跟拍" : snapshot.image_style || "自然",
      resolution: snapshot.resolution,
      purpose: snapshot.purpose,
      subject_keep: snapshot.subject_keep,
      pace: snapshot.pace,
      autosave: state.settings.autosave,
      advanced: {
        depth: options.depth || state.depth,
        depth_label: depthLabels[options.depth || state.depth] || "标准",
        outputs: { json: Boolean(options.showJson) || (options.depth || state.depth) !== "standard" },
      },
    },
  };
}


function composedText(snapshot) {
  if (snapshot.task === "reverse_image") return snapshot.text || "无补充要求。";
  const lines = [snapshot.text];
  if (snapshot.task === "optimize_image") {
    if (snapshot.purpose) lines.push(`用途：${snapshot.purpose}`);
    if (snapshot.image_style) lines.push(`风格方向：${snapshot.image_style}`);
    if (snapshot.subject_keep) lines.push(`主体保留程度：${snapshot.subject_keep}`);
  }
  if (snapshot.task === "optimize_video") {
    lines.push(`视频长度：${snapshot.duration || "8秒"}`);
    lines.push(`分辨率：${snapshot.resolution || "9:16"}`);
    if (snapshot.camera) lines.push(`镜头风格：${snapshot.camera}`);
    if (snapshot.pace) lines.push(`画面节奏：${snapshot.pace}`);
  }
  return lines.filter(Boolean).join("\n");
}


function acceptRunResult(data, snapshot) {
  const card = data.cards?.[0] || {};
  state.currentRun = data;
  state.result = card.content || "";
  state.resultView = "prompt";
  state.currentStep = "result";
  showResultStep();
  renderResultPage();
  upsertHistory(
    data.history_item || {
      id: data.run_id,
      title: titleForTask(),
      mode: modeForTask(snapshot.task),
      pipeline: snapshot.task,
      time: nowLabel(),
      image: snapshot.image || "",
      prompt: snapshot.text,
      content: state.result,
      english: data.metadata?.english || "",
      quality: data.quality || {},
      metadata: data.metadata || {},
    },
    false,
  );
}


export async function copyInlineResult() {
  const text = state.resultView === "json" ? $("#resultJsonText").textContent : $("#resultText").value;
  if (!text.trim()) return;
  await copyText(text);
  showToast("已复制");
}


export async function saveCurrentResult() {
  if (!state.currentRun) {
    showToast("还没有可保存的结果");
    return;
  }
  const snapshot = state.lastRunInput || readInputSnapshot();
  const entry = upsertHistory(
    {
      id: state.currentRun.metadata?.history_id || state.currentRun.run_id,
      title: titleForTask(),
      mode: modeForTask(snapshot.task),
      pipeline: snapshot.task,
      time: nowLabel(),
      image: snapshot.image || "",
      prompt: snapshot.text,
      content: state.result,
      english: state.currentRun.metadata?.english || "",
      quality: state.currentRun.quality || {},
      metadata: state.currentRun.metadata || {},
      favorite: true,
    },
    true,
  );
  if (state.user) {
    try {
      await patchHistoryItem(entry.id, { favorite: true });
    } catch {
      // Local favorite state remains useful even if the sync request fails.
    }
  }
  showToast("已保存到历史");
}


export async function enhanceCurrentResult(depth) {
  await setResultDepth(depth);
}


export async function setResultDepth(depth) {
  const nextDepth = ["standard", "advanced", "expert"].includes(depth) ? depth : "standard";
  if (state.depth === nextDepth && state.currentRun) return;
  state.depth = nextDepth;
  state.resultView = "prompt";
  renderResultPage();
  await runOperation({ reuseInput: true, depth: nextDepth });
}


export async function setResultLanguage(language) {
  const nextLanguage = language === "英文" ? "英文" : "中文";
  if (state.outputLanguage === nextLanguage && state.currentRun) return;
  state.outputLanguage = nextLanguage;
  state.settings.outputLanguage = nextLanguage;
  saveSettings();
  renderResultPage();
  await runOperation({ reuseInput: true, outputLanguage: nextLanguage });
}


export async function toggleResultJson() {
  state.resultView = state.resultView === "json" ? "prompt" : "json";
  const jsonText = state.currentRun?.metadata?.structured_prompt_json || "";
  renderResultPage();
  if (state.resultView === "json" && !jsonText) {
    await runOperation({ reuseInput: true, showJson: true });
    state.resultView = "json";
    renderResultPage();
  }
}


export async function regenerateCurrentResult() {
  await runOperation({ reuseInput: true, depth: state.depth, outputLanguage: state.outputLanguage });
}


export async function makeVersion() {
  closeSheets();
  await regenerateCurrentResult();
}


export function setResult(content, title, item = {}) {
  state.currentTask = item.pipeline || (item.mode === "video" ? "optimize_video" : item.mode === "optimize" ? "optimize_image" : "reverse_image");
  state.mode = modeForTask(state.currentTask);
  state.result = content || item.content || "";
  state.currentRun = {
    ok: true,
    run_id: item.id || `local_${Date.now()}`,
    operation: operationForMode(state.mode),
    cards: [{ title: title || item.title || titleForTask(), content: state.result }],
    metadata: item.metadata || {},
    quality: item.quality || {},
  };
  state.lastRunInput = {
    task: state.currentTask,
    mode: state.mode,
    text: item.prompt || "",
    image_id: item.metadata?.source_image_id || "",
    image: item.image || "",
  };
  state.depth = item.metadata?.depth || state.depth || "standard";
  state.outputLanguage = item.metadata?.output_language || state.outputLanguage || "中文";
  state.resultView = "prompt";
  state.currentStep = "result";
  showResultStep();
  renderResultPage();
}
