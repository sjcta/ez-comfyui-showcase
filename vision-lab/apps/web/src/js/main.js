import { $ } from "./core/dom.js";
import { loadState, state } from "./core/state.js";
import { closeSheets, copyText, openSheet, showToast } from "./ui/sheets.js";
import { setView } from "./ui/navigation.js";
import {
  clearImage,
  copyInlineResult,
  enhanceCurrentResult,
  goInputStep,
  goStudioHome,
  handleImageFile,
  makeVersion,
  openTask,
  regenerateCurrentResult,
  renderStudio,
  runOperation,
  saveCurrentResult,
  setChoice,
  setMode,
  setResultDepth,
  setResultLanguage,
  toggleResultJson,
  updateSourceCount,
} from "./features/studio.js";
import { closeDetails, handleDetailClick, openDetails } from "./features/details.js";
import {
  clearHistory,
  deleteHistoryItem,
  openHistoryItem,
  renderHistory,
  reuseHistoryItem,
  setHistoryFilter,
  toggleHistoryFavorite,
} from "./features/history.js";
import { applyTemplate, copyTemplate, openTemplate, renderTemplates, setTemplateCategory } from "./features/templates.js";
import { handleSetting, loadProviderData, renderSettings, saveApiForm, selectProvider, testVisionLabApi } from "./features/settings.js";
import { exportHistory, openHistoryFromProfile, showInfo } from "./features/profile.js";
import { logout, refreshSession, renderAuthState, setAuthMode, submitLogin, submitRegister } from "./features/auth.js";

function renderActiveView(view) {
  if (view === "studio") renderStudio();
  if (view === "history") renderHistory();
  if (view === "templates") renderTemplates();
  if (view === "settings") renderSettings();
}

function goView(view) {
  if (!state.user && view === "me") {
    setView("auth");
    showToast("登录后可同步历史与收藏");
    return;
  }
  setView(view);
  closeSheets();
  if (view === "studio") {
    goStudioHome();
    return;
  }
  renderActiveView(view);
}

async function handleDocumentClick(event) {
  const viewButton = event.target.closest("[data-view]");
  if (viewButton) {
    goView(viewButton.dataset.view);
    return;
  }

  const authModeButton = event.target.closest("[data-auth-mode]");
  if (authModeButton) {
    setAuthMode(authModeButton.dataset.authMode);
    return;
  }

  const studioAction = event.target.closest("[data-studio-action]");
  if (studioAction) {
    const action = studioAction.dataset.studioAction;
    if (action === "home") goStudioHome();
    else if (action === "input") goInputStep();
    else openTask(action);
    return;
  }

  const modeButton = event.target.closest(".mode-card");
  if (modeButton?.dataset.mode) {
    setMode(modeButton.dataset.mode);
    return;
  }

  const resultDepth = event.target.closest("[data-result-depth]");
  if (resultDepth) {
    await setResultDepth(resultDepth.dataset.resultDepth);
    return;
  }

  const resultLanguage = event.target.closest("[data-result-language]");
  if (resultLanguage) {
    await setResultLanguage(resultLanguage.dataset.resultLanguage);
    return;
  }

  if (event.target.closest("#toggleJsonView")) {
    await toggleResultJson();
    return;
  }

  if (event.target.closest("#regenerateResult")) {
    await regenerateCurrentResult();
    return;
  }

  const enhanceButton = event.target.closest("[data-enhance-depth]");
  if (enhanceButton) {
    await enhanceCurrentResult(enhanceButton.dataset.enhanceDepth);
    return;
  }

  const closeButton = event.target.closest("[data-close-sheet]");
  if (closeButton || event.target.id === "sheetBackdrop") {
    closeSheets();
    return;
  }

  const historyFilter = event.target.closest("[data-history-filter]");
  if (historyFilter) {
    setHistoryFilter(historyFilter.dataset.historyFilter, historyFilter);
    return;
  }

  const openHistory = event.target.closest("[data-history-open]");
  if (openHistory) {
    openHistoryItem(openHistory.dataset.historyOpen);
    return;
  }

  const reuseHistory = event.target.closest("[data-history-reuse]");
  if (reuseHistory) {
    reuseHistoryItem(reuseHistory.dataset.historyReuse);
    return;
  }

  const deleteHistory = event.target.closest("[data-history-delete]");
  if (deleteHistory) {
    await deleteHistoryItem(deleteHistory.dataset.historyDelete);
    return;
  }

  const favoriteHistory = event.target.closest("[data-history-favorite]");
  if (favoriteHistory) {
    await toggleHistoryFavorite(favoriteHistory.dataset.historyFavorite);
    return;
  }

  if (event.target.closest("#clearHistory")) {
    clearHistory();
    return;
  }

  const templateCategory = event.target.closest("[data-template-category]");
  if (templateCategory) {
    setTemplateCategory(templateCategory.dataset.templateCategory, templateCategory);
    return;
  }

  const templateCard = event.target.closest("[data-template-id]");
  if (templateCard) {
    openTemplate(templateCard.dataset.templateId);
    return;
  }

  const applyTemplateButton = event.target.closest("[data-apply-template]");
  if (applyTemplateButton) {
    applyTemplate(applyTemplateButton.dataset.applyTemplate);
    return;
  }

  const copyTemplateButton = event.target.closest("[data-copy-template]");
  if (copyTemplateButton) {
    await copyTemplate(copyTemplateButton.dataset.copyTemplate);
    return;
  }

  const settingButton = event.target.closest("[data-setting]");
  if (settingButton) {
    handleSetting(settingButton.dataset.setting);
    return;
  }

  const infoButton = event.target.closest("[data-info]");
  if (infoButton) {
    showInfo(infoButton.dataset.info);
    return;
  }

  const providerButton = event.target.closest("[data-provider-select]");
  if (providerButton) {
    selectProvider(providerButton.dataset.providerSelect);
    return;
  }

  const infoAction = event.target.closest("[data-info-action]");
  if (infoAction?.dataset.infoAction === "save-api") {
    saveApiForm();
    return;
  }
  if (infoAction?.dataset.infoAction === "test-api") {
    await testVisionLabApi();
    return;
  }

  if (event.target.closest("[data-export-history]")) {
    await exportHistory();
    return;
  }

  if (event.target.closest("[data-open-history]")) {
    openHistoryFromProfile();
    return;
  }

  if (event.target.closest("[data-auth-logout]")) {
    await logout();
    return;
  }

  const copyTextButton = event.target.closest("[data-copy-text]");
  if (copyTextButton) {
    await copyText(copyTextButton.dataset.copyText);
    showToast("已复制");
    return;
  }

  if (await handleDetailClick(event)) return;

  const chip = event.target.closest(".chip");
  const row = chip?.closest(".chip-row");
  if (chip && row) {
    row.querySelectorAll(".chip").forEach((button) => button.classList.remove("is-active"));
    chip.classList.add("is-active");
    if (row.dataset.choice) setChoice(row.dataset.choice, chip.dataset.value || chip.textContent.trim());
  }
}

function bindEvents() {
  document.addEventListener("click", handleDocumentClick);
  window.addEventListener("visionlab:history-updated", renderHistory);
  window.addEventListener("visionlab:history-updated", renderStudio);
  window.addEventListener("visionlab:history-updated", renderAuthState);
  window.addEventListener("visionlab:account-updated", renderAuthState);

  $("#registerForm")?.addEventListener("submit", submitRegister);
  $("#loginForm")?.addEventListener("submit", submitLogin);

  $("#sourceText")?.addEventListener("input", updateSourceCount);
  $("#historySearch")?.addEventListener("input", renderHistory);
  $("#templateSearch")?.addEventListener("input", renderTemplates);

  $("#imageInput")?.addEventListener("change", (event) => {
    handleImageFile(event.target.files?.[0]);
  });

  document.addEventListener("paste", (event) => {
    const item = Array.from(event.clipboardData?.items || []).find((entry) => entry.type.startsWith("image/"));
    if (!item) return;
    handleImageFile(item.getAsFile(), true);
  });

  $(".clear-image")?.addEventListener("click", clearImage);
  $("#runButton")?.addEventListener("click", runOperation);
  $("#copyResult")?.addEventListener("click", copyInlineResult);
  $("#saveResult")?.addEventListener("click", saveCurrentResult);
  $("#openRefine")?.addEventListener("click", () => openSheet("#refineSheet"));
  $("#openDetails")?.addEventListener("click", openDetails);
  $("#closeDetails")?.addEventListener("click", closeDetails);
  $("#makeVersion")?.addEventListener("click", makeVersion);
}

async function init() {
  loadState();
  bindEvents();
  await refreshSession();
  await loadProviderData();
  renderHistory();
  renderTemplates();
  renderSettings();
  renderStudio();
  renderAuthState();
}

init();
