import { $, $$ } from "../core/dom.js";
import { state } from "../core/state.js";


const depthLabels = {
  standard: "标准",
  advanced: "高级",
  expert: "专家",
};


export function renderResultPage() {
  const run = state.currentRun || {};
  const card = run.cards?.[0] || {};
  const metadata = run.metadata || {};
  const promptText = state.result || card.content || "";
  const jsonText = metadata.structured_prompt_json || metadata.structured_json || "";
  const isJson = state.resultView === "json";

  $("#resultTitle").textContent = titleForTask();
  $("#resultSubtitle").textContent = `${depthLabels[state.depth] || "标准"} · ${state.outputLanguage} · ${isJson ? "结构化 JSON" : "纯提示词"}`;
  $("#resultCardTitle").textContent = isJson ? "结构化 JSON" : "纯提示词";
  $("#resultVersion").textContent = versionLabel(run);
  $("#resultText").hidden = isJson;
  $("#resultJsonText").hidden = !isJson;
  $("#resultText").value = promptText;
  $("#resultJsonText").textContent = jsonText || "当前结果没有可展示的 JSON，请重新生成当前颗粒度。";
  $("#toggleJsonView").classList.toggle("is-active", isJson);
  $("#guestPrompt").hidden = Boolean(state.user);

  $$("[data-result-depth]").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.resultDepth === state.depth);
  });
  $$("[data-result-language]").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.resultLanguage === state.outputLanguage);
  });
}


export function setResultPending(message = "正在生成结果，请稍候...") {
  state.result = message;
  state.resultView = "prompt";
  state.currentStep = "result";
  showResultStep();
  $("#resultCard")?.classList.add("is-pending");
  $("#resultCard")?.classList.remove("is-error");
  renderResultPage();
}


export function setResultError(message) {
  state.result = message;
  state.resultView = "prompt";
  state.currentStep = "result";
  showResultStep();
  $("#resultCard")?.classList.remove("is-pending");
  $("#resultCard")?.classList.add("is-error");
  renderResultPage();
}


export function showResultStep() {
  $("#studioHome").hidden = true;
  $("#studioHome").classList.remove("is-active");
  $("#taskInput").hidden = true;
  $("#taskInput").classList.remove("is-active");
  $("#taskResult").hidden = false;
  $("#taskResult").classList.add("is-active");
}


export function titleForTask() {
  if (state.currentTask === "optimize_video") return "视频提示词";
  if (state.currentTask === "optimize_image") return "图片提示词优化";
  return "图像反推";
}


function versionLabel(run) {
  const depth = depthLabels[state.depth] || "标准";
  const suffix = run?.run_id ? "V1" : "待生成";
  return `${depth} · ${suffix}`;
}
