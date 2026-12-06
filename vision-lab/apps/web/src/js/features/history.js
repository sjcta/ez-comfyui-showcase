import { $, $$, escapeHtml } from "../core/dom.js";
import { fetchHistoryItems, patchHistoryItem, removeHistoryItem, saveHistoryItems } from "../core/api.js";
import {
  allHistoryItems,
  clearAllHistory,
  modeMeta,
  saveHiddenSeedHistory,
  saveHistory,
  setHistoryItems,
  state,
} from "../core/state.js";
import { showToast } from "../ui/sheets.js";
import { setView } from "../ui/navigation.js";
import { setMode, setResult, updateSourceCount } from "./studio.js";

export function renderHistory() {
  const list = $("#historyList");
  const query = ($("#historySearch")?.value || "").trim().toLowerCase();
  const items = allHistoryItems().filter((item) => {
    const matchesFilter = state.historyFilter === "all" || item.mode === state.historyFilter;
    const haystack = `${item.title} ${item.prompt} ${item.content} ${modeMeta(item.mode)}`.toLowerCase();
    return matchesFilter && (!query || haystack.includes(query));
  });

  $("#historyEmpty").hidden = items.length > 0;
  list.innerHTML = items.map(historyCard).join("");
}

function historyCard(item) {
  const image = item.image || "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='160' height='120'%3E%3Crect width='160' height='120' fill='%2309121f'/%3E%3C/svg%3E";
  return `
    <article class="history-item" data-history-id="${escapeHtml(item.id)}">
      <img src="${escapeHtml(image)}" alt="" />
      <div>
        <h3>${escapeHtml(item.title)}${item.favorite ? " ★" : ""}</h3>
        <p>${escapeHtml(modeMeta(item.mode))}</p>
        <time>${escapeHtml(item.time)}</time>
        <div class="row-actions">
          <button type="button" data-history-open="${escapeHtml(item.id)}">打开</button>
          <button type="button" data-history-reuse="${escapeHtml(item.id)}">复用</button>
          <button type="button" data-history-favorite="${escapeHtml(item.id)}">${item.favorite ? "已收藏" : "收藏"}</button>
          <button type="button" data-history-delete="${escapeHtml(item.id)}">删除</button>
        </div>
      </div>
    </article>
  `;
}

function getHistoryById(id) {
  return allHistoryItems().find((item) => item.id === id);
}

export function openHistoryItem(id) {
  const item = getHistoryById(id);
  if (!item) return;
  setMode(item.mode);
  $("#sourceText").value = item.prompt || "";
  updateSourceCount();
  setResult(item.content, item.title, item);
  setView("studio");
  showToast("已打开历史结果");
}

export function reuseHistoryItem(id) {
  const item = getHistoryById(id);
  if (!item) return;
  setMode(item.mode);
  $("#sourceText").value = item.prompt || item.content || "";
  updateSourceCount();
  setView("studio");
  showToast("已复用到 Studio");
}

export async function deleteHistoryItem(id) {
  const before = state.history.length;
  state.history = state.history.filter((item) => item.id !== id);
  if (state.user) {
    try {
      await removeHistoryItem(id);
    } catch {
      // Keep the local deletion; the next server refresh can reconcile.
    }
  }
  if (state.history.length === before && allHistoryItems().some((item) => item.id === id)) {
    state.hiddenSeeds = [...new Set([...state.hiddenSeeds, id])];
    saveHiddenSeedHistory();
  } else {
    saveHistory();
  }
  renderHistory();
  showToast("已删除");
}

export async function toggleHistoryFavorite(id) {
  const item = getHistoryById(id);
  if (!item) return;
  item.favorite = !item.favorite;
  saveHistory();
  if (state.user) {
    try {
      await patchHistoryItem(id, { favorite: item.favorite });
    } catch {
      // Local favorite still gives immediate feedback.
    }
  }
  renderHistory();
  showToast(item.favorite ? "已收藏" : "已取消收藏");
}

export function clearHistory() {
  clearAllHistory();
  renderHistory();
  showToast("历史已清空");
}

export function setHistoryFilter(filter, activeButton) {
  state.historyFilter = filter;
  $$("[data-history-filter]").forEach((button) => button.classList.toggle("is-active", button === activeButton));
  renderHistory();
}

export async function loadHistoryFromServer() {
  if (!state.user) return;
  try {
    const items = await fetchHistoryItems();
    setHistoryItems(items);
  } catch {
    // Guest/local history remains available if the server is unreachable.
  }
}

export async function syncGuestHistoryToServer() {
  if (!state.user || !state.history.length) return;
  try {
    const saved = await saveHistoryItems(state.history);
    if (saved.length) setHistoryItems(saved);
  } catch {
    // Keep local history and try again on the next login/session refresh.
  }
}
