export function getApiRoot() {
  if (window.location.pathname.startsWith("/visionlab")) {
    return `${window.location.origin}/visionlab/api/v1`;
  }
  return "http://127.0.0.1:19100/api/v1";
}

const RUN_TIMEOUT_MS = 130000;

export async function createRun(payload) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), RUN_TIMEOUT_MS);
  try {
    const response = await fetch(`${getApiRoot()}/runs`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "run request failed");
    return data;
  } catch (error) {
    if (error?.name === "AbortError") {
      throw new Error("模型响应超时，请稍后重试，或换一张更小的图片");
    }
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export async function fetchCurrentUser() {
  const response = await fetch(`${getApiRoot()}/auth/me`, { credentials: "include" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "auth request failed");
  return data;
}

export async function registerAccount(payload) {
  return authPost("register", payload);
}

export async function loginAccount(payload) {
  return authPost("login", payload);
}

export async function logoutAccount() {
  return authPost("logout", {});
}

async function authPost(action, payload) {
  const response = await fetch(`${getApiRoot()}/auth/${action}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "auth request failed");
  return data;
}

export async function fetchProviders() {
  const response = await fetch(`${getApiRoot()}/providers`, { credentials: "include" });
  if (!response.ok) throw new Error("provider request failed");
  return response.json();
}

export async function fetchWorkflows() {
  const response = await fetch(`${getApiRoot()}/workflows`, { credentials: "include" });
  if (!response.ok) throw new Error("workflow request failed");
  return response.json();
}

export async function testProvider(provider) {
  const response = await fetch(`${getApiRoot()}/provider-test`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "provider test failed");
  return data;
}

export async function uploadImageAsset(file, dataUrl) {
  const response = await fetch(`${getApiRoot()}/assets/images`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      filename: file.name,
      size: file.size,
      type: file.type,
      data_url: dataUrl,
    }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.error || "image upload request failed");
  return data;
}

export async function fetchHistoryItems() {
  const response = await fetch(`${getApiRoot()}/history`, { credentials: "include" });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "history request failed");
  return data.history || [];
}

export async function saveHistoryItems(items) {
  const response = await fetch(`${getApiRoot()}/history`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ items }),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "history save failed");
  return data.history || [];
}

export async function patchHistoryItem(id, patch) {
  const response = await fetch(`${getApiRoot()}/history/${encodeURIComponent(id)}`, {
    method: "PATCH",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "history patch failed");
  return data.item;
}

export async function removeHistoryItem(id) {
  const response = await fetch(`${getApiRoot()}/history/${encodeURIComponent(id)}`, {
    method: "DELETE",
    credentials: "include",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) throw new Error(data.detail || data.error || "history delete failed");
  return data.deleted;
}
