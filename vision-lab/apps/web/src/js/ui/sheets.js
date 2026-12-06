import { $, $$ } from "../core/dom.js";

export function showToast(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("is-visible");
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove("is-visible"), 1800);
}

export function openSheet(id) {
  $("#sheetBackdrop").hidden = false;
  $(id).hidden = false;
}

export function closeSheets() {
  $("#sheetBackdrop").hidden = true;
  $$(".bottom-sheet").forEach((sheet) => {
    sheet.hidden = true;
  });
}

export function openInfo(title, html) {
  $("#infoTitle").textContent = title;
  $("#infoContent").innerHTML = html;
  openSheet("#infoSheet");
}

export async function copyText(text) {
  try {
    await navigator.clipboard?.writeText(text);
  } catch {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.append(textarea);
    textarea.select();
    document.execCommand("copy");
    textarea.remove();
  }
}
