const BRIDGE_ORIGIN = "http://127.0.0.1:8765";
const pendingStreamIds = new Set();
let captureEnabledState = null;
let grabberEnabledState = null;
let lastAnnouncedSettingsState = "";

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

function updateState(text) {
  const state = document.getElementById("state");
  if (state) state.textContent = text;
}

function setResult(text, tone = "") {
  const result = document.getElementById("result");
  if (result) {
    result.textContent = text;
    result.dataset.tone = tone;
  }
  updateState(text);
}

function setGrabberEnabled(enabled) {
  const button = document.getElementById("toggle-grabber");
  if (!button) return;
  grabberEnabledState = Boolean(enabled);
  button.disabled = false;
  button.setAttribute("aria-pressed", String(enabled));
  button.setAttribute("aria-busy", "false");
  button.setAttribute("aria-disabled", "false");
  button.removeAttribute("aria-describedby");
  const state = document.getElementById("grabber-state");
  if (state) {
    state.textContent = enabled ? "On" : "Off";
    state.setAttribute("aria-hidden", "true");
  }
}

function announceSettingsState() {
  if (captureEnabledState === null || grabberEnabledState === null) return;
  const message = `Auto-Capture Downloads is ${captureEnabledState ? "on" : "off"}; `
    + `Floating Video Grabber is ${grabberEnabledState ? "on" : "off"}.`;
  if (message === lastAnnouncedSettingsState) return;
  lastAnnouncedSettingsState = message;
  updateState(message);
}

function setToggleUnavailable(id, label) {
  const button = document.getElementById(id);
  if (!button) return;
  button.disabled = true;
  button.removeAttribute("aria-pressed");
  button.setAttribute("aria-busy", "false");
  button.setAttribute("aria-disabled", "true");
  if (id === "toggle") captureEnabledState = null;
  else grabberEnabledState = null;
  const state = document.getElementById(id === "toggle" ? "toggle-state" : "grabber-state");
  if (state) {
    state.textContent = "Unavailable";
  }
}

function refreshBridgeStatus() {
  if (!chrome.runtime || !chrome.runtime.sendMessage) {
    setStatus("error", "Offline");
    return;
  }
  chrome.runtime.sendMessage({ type: "AURELIA_STATUS" }, (response) => {
    const connected = !chrome.runtime.lastError && Boolean(response && response.ok);
    setStatus(connected ? "ready" : "error", connected ? "Connected" : "Offline");
  });
}

async function syncCaptureState(enabled, captureEnabledAt) {
  try {
    const token = await fetchBridgeToken();
    const response = await fetch(`${BRIDGE_ORIGIN}/capture/state`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Aurelia-Token": token },
      body: JSON.stringify({ enabled, capture_enabled_at: captureEnabledAt }),
    });
    return response.ok;
  } catch (_) {
    // Chrome state remains authoritative for the extension. The next toggle or
    // startup sync will retry the bridge watermark.
    return false;
  }
}

function setEnabled(enabled) {
  const toggle = document.getElementById("toggle");
  captureEnabledState = Boolean(enabled);
  if (toggle) {
    toggle.disabled = false;
    toggle.setAttribute("aria-pressed", String(enabled));
    toggle.setAttribute("aria-busy", "false");
    toggle.setAttribute("aria-disabled", "false");
    toggle.removeAttribute("aria-describedby");
  }
  const state = document.getElementById("toggle-state");
  if (state) {
    state.textContent = enabled ? "On" : "Off";
    state.setAttribute("aria-hidden", "true");
  }
}

/**
 * Ask the page how many players Aurelia has offered a badge for.
 *
 * Feature-detected: pages without an accessible content script simply hide
 * the count rather than throwing.
 */
function refreshDetectedCount() {
  const box = document.getElementById("detected");
  const count = document.getElementById("detected-count");
  if (!box || !count) return;

  const run = (result) => {
    const total = result && typeof result.count === "number" ? result.count : 0;
    count.textContent = String(total);
    box.hidden = total === 0;
  };

  if (chrome.tabs && chrome.tabs.sendMessage) {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (chrome.runtime.lastError || !tabs || !tabs[0] || tabs[0].id == null) return;
      chrome.tabs.sendMessage(
        tabs[0].id,
        { type: "AURELIA_COUNT_MEDIA" },
        { frameId: 0 },
        (result) => {
          if (chrome.runtime.lastError) {
            box.hidden = true;
            return;
          }
          run(result);
        },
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

let renderedStreamUrls = new Set();
const queuedStreamUrls = new Set();
let mediaRefreshSequence = 0;

function renderMediaStreams(streams, tabId, announceChanges = false) {
  const section = document.getElementById("streams");
  const list = document.getElementById("stream-list");
  if (!section || !list) return;
  const incomingStreamUrls = new Set(streams.map((stream) => stream.url));
  const newStreamCount = streams.filter(
    (stream) => !renderedStreamUrls.has(stream.url) && !queuedStreamUrls.has(stream.url),
  ).length;
  const removedStreamCount = [...renderedStreamUrls].filter(
    (url) => !incomingStreamUrls.has(url) && !queuedStreamUrls.has(url),
  ).length;
  for (const url of queuedStreamUrls) {
    if (!incomingStreamUrls.has(url)) queuedStreamUrls.delete(url);
  }
  streams = streams.filter((stream) => !queuedStreamUrls.has(stream.url));
  const nextStreamUrls = new Set(streams.map((stream) => stream.url));
  renderedStreamUrls = nextStreamUrls;
  const focusedId = document.activeElement && document.activeElement.dataset
    ? document.activeElement.dataset.streamId
    : "";
  const previousButtons = Array.from(list.querySelectorAll(".stream-download"));
  const focusedIndex = previousButtons.findIndex((button) => button.dataset.streamId === focusedId);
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
    const streamId = String(stream.id);
    const isPending = pendingStreamIds.has(streamId);
    download.textContent = isPending ? "Queueing…" : "Download";
    download.dataset.streamId = streamId;
    download.setAttribute("aria-disabled", String(isPending));
    download.setAttribute(
      "aria-label",
      `${isPending ? "Queueing…" : "Download"} ${title.textContent}`,
    );
    download.addEventListener("click", () => {
      if (pendingStreamIds.has(streamId)) return;
      const restoreFocus = document.activeElement === download;
      const buttonsBeforeQueue = Array.from(list.querySelectorAll(".stream-download"));
      const queueIndex = buttonsBeforeQueue.indexOf(download);
      pendingStreamIds.add(streamId);
      download.setAttribute("aria-disabled", "true");
      download.textContent = "Queueing…";
      download.setAttribute("aria-label", `Queueing… ${title.textContent}`);
      updateState(`Queueing ${title.textContent}…`);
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
          const shouldRestoreFocus = restoreFocus
            && document.activeElement?.dataset?.streamId === streamId;
          if (chrome.runtime.lastError || !response || !response.ok) {
            pendingStreamIds.delete(streamId);
            const currentButton = Array.from(list.querySelectorAll(".stream-download"))
              .find((button) => button.dataset.streamId === streamId);
            if (currentButton) {
              currentButton.setAttribute("aria-disabled", "false");
              currentButton.textContent = "Download";
              currentButton.setAttribute("aria-label", `Download ${title.textContent}`);
              if (shouldRestoreFocus) currentButton.focus();
            } else if (shouldRestoreFocus) {
              document.getElementById("grab-page")?.focus();
            }
            setResult(response?.error || "Could not queue this stream.", "error");
            return;
          }
          pendingStreamIds.delete(streamId);
          queuedStreamUrls.add(stream.url);
          chrome.runtime.sendMessage(
            { type: "AURELIA_REMOVE_MEDIA_STREAM", tabId, streamId: stream.id },
            () => {
              void chrome.runtime.lastError;
            },
          );
          const currentButton = Array.from(list.querySelectorAll(".stream-download"))
            .find((button) => button.dataset.streamId === streamId);
          (currentButton?.parentNode || row).remove();
          section.hidden = !list.children.length;
          const remainingButtons = Array.from(list.querySelectorAll(".stream-download"));
          const focusTarget = remainingButtons[Math.min(queueIndex, remainingButtons.length - 1)]
            || document.getElementById("grab-page");
          if (shouldRestoreFocus && focusTarget) focusTarget.focus();
          setResult("Media queued in Aurelia.");
        },
      );
    });
    row.append(info, download);
    list.appendChild(row);
  });

  if (focusedId) {
    const currentButtons = Array.from(list.querySelectorAll(".stream-download"));
    const focusTarget = currentButtons.find((button) => button.dataset.streamId === focusedId)
      || currentButtons[Math.min(Math.max(focusedIndex, 0), currentButtons.length - 1)]
      || document.getElementById("grab-page");
    if (focusTarget) focusTarget.focus();
  }
  if (announceChanges && (newStreamCount > 0 || removedStreamCount > 0)) {
    const changes = [];
    if (newStreamCount > 0) {
      changes.push(`Detected ${newStreamCount} new media stream${newStreamCount === 1 ? "" : "s"}`);
    }
    if (removedStreamCount > 0) {
      changes.push(`${removedStreamCount} stream${removedStreamCount === 1 ? "" : "s"} removed`);
    }
    updateState(`${changes.join("; ")}.`);
  }
}

function refreshMediaStreams(announceChanges = false) {
  if (!chrome.tabs || !chrome.tabs.query || !chrome.runtime || !chrome.runtime.sendMessage) return;
  const requestSequence = ++mediaRefreshSequence;
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (chrome.runtime.lastError || !tabs || !tabs[0] || tabs[0].id == null) return;
    if (requestSequence !== mediaRefreshSequence) return;
    const tabId = tabs[0].id;
    chrome.runtime.sendMessage({ type: "AURELIA_GET_MEDIA_STREAMS", tabId }, (response) => {
      if (chrome.runtime.lastError) return;
      if (requestSequence !== mediaRefreshSequence) return;
      renderMediaStreams(
        Array.isArray(response?.streams) ? response.streams : [],
        tabId,
        announceChanges,
      );
    });
  });
}

chrome.storage.local.get(
  { enabled: false, capture_enabled_at: 0, grabber_enabled: true },
  (settings) => {
    if (chrome.runtime?.lastError) {
      setToggleUnavailable("toggle", "Auto-Capture Downloads");
      setToggleUnavailable("toggle-grabber", "Floating Video Grabber");
      updateState(
        "Auto-Capture Downloads unavailable; Floating Video Grabber unavailable. "
          + "Could not load extension settings.",
      );
      refreshBridgeStatus();
      refreshDetectedCount();
      refreshMediaStreams();
      return;
    }
    const enabled = Boolean(settings.enabled);
    setGrabberEnabled(Boolean(settings.grabber_enabled));
    setEnabled(enabled);
    announceSettingsState();
    if (enabled && !settings.capture_enabled_at) {
      const watermark = Date.now() / 1000;
      chrome.storage.local.set({ capture_enabled_at: watermark }, () => {
        if (chrome.runtime.lastError) {
          updateState("Could not save capture settings.");
          return;
        }
        void syncCaptureState(true, watermark).then(refreshBridgeStatus);
      });
    } else {
      void syncCaptureState(enabled, enabled ? Number(settings.capture_enabled_at) : 0)
        .then(refreshBridgeStatus);
    }
    refreshBridgeStatus();
    refreshDetectedCount();
    refreshMediaStreams();
  },
);

chrome.storage.onChanged?.addListener((changes, area) => {
  if (area === "local" && (changes.enabled || changes.grabber_enabled)) {
    chrome.storage.local.get({ enabled: false, grabber_enabled: true }, (settings) => {
      if (chrome.runtime.lastError) {
        setToggleUnavailable("toggle", "Auto-Capture Downloads");
        setToggleUnavailable("toggle-grabber", "Floating Video Grabber");
        updateState(
          "Auto-Capture Downloads unavailable; Floating Video Grabber unavailable. "
            + "Could not reload extension settings.",
        );
        return;
      }
      setEnabled(Boolean(settings.enabled));
      setGrabberEnabled(Boolean(settings.grabber_enabled));
      announceSettingsState();
    });
  }
  if ((area === "local" || area === "session")
    && Object.keys(changes).some((key) => key.startsWith("media_streams_"))) {
    refreshMediaStreams(true);
  }
});

document.getElementById("grab-page")?.addEventListener("click", () => {
  const state = document.getElementById("state");
  if (state) state.textContent = "Scanning page links…";

  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (chrome.runtime.lastError || !tabs || !tabs[0] || tabs[0].id == null) {
      if (state) state.textContent = "Could not inspect the active tab.";
      return;
    }

    chrome.tabs.sendMessage(
      tabs[0].id,
      { type: "AURELIA_COLLECT_PAGE_LINKS" },
      (pageResult) => {
        if (chrome.runtime.lastError) {
          updateState("This page does not allow extension access.");
          return;
        }
        const urls = pageResult && Array.isArray(pageResult.urls) ? pageResult.urls : [];
        if (!urls.length) {
          updateState("No downloadable HTTP(S) links found.");
          return;
        }

        chrome.runtime.sendMessage({ type: "AURELIA_BATCH_CAPTURE", urls }, (result) => {
          if (chrome.runtime.lastError) {
            updateState("Could not reach Aurelia.");
            return;
          }
          if (!result || !result.ok) {
            updateState(result?.error || "Aurelia rejected the links.");
            return;
          }
          const count = Number(result.data?.count) || urls.length;
          updateState(`Queued ${count} link(s) in Aurelia.`);
        });
      }
    );
  });
});

document.getElementById("toggle")?.addEventListener("click", () => {
  if (captureEnabledState === null) return;
  chrome.storage.local.get({ enabled: false, capture_enabled_at: 0 }, async (settings) => {
    if (chrome.runtime.lastError) {
      updateState("Could not read capture settings.");
      return;
    }
    if (settings.enabled) {
      if (captureEnabledState === null) return;
      chrome.storage.local.set({ enabled: false, capture_enabled_at: 0 }, () => {
        if (chrome.runtime.lastError) {
          updateState("Could not save capture settings.");
          return;
        }
        setEnabled(false);
        announceSettingsState();
        void syncCaptureState(false, 0).then(refreshBridgeStatus);
      });
      return;
    }

    const state = document.getElementById("state");
    try {
      const token = await fetchBridgeToken();
      if (captureEnabledState === null) return;
      const watermark = Date.now() / 1000;
      chrome.storage.local.set(
        { enabled: true, capture_enabled_at: watermark, token },
        () => {
          if (chrome.runtime.lastError) {
            updateState("Could not save capture settings.");
            return;
          }
          setEnabled(true);
          announceSettingsState();
          void syncCaptureState(true, watermark).then(refreshBridgeStatus);
        },
      );
    } catch (error) {
      setStatus("error", "Offline");
      updateState(error && error.message ? error.message : "Could not reach Aurelia.");
    }
  });
});

// Floating-grabber toggle (persisted; the content script reads it on next scan).
document.getElementById("toggle-grabber")?.addEventListener("click", () => {
  if (grabberEnabledState === null) return;
  chrome.storage.local.get({ grabber_enabled: true }, (settings) => {
    if (chrome.runtime.lastError) {
      updateState("Could not read Floating Video Grabber settings.");
      return;
    }
    if (grabberEnabledState === null) return;
    const next = !settings.grabber_enabled;
    chrome.storage.local.set({ grabber_enabled: next }, () => {
      if (chrome.runtime.lastError) {
        updateState("Could not save Floating Video Grabber settings.");
        return;
      }
      setGrabberEnabled(next);
      announceSettingsState();
    });
  });
});

// Launch / focus the desktop app via the background service worker.
document.getElementById("launch-app")?.addEventListener("click", () => {
  if (!chrome.runtime || !chrome.runtime.sendMessage) return;
  chrome.runtime.sendMessage({ type: "AURELIA_OPEN_APP" }, (response) => {
    if (chrome.runtime.lastError) {
      updateState("Could not contact the extension background service.");
      return;
    }
    updateState(response && response.ok
      ? "Opening Aurelia…"
      : (response?.error || "Aurelia is not running."));
  });
});
