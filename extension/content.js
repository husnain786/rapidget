// RapidGet - floating "Download this video" button on top of videos.
(() => {
  if (window.__rapidgetLoaded) return;
  window.__rapidgetLoaded = true;

  let enabled = true;
  let capture = true;
  const alive = () => { try { return !!chrome.runtime.id; } catch (e) { return false; } };
  try {
    chrome.storage.local.get({ overlay: true, capture: true }, (s) => { enabled = s.overlay; capture = s.capture; });
    chrome.storage.onChanged.addListener((c) => {
      if (c.overlay) { enabled = c.overlay.newValue; if (!enabled) hide(); }
      if (c.capture) capture = c.capture.newValue;
    });
  } catch (e) { /* extension reloaded */ }

  // Magnet links go to RapidGet; if the app can't take them, the browser's own handler runs.
  document.addEventListener("click", (e) => {
    if (!capture || e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey) return;
    const a = e.target.closest && e.target.closest('a[href^="magnet:" i]');
    if (!a || !alive()) return;
    e.preventDefault();
    e.stopPropagation();
    const href = a.href;
    try {
      chrome.runtime.sendMessage({ type: "torrent", url: href }, (res) => {
        if (chrome.runtime.lastError || !res || !res.ok) window.location.href = href;
      });
    } catch (err) {
      window.location.href = href;
    }
  }, true);
  const host = document.createElement("div");
  host.style.cssText = "all:initial;position:fixed;z-index:2147483647;top:0;left:0;display:none;";
  const root = host.attachShadow({ mode: "closed" });
  // Built with DOM calls (no innerHTML): sites like YouTube enforce Trusted Types.
  const style = document.createElement("style");
  style.textContent = `
      button{all:unset;display:flex;align-items:center;gap:6px;box-sizing:border-box;
        font:600 13px/1 system-ui,-apple-system,"Segoe UI",Ubuntu,sans-serif;color:#fff;
        background:rgba(28,113,216,.94);padding:8px 12px 8px 10px;border-radius:9px;cursor:pointer;
        box-shadow:0 2px 12px rgba(0,0,0,.4);user-select:none;white-space:nowrap;
        transition:background .15s,transform .1s;opacity:.96}
      button:hover{background:#1a5fb4;opacity:1}
      button:active{transform:scale(.97)}
      button.ok{background:#26a269} button.err{background:#c01c28}
      svg{width:16px;height:16px;flex:none}
      .x{margin-left:4px;opacity:.7;font-weight:400;padding:0 2px}
      .x:hover{opacity:1}
      .grip{opacity:.6;cursor:grab;font-size:11px;letter-spacing:-2px;margin-right:2px}
      button.dragging{cursor:grabbing;opacity:.85;transform:scale(1.03)}`;
  const btn = document.createElement("button");
  btn.title = "Download with RapidGet";
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  const path = document.createElementNS(NS, "path");
  path.setAttribute("fill", "currentColor");
  path.setAttribute("d", "M7 1h2v7.6l2.6-2.6 1.4 1.4L8 12.4 3 7.4 4.4 6 7 8.6zM2 13h12v2H2z");
  svg.appendChild(path);
  const label = document.createElement("span");
  label.className = "t";
  label.textContent = "Download this video";
  const closeX = document.createElement("span");
  closeX.className = "x";
  closeX.title = "Hide";
  closeX.textContent = "✕";
  const grip = document.createElement("span");
  grip.className = "grip";
  grip.title = "Drag to move";
  grip.textContent = "⋮⋮";
  btn.title = "Click to download · drag to move";
  btn.append(grip, svg, label, closeX);
  root.append(style, btn);

  let current = null;
  let hideTimer = null;
  let overButton = false;
  let dismissed = new WeakSet();
  let busy = false;
  let dragging = false;
  let suppressClick = false;

  function mount() {
    const parent = document.fullscreenElement || document.body || document.documentElement;
    if (host.parentNode !== parent) parent.appendChild(host);
  }

  function pageUrlFor(v) {
    const h = location.hostname;
    if (/(^|\.)(youtube\.com|youtube-nocookie\.com)$/.test(h)) {
      // ignore hover previews on the home/search pages
      return /^\/(watch|shorts|live|embed)/.test(location.pathname) ? location.href : null;
    }
    const a = v.closest && v.closest("a[href]");
    if (a && /^https?:/.test(a.href) && a.href !== location.href) return a.href;
    return location.href;
  }

  // The visible box of a video. Some players (YouTube) move the <video>
  // element around inside their own container, so use the player box there.
  function boxOf(v) {
    const player = v.closest && v.closest(".html5-video-player, .video-js, .jwplayer, .plyr");
    const r = (player || v).getBoundingClientRect();
    return r.width >= 50 && r.height >= 50 ? r : v.getBoundingClientRect();
  }

  function videoAt(x, y) {
    let best = null, bestArea = 0;
    for (const v of document.querySelectorAll("video")) {
      const r = boxOf(v);
      if (r.width < 200 || r.height < 110) continue;
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) {
        const area = r.width * r.height;
        if (area > bestArea) { best = v; bestArea = area; }
      }
    }
    return best;
  }

  // Offset from the video's top-right corner (user can drag to change it).
  let offset = { right: 12, top: 12 };
  try {
    chrome.storage.local.get({ btnOffset: null }, (s) => { if (s.btnOffset) offset = s.btnOffset; });
    chrome.storage.onChanged.addListener((c) => {
      if (c.btnOffset) { offset = c.btnOffset.newValue || { right: 12, top: 12 }; place(); }
    });
  } catch (e) { /* extension reloaded */ }

  const PAD = 4;
  const clamp = (v, lo, hi) => Math.min(Math.max(v, lo), Math.max(lo, hi));

  // Keep the button fully inside the video (and on screen).
  function clampToVideo(left, top, r) {
    const bw = btn.offsetWidth || 190, bh = btn.offsetHeight || 32;
    const minTop = Math.max(r.top + PAD, PAD);
    const maxTop = Math.min(r.bottom - bh - PAD, window.innerHeight - bh - PAD);
    return {
      left: clamp(left, r.left + PAD, r.right - bw - PAD),
      top: clamp(top, minTop, maxTop),
    };
  }

  function place() {
    if (!current || dragging) return;
    const r = boxOf(current);
    if (r.width === 0 || r.bottom < 40 || r.top > window.innerHeight - 40) return hide();
    const bw = btn.offsetWidth || 190;
    const p = clampToVideo(r.right - bw - offset.right, r.top + offset.top, r);
    host.style.top = `${Math.round(p.top)}px`;
    host.style.left = `${Math.round(p.left)}px`;
  }

  function show(v) {
    clearTimeout(hideTimer);
    if (current !== v && !busy) { label.textContent = "Download this video"; btn.className = ""; }
    current = v;
    mount();
    host.style.display = "block";
    place();
  }

  function hide() {
    host.style.display = "none";
    current = null;
  }

  function scheduleHide() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => { if (!overButton) hide(); }, 1200);
  }

  function flash(cls, text) {
    btn.className = cls;
    label.textContent = text;
    setTimeout(() => {
      busy = false;
      btn.className = "";
      label.textContent = "Download this video";
    }, 2500);
  }
  let lx = 0, ly = 0, raf = 0;
  function check() {
    raf = 0;
    if (!enabled || !alive()) return;
    const v = videoAt(lx, ly);
    if (v && !dismissed.has(v) && pageUrlFor(v)) show(v);
    else if (current && !overButton) scheduleHide();
  }
  const onMove = (e) => {
    lx = e.clientX; ly = e.clientY;
    if (!raf) raf = requestAnimationFrame(check);
  };
  // window + capture runs before the page's own handlers can stop the event
  window.addEventListener("mousemove", onMove, { passive: true, capture: true });
  window.addEventListener("pointermove", onMove, { passive: true, capture: true });
  window.addEventListener("scroll", () => place(), { passive: true, capture: true });
  window.addEventListener("resize", () => place(), { passive: true });
  document.addEventListener("fullscreenchange", () => { if (current) { mount(); place(); } });

  btn.addEventListener("mouseenter", () => { overButton = true; clearTimeout(hideTimer); });
  btn.addEventListener("mouseleave", () => { overButton = false; scheduleHide(); });

  closeX.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation();
    if (current) dismissed.add(current);
    hide();
  }, true);
  let drag = null;
  function onDragMove(e) {
    if (!drag || !current) return;
    if (!dragging && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 5) return;
    if (!dragging) { dragging = true; btn.classList.add("dragging"); }
    e.preventDefault();
    const r = boxOf(current);
    const p = clampToVideo(e.clientX - drag.ox, e.clientY - drag.oy, r);
    host.style.left = `${Math.round(p.left)}px`;
    host.style.top = `${Math.round(p.top)}px`;
  }
  function onDragEnd() {
    window.removeEventListener("pointermove", onDragMove, true);
    window.removeEventListener("pointerup", onDragEnd, true);
    window.removeEventListener("pointercancel", onDragEnd, true);
    if (dragging && current) {
      const r = boxOf(current);
      const hr = host.getBoundingClientRect();
      offset = { right: Math.round(r.right - hr.right), top: Math.round(hr.top - r.top) };
      try { chrome.storage.local.set({ btnOffset: offset }); } catch (err) { /* ignore */ }
      suppressClick = true;           // the click that ends a drag shouldn't download
      setTimeout(() => { suppressClick = false; }, 50);
    }
    dragging = false;
    drag = null;
    btn.classList.remove("dragging");
  }
  btn.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || !current) return;
    const hr = host.getBoundingClientRect();
    drag = { sx: e.clientX, sy: e.clientY, ox: e.clientX - hr.left, oy: e.clientY - hr.top };
    window.addEventListener("pointermove", onDragMove, true);
    window.addEventListener("pointerup", onDragEnd, true);
    window.addEventListener("pointercancel", onDragEnd, true);
  }, true);

  btn.addEventListener("click", (e) => {
    e.preventDefault(); e.stopPropagation();
    if (suppressClick) { suppressClick = false; return; }
    const v = current;
    if (!v || busy) return;
    if (!alive()) return flash("err", "Reload this page");
    busy = true;
    label.textContent = "Opening…";
    const src = v.currentSrc || v.src || "";
    try {
      chrome.runtime.sendMessage({
        type: "video",
        pageUrl: pageUrlFor(v),
        src: /^https?:/.test(src) ? src : "",
        title: document.title,
      }, (res) => {
        if (chrome.runtime.lastError || !res) return flash("err", "Extension error");
        if (res.ok) flash("ok", "Opened in RapidGet ✓");
        else flash("err", res.reason === "not-running" ? "Start RapidGet first" : "Failed to send");
      });
    } catch (err) {
      flash("err", "Reload this page");
    }
  }, true);

  // stop the click from reaching the page/player underneath
  for (const t of ["mousedown", "mouseup", "pointerdown", "pointerup", "dblclick"]) {
    btn.addEventListener(t, (e) => e.stopPropagation(), true);
  }

})();
