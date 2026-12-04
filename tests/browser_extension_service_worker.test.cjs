const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(
  path.join(__dirname, "..", "browser_extension", "service_worker.js"),
  "utf8"
);

function loadServiceWorker({ fetchImpl, initialStorage = {} }) {
  const storage = {
    capture_enabled_at:
      initialStorage.enabled && !initialStorage.capture_enabled_at
        ? Math.floor(Date.now() / 1000) - 1
        : initialStorage.capture_enabled_at || 0,
    ...initialStorage,
  };
  const requests = [];
  const tabs = [];
  const cancelled = [];
  const badges = [];
  const badgeUpdates = [];
  const listeners = {};
  const sessionStorage = {};
  const tabMessages = [];
  const makeWebRequestEvent = (name) => ({
    addListener: (callback) => (listeners[name] = callback),
  });
  const chrome = {
    runtime: {
      onInstalled: { addListener: (callback) => (listeners.onInstalled = callback) },
      onStartup: { addListener: (callback) => (listeners.onStartup = callback) },
      onMessage: { addListener: (callback) => (listeners.onMessage = callback) },
      getURL: (file) => `chrome-extension://test/${file}`,
    },
    storage: {
      onChanged: { addListener: (callback) => (listeners.storageChanged = callback) },
      local: {
        get: (defaults, callback) => {
          const values = { ...defaults, ...storage };
          if (callback) callback(values);
          return Promise.resolve(values);
        },
        set: (values) => {
          Object.assign(storage, values);
          return Promise.resolve();
        },
        remove: (key) => {
          delete storage[key];
          return Promise.resolve();
        },
      },
      session: {
        get: (defaults, callback) => {
          const values = { ...defaults, ...sessionStorage };
          if (callback) callback(values);
          return Promise.resolve(values);
        },
        set: (values, callback) => {
          Object.assign(sessionStorage, values);
          if (callback) callback();
          return Promise.resolve();
        },
        remove: (keys, callback) => {
          for (const key of Array.isArray(keys) ? keys : [keys]) delete sessionStorage[key];
          if (callback) callback();
          return Promise.resolve();
        },
      },
    },
    action: {
      setBadgeText: (details) => {
        badges.push(details.text);
        badgeUpdates.push(details);
      },
      setBadgeBackgroundColor: () => {},
    },
    tabs: {
      create: (tab) => tabs.push(tab),
      query: (_query, callback) => callback([]),
      sendMessage: (tabId, message, callback) => {
        tabMessages.push({ tabId, message });
        if (callback) callback();
      },
      onUpdated: { addListener: (callback) => (listeners.tabUpdated = callback) },
      onRemoved: { addListener: (callback) => (listeners.tabRemoved = callback) },
    },
    webRequest: {
      onBeforeSendHeaders: makeWebRequestEvent("beforeSendHeaders"),
      onHeadersReceived: makeWebRequestEvent("headersReceived"),
      onCompleted: makeWebRequestEvent("requestCompleted"),
      onErrorOccurred: makeWebRequestEvent("requestError"),
    },
    downloads: {
      onCreated: { addListener: (callback) => (listeners.onCreated = callback) },
      cancel: async (id) => {
        cancelled.push(id);
      },
    },
  };
  const fetch = async (url, options) => {
    requests.push({ url, options });
    return fetchImpl(url, options);
  };

  vm.runInNewContext(source, { chrome, fetch, encodeURIComponent, URL });

  return {
    listeners,
    requests,
    storage,
    sessionStorage,
    tabs,
    tabMessages,
    cancelled,
    badges,
    badgeUpdates,
  };
}

/** Wait until *predicate* holds, so promise chains in the worker settle. */
async function waitFor(predicate, attempts = 50) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (predicate()) return;
    await new Promise((resolve) => setImmediate(resolve));
  }
  throw new Error("condition was never met");
}

function jsonResponse(data, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => data };
}

function sendMessage(listener, message) {
  return new Promise((resolve) => {
    const asynchronous = listener(message, {}, resolve);
    if (!asynchronous) resolve(undefined);
  });
}

test("opens the desktop app through the authenticated bridge", async () => {
  const { listeners, requests } = loadServiceWorker({
    initialStorage: { token: "bridge-secret" },
    fetchImpl: async () => jsonResponse({ status: "opening" }, 202),
  });

  const response = await sendMessage(listeners.onMessage, { type: "AURELIA_OPEN_APP" });

  assert.deepEqual(JSON.parse(JSON.stringify(response)), { ok: true });
  assert.equal(requests[0].url, "http://127.0.0.1:8765/open_app");
  assert.equal(requests[0].options.body, "{}");
});

test("opens onboarding only for a new installation, not every browser startup", () => {
  const { listeners, tabs } = loadServiceWorker({ fetchImpl: async () => jsonResponse({}) });

  listeners.onStartup();
  listeners.onInstalled({ reason: "update" });
  assert.equal(tabs.length, 0);

  listeners.onInstalled({ reason: "install" });
  assert.equal(tabs.length, 1);
  assert.equal(tabs[0].url, "chrome-extension://test/onboarding.html");
});

test("probes, captures, and batches through the authenticated bridge", async () => {
  const { listeners, requests } = loadServiceWorker({
    initialStorage: { token: "bridge-secret" },
    fetchImpl: async () => jsonResponse({ status: "queued" }),
  });

  const messages = [
    { type: "AURELIA_PROBE", url: "https://media.example.test/watch", requestId: 101 },
    {
      type: "AURELIA_DOWNLOAD",
      url: "https://media.example.test/watch",
      format: "best",
      requestId: 102,
    },
    { type: "AURELIA_BATCH_CAPTURE", urls: ["https://cdn.example.test/video.mp4"] },
  ];
  const expected = [
    [
      "/formats",
      { url: messages[0].url, requestId: messages[0].requestId },
    ],
    ["/capture", { url: messages[1].url, format: "best", requestId: messages[1].requestId }],
    ["/capture/batch", { urls: messages[2].urls }],
  ];

  for (let index = 0; index < messages.length; index += 1) {
    const response = await sendMessage(listeners.onMessage, messages[index]);
    assert.equal(response.ok, true);
    if (messages[index].requestId !== undefined) {
      assert.equal(response.requestId, messages[index].requestId);
    }
    assert.deepEqual(JSON.parse(JSON.stringify(requests[index].options)), {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-Aurelia-Token": "bridge-secret" },
      body: JSON.stringify(expected[index][1]),
    });
    assert.equal(requests[index].url, `http://127.0.0.1:8765${expected[index][0]}`);
  }
});

test("loads and stores a bridge token when none is cached", async () => {
  const { listeners, requests, storage } = loadServiceWorker({
    fetchImpl: async (url) =>
      url.endsWith("/token")
        ? jsonResponse({ token: "fresh-secret" })
        : jsonResponse({ status: "queued" }),
  });

  const response = await sendMessage(listeners.onMessage, {
    type: "AURELIA_DOWNLOAD",
    url: "https://cdn.example.test/file.zip",
  });

  assert.equal(response.ok, true);
  assert.equal(requests[0].url, "http://127.0.0.1:8765/token");
  assert.equal(storage.token, "fresh-secret");
  assert.equal(requests[1].options.headers["X-Aurelia-Token"], "fresh-secret");
});

test("rejects format metadata tagged for another request", async () => {
  const { listeners } = loadServiceWorker({
    initialStorage: { token: "bridge-secret" },
    fetchImpl: async () => jsonResponse({ title: "old video", requestId: 99 }),
  });

  const response = await sendMessage(listeners.onMessage, {
    type: "AURELIA_PROBE",
    url: "https://www.youtube.com/watch?v=current",
    requestId: 100,
  });

  assert.equal(response.ok, false);
  assert.equal(response.requestId, 100);
  assert.equal(response.error, "Stale format response");
});

test("detects active-tab media responses without storing cookies or authorization", async () => {
  const { listeners, sessionStorage, tabMessages, badgeUpdates } = loadServiceWorker({
    initialStorage: { enabled: true },
    fetchImpl: async () => jsonResponse({}),
  });
  listeners.onMessage(
    {
      type: "AURELIA_PAGE_NAVIGATION",
      url: "https://site.example/watch?private=not-retained",
      title: "Current video",
    },
    { tab: { id: 8 } },
    () => {},
  );

  listeners.beforeSendHeaders({
    requestId: "request-1",
    tabId: 8,
    type: "media",
    url: "https://cdn.example/video.mp4?token=stream-token",
    documentUrl: "https://site.example/watch?private=not-retained",
    requestHeaders: [
      { name: "Referer", value: "https://site.example/watch?private=not-retained" },
      { name: "Origin", value: "https://site.example" },
      { name: "User-Agent", value: "Test Browser" },
      { name: "Cookie", value: "session=secret" },
      { name: "Authorization", value: "Bearer secret" },
    ],
  });
  listeners.headersReceived({
    requestId: "request-1",
    tabId: 8,
    type: "media",
    url: "https://cdn.example/video.mp4?token=stream-token",
    responseHeaders: [
      { name: "Content-Type", value: "video/mp4; codecs=avc1" },
      { name: "Content-Length", value: "500000" },
    ],
  });

  await waitFor(() => sessionStorage.media_streams_8);
  const [stream] = sessionStorage.media_streams_8;
  assert.equal(stream.pageTitle, "Current video");
  assert.equal(stream.pageUrl, "https://site.example/watch");
  assert.equal(stream.referer, "https://site.example/watch");
  assert.equal(stream.origin, "https://site.example");
  assert.equal(stream.userAgent, "Test Browser");
  assert.equal("cookie" in stream, false);
  assert.equal("authorization" in stream, false);
  assert.equal(tabMessages.length, 0, "stored stream changes are consumed by the popup");
  assert.equal(badgeUpdates.at(-1).tabId, 8);
});

test("disabling capture clears session-stored streams and their badges", () => {
  const { listeners, sessionStorage, badges } = loadServiceWorker({
    initialStorage: { enabled: true },
    fetchImpl: async () => jsonResponse({}),
  });
  sessionStorage.media_streams_12 = [{ id: "stream-1" }];

  listeners.storageChanged({ enabled: { newValue: false } }, "local");

  assert.equal(sessionStorage.media_streams_12, undefined);
  assert.equal(badges.at(-1), "");
});

test("ignores tiny files and clears streams and pending responses on tab navigation", async () => {
  const { listeners, sessionStorage } = loadServiceWorker({
    initialStorage: { enabled: true },
    fetchImpl: async () => jsonResponse({}),
  });

  listeners.beforeSendHeaders({
    requestId: "tiny",
    tabId: 3,
    type: "media",
    url: "https://cdn.example/tracker.mp4",
    requestHeaders: [],
  });
  listeners.headersReceived({
    requestId: "tiny",
    tabId: 3,
    type: "media",
    url: "https://cdn.example/tracker.mp4",
    responseHeaders: [
      { name: "Content-Type", value: "video/mp4" },
      { name: "Content-Length", value: "1024" },
    ],
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sessionStorage.media_streams_3, undefined);

  listeners.beforeSendHeaders({
    requestId: "manifest",
    tabId: 3,
    type: "xmlhttprequest",
    url: "https://cdn.example/master.m3u8",
    requestHeaders: [],
  });
  listeners.headersReceived({
    requestId: "manifest",
    tabId: 3,
    type: "xmlhttprequest",
    url: "https://cdn.example/master.m3u8",
    responseHeaders: [
      { name: "Content-Type", value: "application/vnd.apple.mpegurl" },
      { name: "Content-Length", value: "2048" },
    ],
  });
  await waitFor(() => sessionStorage.media_streams_3);
  assert.equal(sessionStorage.media_streams_3[0].url, "https://cdn.example/master.m3u8");

  listeners.beforeSendHeaders({
    requestId: "old-page-pending",
    tabId: 3,
    type: "media",
    url: "https://cdn.example/old.mp4",
    requestHeaders: [],
  });
  listeners.tabUpdated(3, { url: "https://site.example/next" }, { title: "Next page" });
  assert.equal(sessionStorage.media_streams_3, undefined);
  listeners.headersReceived({
    requestId: "old-page-pending",
    tabId: 3,
    type: "media",
    url: "https://cdn.example/old.mp4",
    responseHeaders: [{ name: "Content-Type", value: "video/mp4" }],
  });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sessionStorage.media_streams_3, undefined);
});

test("clears stored media streams when only the YouTube video query changes", () => {
  const { listeners, sessionStorage } = loadServiceWorker({
    initialStorage: { enabled: true },
    fetchImpl: async () => jsonResponse({}),
  });
  const announce = (url) => listeners.onMessage(
    { type: "AURELIA_PAGE_NAVIGATION", url, title: "YouTube" },
    { tab: { id: 12 } },
    () => {},
  );

  announce("https://www.youtube.com/watch?v=first");
  sessionStorage.media_streams_12 = [{ id: "old", url: "https://cdn.example/old.m3u8" }];
  announce("https://www.youtube.com/watch?v=second");

  assert.equal(sessionStorage.media_streams_12, undefined);
});

test("clears an expired token and reports that the session needs refreshing", async () => {
  const { listeners, storage } = loadServiceWorker({
    initialStorage: { token: "expired-secret" },
    fetchImpl: async () => jsonResponse({ error: "invalid or missing token" }, 403),
  });

  const response = await sendMessage(listeners.onMessage, {
    type: "AURELIA_BATCH_CAPTURE",
    urls: ["https://cdn.example.test/file.zip"],
  });

  assert.equal(response.ok, false);
  assert.match(response.error, /Session expired/);
  assert.equal(Object.hasOwn(storage, "token"), false);
});

test("recovers on its own when the background service rotated its token", async () => {
  const { listeners, requests, storage } = loadServiceWorker({
    initialStorage: { token: "stale-secret" },
    fetchImpl: async (url, options) => {
      if (url.endsWith("/token")) return jsonResponse({ token: "fresh-secret" });
      const token = options.headers["X-Aurelia-Token"];
      return token === "fresh-secret"
        ? jsonResponse({ status: "queued" })
        : jsonResponse({ error: "invalid or missing token" }, 403);
    },
  });

  const response = await sendMessage(listeners.onMessage, {
    type: "AURELIA_DOWNLOAD",
    url: "https://cdn.example.test/file.zip",
  });

  assert.equal(response.ok, true);
  assert.equal(storage.token, "fresh-secret");
  assert.equal(requests[0].options.headers["X-Aurelia-Token"], "stale-secret");
  assert.equal(requests[requests.length - 1].options.headers["X-Aurelia-Token"], "fresh-secret");
});

test("reports bridge health without requesting a token", async () => {
  const { listeners, requests } = loadServiceWorker({
    fetchImpl: async () => jsonResponse({ status: "ready" }),
  });

  const response = await sendMessage(listeners.onMessage, { type: "AURELIA_STATUS" });

  assert.deepEqual(JSON.parse(JSON.stringify(response)), { ok: true });
  assert.equal(requests[0].url, "http://127.0.0.1:8765/health");
});

test("captures any browser download and cancels the duplicate browser copy", async () => {
  const { listeners, requests, cancelled, tabs } = loadServiceWorker({
    initialStorage: { enabled: true, token: "bridge-secret" },
    fetchImpl: async () => jsonResponse({ status: "queued" }),
  });

  listeners.onCreated({
    id: 7,
    url: "https://cdn.example.test/invoice.pdf",
    state: "in_progress",
    startTime: new Date().toISOString(),
  });
  await waitFor(() => cancelled.length === 1);

  assert.deepEqual(cancelled, [7]);
  assert.equal(requests[0].url, "http://127.0.0.1:8765/capture");
  assert.equal(JSON.parse(requests[0].options.body).url, "https://cdn.example.test/invoice.pdf");
  assert.equal(JSON.parse(requests[0].options.body).browser_download_id, "7");
  assert.equal(JSON.parse(requests[0].options.body).state, "in_progress");
  assert.equal(tabs.length, 0, "capturing must not need a confirmation tab");
});

test("follows the final URL a redirect settled on", async () => {
  const { listeners, requests, cancelled } = loadServiceWorker({
    initialStorage: { enabled: true, token: "bridge-secret" },
    fetchImpl: async () => jsonResponse({ status: "queued" }),
  });

  listeners.onCreated({
    id: 12,
    url: "https://tracker.example.test/redirect",
    finalUrl: "https://cdn.example.test/movie.mp4",
    state: "in_progress",
    startTime: new Date().toISOString(),
  });
  await waitFor(() => cancelled.length === 1);

  assert.equal(JSON.parse(requests[0].options.body).url, "https://cdn.example.test/movie.mp4");
  assert.equal(JSON.parse(requests[0].options.body).browser_download_id, "12");
});

test("ignores non-HTTP downloads and anything from a page with capture off", async () => {
  const { listeners, requests, cancelled, badges } = loadServiceWorker({
    initialStorage: { enabled: false, token: "bridge-secret" },
    fetchImpl: async () => jsonResponse({ status: "queued" }),
  });

  listeners.onCreated({
    id: 1,
    url: "https://cdn.example.test/off.zip",
    state: "in_progress",
    startTime: new Date().toISOString(),
  });
  listeners.onCreated({ id: 2, url: "file:///C:/local.zip", state: "in_progress", startTime: new Date().toISOString() });
  await waitFor(() => true);
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(cancelled, []);
  assert.deepEqual(requests, []);
  assert.deepEqual(badges, []);
});

test("keeps the browser download when the bridge cannot be reached", async () => {
  const { listeners, cancelled, badges } = loadServiceWorker({
    initialStorage: { enabled: true, token: "bridge-secret" },
    fetchImpl: async () => {
      throw new Error("connection refused");
    },
  });

  listeners.onCreated({
    id: 21,
    url: "https://cdn.example.test/keep.zip",
    state: "in_progress",
    startTime: new Date().toISOString(),
  });
  await waitFor(() => badges.length === 1);

  assert.deepEqual(cancelled, [], "a failed capture must not lose the file");
  assert.deepEqual(badges, ["!"]);
});

test("keeps the browser download when Aurelia rejects a stale capture", async () => {
  const now = Math.floor(Date.now() / 1000);
  const { listeners, cancelled, badges } = loadServiceWorker({
    initialStorage: {
      enabled: true,
      capture_enabled_at: now,
      token: "bridge-secret",
    },
    fetchImpl: async (url) =>
      url.endsWith("/token")
        ? jsonResponse({ token: "bridge-secret" })
        : jsonResponse({ error: "capture was not accepted" }, 409),
  });

  listeners.onCreated({
    id: 22,
    url: "https://cdn.example.test/stale.zip",
    state: "in_progress",
    startTime: new Date().toISOString(),
  });
  await waitFor(() => badges.length === 1);

  assert.deepEqual(cancelled, []);
  assert.deepEqual(badges, ["!"]);
});

test("reports an actionable error when a quality probe cannot reach Aurelia", async () => {
  const { listeners } = loadServiceWorker({
    initialStorage: { token: "bridge-secret" },
    fetchImpl: async () => {
      throw new Error("Failed to fetch");
    },
  });

  const response = await sendMessage(listeners.onMessage, {
    type: "AURELIA_PROBE",
    url: "https://media.example.test/watch",
  });

  assert.equal(response.ok, false);
  assert.match(response.error, /Start the app and try again/);
});

test("ignores old or completed onCreated downloads", async () => {
  const now = Math.floor(Date.now() / 1000);
  const { listeners, requests, cancelled } = loadServiceWorker({
    initialStorage: {
      enabled: true,
      capture_enabled_at: now,
      token: "bridge-secret",
    },
    fetchImpl: async () => jsonResponse({ status: "queued" }),
  });

  listeners.onCreated({
    id: 90,
    url: "https://cdn.example.test/old.zip",
    state: "in_progress",
    startTime: new Date((now - 3600) * 1000).toISOString(),
  });
  listeners.onCreated({
    id: 91,
    url: "https://cdn.example.test/completed.zip",
    state: "complete",
    startTime: new Date().toISOString(),
  });
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(cancelled, []);
  assert.deepEqual(requests, []);
});

test("ignores downloads whose start time equals the activation watermark", async () => {
  const now = Math.floor(Date.now() / 1000);
  const { listeners, requests, cancelled } = loadServiceWorker({
    initialStorage: {
      enabled: true,
      capture_enabled_at: now,
      token: "bridge-secret",
    },
    fetchImpl: async () => jsonResponse({ status: "queued" }),
  });

  listeners.onCreated({
    id: 92,
    url: "https://cdn.example.test/same-time.zip",
    state: "in_progress",
    startTime: new Date(now * 1000).toISOString(),
  });
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(cancelled, []);
  assert.deepEqual(requests, []);
});

test("browser capture stays disabled until the user enables it", async () => {
  const { listeners, requests, cancelled } = loadServiceWorker({
    fetchImpl: async (url) =>
      url.endsWith("/token") ? jsonResponse({ token: "fresh-secret" }) : jsonResponse({ status: "queued" }),
  });

  listeners.onCreated({
    id: 33,
    url: "https://cdn.example.test/default.zip",
    state: "in_progress",
    startTime: new Date().toISOString(),
  });
  await new Promise((resolve) => setImmediate(resolve));

  assert.deepEqual(requests, []);
  assert.deepEqual(cancelled, []);
});