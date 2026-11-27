(function () {
  "use strict";

  if (window.__aureliaInjected) return;
  window.__aureliaInjected = true;

  const STYLE_ID = "aurelia-capture-style";
  const ROOT_CLASS = "aurelia-root";
  const BADGE_CLASS = "aurelia-badge";
  const POPOVER_CLASS = "aurelia-popover";

  const D = window.AureliaMediaDetector;

  // Hosts whose <video> is a DRM stream or a live call rather than a file.
  const SKIP_HOSTS = [
    "meet.google.com", "zoom.us", "webex.com", "teams.microsoft.com",
    "twitch.tv", "netflix.com", "hulu.com", "disneyplus.com",
    "primevideo.com", "plex.tv",
  ];

  const STYLE = `
    .${ROOT_CLASS} {
      position: fixed;
      z-index: 2147483640;
      font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, Roboto, "Helvetica Neue", Arial, sans-serif;
      -webkit-font-smoothing: antialiased;
      color: #f1f5f9;
    }
    .${ROOT_CLASS} * { box-sizing: border-box; }

    .${BADGE_CLASS} {
      display: inline-flex; align-items: center; gap: 8px;
      height: 34px; padding: 0 14px;
      border: 1px solid rgba(56,189,248,0.35); border-radius: 999px;
      background: linear-gradient(135deg, #0088FF 0%, #38BDF8 100%);
      backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
      color: #fff; font-size: 13px; font-weight: 600; letter-spacing: 0.02em;
      cursor: pointer;
      box-shadow: 0 8px 24px rgba(0, 136, 255, 0.45);
      transition: background 150ms ease, transform 150ms ease, border-color 150ms ease;
      white-space: nowrap;
    }
    .${BADGE_CLASS}:hover { background: #38BDF8; border-color: #7dd3fc; transform: translateY(-1px); }
    .${BADGE_CLASS}:focus-visible { outline: 2px solid #7dd3fc; outline-offset: 2px; }
    .${BADGE_CLASS} svg { width: 15px; height: 15px; flex: none; }

    .${POPOVER_CLASS} {
      position: fixed;
      width: 420px; max-height: 640px;
      display: flex; flex-direction: column;
      background: #0f1117; color: #e2e8f0;
      border: 1px solid rgba(255,255,255,0.09); border-radius: 14px;
      box-shadow: 0 32px 96px rgba(0,0,0,0.62);
      overflow: hidden;
      animation: aurelia-pop 200ms cubic-bezier(0.16, 1, 0.3, 1);
    }
    @keyframes aurelia-pop {
      from { opacity: 0; transform: translateY(-8px) scale(0.96); }
      to   { opacity: 1; transform: none; }
    }

    /* ---------- Header / file info ---------- */
    .aurelia-info { padding: 20px 20px 16px; border-bottom: 1px solid rgba(255,255,255,0.06); }
    .aurelia-info-icon {
      flex: none; width: 44px; height: 44px; border-radius: 10px;
      background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
      display: grid; place-items: center;
      box-shadow: 0 4px 12px rgba(37, 99, 235, 0.35);
    }
    .aurelia-info-icon svg { width: 22px; height: 22px; fill: none; stroke: #fff; stroke-width: 2.5; }
    .aurelia-info-main { flex: 1; min-width: 0; }
    .aurelia-info-name {
      font-size: 15px; font-weight: 700; color: #fff; line-height: 1.35;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      margin-bottom: 4px;
    }
    .aurelia-info-meta {
      display: flex; gap: 14px; font-size: 12.5px; color: #94a3b8; line-height: 1.4;
    }
    .aurelia-info-meta span { white-space: nowrap; }

    /* ---------- Close ---------- */
    .aurelia-close {
      position: absolute; top: 12px; right: 12px;
      width: 30px; height: 30px; border: 0; border-radius: 8px;
      background: rgba(255,255,255,0.06); color: #94a3b8; font-size: 17px; line-height: 1;
      cursor: pointer; display: grid; place-items: center;
      transition: background 120ms ease, color 120ms ease;
    }
    .aurelia-close:hover { background: rgba(255,255,255,0.12); color: #fff; }

    /* ---------- Format list ---------- */
    .aurelia-body { overflow-y: auto; padding: 16px 20px; }
    .aurelia-empty { padding: 24px; font-size: 13.5px; color: #94a3b8; text-align: center; }
    .aurelia-empty[data-tone="error"] { color: #fca5a5; }

    .aurelia-row {
      display: flex; align-items: center; gap: 12px;
      width: 100%; padding: 11px 14px;
      border: 1px solid rgba(255,255,255,0.06); border-radius: 10px; background: transparent;
      color: #e2e8f0; font-size: 13.5px; cursor: pointer;
      transition: background 140ms ease, border-color 140ms ease, box-shadow 140ms ease;
    }
    .aurelia-row:hover { background: rgba(255,255,255,0.03); border-color: rgba(255,255,255,0.10); }
    .aurelia-row:focus-visible { outline: 2px solid #60a5fa; outline-offset: -2px; }
    .aurelia-row[aria-disabled="true"] { opacity: 0.5; cursor: default; }
    .aurelia-row[aria-selected="true"] {
      background: rgba(37, 99, 235, 0.08);
      border-color: #3b82f6;
      box-shadow: 0 0 0 1px rgba(37, 99, 235, 0.25) inset;
    }
    .aurelia-radio {
      flex: none; width: 20px; height: 20px; border: 2px solid rgba(255,255,255,0.20);
      border-radius: 50%; display: grid; place-items: center; flex-shrink: 0;
      transition: border-color 140ms ease, background 140ms ease;
    }
    .aurelia-row[aria-selected="true"] .aurelia-radio {
      border-color: #2563eb; background: #2563eb;
    }
    .aurelia-radio-inner {
      width: 8px; height: 8px; border-radius: 50%; background: #fff;
      opacity: 0; transform: scale(0.6);
      transition: opacity 140ms ease, transform 140ms ease;
    }
    .aurelia-row[aria-selected="true"] .aurelia-radio-inner {
      opacity: 1; transform: scale(1);
    }
    .aurelia-row-main { min-width: 0; flex: 1; }
    .aurelia-q { font-weight: 600; color: #f8fafc; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .aurelia-meta { margin-top: 2px; font-size: 11.5px; color: #64748b; line-height: 1.3; }
    .aurelia-size { flex: none; font-size: 12.5px; color: #94a3b8; font-variant-numeric: tabular-nums; white-space: nowrap; }
    .aurelia-chip {
      flex: none; font-size: 10px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
      padding: 2px 8px; border-radius: 4px;
    }
    .aurelia-row[aria-selected="true"] .aurelia-chip { background: #2563eb; color: #fff; }
    .aurelia-row:not([aria-selected="true"]) .aurelia-chip { background: rgba(255,255,255,0.06); color: #94a3b8; }

    /* ---------- Footer ---------- */
    .aurelia-footer {
      border-top: 1px solid rgba(255,255,255,0.06);
      padding: 16px 20px 20px;
      display: flex; flex-direction: column; gap: 10px;
    }
    .aurelia-save {
      font-size: 12px; color: #94a3b8; display: flex; align-items: center; gap: 6px;
    }
    .aurelia-save svg { width: 13px; height: 13px; flex-shrink: 0; }
    .aurelia-start {
      display: flex; align-items: center; justify-content: center; gap: 8px;
      width: 100%; padding: 12px 18px;
      border: 0; border-radius: 10px; background: #2563eb;
      color: #fff; font-size: 14.5px; font-weight: 700; letter-spacing: 0.01em;
      cursor: pointer;
      box-shadow: 0 6px 16px rgba(37, 99, 235, 0.4);
      transition: background 150ms ease, transform 150ms ease, box-shadow 150ms ease;
    }
    .aurelia-start:hover:not([disabled]) { background: #1d4ed8; box-shadow: 0 8px 20px rgba(37, 99, 235, 0.5); transform: translateY(-1px); }
    .aurelia-start:focus-visible { outline: 2px solid #60a5fa; outline-offset: 2px; }
    .aurelia-start:disabled { background: #334155; color: #94a3b8; box-shadow: none; cursor: default; transform: none; }
    .aurelia-hint { font-size: 11.5px; color: #64748b; text-align: center; line-height: 1.4; }
    .aurelia-spinner {
      width: 16px; height: 16px; border-radius: 50%;
      border: 2px solid rgba(255,255,255,0.18); border-top-color: #fff;
      animation: aurelia-spin 700ms linear infinite;
    }
    @keyframes aurelia-spin { to { transform: rotate(360deg); } }
  `;

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = STYLE;
    (document.head || document.documentElement).appendChild(style);
  }

  function shouldSkip() {
    const host = location.hostname;
    return SKIP_HOSTS.some((h) => host === h || host.endsWith("." + h));
  }

  function send(message) {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage(message, (response) => {
        if (chrome.runtime.lastError) {
          resolve({ ok: false, error: chrome.runtime.lastError.message || "Extension error" });
          return;
        }
        resolve(response || { ok: false, error: "No response from Aurelia" });
      });
    });
  }

  function formatBytes(bytes) {
    if (!bytes) return "";
    const units = ["B", "KB", "MB", "GB"];
    let value = bytes;
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
      value /= 1024;
      unit += 1;
    }
    return value.toFixed(value < 10 && unit > 0 ? 1 : 0) + " " + units[unit];
  }

  function formatDuration(seconds) {
    if (!seconds || seconds <= 0) return "";
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return mins + ":" + String(secs).padStart(2, "0");
  }

  function resolveLiveTarget(target) {
    const url = target.kind === "page"
      ? D.canonicalVideoUrl(location.href) || location.href
      : target.anchor && target.anchor.isConnected
        ? elementMediaUrl(target.anchor) || target.url
        : target.url;
    return { ...target, url, title: document.title || target.title };
  }

  const ICON_DOWNLOAD =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '<path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/></svg>';

  // ---------------------------------------------------------------------
  // Detection
  // ---------------------------------------------------------------------

  /** Every media element on the page, piercing open shadow roots. */
  function findMediaElements() {
    const found = [];
    const visit = (node) => {
      if (!node || found.length >= D.MAX_CANDIDATES) return;
      if (node.nodeType !== 1) return;
      const tag = node.tagName;
      if (tag === "VIDEO" || tag === "AUDIO") {
        found.push(node);
        if (found.length >= D.MAX_CANDIDATES) return;
      }
      if (node.shadowRoot) visit(node.shadowRoot);
      const children = node.children || [];
      for (let i = 0; i < children.length; i += 1) visit(children[i]);
    };
    visit(document.body || document.documentElement);
    return found;
  }

  /** Direct media file URLs linked from the page, best first. */
  function findDirectMedia() {
    if (!window.AureliaPageGrabber) return [];
    const urls = window.AureliaPageGrabber.collect(document, location.href) || [];
    return urls.filter((url) => D.isDirectMedia(url)).slice(0, D.MAX_CANDIDATES);
  }

  /** The media element's own source, if it is a real file rather than a blob. */
  function elementMediaUrl(element) {
    const sources = element.querySelectorAll ? element.querySelectorAll("source[src]") : [];
    for (let i = 0; i < sources.length; i += 1) {
      const src = sources[i].src || sources[i].getAttribute("src");
      if (src && !D.isOpaqueStream(src) && D.isDirectMedia(src)) return src;
    }
    const own = element.src || element.currentSrc;
    if (own && !D.isOpaqueStream(own) && D.isDirectMedia(own)) return own;
    return "";
  }

  // ---------------------------------------------------------------------
  // Badges
  // ---------------------------------------------------------------------

  // Badges live on the body and track their player with fixed positioning.
  // Appending into the player itself is far more fragile: complex players
  // rewrite their own DOM, and forcing a positioning context on them can
  // break the layout of the page.
  const anchors = [];
  let selectedChoice = null;
  let selectedUrl = null;

  function updateStartButton() {
    const start = document.querySelector(".aurelia-start");
    if (start) start.disabled = !selectedChoice;
  }

  function selectRow(row, choice, url) {
    const body = row.closest(".aurelia-body");
    if (body) {
      body.querySelectorAll(".aurelia-row").forEach((r) => {
        r.removeAttribute("aria-selected");
      });
    }
    row.setAttribute("aria-selected", "true");
    selectedChoice = choice;
    selectedUrl = url;
    updateStartButton();
  }

  function addStartButton(footer, target, entry) {
    const existing = footer.querySelector(".aurelia-start");
    if (existing) existing.remove();

    const start = document.createElement("button");
    start.className = "aurelia-start";
    start.type = "button";
    start.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" width="16" height="16"><path d="M5 3l14 9-14 9z"/></svg>Start download';
    start.disabled = true;

    start.addEventListener("click", (event) => {
      event.stopPropagation();
      if (!selectedChoice || !selectedUrl) return;
      if (entry.navigationHref !== location.href) {
        handleNavigation();
        return;
      }
      const liveTarget = resolveLiveTarget(target);
      if (liveTarget.url !== selectedUrl) {
        closeAll();
        return;
      }
      const requestId = Date.now();
      start.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" width="16" height="16"><circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3" fill="none" stroke-dasharray="10 15" stroke-dashoffset="25" /><circle cx="12" cy="12" r="3" fill="currentColor"/></svg>Starting…';
      start.disabled = true;
      send({
        type: "AURELIA_DOWNLOAD",
        url: liveTarget.url,
        requestId,
        format: selectedChoice.selector || "",
        convert_profile: selectedChoice.has_video ? "" : "mp3",
        convert_quality: selectedChoice.has_video ? "" : "192k",
      }).then(() => {
        closeAll();
      }).catch(() => {
        start.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" width="16" height="16"><path d="M5 3l14 9-14 9z"/></svg>Start download';
        start.disabled = false;
      });
    });

    footer.appendChild(start);

    const hint = document.createElement("div");
    hint.className = "aurelia-hint";
    hint.textContent = "Select a format, then press Start download.";
    footer.appendChild(hint);
  }

  function makeBadge(label, target) {
    const host = document.createElement("div");
    host.className = ROOT_CLASS;

    const button = document.createElement("button");
    button.className = BADGE_CLASS;
    button.type = "button";
    button.title = "Download with Aurelia";
    button.innerHTML = ICON_DOWNLOAD + "<span></span>";
    button.querySelector("span").textContent = label;
    host.appendChild(button);

    const popover = document.createElement("div");
    popover.className = POPOVER_CLASS;
    popover.setAttribute("role", "dialog");
    popover.hidden = true;
    host.appendChild(popover);

    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      togglePopover(host, popover, target);
    });

    const entry = {
      host,
      popover,
      anchor: target.anchor || null,
      open: false,
      requestId: null,
      navigationHref: "",
    };
    anchors.push(entry);

    document.documentElement.appendChild(host);
    positionAnchor(entry);
    return entry;
  }

  function positionAnchor(entry) {
    if (!entry.anchor || !entry.anchor.isConnected) {
      entry.host.style.display = "none";
      return;
    }
    const rect = entry.anchor.getBoundingClientRect();
    if (rect.width === 0 && rect.height === 0) {
      entry.host.style.display = "none";
      return;
    }
    entry.host.style.display = "";
    entry.host.style.left = Math.max(8, Math.round(rect.right - 132)) + "px";
    entry.host.style.top = Math.max(8, Math.round(rect.top + 8)) + "px";

    if (entry.open) {
      const popRect = entry.popover.getBoundingClientRect();
      let left = Math.max(8, Math.min(rect.left, window.innerWidth - popRect.width - 8));
      let top = rect.bottom + 8;
      if (top + popRect.height > window.innerHeight - 8) {
        top = Math.max(8, rect.top - popRect.height - 8);
      }
      entry.popover.style.left = left + "px";
      entry.popover.style.top = top + "px";
    }
  }

  function syncPositions() {
    anchors.forEach(positionAnchor);
  }

  let rafQueued = false;
  function scheduleSync() {
    if (rafQueued) return;
    rafQueued = true;
    requestAnimationFrame(() => {
      rafQueued = false;
      syncPositions();
    });
  }

  // ---------------------------------------------------------------------
  // Popover
  // ---------------------------------------------------------------------

  function closeAll(except) {
    anchors.forEach((entry) => {
      if (entry === except) return;
      entry.open = false;
      entry.requestId = null;
      entry.popover.hidden = true;
      entry.popover.textContent = "";
    });
    selectedChoice = null;
    selectedUrl = null;
  }

  function togglePopover(host, popover, target) {
    const entry = anchors.find((item) => item.host === host);
    if (entry && entry.open) {
      entry.open = false;
      popover.hidden = true;
      popover.textContent = "";
      return;
    }
    closeAll(entry);
    entry.open = true;
    entry.navigationHref = location.href;
    popover.hidden = false;
    popover.textContent = "";
    renderPopover(popover, resolveLiveTarget(target), entry);
    scheduleSync();
  }

  function renderPopover(popover, target, entry) {
    selectedChoice = null;
    selectedUrl = null;

    const info = document.createElement("div");
    info.className = "aurelia-info";

    const icon = document.createElement("div");
    icon.className = "aurelia-info-icon";
    icon.innerHTML = '<svg viewBox="0 0 24 24"><path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/></svg>';

    const infoMain = document.createElement("div");
    infoMain.className = "aurelia-info-main";

    const name = document.createElement("div");
    name.className = "aurelia-info-name";
    name.textContent = target.title || document.title || "Media";

    const meta = document.createElement("div");
    meta.className = "aurelia-info-meta";
    meta.innerHTML = '<span id="aurelia-info-size">—</span><span id="aurelia-info-type">—</span>';

    infoMain.appendChild(name);
    infoMain.appendChild(meta);

    const close = document.createElement("button");
    close.className = "aurelia-close";
    close.type = "button";
    close.textContent = "×";
    close.setAttribute("aria-label", "Close");
    close.addEventListener("click", (event) => {
      event.stopPropagation();
      closeAll();
    });

    info.appendChild(icon);
    info.appendChild(infoMain);
    info.appendChild(close);
    popover.appendChild(info);

    const body = document.createElement("div");
    body.className = "aurelia-body";
    const state = document.createElement("div");
    state.className = "aurelia-state";
    state.innerHTML = '<span class="aurelia-spinner"></span>';
    state.appendChild(document.createTextNode(" Reading available qualities…"));
    body.appendChild(state);
    popover.appendChild(body);

    const footer = document.createElement("div");
    footer.className = "aurelia-footer";

    const saveLine = document.createElement("div");
    saveLine.className = "aurelia-save";
    saveLine.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg><span id="aurelia-save-path">Downloads</span>';
    footer.appendChild(saveLine);

    popover.appendChild(footer);

    if (target.kind === "direct") {
      // A direct file needs no probe: hand it straight to Aurelia.
      state.remove();
      body.appendChild(buildRow({
        label: target.label || "File",
        meta: "Direct file",
        filesize: 0,
        selector: "",
        has_video: false,
      }, target.url));
      addStartButton(footer, target, entry);
      return;
    }

    const requestId = Date.now();
    const requestHref = location.href;
    entry.requestId = requestId;
    send({ type: "AURELIA_PROBE", url: target.url, requestId }).then((response) => {
      if (
        !entry.open ||
        entry.requestId !== requestId ||
        entry.navigationHref !== requestHref ||
        location.href !== requestHref ||
        (response && response.requestId !== undefined && response.requestId !== requestId)
      ) return;
      if (!response || !response.ok) {
        state.remove();
        const error = document.createElement("div");
        error.className = "aurelia-state";
        error.setAttribute("data-tone", "error");
        error.textContent = (response && response.error) || "Aurelia is not running.";
        body.appendChild(error);
        body.appendChild(buildRow({
          label: "Try automatic download",
          meta: "Aurelia will choose the best available format",
          filesize: 0,
          selector: "",
          has_video: false,
        }, target.url));
        addStartButton(footer, target, entry);
        return;
      }

      const data = response.data || {};
      const formats = data.formats || [];
      const video = formats.filter((f) => f.has_video);
      const audio = formats.filter((f) => !f.has_video);

      name.textContent = data.title || target.title || document.title || "Media";

      const sizeEl = document.getElementById("aurelia-info-size");
      if (sizeEl) sizeEl.textContent = "Size: —";

      const typeEl = document.getElementById("aurelia-info-type");
      if (typeEl) typeEl.textContent = audio.length && !video.length ? "Audio only" : "Video";

      state.remove();
      if (!formats.length) {
        const empty = document.createElement("div");
        empty.className = "aurelia-empty";
        empty.textContent = "No downloadable format was found.";
        body.appendChild(empty);
        addStartButton(footer, target, entry);
        return;
      }

      video.concat(audio).forEach((choice) => {
        body.appendChild(buildRow(choice, target.url));
      });
      addStartButton(footer, target, entry);
    });
  }

  function buildRow(choice, url) {
    const row = document.createElement("button");
    row.className = "aurelia-row";
    row.type = "button";

    const radio = document.createElement("div");
    radio.className = "aurelia-radio";
    const inner = document.createElement("div");
    inner.className = "aurelia-radio-inner";
    radio.appendChild(inner);

    const main = document.createElement("div");
    main.className = "aurelia-row-main";
    const label = document.createElement("div");
    label.className = "aurelia-q";
    label.textContent = choice.has_video ? (choice.label || "Best available") : "MP3 Audio";
    main.appendChild(label);
    if (choice.meta) {
      const meta = document.createElement("div");
      meta.className = "aurelia-meta";
      meta.textContent = choice.meta;
      main.appendChild(meta);
    }

    const size = document.createElement("div");
    size.className = "aurelia-size";
    size.textContent = formatBytes(choice.filesize);

    const chip = document.createElement("div");
    chip.className = "aurelia-chip";
    chip.textContent = choice.has_video ? "Video" : "Audio";

    row.appendChild(radio);
    row.appendChild(main);
    row.appendChild(size);
    row.appendChild(chip);

    row.addEventListener("click", (event) => {
      event.stopPropagation();
      if (row.getAttribute("aria-disabled") === "true") return;
      selectRow(row, choice, url);
    });

    return row;
  }

  // ---------------------------------------------------------------------
  // Wiring
  // ---------------------------------------------------------------------

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    if (!message) return false;
    if (message.type === "AURELIA_COUNT_MEDIA") {
      sendResponse({ count: anchors.filter((entry) => entry.host.isConnected).length });
      return false;
    }
    if (message.type !== "AURELIA_COLLECT_PAGE_LINKS") return false;
    const urls = window.AureliaPageGrabber
      ? window.AureliaPageGrabber.collect(document, location.href)
      : [];
    sendResponse({ urls });
    return false;
  });

  document.addEventListener("click", (event) => {
    if (event.target && event.target.closest && event.target.closest("." + ROOT_CLASS)) return;
    closeAll();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeAll();
  });

  window.addEventListener("scroll", scheduleSync, true);
  window.addEventListener("resize", scheduleSync);

  function attachPageBadge() {
    const direct = findDirectMedia();
    if (!direct.length) return;
    const pageTarget = D.chooseTarget(direct, location.href);
    const key = "aurelia-page-badge";
    if (document.querySelector("." + ROOT_CLASS + '[data-key="' + key + '"]')) return;
    const entry = makeBadge(pageTarget.label, {
      kind: pageTarget.kind,
      url: pageTarget.url,
      label: pageTarget.label,
      title: document.title || "Media on this page",
      anchor: document.documentElement,
    });
    entry.host.setAttribute("data-key", key);
    // Anchor the page-level badge to the viewport, not the document element.
    entry.anchor = null;
    entry.host.style.left = "16px";
    entry.host.style.top = "16px";
    entry.host.style.position = "fixed";
  }

  function attachToElement(element) {
    if (element.dataset.aureliaBadge) return;
    const rect = element.getBoundingClientRect();
    if (!D.isWorthOffering(element, rect.width, rect.height)) return;

    const directUrl = elementMediaUrl(element);
    const target = directUrl
      ? { kind: "direct", url: directUrl, label: D.describeDirect(directUrl), anchor: element }
      : { kind: "page", url: location.href, label: "Extracted quality", anchor: element };

    element.dataset.aureliaBadge = "1";
    makeBadge(target.kind === "direct" ? target.label : "Download with Aurelia", target);
  }

  function scan() {
    if (shouldSkip() || !D) return;
    ensureStyle();
    attachPageBadge();
    findMediaElements().forEach(attachToElement);
  }

  function resetNavigation() {
    closeAll();
    anchors.forEach((entry) => entry.host.remove());
    anchors.length = 0;
    document.querySelectorAll("[data-aurelia-badge]").forEach((element) => {
      delete element.dataset.aureliaBadge;
    });
    announcePageNavigation();
    scan();
  }

  function announcePageNavigation() {
    if (!chrome.runtime || !chrome.runtime.sendMessage) return;
    chrome.runtime.sendMessage(
      { type: "AURELIA_PAGE_NAVIGATION", url: location.href, title: document.title || "" },
      () => void chrome.runtime.lastError,
    );
  }

  const observeUrlChange = D.createUrlChangeObserver(location.href, resetNavigation);
  function handleNavigation() {
    observeUrlChange(location.href);
  }

  let scanQueued = false;
  const observer = new MutationObserver(() => {
    if (scanQueued) return;
    scanQueued = true;
    requestAnimationFrame(() => {
      scanQueued = false;
      scan();
    });
  });

  function start() {
    announcePageNavigation();
    scan();
    observer.observe(document.documentElement, { childList: true, subtree: true });
    window.addEventListener("yt-navigate-finish", handleNavigation);
    window.addEventListener("popstate", handleNavigation);
    window.setInterval(handleNavigation, 500);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start, { once: true });
  } else {
    start();
  }
})();