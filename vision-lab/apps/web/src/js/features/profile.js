import { escapeHtml } from "../core/dom.js";
import { getApiRoot } from "../core/api.js";
import { state } from "../core/state.js";
import { setView } from "../ui/navigation.js";
import { closeSheets, copyText, openInfo, showToast } from "../ui/sheets.js";

function profileContent(kind) {
  const historyCount = state.history.length;
  const favoriteCount = state.history.filter((item) => item.favorite).length;
  const user = state.user || {};
  const username = user.username || "未登录";
  const email = user.email || "";
  const runCount = Number(user.run_count || 0);
  const planLabel = labelForPlan(user.plan);
  const createdAt = user.created_at ? new Date(Number(user.created_at) * 1000).toLocaleDateString("zh-CN") : "未登录";
  return (
    {
      profile: ["个人资料", `<p class="sheet-copy">${escapeHtml(username)}<br />${escapeHtml(email)}<br />Vision Lab 独立账号。</p>`],
      pro: ["账户状态", `<p class="sheet-copy">账号等级：${escapeHtml(planLabel)}<br />注册日期：${escapeHtml(createdAt)}<br />生成次数：${runCount}</p>`],
      about: ["关于 Vision Lab", `<p class="sheet-copy">Vision Lab v1.2.0<br />独立 Web/Python 原型。当前接口：${escapeHtml(getApiRoot())}</p>`],
      favorites: ["我的收藏", `<p class="sheet-copy">已收藏 ${favoriteCount} 条结果。</p><button class="sheet-apply" type="button" data-open-history="favorites">查看历史</button>`],
      stats: ["使用统计", `<p class="sheet-copy">账号生成 ${runCount} 次；本机历史 ${historyCount} 条；当前 Provider：${escapeHtml(state.settings.provider.label)}；自动保存：${state.settings.autosave ? "开启" : "关闭"}。</p>`],
      exports: ["导出记录", `<p class="sheet-copy">可导出当前浏览器历史 JSON。</p><button class="sheet-apply" type="button" data-export-history>复制历史 JSON</button>`],
      help: ["帮助与反馈", `<p class="sheet-copy">常用流程：选择模式 → 上传或输入 → 生成 → 保存/复制/继续优化。</p>`],
      shared: ["我的共享内容", `<p class="sheet-copy">模板共享与管理员审核入口已预留；当前版本暂未开放提交。</p>`],
    }[kind] || ["详情", `<p class="sheet-copy">暂无内容</p>`]
  );
}

function labelForPlan(plan) {
  return (
    {
      free: "基础版",
      pro: "专业版",
      team: "团队版",
    }[String(plan || "free").toLowerCase()] || "基础版"
  );
}

export function showInfo(kind) {
  const [title, html] = profileContent(kind);
  openInfo(title, html);
}

export async function exportHistory() {
  await copyText(JSON.stringify(state.history, null, 2));
  showToast("历史 JSON 已复制");
}

export function openHistoryFromProfile() {
  closeSheets();
  setView("history");
}
