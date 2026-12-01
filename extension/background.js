// Service worker. All calls to the R.E.P.O. backend go through here.
// Content scripts on github.com hit CORS when calling localhost directly,
// the service worker does not (it has host_permissions).

const DEFAULT_BACKEND = "http://localhost:8000";

async function getBackendUrl() {
  const { backendUrl } = await chrome.storage.sync.get("backendUrl");
  return (backendUrl || DEFAULT_BACKEND).replace(/\/+$/, "");
}

async function callApi(path, body) {
  const base = await getBackendUrl();
  let res;
  try {
    res = await fetch(base + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
  } catch (e) {
    return { ok: false, error: `Cannot reach backend at ${base}. Is it running?` };
  }

  let data = null;
  try {
    data = await res.json();
  } catch (_) {
    // non-JSON response
  }

  if (!res.ok) {
    const msg = (data && (data.detail || data.error)) || `HTTP ${res.status}`;
    return { ok: false, status: res.status, error: typeof msg === "string" ? msg : JSON.stringify(msg) };
  }
  return { ok: true, data };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "repo-api") {
    callApi(msg.path, msg.body).then(sendResponse);
    return true; // keep the channel open for the async response
  }
  return false;
});
