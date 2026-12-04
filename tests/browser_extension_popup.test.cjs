const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const popupSource = fs.readFileSync(
  path.join(__dirname, "..", "browser_extension", "popup.js"),
  "utf8"
);
const onboardingSource = fs.readFileSync(
  path.join(__dirname, "..", "browser_extension", "onboarding.html"),
  "utf8"
);
const popupHtmlSource = fs.readFileSync(
  path.join(__dirname, "..", "browser_extension", "popup.html"),
  "utf8"
);

function loadPopup({
  enabled = false,
  token = "",
  fetchImpl,
  pageUrls = [],
  grabberEnabled = true,
  streams = [],
  openAppResponse = { ok: true },
  bridgeStatus = { ok: true },
  detectedCount = 0,
  deferDownload = false,
  failTimestampWrite = false,
  failSettingsRead = false,
  batchResponse = { ok: true, data: { count: pageUrls.length } },
} = {}) {
  const handlers = {};
  let currentStreams = streams;
  let deferredDownloadResponse;
  const makeButton = (id, textContent) => ({
    textContent,
    disabled: false,
    attributes: {},
    addEventListener(name, callback) {
      handlers[`${id}:${name}`] = callback;
    },
    setAttribute(name, value) {
      this.attributes[name] = value;
    },
    removeAttribute(name) {
      delete this.attributes[name];
    },
    focus() {
      document.activeElement = this;
    },
  });
  const makeNode = (tagName) => ({
    tagName,
    className: "",
    textContent: "",
    children: [],
    dataset: {},
    attributes: {},
    listeners: {},
    append(...nodes) {
      nodes.forEach((node) => this.appendChild(node));
    },
    appendChild(node) {
      node.parentNode = this;
      this.children.push(node);
    },
    replaceChildren() {
      this.children.forEach((node) => { node.parentNode = null; });
      this.children = [];
    },
    addEventListener(name, callback) {
      this.listeners[name] = callback;
    },
    setAttribute(name, value) {
      this.attributes[name] = value;
    },
    focus() {
      document.activeElement = this;
    },
    remove() {
      if (!this.parentNode) return;
      this.parentNode.children = this.parentNode.children.filter((node) => node !== this);
      this.parentNode = null;
    },
    querySelectorAll(selector) {
      const className = selector.slice(1);
      const found = [];
      const visit = (node) => {
        if (node.className.split(" ").includes(className)) found.push(node);
        node.children.forEach(visit);
      };
      visit(this);
      return found;
    },
    querySelector(selector) {
      return this.querySelectorAll(selector)[0] || null;
    },
  });
  const elements = {
    state: { textContent: "Checking status..." },
    result: { textContent: "", dataset: {} },
    "status-text": { textContent: "Checking" },
    dot: { setAttribute(name, value) { this[name] = value; } },
    detected: { hidden: true },
    "detected-count": { textContent: "0" },
    streams: { hidden: true },
    "stream-list": makeNode("div"),
    "grab-page": makeButton("grab-page", "Grab links from this page"),
    "toggle-state": { textContent: "Loading…", attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } },
    "grabber-state": { textContent: "Loading…", attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } },
    toggle: makeButton("toggle", "Capture"),
    "toggle-grabber": makeButton("toggle-grabber", "Grabber"),
    "launch-app": makeButton("launch-app", "Open Desktop App"),
  };
  const storage = { enabled, token, grabber_enabled: grabberEnabled };
  let storageChanged;
  const runtime = {
    lastError: undefined,
    sendMessage: (message, callback) => {
      runtime.lastMessage = message;
      if (message.type === "AURELIA_STATUS") callback(bridgeStatus);
      else if (message.type === "AURELIA_GET_MEDIA_STREAMS") callback({ streams: currentStreams });
      else if (message.type === "AURELIA_OPEN_APP") callback(openAppResponse);
      else if (message.type === "AURELIA_DOWNLOAD" && deferDownload) {
        deferredDownloadResponse = callback;
      }
      else callback(batchResponse);
    },
  };
  const chrome = {
    tabs: {
      query: (_options, callback) => callback([{ id: 12 }]),
      sendMessage: (tabId, message, options, callback) => {
        if (typeof options === "function") callback = options;
        runtime.lastTabMessage = { tabId, message };
        callback(message.type === "AURELIA_COUNT_MEDIA" ? { count: detectedCount } : { urls: pageUrls });
      },
    },
    runtime,
    storage: {
      onChanged: { addListener: (callback) => { storageChanged = callback; } },
      local: {
        get: (defaults, callback) => {
          if (failSettingsRead) runtime.lastError = { message: "storage unavailable" };
          callback({ ...defaults, ...storage });
          runtime.lastError = undefined;
        },
        set: (values, callback) => {
          Object.assign(storage, values);
          if (callback) {
            if (failTimestampWrite && Object.hasOwn(values, "capture_enabled_at")) {
              runtime.lastError = { message: "storage unavailable" };
            }
            callback();
            runtime.lastError = undefined;
          }
        },
      },
    },
  };
  const document = {
    activeElement: null,
    getElementById: (id) => elements[id] || null,
    createElement: makeNode,
  };
  const context = { chrome, document, fetch: fetchImpl, Error };
  vm.runInNewContext(popupSource, context);
  runtime.lastMessage = undefined;
  return {
    elements,
    handlers,
    storage,
    runtime,
    document,
    notifyStorageChanged: storageChanged,
    setStreams: (value) => { currentStreams = value; },
    resolveDownload: (response) => deferredDownloadResponse && deferredDownloadResponse(response),
  };
}

test("new installs leave capture disabled until the user explicitly enables it", () => {
  let observedDefaults = null;
  const elements = {
    state: { textContent: "Checking status..." },
    toggle: {
      textContent: "Capture",
      setAttribute: () => {},
      removeAttribute: () => {},
      addEventListener: () => {},
    },
    "toggle-grabber": {
      textContent: "Grabber",
      setAttribute: () => {},
      removeAttribute: () => {},
      addEventListener: () => {},
    },
    "toggle-state": { textContent: "Loading…", attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } },
    "grabber-state": { textContent: "Loading…", attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } },
  };
  const chrome = {
    storage: {
      local: {
        get: (defaults, callback) => {
          observedDefaults = defaults;
          callback({ ...defaults, enabled: false, token: "" });
        },
        set: (_values, callback) => callback && callback(),
      },
    },
  };
  const document = { getElementById: (id) => elements[id] || null };
  const context = { chrome, document, fetch: async () => ({ ok: true, json: async () => ({ token: "bridge-secret" }) }), Error };

  vm.runInNewContext(popupSource, context);

  assert.equal(observedDefaults.enabled, false);
  assert.equal(elements.state.textContent, "Auto-Capture Downloads is off; Floating Video Grabber is on.");
  assert.match(popupHtmlSource, /id="state" class="state" role="status"/);
  assert.match(popupHtmlSource, /id="status" role="status"/);
  assert.match(popupHtmlSource, /aria-labelledby="auto-capture-title auto-capture-label"/);
  assert.match(popupHtmlSource, /aria-describedby="toggle-state"/);
});

test("startup reflects persisted toggles, connection, and player count", () => {
  const { elements } = loadPopup({
    enabled: true,
    grabberEnabled: false,
    detectedCount: 2,
    bridgeStatus: { ok: false },
  });

  assert.equal(elements.toggle.attributes["aria-pressed"], "true");
  assert.equal(elements.toggle.disabled, false);
  assert.equal(elements.toggle.attributes["aria-disabled"], "false");
  assert.equal(elements.toggle.textContent, "Capture");
  assert.equal(elements["toggle-state"].textContent, "On");
  assert.equal(elements["toggle-grabber"].attributes["aria-pressed"], "false");
  assert.equal(elements["toggle-grabber"].disabled, false);
  assert.equal(elements["toggle-grabber"].attributes["aria-disabled"], "false");
  assert.equal(elements["toggle-grabber"].textContent, "Grabber");
  assert.equal(elements["grabber-state"].textContent, "Off");
  assert.equal(elements.detected.hidden, false);
  assert.equal(elements["detected-count"].textContent, "2");
  assert.equal(elements["status-text"].textContent, "Offline");
});

test("startup keeps an enabled toggle enabled when timestamp persistence fails", () => {
  const { elements } = loadPopup({ enabled: true, failTimestampWrite: true });

  assert.equal(elements.toggle.attributes["aria-pressed"], "true");
  assert.equal(elements["toggle-state"].textContent, "On");
  assert.equal(elements.state.textContent, "Could not save capture settings.");
});

test("startup reports unavailable settings without claiming capture is off", () => {
  const { elements } = loadPopup({ failSettingsRead: true });

  assert.equal(elements.toggle.textContent, "Capture");
  assert.equal(Object.hasOwn(elements.toggle.attributes, "aria-pressed"), false);
  assert.equal(elements["toggle-grabber"].textContent, "Grabber");
  assert.equal(elements.toggle.attributes["aria-disabled"], "true");
  assert.equal(elements["toggle-grabber"].attributes["aria-disabled"], "true");
  assert.equal(elements.toggle.disabled, true);
  assert.equal(elements["toggle-grabber"].disabled, true);
  assert.equal(elements["toggle-state"].attributes["aria-hidden"], undefined);
  assert.equal(elements["grabber-state"].attributes["aria-hidden"], undefined);
  assert.equal(elements["toggle-state"].textContent, "Unavailable");
  assert.equal(elements["grabber-state"].textContent, "Unavailable");
  assert.equal(Object.hasOwn(elements["toggle-grabber"].attributes, "aria-pressed"), false);
  assert.equal(
    elements.state.textContent,
    "Auto-Capture Downloads unavailable; Floating Video Grabber unavailable. "
      + "Could not load extension settings.",
  );
});

test("removed settings are re-read using defaults instead of treated as false", () => {
  const { elements, storage, notifyStorageChanged } = loadPopup({
    enabled: true,
    grabberEnabled: false,
  });
  delete storage.enabled;
  delete storage.grabber_enabled;

  notifyStorageChanged(
    {
      enabled: { oldValue: true },
      grabber_enabled: { oldValue: false },
    },
    "local",
  );

  assert.equal(elements.toggle.attributes["aria-pressed"], "false");
  assert.equal(elements["toggle-state"].textContent, "Off");
  assert.equal(elements["toggle-grabber"].attributes["aria-pressed"], "true");
  assert.equal(elements["grabber-state"].textContent, "On");
});

test("enabling captures only after the bridge token is stored", async () => {
  const { handlers, storage, elements } = loadPopup({
    fetchImpl: async (url) => {
      assert.equal(url, "http://127.0.0.1:8765/token");
      return { ok: true, status: 200, json: async () => ({ token: "bridge-secret" }) };
    },
  });

  handlers["toggle:click"]();
  await new Promise(setImmediate);

  assert.equal(storage.enabled, true);
  assert.equal(storage.token, "bridge-secret");
  assert.equal(typeof storage.capture_enabled_at, "number");
  assert.ok(storage.capture_enabled_at > 0);
  assert.equal(elements.state.textContent, "Auto-Capture Downloads is on; Floating Video Grabber is on.");
});

test("the onboarding enable button activates capture and stores the bridge token", async () => {
  assert.match(onboardingSource, /<button id="toggle">/);
  assert.match(onboardingSource, /<p id="state"/);
  const { handlers, storage, elements } = loadPopup({
    fetchImpl: async () => ({
      ok: true,
      status: 200,
      json: async () => ({ token: "onboarding-secret" }),
    }),
  });

  handlers["toggle:click"]();
  await new Promise(setImmediate);

  assert.equal(storage.enabled, true);
  assert.equal(storage.token, "onboarding-secret");
  assert.equal(elements.state.textContent, "Auto-Capture Downloads is on; Floating Video Grabber is on.");
  assert.equal(elements.toggle.textContent, "Capture");
  assert.equal(elements["toggle-state"].textContent, "On");
});

test("disabling capture does not request a bridge token", async () => {
  const { handlers, storage } = loadPopup({
    enabled: true,
    token: "bridge-secret",
    fetchImpl: async () => {
      throw new Error("fetch should not be called while disabling");
    },
  });

  handlers["toggle:click"]();

  assert.equal(storage.enabled, false);
  assert.equal(storage.token, "bridge-secret");
});

test("a bridge failure leaves capture disabled and reports the error", async () => {
  const { handlers, storage, elements } = loadPopup({
    fetchImpl: async () => {
      throw new Error("Aurelia is not running. Start the app and try again.");
    },
  });

  handlers["toggle:click"]();
  await new Promise(setImmediate);

  assert.equal(storage.enabled, false);
  assert.equal(elements.state.textContent, "Aurelia is not running. Start the app and try again.");
});

test("site grabber forwards active-page links as one batch", () => {
  const pageUrls = ["https://example.test/a.zip", "https://cdn.example.test/video.mp4"];
  const { handlers, elements, runtime } = loadPopup({ pageUrls });

  handlers["grab-page:click"]();

  assert.equal(runtime.lastTabMessage.tabId, 12);
  assert.equal(runtime.lastTabMessage.message.type, "AURELIA_COLLECT_PAGE_LINKS");
  assert.equal(runtime.lastMessage.type, "AURELIA_BATCH_CAPTURE");
  assert.deepEqual(Array.from(runtime.lastMessage.urls), pageUrls);
  assert.equal(elements.state.textContent, "Queued 2 link(s) in Aurelia.");
});

test("site grabber does not send an empty batch", () => {
  const { handlers, elements, runtime } = loadPopup({ pageUrls: [] });

  handlers["grab-page:click"]();

  assert.equal(runtime.lastMessage, undefined);
  assert.equal(elements.state.textContent, "No downloadable HTTP(S) links found.");
});

test("desktop launch reports bridge errors through the status message", () => {
  const { handlers, elements, runtime } = loadPopup({
    openAppResponse: { ok: false, error: "Aurelia could not be started." },
  });

  handlers["launch-app:click"]();

  assert.equal(runtime.lastMessage.type, "AURELIA_OPEN_APP");
  assert.equal(elements.state.textContent, "Aurelia could not be started.");
});

test("queuing a stream moves focus to the next available download action", () => {
  const streams = [
    { id: "first", url: "https://cdn.example/first.mp4", pageTitle: "First", size: 1024 },
    { id: "second", url: "https://cdn.example/second.mp4", pageTitle: "Second", size: 2048 },
  ];
  const { elements, document } = loadPopup({ streams });
  const [firstButton] = elements["stream-list"].querySelectorAll(".stream-download");
  document.activeElement = firstButton;
  firstButton.listeners.click();

  assert.equal(elements["stream-list"].children.length, 1);
  assert.equal(document.activeElement.dataset.streamId, "second");
  assert.equal(elements.state.textContent, "Media queued in Aurelia.");
});

test("a live storage update refreshes detected streams while the popup is open", () => {
  const { elements, notifyStorageChanged, setStreams } = loadPopup();
  setStreams([{ id: "live", url: "https://cdn.example/live.mp4", pageTitle: "Live" }]);

  notifyStorageChanged({ media_streams_12: { newValue: [{ id: "live" }] } }, "session");

  assert.equal(elements["stream-list"].children.length, 1);
  assert.equal(elements.streams.hidden, false);
  assert.equal(elements.state.textContent, "Detected 1 new media stream.");

  setStreams([]);
  notifyStorageChanged({ media_streams_12: { newValue: [] } }, "session");
  assert.equal(elements.state.textContent, "1 stream removed.");

  setStreams([{ id: "next", url: "https://cdn.example/next.mp4", pageTitle: "Next" }]);
  notifyStorageChanged({ media_streams_12: { newValue: [{ id: "next" }] } }, "session");
  assert.equal(elements.state.textContent, "Detected 1 new media stream.");

  setStreams([{ id: "other", url: "https://cdn.example/other.mp4", pageTitle: "Other" }]);
  notifyStorageChanged({ media_streams_12: { newValue: [{ id: "other" }] } }, "session");
  assert.equal(elements.state.textContent, "Detected 1 new media stream; 1 stream removed.");
});

test("a failed pending download survives refresh and restores focus to the current button", () => {
  const { elements, document, notifyStorageChanged, setStreams, resolveDownload } = loadPopup({
    streams: [{ id: "pending", url: "https://cdn.example/pending.mp4", pageTitle: "Pending" }],
    deferDownload: true,
  });
  let [button] = elements["stream-list"].querySelectorAll(".stream-download");
  document.activeElement = button;
  button.listeners.click();
  assert.equal(button.attributes["aria-disabled"], "true");
  assert.equal(button.attributes["aria-label"], "Queueing… Pending");
  assert.equal(elements.state.textContent, "Queueing Pending…");

  setStreams([{ id: "pending", url: "https://cdn.example/pending.mp4", pageTitle: "Pending" }]);
  notifyStorageChanged({ media_streams_12: { newValue: [{ id: "pending" }] } }, "session");
  [button] = elements["stream-list"].querySelectorAll(".stream-download");
  assert.equal(button.attributes["aria-disabled"], "true");
  resolveDownload({ ok: false, error: "Aurelia is offline." });

  assert.equal(button.attributes["aria-disabled"], "false");
  assert.equal(button.attributes["aria-label"], "Download Pending");
  assert.equal(document.activeElement, button);
  assert.equal(elements.state.textContent, "Aurelia is offline.");
});

test("queue completion does not steal focus after the user moves to another control", () => {
  const { elements, document, resolveDownload } = loadPopup({
    streams: [{ id: "pending-focus", url: "https://cdn.example/pending.mp4", pageTitle: "Pending" }],
    deferDownload: true,
  });
  const [button] = elements["stream-list"].querySelectorAll(".stream-download");
  document.activeElement = button;
  button.listeners.click();
  elements["launch-app"].focus();

  resolveDownload({ ok: true });

  assert.equal(document.activeElement, elements["launch-app"]);
});

test("successful pending download removes the refreshed row", () => {
  const { elements, document, notifyStorageChanged, setStreams, resolveDownload } = loadPopup({
    streams: [{ id: "pending-success", url: "https://cdn.example/pending.mp4", pageTitle: "Pending" }],
    deferDownload: true,
  });
  let [button] = elements["stream-list"].querySelectorAll(".stream-download");
  document.activeElement = button;
  button.listeners.click();

  setStreams([{ id: "pending-success", url: "https://cdn.example/pending.mp4", pageTitle: "Pending" }]);
  notifyStorageChanged({ media_streams_12: { newValue: [{ id: "pending-success" }] } }, "session");
  resolveDownload({ ok: true });

  assert.equal(elements["stream-list"].children.length, 0);
  assert.equal(elements.streams.hidden, true);
  assert.equal(elements.state.textContent, "Media queued in Aurelia.");

  setStreams([{ id: "pending-success", url: "https://cdn.example/pending.mp4", pageTitle: "Pending" }]);
  notifyStorageChanged({ media_streams_12: { newValue: [{ id: "pending-success" }] } }, "session");
  assert.equal(elements["stream-list"].children.length, 0);
});
