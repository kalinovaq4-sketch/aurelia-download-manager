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

function loadPopup({
  enabled = false,
  token = "",
  fetchImpl,
  pageUrls = [],
  batchResponse = { ok: true, data: { count: pageUrls.length } },
} = {}) {
  const handlers = {};
  const elements = {
    state: { textContent: "Checking status..." },
    "grab-page": {
      addEventListener: (name, callback) => {
        handlers[`grab-page:${name}`] = callback;
      },
    },
    toggle: {
      textContent: "Enable capture",
      addEventListener: (name, callback) => {
        handlers[name] = callback;
      },
    },
  };
  const storage = { enabled, token };
  const runtime = {
    lastError: undefined,
    sendMessage: (message, callback) => {
      runtime.lastMessage = message;
      callback(batchResponse);
    },
  };
  const chrome = {
    tabs: {
      query: (_options, callback) => callback([{ id: 12 }]),
      sendMessage: (tabId, message, callback) => {
        runtime.lastTabMessage = { tabId, message };
        callback({ urls: pageUrls });
      },
    },
    runtime,
    storage: {
      local: {
        get: (defaults, callback) => callback({ ...defaults, ...storage }),
        set: (values, callback) => {
          Object.assign(storage, values);
          if (callback) callback();
        },
      },
    },
  };
  const document = { getElementById: (id) => elements[id] || null };
  const context = { chrome, document, fetch: fetchImpl, Error };
  vm.runInNewContext(popupSource, context);
  runtime.lastMessage = undefined;
  return { elements, handlers, storage, runtime };
}

test("new installs leave capture disabled until the user explicitly enables it", () => {
  let observedDefaults = null;
  const elements = {
    state: { textContent: "Checking status..." },
    toggle: {
      textContent: "Enable capture",
      addEventListener: () => {},
    },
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
  assert.equal(elements.state.textContent, "Capture is disabled.");
});

test("enabling captures only after the bridge token is stored", async () => {
  const { handlers, storage, elements } = loadPopup({
    fetchImpl: async (url) => {
      assert.equal(url, "http://127.0.0.1:8765/token");
      return { ok: true, status: 200, json: async () => ({ token: "bridge-secret" }) };
    },
  });

  handlers.click();
  await new Promise(setImmediate);

  assert.equal(storage.enabled, true);
  assert.equal(storage.token, "bridge-secret");
  assert.equal(typeof storage.capture_enabled_at, "number");
  assert.ok(storage.capture_enabled_at > 0);
  assert.equal(elements.state.textContent, "Capture is enabled.");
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

  handlers.click();
  await new Promise(setImmediate);

  assert.equal(storage.enabled, true);
  assert.equal(storage.token, "onboarding-secret");
  assert.equal(elements.state.textContent, "Capture is enabled.");
  assert.equal(elements.toggle.textContent, "Disable capture");
});

test("disabling capture does not request a bridge token", async () => {
  const { handlers, storage } = loadPopup({
    enabled: true,
    token: "bridge-secret",
    fetchImpl: async () => {
      throw new Error("fetch should not be called while disabling");
    },
  });

  handlers.click();

  assert.equal(storage.enabled, false);
  assert.equal(storage.token, "bridge-secret");
});

test("a bridge failure leaves capture disabled and reports the error", async () => {
  const { handlers, storage, elements } = loadPopup({
    fetchImpl: async () => {
      throw new Error("Aurelia is not running. Start the app and try again.");
    },
  });

  handlers.click();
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
