(function () {
  "use strict";

  if (window.__aureliaInjected) return;
  window.__aureliaInjected = true;

  const STYLE_ID = "aurelia-capture-style";
  const ROOT_CLASS = "aurelia-root";
  const BADGE_CLASS = "aurelia-badge";
  const DROPDOWN_CLASS = "aurelia-dropdown";

  const D = window.AureliaMediaDetector;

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

    .${DROPDOWN_CLASS} {
      position: fixed;
      width: 340px; max-height: 520px;
      display: flex; flex-direction: column;
      background: #0B1220; color: #e2e8f0;
      border: 1px solid rgba(0, 136, 255, 0.35); border-radius: 12px;
      box-shadow: 0 32px 96px rgba(0,0,0,0.7);
      overflow: hidden;
      animation: aurelia-pop 180ms cubic-bezier(0.16, 1, 0.3, 1);
    }
    @keyframes aurelia-pop {
      from { opacity: 0; transform: translateY(-6px) scale(0.97); }
      to   { opacity: 1; transform: none; }
    }

    .aurelia-info { padding: 14px 16px 10px; border-bottom: 1px solid rgba(0, 136, 255, 0.15); }
    .aurelia-info-icon {
      flex: none; width: 36px; height: 36px; border-radius: 9px;
      background: linear-gradient(135deg, #0088FF 0%, #0066CC 100%);
      display: grid; place-items: center;
      box-shadow: 0 4px 12px rgba(0, 136, 255, 0.35);
    }
    .aurelia-info-icon svg { width: 18px; height: 18px; fill: none; stroke: #fff; stroke-width: 2.5; }
    .aurelia-info-main { flex: 1; min-width: 0; }
    .aurelia-info-name {
      font-size: 13px; font-weight: 700; color: #fff; line-height: 1.35;
      overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
      margin-bottom: 3px;
    }
    .aurelia-info-meta {
      display: flex; gap: 10px; font-size: 11px; color: #64748b; line-height: 1.4;
    }
    .aurelia-info-meta span { white-space: nowrap; }

    .aurelia-close {
      position: absolute; top: 8px; right: 8px;
      width: 26px; height: 26px; border: 0; border-radius: 7px;
      background: rgba(255,255,255,0.06); color: #94a3b8; font-size: 15px; line-height: 1;
      cursor: pointer; display: grid; place-items: center;
      transition: background 120ms ease, color 120ms ease;
    }
    .aurelia-close:hover { background: rgba(255,255,255,0.12); color: #fff; }

    .aurelia-body { overflow-y: auto; padding: 8px 10px 12px; }
    .aurelia-empty { padding: 16px; font-size: 12px; color: #64748b; text-align: center; }
    .aurelia-empty[data-tone="error"] { color: #fca5a5; }

    .aurelia-format-row {
      display: flex; align-items: center; gap: 10px;
      width: 100%; padding: 10px 12px;
      border: 1px solid rgba(255,255,255,0.05); border-radius: 8px; background: transparent;
      color: #e2e8f0; font-size: 12.5px; cursor: pointer;
      transition: background 100ms ease, border-color 100ms ease;
    }
    .aurelia-format-row:hover {
      background: rgba(0, 136, 255, 0.12);
      border-color: rgba(0, 136, 255, 0.25);
    }
    .aurelia-format-row:focus-visible { outline: 2px solid #0088FF; outline-offset: -2px; }
    .aurelia-format-row[aria-disabled="true"] { opacity: 0.4; cursor: default; }

    .aurelia-format-main { min-width: 0; flex: 1; }
    .aurelia-format-label { font-weight: 600; color: #f8fafc; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .aurelia-format-meta { margin-top: 1px; font-size: 10.5px; color: #64748b; line-height: 1.3; }
    .aurelia-format-size { flex: none; font-size: 11.5px; color: #94a3b8; font-variant-numeric: tabular-nums; white-space: nowrap; }

    .aurelia-format-chip {
      flex: none; font-size: 8.5px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase;
      padding: 1px 6px; border-radius: 3px;
      background: rgba(0, 136, 255, 0.15); color: #0088FF;
    }

    .aurelia-state {
      display: flex; align-items: center; gap: 8px;
      padding: 12px; color: #64748b; font-size: 12px;
    }
    .aurelia-state[data-tone="error"] { color: #fca5a5; }
    .aurelia-spinner {
      width: 14px; height: 14px; border-radius: 50%;
      border: 2px solid rgba(255,255,255,0.15); border-top-color: #0088FF;
      animation: aurelia-spin 650ms linear infinite;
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
    if (!bytes || bytes < 50 * 1024) return "";
    const units = ["B", "KB", "MB", "GB"];
    let value = bytes;
    let unit = 0;
    while (value >= 1024 && unit < units.length - 1) {
      value /= 1024;
      unit += 1;
    }
    return value.toFixed(value < 10 && unit > 0 ? 1 : 0) + " " + units[unit];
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

  const anchors = [];

  const probeCache = new Map();

  function closeAll() {
    anchors.forEach((entry) => {
      entry.open = false;
      entry.dropdown.hidden = true;
      entry.dropdown.textContent = "";
    });
  }

  function makeBadge(label, target) {
    const host = document.createElement("div");
    host.className = ROOT_CLASS;

    const button = document.createElement("button");
    button.className = BADGE_CLASS;
    button.type = "button";
    button.title = "Download with Aurelia";
    button.innerHTML = ICON_DOWNLOAD + "<span>Download with Aurelia</span>";
    host.appendChild(button);

    const dropdown = document.createElement("div");
    dropdown.className = DROPDOWN_CLASS;
    dropdown.setAttribute("role", "menu");
    dropdown.hidden = true;
    host.appendChild(dropdown);

    const entry = {
      host,
      dropdown,
      anchor: target.anchor || null,
      target,
      open: false,
      requestId: null,
      navigationHref: "",
      probePromise: null,
    };
    anchors.push(entry);

    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      toggleDropdown(host, dropdown, target);
    });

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
      const dropRect = entry.dropdown.getBoundingClientRect();
      let left = Math.max(8, Math.min(rect.left, window.innerWidth - dropRect.width - 8));
      let top = rect.bottom + 8;
      if (top + dropRect.height > window.innerHeight - 8) {
        top = Math.max(8, rect.top - dropRect.height - 8);
      }
      entry.dropdown.style.left = left + "px";
      entry.dropdown.style.top = top + "px";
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

  function toggleDropdown(host, dropdown, target) {
    const entry = anchors.find((item) => item.host === host);
    if (entry && entry.open) {
      entry.open = false;
      dropdown.hidden = true;
      dropdown.textContent = "";
      return;
    }
    closeAll();
    entry.open = true;
    entry.navigationHref = location.href;
    dropdown.hidden = false;
    dropdown.textContent = "";
    renderDropdown(dropdown, resolveLiveTarget(target), entry);
    scheduleSync();
  }

  function renderDropdown(dropdown, target, entry) {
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
    dropdown.appendChild(info);

    const body = document.createElement("div");
    body.className = "aurelia-body";
    const state = document.createElement("div");
    state.className = "aurelia-state";
    state.innerHTML = '<span class="aurelia-spinner"></span>';
    state.appendChild(document.createTextNode(" Reading qualities…"));
    body.appendChild(state);
    dropdown.appendChild(body);

    // Direct file: no probe needed, open dialog immediately with auto format
    if (target.kind === "direct") {
      state.remove();
      const row = buildFormatRow({
        label: target.label || "File",
        meta: "Direct file",
        filesize: 0,
        selector: "",
        has_video: false,
        ext: "",
      }, target.url);
      row.addEventListener("click", () => {
        openDownloadDialog(target.url, target.title, {
          label: target.label || "File",
          meta: "Direct file",
          filesize: 0,
          selector: "",
          has_video: false,
          ext: "",
        });
      });
      body.appendChild(row);
      return;
    }

    // Probe qualities - use cache for instant re-open on the same video.
    const cacheKey = target.url;
    if (probeCache.has(cacheKey)) {
      populateFormats(dropdown, body, state, target, probeCache.get(cacheKey));
      return;
    }

    if (entry.probePromise) {
      entry.probePromise.then((data) => {
        if (!entry.open || entry.navigationHref !== location.href) return;
        probeCache.set(cacheKey, data);
        populateFormats(dropdown, body, state, target, data);
      });
      return;
    }

    const requestId = Date.now();
    entry.requestId = requestId;
    entry.probePromise = send({ type: "AURELIA_PROBE", url: target.url, requestId })
      .then((response) => {
        if (
          !entry.open ||
          entry.requestId !== requestId ||
          entry.navigationHref !== location.href ||
          location.href !== entry.navigationHref ||
          (response && response.requestId !== undefined && response.requestId !== requestId)
        ) return response;
        if (!response || !response.ok) {
          state.remove();
          const error = document.createElement("div");
          error.className = "aurelia-state";
          error.setAttribute("data-tone", "error");
          error.textContent = (response && response.error) || "Aurelia is not running.";
          body.appendChild(error);
          // Fallback: direct download row
          const row = buildFormatRow({
            label: "Try automatic download",
            meta: "Aurelia will choose the best available format",
            filesize: 0,
            selector: "",
            has_video: false,
            ext: "",
          }, target.url);
          row.addEventListener("click", () => {
            openDownloadDialog(target.url, target.title, {
              label: "Try automatic download",
              meta: "Aurelia will choose the best available format",
              filesize: 0,
              selector: "",
              has_video: false,
              ext: "",
            });
          });
          body.appendChild(row);
          return response;
        }
        const data = response.data || {};
        probeCache.set(cacheKey, data);
        populateFormats(dropdown, body, state, target, data);
        return response;
      })
      .catch((err) => {
        state.remove();
        const error = document.createElement("div");
        error.className = "aurelia-state";
        error.setAttribute("data-tone", "error");
        error.textContent = err.message || "Aurelia is not running.";
        body.appendChild(error);
      });
  }

  function populateFormats(dropdown, body, state, target, data) {
    state.remove();

    const formats = data.formats || [];
    const video = formats.filter((f) => f.has_video);
    const audio = formats.filter((f) => !f.has_video);

    const nameEl = dropdown.querySelector(".aurelia-info-name");
    if (nameEl) {
      nameEl.textContent = data.title || target.title || document.title || "Media";
    }

    const sizeEl = dropdown.querySelector("#aurelia-info-size");
    if (sizeEl) sizeEl.textContent = "Size: —";

    const typeEl = dropdown.querySelector("#aurelia-info-type");
    if (typeEl) typeEl.textContent = audio.length && !video.length ? "Audio only" : "Video";

    if (!formats.length) {
      const empty = document.createElement("div");
      empty.className = "aurelia-empty";
      empty.textContent = "No downloadable format was found.";
      body.appendChild(empty);
      return;
    }

    video.concat(audio).forEach((choice) => {
      const row = buildFormatRow(choice, target.url);
      row.addEventListener("click", () => {
        openDownloadDialog(target.url, data.title || target.title, choice);
      });
      body.appendChild(row);
    });
  }

  function buildFormatRow(choice, url) {
    const row = document.createElement("button");
    row.className = "aurelia-format-row";
    row.type = "button";
    row.setAttribute("role", "menuitem");
    row.setAttribute("tabindex", "0");

    const main = document.createElement("div");
    main.className = "aurelia-format-main";
    const label = document.createElement("div");
    label.className = "aurelia-format-label";
    label.textContent = choice.label || (choice.has_video ? "Best available" : "MP3 Audio");
    main.appendChild(label);
    if (choice.meta) {
      const meta = document.createElement("div");
      meta.className = "aurelia-format-meta";
      meta.textContent = choice.meta;
      main.appendChild(meta);
    }

    const size = document.createElement("div");
    size.className = "aurelia-format-size";
    size.textContent = formatBytes(choice.filesize);

    const chip = document.createElement("div");
    chip.className = "aurelia-format-chip";
    chip.textContent = choice.has_video ? "VIDEO" : "AUDIO";

    row.appendChild(main);
    row.appendChild(size);
    row.appendChild(chip);

    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        row.click();
      }
    });

    return row;
  }

  function openDownloadDialog(url, title, choice) {
    closeAll();
    send({
      type: "AURELIA_OPEN_DOWNLOAD_DIALOG",
      url,
      title,
      format_id: choice.selector || "",
      ext: choice.ext || "",
      resolution: choice.height ? `${choice.height}p` : "",
      quality_label: choice.label || "",
      estimated_size: choice.filesize || 0,
      has_video: choice.has_video || false,
    }).catch(() => {
      // Desktop app may not be running
    });
  }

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
    entry.anchor = null;
    entry.host.style.left = "16px";
    entry.host.style.top = "16px";
    entry.host.style.position = "fixed";
  }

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

  function findDirectMedia() {
    if (!window.AureliaPageGrabber) return [];
    const urls = window.AureliaPageGrabber.collect(document, location.href) || [];
    return urls.filter((url) => D.isDirectMedia(url)).slice(0, D.MAX_CANDIDATES);
  }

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
    probeCache.clear();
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