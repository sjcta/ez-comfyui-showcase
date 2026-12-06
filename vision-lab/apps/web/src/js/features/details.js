import { $, $$ } from "../core/dom.js";
import { state, upsertHistory } from "../core/state.js";
import { copyText, showToast } from "../ui/sheets.js";

export function updateDetailPayload(run) {
  const content = run?.content || state.result || "";
  const title = run?.title || $("#resultTitle")?.textContent || "中文提示词";
  const metadata = run?.metadata || state.currentRun?.metadata || {};
  $("#detailMainText").textContent = content;
  $("#detailEnglishText").textContent =
    run?.english ||
    metadata.english ||
    (state.mode === "video"
      ? "A cinematic Seedance 2.0 timeline with stable motion, clear subject continuity, and controlled camera movement."
      : "A high-quality visual prompt with clear subject, lighting, composition, atmosphere, and camera details.");
  $("#detailJsonText").textContent = JSON.stringify(
    {
      title,
      mode: run?.mode || state.mode,
      provider: metadata.provider || state.settings.provider.label,
      model: metadata.model || state.settings.provider.model,
      outputLanguage: state.settings.outputLanguage,
      structured_prompt_json: metadata.structured_prompt_json || "",
      content,
    },
    null,
    2,
  );
  $("#detailQualityText").textContent = `质量分：${run?.quality?.score || 92}/100。${
    run?.quality?.warnings?.[0] || "当前结果可用于复制、保存、继续优化；真实模型接入后会显示更完整的质量提示。"
  }`;
}

export function openDetails() {
  updateDetailPayload(state.currentRun);
  $("#detailView").hidden = false;
}

export function closeDetails() {
  $("#detailView").hidden = true;
}

export function saveResultFromDetail() {
  if (!state.currentRun && !state.result) {
    showToast("暂无可保存结果");
    return;
  }
  const entry = upsertHistory(state.currentRun || { title: $("#resultTitle").textContent, content: state.result }, true);
  state.currentRun = entry;
  updateDetailPayload(entry);
  showToast("已保存到历史");
}

export async function handleDetailClick(event) {
  const copyTargetButton = event.target.closest("[data-copy-target]");
  if (copyTargetButton) {
    await copyText($(`#${copyTargetButton.dataset.copyTarget}`).textContent);
    showToast("已复制");
    return true;
  }

  const detailTab = event.target.closest("[data-detail-tab]");
  if (detailTab) {
    const tab = detailTab.dataset.detailTab;
    $$("[data-detail-tab]").forEach((button) => button.classList.toggle("is-active", button === detailTab));
    $$("[data-detail-pane]").forEach((pane) => {
      pane.hidden = pane.dataset.detailPane !== tab;
    });
    return true;
  }

  const detailAction = event.target.closest("[data-detail-action]");
  if (detailAction?.dataset.detailAction === "copy") {
    await copyText(state.result);
    showToast("已复制");
    return true;
  }
  if (detailAction?.dataset.detailAction === "save") {
    saveResultFromDetail();
    return true;
  }
  if (detailAction?.dataset.detailAction === "share") {
    if (navigator.share) await navigator.share({ title: "Vision Lab", text: state.result });
    else await copyText(state.result);
    showToast("已准备分享");
    return true;
  }

  return false;
}
