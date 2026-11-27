const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(
  path.join(__dirname, "..", "browser_extension", "media_detector.js"),
  "utf8"
);
const context = { URL, Array };
vm.runInNewContext(source, context);
const D = context.AureliaMediaDetector;

test("reads the extension from a plain URL", () => {
  assert.equal(D.extensionOf("https://cdn.example.com/movie.mp4"), "mp4");
  assert.equal(D.extensionOf("https://cdn.example.com/movie.MP4"), "mp4");
});

test("ignores query strings and fragments when reading the extension", () => {
  assert.equal(D.extensionOf("https://cdn.example.com/movie.mp4?token=abc&x=1"), "mp4");
  assert.equal(D.extensionOf("https://cdn.example.com/movie.webm#t=30"), "webm");
});

test("reports no extension when the last segment is not a filename", () => {
  assert.equal(D.extensionOf("https://example.com/watch"), "");
  assert.equal(D.extensionOf("https://example.com/a.b/watch"), "");
  assert.equal(D.extensionOf(""), "");
  assert.equal(D.extensionOf(null), "");
});

test("recognises direct media files", () => {
  assert.equal(D.isDirectMedia("https://cdn.example.com/a.mp4"), true);
  assert.equal(D.isDirectMedia("https://cdn.example.com/stream.m3u8"), true);
  assert.equal(D.isDirectMedia("https://cdn.example.com/song.opus"), true);
});

test("does not mistake pages or other assets for media", () => {
  assert.equal(D.isDirectMedia("https://example.com/watch?v=abc"), false);
  assert.equal(D.isDirectMedia("https://example.com/style.css"), false);
  assert.equal(D.isDirectMedia("https://example.com/app.js"), false);
  assert.equal(D.isDirectMedia("https://example.com/photo.png"), false);
});

test("detects opaque blob streams that have no usable URL", () => {
  assert.equal(D.isOpaqueStream("blob:https://example.com/9f1c-4b2a"), true);
  assert.equal(D.isOpaqueStream("https://example.com/a.mp4"), false);
  assert.equal(D.isOpaqueStream(""), false);
});

test("labels direct files by kind", () => {
  assert.equal(D.describeDirect("https://e.com/a.mp4"), "MP4 file");
  assert.equal(D.describeDirect("https://e.com/a.mp3"), "MP3 audio");
});

function fakeVideo(options) {
  const attrs = options.attrs || {};
  return {
    muted: options.muted === true,
    controls: options.controls === true,
    hasAttribute: (name) => Object.prototype.hasOwnProperty.call(attrs, name),
    getAttribute: (name) => (Object.prototype.hasOwnProperty.call(attrs, name) ? attrs[name] : null),
  };
}

test("offers a real player", () => {
  const video = fakeVideo({ controls: true });
  assert.equal(D.isWorthOffering(video, 640, 360), true);
});

test("ignores players too small to be content", () => {
  const video = fakeVideo({ controls: true });
  assert.equal(D.isWorthOffering(video, 40, 40), false);
  assert.equal(D.isWorthOffering(video, 100, 200), false);
});

test("ignores silent looping decoration but keeps looping content", () => {
  const decorative = fakeVideo({ attrs: { loop: "" }, muted: true });
  assert.equal(D.isWorthOffering(decorative, 640, 360), false);

  const withControls = fakeVideo({ attrs: { loop: "" }, muted: true, controls: true });
  assert.equal(D.isWorthOffering(withControls, 640, 360), true);
});

test("ignores a missing element", () => {
  assert.equal(D.isWorthOffering(null, 640, 360), false);
});

test("prefers a direct file over probing the page", () => {
  const target = D.chooseTarget(["https://cdn.example.com/a.mp4"], "https://example.com/watch");
  assert.equal(target.kind, "direct");
  assert.equal(target.url, "https://cdn.example.com/a.mp4");
});

test("falls back to the page URL when no direct file is known", () => {
  const target = D.chooseTarget([], "https://example.com/watch");
  assert.equal(target.kind, "page");
  assert.equal(target.url, "https://example.com/watch");
});

test("canonicalizes YouTube watch, shorts, embed, live, and short URLs", () => {
  for (const url of [
    "https://www.youtube.com/watch?v=first&feature=share",
    "https://m.youtube.com/shorts/first?si=share",
    "https://www.youtube.com/embed/first",
    "https://www.youtube.com/live/first",
    "https://youtu.be/first?t=30",
  ]) {
    assert.equal(D.canonicalVideoUrl(url), "https://www.youtube.com/watch?v=first");
  }
});

test("preserves non-YouTube page URLs", () => {
  assert.equal(
    D.canonicalVideoUrl("https://example.com/watch?id=first"),
    "https://example.com/watch?id=first",
  );
  assert.equal(D.canonicalVideoUrl("not a url"), "");
});

test("detects a YouTube SPA URL change once and ignores unchanged URLs", () => {
  const changes = [];
  const observe = D.createUrlChangeObserver(
    "https://www.youtube.com/watch?v=first",
    (url) => changes.push(url),
  );

  assert.equal(observe("https://www.youtube.com/watch?v=first"), false);
  assert.equal(observe("https://www.youtube.com/watch?v=second"), true);
  assert.equal(observe("https://www.youtube.com/watch?v=second"), false);
  assert.deepEqual(changes, ["https://www.youtube.com/watch?v=second"]);
});