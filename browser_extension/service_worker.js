const BRIDGE_ORIGIN = "http://127.0.0.1:8765";
const MEDIA_STREAMS_KEY = "media_streams_";
const MAX_MEDIA_STREAMS_PER_TAB = 30;
const MEDIA_URL_PATTERN = /\.(?:m3u8|mpd|mp4|webm|mkv|flv|mov|mp3|m4a)(?:[?#]|$)/i;
const PLAYLIST_PATTERN = /\.(?:m3u8|mpd)(?:[?#]|$)/i;
const SAFE_REQUEST_HEADERS = new Set(["referer", "origin", "user-agent"]);
const mediaStorage = chrome.storage.session || chrome.storage.local;
const pendingMediaRequests = new Map();
const tabPages = new Map();
let captureEnabled = false;

chrome.storage.local.get({ enabled: false }, (settings) => {
  captureEnabled = Boolean(settings.enabled);
});
if (chrome.storage.onChanged && chrome.storage.onChanged.addListener) {
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && changes.enabled) {
      captureEnabled = Boolean(changes.enabled.newValue);
      if (!captureEnabled) clearAllMediaStreams();
    }
  });
}

function safePageUrl(rawUrl) {
  if (!rawUrl) return "";
  try {
    const url = new URL(rawUrl);
    return `${url.origin}${url.pathname}`;
  } catch (_) {
    return "";
  }
}

function pageIdentityUrl(rawUrl) {
  if (!rawUrl) return "";
  try {
    const url = new URL(rawUrl);
    url.hash = "";
    return url.href;
  } catch (_) {
    return "";
  }
}

function requestContext(headers) {
  const result = {};
  for (const header of headers || []) {
    const name = String(header.name || "").toLowerCase();
    if (!SAFE_REQUEST_HEADERS.has(name) || typeof header.value !== "string") continue;
    result[name] = name === "referer" ? safePageUrl(header.value) : header.value;
  }
  return result;
}

function headerValue(headers, name) {
  const header = (headers || []).find((item) => String(item.name || "").toLowerCase() === name);
  return header ? String(header.value || "") : "";
}

function getStoredMediaStreams(tabId) {
  const key = `${MEDIA_STREAMS_KEY}${tabId}`;
  return new Promise((resolve) => {
    mediaStorage.get({ [key]: [] }, (stored) => {
      if (chrome.runtime.lastError || !stored) {
        resolve([]);
        return;
      }
      resolve(Array.isArray(stored[key]) ? stored[key] : []);
    });
  });
}

function clearMediaStreams(tabId) {
  if (!Number.isInteger(tabId) || tabId < 0) return;
  for (const [requestId, candidate] of pendingMediaRequests) {
    if (candidate.tabId === tabId) pendingMediaRequests.delete(requestId);
  }
  const key = `${MEDIA_STREAMS_KEY}${tabId}`;
  mediaStorage.remove(key, () => {
    void chrome.runtime.lastError;
  });
  setStreamBadge(tabId, "");
}

function clearAllMediaStreams() {
  pendingMediaRequests.clear();
  tabPages.clear();
  setBadge("");
  if (chrome.tabs && chrome.tabs.query) {
    chrome.tabs.query({}, (tabs) => {
      if (chrome.runtime.lastError) {
        void chrome.runtime.lastError;
        return;
      }
      for (const tab of tabs || []) {
        if (Number.isInteger(tab.id) && tab.id >= 0) setStreamBadge(tab.id, "");
      }
    });
  }
  mediaStorage.get(null, (stored) => {
    if (chrome.runtime.lastError) {
      void chrome.runtime.lastError;
      return;
    }
    const keys = Object.keys(stored || {}).filter((key) => key.startsWith(MEDIA_STREAMS_KEY));
    if (keys.length) {
      mediaStorage.remove(keys, () => {
        void chrome.runtime.lastError;
      });
    }
  });
}

async function saveMediaStream(candidate, mimeType, size) {
  const tabPage = tabPages.get(candidate.tabId) || {};
  const stream = {
    id: candidate.requestId,
    url: candidate.url,
    pageUrl: tabPage.pageUrl || candidate.pageUrl,
    pageTitle: tabPage.title || "",
    referer: candidate.headers.referer || "",
    origin: candidate.headers.origin || "",
    userAgent: candidate.headers["user-agent"] || "",
    mimeType,
    size,
  };
  const streams = await getStoredMediaStreams(candidate.tabId);
  const existingIndex = streams.findIndex((entry) => entry.url === stream.url);
  if (existingIndex >= 0) streams.splice(existingIndex, 1);
  streams.unshift(stream);
  streams.length = Math.min(streams.length, MAX_MEDIA_STREAMS_PER_TAB);
  const key = `${MEDIA_STREAMS_KEY}${candidate.tabId}`;
  await new Promise((resolve, reject) => mediaStorage.set({ [key]: streams }, () => {
    const error = chrome.runtime.lastError;
    if (error) reject(new Error(error.message));
    else resolve();
  }));
  setStreamBadge(candidate.tabId, String(streams.length));
}

function onMediaRequest(details) {
  if (!captureEnabled || details.tabId < 0) return;
  if (!MEDIA_URL_PATTERN.test(details.url) && !["media", "xmlhttprequest"].includes(details.type)) {
    return;
  }
  pendingMediaRequests.set(details.requestId, {
    requestId: details.requestId,
    tabId: details.tabId,
    url: details.url,
    pageUrl: safePageUrl(details.documentUrl || details.initiator || ""),
    headers: requestContext(details.requestHeaders),
  });
}

function onMediaResponse(details) {
  const candidate = pendingMediaRequests.get(details.requestId);
  pendingMediaRequests.delete(details.requestId);
  if (!candidate || !captureEnabled) return;

  const mimeType = headerValue(details.responseHeaders, "content-type")
    .split(";", 1)[0]
    .trim()
    .toLowerCase();
  const isPlaylist = PLAYLIST_PATTERN.test(candidate.url);
  const isMediaMime = /^(video|audio)\//.test(mimeType)
    || ["application/x-mpegurl", "application/vnd.apple.mpegurl", "application/dash+xml"].includes(mimeType);
  if (!isPlaylist && !MEDIA_URL_PATTERN.test(candidate.url) && !isMediaMime) return;
  if (mimeType === "video/mp2t") return;

  const rawSize = headerValue(details.responseHeaders, "content-length");
  const size = Number.parseInt(rawSize, 10) || 0;
  if (!isPlaylist && size > 0 && size < 100 * 1024) return;
  void saveMediaStream(candidate, mimeType, size).catch((error) => {
    console.warn("Aurelia could not store a detected media stream.", error);
  });
}

if (chrome.webRequest && chrome.webRequest.onBeforeSendHeaders) {
  chrome.webRequest.onBeforeSendHeaders.addListener(
    onMediaRequest,
    { urls: ["<all_urls>"] },
    ["requestHeaders"],
  );
  chrome.webRequest.onHeadersReceived.addListener(
    onMediaResponse,
    { urls: ["<all_urls>"] },
    ["responseHeaders"],
  );
  chrome.webRequest.onCompleted.addListener(
    (details) => pendingMediaRequests.delete(details.requestId),
    { urls: ["<all_urls>"] },
  );
  chrome.webRequest.onErrorOccurred.addListener(
    (details) => pendingMediaRequests.delete(details.requestId),
    { urls: ["<all_urls>"] },
  );
}

if (chrome.tabs && chrome.tabs.onUpdated) {
  chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    if (!changeInfo.url) return;
    tabPages.set(tabId, {
      url: pageIdentityUrl(changeInfo.url),
      pageUrl: safePageUrl(changeInfo.url),
      title: tab.title || "",
    });
    clearMediaStreams(tabId);
  });
}
if (chrome.tabs && chrome.tabs.onRemoved) {
  chrome.tabs.onRemoved.addListener((tabId) => {
    tabPages.delete(tabId);
    clearMediaStreams(tabId);
  });
}

function openOnboarding() {
  chrome.tabs.create({ url: chrome.runtime.getURL("onboarding.html") });
}

chrome.runtime.onInstalled.addListener((details) => {
  if (details && details.reason === "install") openOnboarding();
  chrome.storage.local.get({ enabled: false, capture_enabled_at: 0 }, (settings) => {
    if (!settings.enabled) {
      return;
    }
    const watermark = Date.now() / 1000;
    chrome.storage.local.set({ capture_enabled_at: watermark });
    bridgeRequest("/capture/state", {
      enabled: true,
      capture_enabled_at: watermark,
    }).catch(() => {});
  });
});
chrome.runtime.onStartup.addListener(() => {
  chrome.storage.local.get({ enabled: false, capture_enabled_at: 0 }, (settings) => {
    if (!settings.enabled) {
      return;
    }
    if (!settings.capture_enabled_at) {
      const watermark = Date.now() / 1000;
      chrome.storage.local.set({ capture_enabled_at: watermark });
      bridgeRequest("/capture/state", {
        enabled: true,
        capture_enabled_at: watermark,
      }).catch(() => {});
      return;
    }
    bridgeRequest("/capture/state", {
      enabled: true,
      capture_enabled_at: Number(settings.capture_enabled_at),
    }).catch(() => {});
  });
});

/**
 * Read the shared secret, fetching it when it is missing or known to be stale.
 *
 * @param {boolean} force Ignore the cached copy and ask the bridge for a new one.
 */
async function getToken(force = false) {
  if (!force) {
    const stored = await chrome.storage.local.get({ token: "" });
    if (stored.token) return stored.token;
  }
  let response;
  try {
    response = await fetch(`${BRIDGE_ORIGIN}/token`, { method: "GET" });
  } catch (_) {
    throw new Error("Cannot reach Aurelia. Start the app and try again.");
  }
  if (!response.ok) throw new Error("Aurelia is not running");
  const data = await response.json();
  if (!data.token) throw new Error("Aurelia returned no token");
  await chrome.storage.local.set({ token: data.token });
  return data.token;
}

/**
 * POST to the bridge, refreshing the token once if the secret was rotated.
 *
 * @returns {Promise<object|null>} the response body, or null when the bridge
 *   rejected the token twice.
 */
async function bridgeRequest(path, body) {
  const send = async (token) => {
    let response;
    try {
      response = await fetch(`${BRIDGE_ORIGIN}${path}`, {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-Aurelia-Token": token },
        body: JSON.stringify(body),
      });
    } catch (_) {
      throw new Error("Cannot reach Aurelia. Start the app and try again.");
    }

    if (response.status === 403) return null;
    if (!response.ok) {
      let detail = `Aurelia returned ${response.status}`;
      try {
        const data = await response.json();
        if (data && data.error) detail = data.error;
      } catch (_) {
        /* keep the status-code message */
      }
      throw new Error(detail);
    }
    return response.json();
  };

  let data = await send(await getToken());
  if (data === null) {
    // The service restarted and minted a new secret. Refresh and retry instead
    // of stranding the download until the user reloads the extension by hand:
    // an Aurelia running in the background is expected to survive restarts.
    await chrome.storage.local.remove("token");
    try {
      data = await send(await getToken(true));
    } catch (_) {
      data = null;
    }
    if (data === null) {
      await chrome.storage.local.remove("token");
      throw new Error("Session expired. Open the Aurelia extension again.");
    }
  }
  return data;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (!message || typeof message.type !== "string") return false;

  if (message.type === "AURELIA_PAGE_NAVIGATION") {
    const tabId = _sender && _sender.tab ? _sender.tab.id : -1;
    if (Number.isInteger(tabId) && tabId >= 0) {
      const url = pageIdentityUrl(message.url || "");
      const current = tabPages.get(tabId);
      if (!current || current.url !== url) clearMediaStreams(tabId);
      tabPages.set(tabId, {
        url,
        pageUrl: safePageUrl(message.url || ""),
        title: String(message.title || ""),
      });
    }
    sendResponse({ ok: true });
    return false;
  }

  if (message.type === "AURELIA_GET_MEDIA_STREAMS") {
    const tabId = Number(message.tabId);
    getStoredMediaStreams(tabId).then((streams) => sendResponse({ streams }));
    return true;
  }

  if (message.type === "AURELIA_REMOVE_MEDIA_STREAM") {
    const tabId = Number(message.tabId);
    const key = `${MEDIA_STREAMS_KEY}${tabId}`;
    getStoredMediaStreams(tabId).then((streams) => {
      const remaining = streams.filter((stream) => stream.id !== message.streamId);
      mediaStorage.set({ [key]: remaining }, () => {
        const error = chrome.runtime.lastError;
        if (error) {
          sendResponse({ ok: false, error: "Could not remove the media stream." });
          return;
        }
        setStreamBadge(tabId, remaining.length ? String(remaining.length) : "");
        sendResponse({ ok: true, count: remaining.length });
      });
    });
    return true;
  }

  if (message.type === "AURELIA_CLEAR_MEDIA_STREAMS") {
    clearMediaStreams(Number(message.tabId));
    sendResponse({ ok: true });
    return false;
  }

  if (message.type === "AURELIA_PROBE") {
    const requestId = message.requestId ?? Date.now();
    bridgeRequest("/formats", { url: message.url, requestId })
      .then((data) => {
        if (data.requestId !== undefined && data.requestId !== requestId) {
          sendResponse({ ok: false, requestId, error: "Stale format response" });
          return;
        }
        sendResponse({ ok: true, requestId, data });
      })
      .catch((error) => sendResponse({ ok: false, requestId, error: error.message }));
    return true; // keep the message channel open for the async response
  }

  if (message.type === "AURELIA_DOWNLOAD") {
    const requestId = message.requestId ?? Date.now();
    const body = { url: message.url, format: message.format, requestId };
    const requestHeaders = {};
    for (const name of SAFE_REQUEST_HEADERS) {
      const value = message.requestHeaders && message.requestHeaders[name];
      if (typeof value === "string" && value) requestHeaders[name] = value;
    }
    if (Object.keys(requestHeaders).length) body.request_headers = requestHeaders;
    if (message.convert_profile) body.convert_profile = message.convert_profile;
    if (message.convert_quality) body.convert_quality = message.convert_quality;
    bridgeRequest("/capture", body)
      .then((data) => sendResponse({ ok: true, requestId, data }))
      .catch((error) => sendResponse({ ok: false, requestId, error: error.message }));
    return true;
  }

  if (message.type === "AURELIA_BATCH_CAPTURE") {
    bridgeRequest("/capture/batch", { urls: message.urls })
      .then((data) => sendResponse({ ok: true, data }))
      .catch((error) => sendResponse({ ok: false, error: error.message }));
    return true;
  }

  if (message.type === "AURELIA_STATUS") {
    fetch(`${BRIDGE_ORIGIN}/health`, { cache: "no-store" })
      .then((response) => sendResponse({ ok: response.ok }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

  if (message.type === "AURELIA_OPEN_APP") {
    bridgeRequest("/open_app", {})
      .then(() => sendResponse({ ok: true }))
      .catch((error) => sendResponse({ ok: false, error: error.message }));
    return true;
  }

  if (message.type === "AURELIA_OPEN_DOWNLOAD_DIALOG") {
    const requestId = message.requestId ?? Date.now();
    const body = {
      url: message.url,
      title: message.title,
      format: message.format_id,
      ext: message.ext,
      resolution: message.resolution,
      quality_label: message.quality_label,
      estimated_size: message.estimated_size,
      has_video: message.has_video,
      requestId,
    };
    bridgeRequest("/open_download_dialog", body)
      .then((data) => sendResponse({ ok: true, requestId, data }))
      .catch((error) => sendResponse({ ok: false, requestId, error: error.message }));
    return true;
  }

  return false;
});

function setBadge(text) {
  // Feature-detected: MV2-era builds and the test harness have no badge API.
  if (!chrome.action || !chrome.action.setBadgeText) return;
  chrome.action.setBadgeText({ text });
  if (chrome.action.setBadgeBackgroundColor) {
    chrome.action.setBadgeBackgroundColor({ color: "#c2410c" });
  }
}

function setStreamBadge(tabId, text) {
  if (!chrome.action || !chrome.action.setBadgeText) return;
  chrome.action.setBadgeText({ text, tabId });
  if (chrome.action.setBadgeBackgroundColor) {
    chrome.action.setBadgeBackgroundColor({ color: "#c2410c", tabId });
  }
}

/**
 * Hand every browser download to Aurelia, whatever the site and file type.
 *
 * The link is captured first and the browser copy cancelled afterwards, so a
 * bridge that is slow or unreachable costs a duplicate transfer rather than a
 * lost file. When the bridge cannot be reached the browser download is left to
 * finish on its own and the toolbar icon is marked so the user knows to look.
 */
chrome.downloads.onCreated.addListener((item) => {
  if (item.state !== "in_progress") {
    return;
  }

  const url = item.finalUrl || item.url || "";
  if (!/^https?:\/\//i.test(url)) {
    return;
  }

  chrome.storage.local.get(
    { enabled: false, capture_enabled_at: 0, token: "" },
    (settings) => {
      if (!settings.enabled) {
        return;
      }
      const startTime = Date.parse(item.startTime || "") / 1000;
      if (!Number.isFinite(startTime) || startTime <= Number(settings.capture_enabled_at || 0)) {
        return;
      }
      bridgeRequest("/capture", {
        url,
        browser_download_id: String(item.id),
        start_time: item.startTime || "",
        state: item.state,
      })
      .then(async () => {
        if (chrome.downloads.cancel) await chrome.downloads.cancel(item.id);
        setBadge("");
      })
      .catch(() => {
        setBadge("!");
      });
    },
  );
});
