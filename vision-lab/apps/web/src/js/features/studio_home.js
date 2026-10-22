import { $, escapeHtml } from "../core/dom.js";
import { templateLibrary } from "../core/data.js";
import { allHistoryItems, modeMeta, state } from "../core/state.js";


export function renderStudioHome() {
  const recent = allHistoryItems().slice(0, 5);
  const recentRail = $("#homeRecentRail");
  const recentEmpty = $("#homeRecentEmpty");
  if (recentRail) recentRail.innerHTML = recent.map(recentCard).join("");
  if (recentEmpty) recentEmpty.hidden = recent.length > 0;

  const recommended = templateLibrary.filter((item) => item.uses).slice(0, 6);
  const templateRail = $("#homeTemplateRail");
  if (templateRail) templateRail.innerHTML = recommended.map(templateCard).join("");
}


function recentCard(item) {
  const image = item.image || fallbackCover(item.mode);
  return `
    <button class="rail-card recent-card" type="button" data-history-open="${escapeHtml(item.id)}">
      <img src="${escapeHtml(image)}" alt="" />
      <span>${escapeHtml(item.title || "Vision Lab 结果")}</span>
      <small>${escapeHtml(modeMeta(item.mode))}</small>
    </button>
  `;
}


function templateCard(item) {
  return `
    <button class="rail-card template-mini-card" type="button" data-template-id="${escapeHtml(item.id)}">
      <img src="${escapeHtml(item.image)}" alt="" />
      <span>${escapeHtml(item.title)}</span>
      <small>${escapeHtml(item.category)} · ${escapeHtml(item.uses)}</small>
    </button>
  `;
}


function fallbackCover(mode = state.mode) {
  const template = templateLibrary.find((item) => item.mode === mode) || templateLibrary[0];
  return template?.image || "";
}
