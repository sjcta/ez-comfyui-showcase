import { $ } from "../core/dom.js";
import { fetchCurrentUser, loginAccount, logoutAccount, registerAccount } from "../core/api.js";
import { setCurrentUser, state } from "../core/state.js";
import { setView } from "../ui/navigation.js";
import { showToast } from "../ui/sheets.js";
import { loadHistoryFromServer, syncGuestHistoryToServer } from "./history.js";

export async function refreshSession() {
  try {
    const data = await fetchCurrentUser();
    setCurrentUser(data.authenticated ? data.user : null);
    if (state.user) await loadHistoryFromServer();
  } catch {
    setCurrentUser(null);
  }
  renderAuthState();
  return state.user;
}

export function renderAuthState() {
  document.body.classList.toggle("auth-locked", false);
  document.body.classList.toggle("is-guest", !state.user);
  document.body.classList.toggle("is-authenticated", Boolean(state.user));
  renderAuthForms();
  renderAccountSurfaces();
  if (state.user && (state.view === "auth" || document.querySelector("[data-panel].is-active")?.dataset.panel === "auth")) {
    setView("studio");
  }
}

export function setAuthMode(mode) {
  state.authMode = mode === "login" ? "login" : "register";
  renderAuthForms();
}

export async function submitRegister(event) {
  event.preventDefault();
  const payload = {
    username: $("#registerUsername").value.trim(),
    email: $("#registerEmail").value.trim(),
    password: $("#registerPassword").value,
  };
  try {
    const data = await registerAccount(payload);
    setCurrentUser(data.user);
    await syncGuestHistoryToServer();
    await loadHistoryFromServer();
    renderAuthState();
    showToast("注册成功");
  } catch (error) {
    showToast(`注册失败：${error.message.slice(0, 42)}`);
  }
}

export async function submitLogin(event) {
  event.preventDefault();
  const payload = {
    identifier: $("#loginIdentifier").value.trim(),
    password: $("#loginPassword").value,
  };
  try {
    const data = await loginAccount(payload);
    setCurrentUser(data.user);
    await syncGuestHistoryToServer();
    await loadHistoryFromServer();
    renderAuthState();
    showToast("已登录");
  } catch (error) {
    showToast(`登录失败：${error.message.slice(0, 42)}`);
  }
}

export async function logout() {
  try {
    await logoutAccount();
  } catch {
    // The local session is cleared even if the network request fails.
  }
  setCurrentUser(null);
  renderAuthState();
  if (state.view === "me") setView("studio");
  showToast("已退出登录");
}

function renderAuthForms() {
  const isLogin = state.authMode === "login";
  $("#authTabRegister")?.classList.toggle("is-active", !isLogin);
  $("#authTabLogin")?.classList.toggle("is-active", isLogin);
  if ($("#registerForm")) $("#registerForm").hidden = isLogin;
  if ($("#loginForm")) $("#loginForm").hidden = !isLogin;
}

function renderAccountSurfaces() {
  const user = state.user;
  const username = user?.username || "游客";
  const email = user?.email || "";
  const initials = username.slice(0, 2).toUpperCase() || "VL";
  const runCount = Number(user?.run_count || 0);
  const favoriteCount = state.history.filter((item) => item.favorite).length;
  const planLabel = labelForPlan(user?.plan);

  if ($("#avatarInitials")) $("#avatarInitials").textContent = initials;
  if ($("#profileInitials")) $("#profileInitials").textContent = initials;
  if ($("#profileName")) $("#profileName").textContent = username;
  if ($("#profileEmail")) $("#profileEmail").textContent = email || "登录后显示邮箱";
  if ($("#profileRunCount")) $("#profileRunCount").textContent = String(runCount);
  if ($("#profileFavoriteCount")) $("#profileFavoriteCount").textContent = String(favoriteCount);
  if ($("#profilePlanStat")) $("#profilePlanStat").textContent = planLabel;
  if ($("#profilePlanBanner")) $("#profilePlanBanner").textContent = planLabel;
  if ($("#profilePlanNote")) $("#profilePlanNote").textContent = user ? "Vision Lab 独立账号" : "未登录";
  if ($("#settingPlanLabel")) $("#settingPlanLabel").textContent = planLabel;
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
