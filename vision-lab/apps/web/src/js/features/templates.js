import { $, $$, escapeHtml } from "../core/dom.js";
import { templateLibrary } from "../core/data.js";
import { state } from "../core/state.js";
import { setView } from "../ui/navigation.js";
import { closeSheets, copyText, openInfo, showToast } from "../ui/sheets.js";
import { setChoice, setMode, updateSourceCount } from "./studio.js";

export function renderTemplates() {
  const query = ($("#templateSearch")?.value || "").trim().toLowerCase();
  const filtered = templateLibrary.filter((item) => {
    const matchesCategory = state.templateCategory === "全部" || item.category === state.templateCategory;
    const haystack = `${item.title} ${item.category} ${item.prompt}`.toLowerCase();
    return matchesCategory && (!query || haystack.includes(query));
  });

  $("#templateEmpty").hidden = filtered.length > 0;
  $("#templateGrid").innerHTML = filtered.map(templateCard).join("");
}

function templateCard(item) {
  return `
    <button class="template-card" type="button" data-template-id="${escapeHtml(item.id)}">
      <img src="${escapeHtml(item.image)}" alt="" />
      <div>
        <h3>${escapeHtml(item.title)}</h3>
        <p>${escapeHtml(item.uses)} · ${escapeHtml(item.category)}</p>
      </div>
    </button>
  `;
}

export function setTemplateCategory(category, activeButton) {
  state.templateCategory = category;
  $$("[data-template-category]").forEach((button) => button.classList.toggle("is-active", button === activeButton));
  renderTemplates();
}

export function applyTemplate(id) {
  const template = templateLibrary.find((item) => item.id === id);
  if (!template) return;
  setMode(template.mode);
  setChoice("style", template.style);
  setChoice("motion", template.motion);
  $("#sourceText").value = template.prompt;
  updateSourceCount();
  setView("studio");
  closeSheets();
  showToast(`已套用模板：${template.title}`);
}

export function openTemplate(id) {
  const template = templateLibrary.find((item) => item.id === id);
  if (!template) return;
  openInfo(
    template.title,
    `
      <img class="sheet-image" src="${escapeHtml(template.image)}" alt="" />
      <p class="sheet-muted">${escapeHtml(template.category)} · ${escapeHtml(template.uses)}</p>
      <p class="sheet-copy">${escapeHtml(template.prompt)}</p>
      <div class="sheet-actions">
        <button class="sheet-apply" type="button" data-apply-template="${escapeHtml(template.id)}">套用到 Studio</button>
        <button class="secondary-action" type="button" data-copy-template="${escapeHtml(template.id)}">复制提示词</button>
      </div>
    `,
  );
}

export async function copyTemplate(id) {
  const template = templateLibrary.find((item) => item.id === id);
  if (!template) return;
  await copyText(template.prompt);
  showToast("已复制模板提示词");
}
