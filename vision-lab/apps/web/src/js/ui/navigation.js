import { $$ } from "../core/dom.js";
import { state } from "../core/state.js";

export function setView(view) {
  state.view = view;
  $$("[data-panel]").forEach((panel) => panel.classList.toggle("is-active", panel.dataset.panel === view));
  $$(".bottom-nav [data-view]").forEach((button) => {
    button.classList.toggle("is-active", button.dataset.view === view);
  });
}
