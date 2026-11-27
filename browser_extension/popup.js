const BRIDGE_ORIGIN = "http://127.0.0.1:8765";

async function fetchBridgeToken() {
  let response;
  try {
    response = await fetch(`${BRIDGE_ORIGIN}/token`, { method: "GET" });
  } catch (error) {
    throw new Error("Aurelia is not running. Start the app and try again.");
  }
  if (response.status === 403) {
    throw new Error("Aurelia rejected this page. Reload the extension.");
  }
  if (!response.ok) {
    throw new Error(`Aurelia returned ${response.status}`);
  }
  const data = await response.json();
  if (!data.token) throw new Error("Aurelia returned no token");
  return data.token;
}

function setStatus(state, text) {
  const dot = document.getElementById("dot");
  const label = document.getElementById("status-text");
  if (dot) dot.setAttribute("data-state", state);
  if (label) label.textContent = text;
}

async function syncCaptureState(enabled, captureEnabledAt) {
  try {
    const token = await fetchBridgeToken();
    await fetch(`${BRIDGE_ORIGIN}/capture/state`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Aurelia-Token": token },
      body: JSON.stringify({ enabled, capture_enabled_at: captureEnabledAt }),
    });
  } catch (_) {
    // Chrome state remains authoritative for the extension. The next toggle or
    // startup sync will retry the bridge watermark.
  }
}

function setEnabled(enabled) {
  chrome.storage.local.set({ enabled }, () => {
    const state = document.getElementById("state");
    const toggle = document.getElementById("toggle");
    const result = document.getElementById("result");
    if (state) state.textContent = enabled ? "Capture is enabled." : "Capture is disabled.";
    if (toggle) toggle.textContent = enabled ? "Disable capture" : "Enable capture";
    if (result && enabled) result.textContent = "Aurelia is ready for browser downloads.";
    setStatus(enabled ? "ready" : "off", enabled ? "Connected" : "Paused");
  });
}

/**
 * Ask the page how many players Aurelia has offered a badge for.
 *
 * Feature-detected: in environments without the scripting API (and in tests)
 * the count is simply not shown, rather than throwing.
 */
function refreshDetectedCount() {
  const box = document.getElementById("detected");
  const count = document.getElementById("detected-count");
  if (!box || !count) return;

  const run = (result) => {
    const value = Array.isArray(result) && result && result[0] ? result[0].result : null;
    const total = value && typeof value.count === "number" ? value.count : 0;
    count.textContent = String(total);
    box.hidden = total === 0;
  };

  if (chrome.scripting && chrome.scripting.executeScript) {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (chrome.runtime.lastError || !tabs || !tabs[0] || tabs[0].id == null) return;
      chrome.scripting.executeScript(
        { target: { tabId: tabs[0].id }, func: () => ({ count: document.querySelectorAll(".aurelia-badge").length }) },
        run
      );
    });
    return;
  }
  box.hidden = true;
}

function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (!value) return "Size unknown";
  const units = ["B", "KB", "MB", "GB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(size < 10 && unit > 0 ? 1 : 0)} ${units[unit]}`;
}

function renderMediaStreams(streams, tabId) {
  const section = document.getElementById("streams");
  const list = document.getElementById("stream-list");
  if (!section || !list) return;
  list.replaceChildren();
  section.hidden = !streams.length;

  streams.forEach((stream) => {
    const row = document.createElement("div");
    row.className = "stream-item";
    const info = document.createElement("div");
    info.className = "stream-info";
    const title = document.createElement("div");
    title.className = "stream-title";
    title.textContent = stream.pageTitle || stream.mimeType || "Media stream";
    const detail = document.createElement("div");
    detail.className = "stream-detail";
    detail.textContent = `${stream.mimeType || "Media"} · ${formatBytes(stream.size)}`;
    detail.title = stream.url;
    info.append(title, detail);

    const download = document.createElement("button");
    download.className = "stream-download";
    download.type = "button";
    download.textContent = "Download";
    download.addEventListener("click", () => {
      download.disabled = true;
      const requestHeaders = {};
      if (stream.referer) requestHeaders.referer = stream.referer;
      if (stream.origin) requestHeaders.origin = stream.origin;
      if (stream.userAgent) requestHeaders["user-agent"] = stream.userAgent;
      chrome.runtime.sendMessage(
        {
          type: "AURELIA_DOWNLOAD",
          url: stream.url,
          format: "",
          requestId: Date.now(),
          requestHeaders,
        },
        (response) => {
          if (chrome.runtime.lastError || !response || !response.ok) {
            download.disabled = false;
            const result = document.getElementById("result");
            if (result) {
              result.dataset.tone = "error";
              result.textContent = response?.error || "Could not queue this stream.";
            }
            return;
          }
          chrome.runtime.sendMessage(
            { type: "AURELIA_REMOVE_MEDIA_STREAM", tabId, streamId: stream.id },
            () => {},
          );
          row.remove();
          if (!list.children.length) section.hidden = true;
          const result = document.getElementById("result");
          if (result) {
            result.dataset.tone = "";
            result.textContent = "Media queued in Aurelia.";
          }
        },
      );
    });
    row.append(info, download);
    list.appendChild(row);
  });
}

function refreshMediaStreams() {
  if (!chrome.tabs || !chrome.tabs.query || !chrome.runtime || !chrome.runtime.sendMessage) return;
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (chrome.runtime.lastError || !tabs || !tabs[0] || tabs[0].id == null) return;
    const tabId = tabs[0].id;
    chrome.runtime.sendMessage({ type: "AURELIA_GET_MEDIA_STREAMS", tabId }, (response) => {
      if (chrome.runtime.lastError) return;
      renderMediaStreams(Array.isArray(response?.streams) ? response.streams : [], tabId);
    });
  });
}

chrome.storage.local.get({ enabled: false, capture_enabled_at: 0 }, (settings) => {
  const enabled = Boolean(settings.enabled);
  if (enabled && !settings.capture_enabled_at) {
    const watermark = Date.now() / 1000;
    chrome.storage.local.set({ capture_enabled_at: watermark }, () => {
      setEnabled(true);
      syncCaptureState(true, watermark);
    });
  } else {
    setEnabled(enabled);
    syncCaptureState(enabled, enabled ? Number(settings.capture_enabled_at) : 0);
  }
  refreshDetectedCount();
  refreshMediaStreams();
});

document.getElementById("grab-page")?.addEventListener("click", () => {
  const state = document.getElementById("state");
  if (state) state.textContent = "Scanning page links…";

  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (chrome.runtime.lastError || !tabs || !tabs[0] || !tabs[0].id) {
      if (state) state.textContent = "Could not inspect the active tab.";
      return;
    }

    chrome.tabs.sendMessage(
      tabs[0].id,
      { type: "AURELIA_COLLECT_PAGE_LINKS" },
      (pageResult) => {
        if (chrome.runtime.lastError) {
          if (state) state.textContent = "This page does not allow extension access.";
          return;
        }
        const urls = pageResult && Array.isArray(pageResult.urls) ? pageResult.urls : [];
        if (!urls.length) {
          if (state) state.textContent = "No downloadable HTTP(S) links found.";
          return;
        }

        chrome.runtime.sendMessage({ type: "AURELIA_BATCH_CAPTURE", urls }, (result) => {
          if (chrome.runtime.lastError) {
            if (state) state.textContent = "Could not reach Aurelia.";
            return;
          }
          if (!result || !result.ok) {
            if (state) state.textContent = result?.error || "Aurelia rejected the links.";
            return;
          }
          const count = Number(result.data?.count) || urls.length;
          if (state) state.textContent = `Queued ${count} link(s) in Aurelia.`;
        });
      }
    );
  });
});

document.getElementById("toggle")?.addEventListener("click", () => {
  chrome.storage.local.get({ enabled: false, capture_enabled_at: 0 }, async (settings) => {
    if (settings.enabled) {
      chrome.storage.local.set({ enabled: false, capture_enabled_at: 0 }, () => {
        setEnabled(false);
        syncCaptureState(false, 0);
      });
      return;
    }

    const state = document.getElementById("state");
    try {
      const token = await fetchBridgeToken();
      const watermark = Date.now() / 1000;
      chrome.storage.local.set(
        { enabled: true, capture_enabled_at: watermark, token },
        () => {
          setEnabled(true);
          syncCaptureState(true, watermark);
        },
      );
    } catch (error) {
      setStatus("error", "Offline");
      if (state) {
        state.textContent = error && error.message ? error.message : "Could not reach Aurelia.";
      }
    }
  });
});

// Floating-grabber toggle (persisted; the content script reads it on next scan).
document.getElementById("toggle-grabber")?.addEventListener("click", () => {
  const button = document.getElementById("toggle-grabber");
  chrome.storage.local.get({ grabber_enabled: true }, (settings) => {
    const next = !settings.grabber_enabled;
    chrome.storage.local.set({ grabber_enabled: next }, () => {
      if (button) {
        button.setAttribute("aria-pressed", String(next));
        button.textContent = next ? "On" : "Off";
      }
    });
  });
});

// Launch / focus the desktop app via the background service worker.
document.getElementById("launch-app")?.addEventListener("click", () => {
  const state = document.getElementById("state");
  if (!chrome.runtime || !chrome.runtime.sendMessage) return;
  chrome.runtime.sendMessage({ type: "AURELIA_OPEN_APP" }, (response) => {
    if (chrome.runtime.lastError) return;
    if (state) {
      state.textContent =
        response && response.ok ? "Opening Aurelia…" : (response?.error || "Aurelia is not running.");
    }
  });
});
