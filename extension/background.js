// RapidGet extension - background service worker.
const APP = "http://127.0.0.1:47865";
const HDR = { "X-RapidGet": "1", "Content-Type": "application/json" };

// Files smaller than this stay in the browser (icons, tiny JSON, etc.)
const MIN_CAPTURE_BYTES = 0; // size is often unknown at start, so capture everything

async function getSettings() {
  const s = await chrome.storage.local.get({ capture: true, overlay: true });
  return s;
}

async function ping() {
  try {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), 800);
    const r = await fetch(APP + "/ping", { headers: HDR, signal: ctl.signal });
    clearTimeout(t);
    if (!r.ok) return null;
    return await r.json();
  } catch (e) {
    return null;
  }
}

async function cookieHeader(url) {
  try {
    const list = await chrome.cookies.getAll({ url });
    return list.map((c) => `${c.name}=${c.value}`).join("; ");
  } catch (e) {
    return "";
  }
}

async function post(path, body) {
  try {
    const r = await fetch(APP + path, { method: "POST", headers: HDR, body: JSON.stringify(body) });
    return r.ok;
  } catch (e) {
    return false;
  }
}

async function sendDownload(url, referrer, filename) {
  return post("/download", {
    url,
    referrer: referrer || "",
    filename: filename || "",
    cookies: await cookieHeader(url),
    userAgent: navigator.userAgent,
  });
}

async function sendTorrent(url, referrer) {
  return post("/torrent", { url, referrer: referrer || "", cookies: /^https?:/i.test(url) ? await cookieHeader(url) : "",
                            userAgent: navigator.userAgent });
}

function isTorrentDownload(item) {
  return item.mime === "application/x-bittorrent" || /\.torrent([?#]|$)/i.test(item.finalUrl || item.url) ||
    /\.torrent$/i.test(item.filename || "");
}

async function sendVideo(pageUrl, src, title, referrer) {
  return post("/video", { pageUrl, src: src || "", title: title || "", referrer: referrer || "",
                          userAgent: navigator.userAgent, ext: 2 });
}

function notify(title, message) {
  chrome.notifications.create({ type: "basic", iconUrl: "icons/128.png", title, message });
}
// URLs we deliberately let the browser download (fallback when the app is off).
const passThrough = new Set();

chrome.downloads.onCreated.addListener(async (item) => {
  const url = item.finalUrl || item.url;
  if (!/^https?:/i.test(url) || passThrough.has(url)) return;
  if (item.state !== "in_progress") return;
  const { capture } = await getSettings();
  if (!capture) return;
  if (MIN_CAPTURE_BYTES && item.totalBytes > 0 && item.totalBytes < MIN_CAPTURE_BYTES) return;
  const app = await ping();
  if (!app || !app.capture) return;
  if (isTorrentDownload(item) && !app.torrents) return;
  try {
    await chrome.downloads.cancel(item.id);
    await chrome.downloads.erase({ id: item.id });
  } catch (e) {
    return; // already finished - leave it alone
  }
  const ok = await sendDownload(url, item.referrer, item.filename);
  if (!ok) {
    // app vanished between ping and send: give it back to the browser
    passThrough.add(url);
    chrome.downloads.download({ url });
  }
});
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: "rg-link", title: "Download with RapidGet", contexts: ["link"] });
    chrome.contextMenus.create({ id: "rg-media", title: "Download with RapidGet",
                                 contexts: ["video", "audio", "image"] });
    chrome.contextMenus.create({ id: "rg-page", title: "Download video from this page (RapidGet)",
                                 contexts: ["page", "frame"] });
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (!(await ping())) {
    notify("RapidGet is not running", "Open RapidGet from your app menu and try again.");
    return;
  }
  const pageUrl = info.frameUrl || info.pageUrl || (tab && tab.url);
  if (info.menuItemId === "rg-link") {
    if (/^magnet:/i.test(info.linkUrl || "")) await sendTorrent(info.linkUrl, pageUrl);
    else await sendDownload(info.linkUrl, pageUrl);
  } else if (info.menuItemId === "rg-media") {
    if (info.mediaType === "video" || info.mediaType === "audio") {
      const src = /^https?:/.test(info.srcUrl || "") ? info.srcUrl : "";
      await sendVideo(pageUrl, src, tab && tab.title, pageUrl);
    } else {
      await sendDownload(info.srcUrl, pageUrl);
    }
  } else if (info.menuItemId === "rg-page") {
    await sendVideo(pageUrl, "", tab && tab.title, pageUrl);
  }
});
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    if (msg.type === "video") {
      if (!(await ping())) return reply({ ok: false, reason: "not-running" });
      const ok = await sendVideo(msg.pageUrl, msg.src, msg.title, sender.tab && sender.tab.url);
      reply({ ok });
    } else if (msg.type === "torrent") {
      const app = await ping();
      if (!app || !app.capture || !app.torrents) return reply({ ok: false });
      reply({ ok: await sendTorrent(msg.url, sender.tab && sender.tab.url) });
    } else if (msg.type === "status") {
      reply({ app: await ping(), settings: await getSettings() });
    } else if (msg.type === "settings") {
      const s = await getSettings();
      reply(s);
    }
  })();
  return true; // async reply
});
