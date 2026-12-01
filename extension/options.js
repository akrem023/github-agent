const input = document.getElementById("backendUrl");
const tokenInput = document.getElementById("accessToken");
const status = document.getElementById("status");

chrome.storage.sync.get("backendUrl").then(({ backendUrl }) => {
  input.value = backendUrl || "http://localhost:8000";
});

chrome.storage.local.get("accessToken").then(({ accessToken }) => {
  tokenInput.value = accessToken || "";
});

document.getElementById("save").addEventListener("click", async () => {
  const value = input.value.trim().replace(/\/+$/, "");
  try {
    new URL(value);
  } catch {
    status.style.color = "#cf222e";
    status.textContent = "Not a valid URL";
    return;
  }
  await chrome.storage.sync.set({ backendUrl: value });
  await chrome.storage.local.set({ accessToken: tokenInput.value.trim() });
  status.style.color = "#1a7f37";
  status.textContent = "Saved";
  setTimeout(() => (status.textContent = ""), 1500);
});
