const $ = (id) => document.getElementById(id);

chrome.runtime.sendMessage({ type: "status" }, (res) => {
  const app = res && res.app;
  $("dot").classList.toggle("on", !!app);
  $("status").textContent = app ? `App running · v${app.version}` : "App not running";
  $("grab").disabled = !app;
  $("hint").textContent = app
    ? (app.capture ? "" : "Download capture is turned off in the app's Preferences.")
    : "Open RapidGet from your app menu (or enable “Start at login” in its Preferences).";
  const s = (res && res.settings) || { capture: true, overlay: true };
  $("capture").checked = s.capture;
  $("overlay").checked = s.overlay;
});

$("capture").addEventListener("change", (e) => chrome.storage.local.set({ capture: e.target.checked }));
$("overlay").addEventListener("change", (e) => chrome.storage.local.set({ overlay: e.target.checked }));

$("reset").addEventListener("click", () => {
  chrome.storage.local.remove("btnOffset");
  $("hint").textContent = "Button moved back to the top-right corner.";
});

$("grab").addEventListener("click", async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) return;
  chrome.runtime.sendMessage({ type: "video", pageUrl: tab.url, src: "", title: tab.title }, (res) => {
    $("hint").textContent = res && res.ok ? "Opened in RapidGet." : "Couldn't reach RapidGet.";
    if (res && res.ok) setTimeout(() => window.close(), 900);
  });
});
