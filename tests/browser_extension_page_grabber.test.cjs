const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(
  path.join(__dirname, "..", "browser_extension", "page_grabber.js"),
  "utf8"
);
const context = { URL, Set, Array };
vm.runInNewContext(source, context);
const { collect, MAX_PAGE_LINKS } = context.AureliaPageGrabber;

function makeDocument(values) {
  return {
    querySelectorAll: (selector) => {
      assert.match(selector, /a\[href\]/);
      return values.map((value) => ({
        href: value.href || "",
        src: value.src || "",
        getAttribute: (name) => value[name] || "",
      }));
    },
  };
}

test("collects absolute and relative HTTP links, deduplicates fragments, and rejects unsafe schemes", () => {
  const document = makeDocument([
    { href: "/files/a.zip" },
    { href: "https://cdn.example.test/video.mp4#first" },
    { href: "https://cdn.example.test/video.mp4#second" },
    { href: "mailto:user@example.test" },
    { src: "data:video/mp4;base64,AAAA" },
    { href: "https://user:secret@example.test/private.zip" },
  ]);

  assert.deepEqual(
    collect(document, "https://page.example.test/watch"),
    [
      "https://page.example.test/files/a.zip",
      "https://cdn.example.test/video.mp4",
    ]
  );
});

test("ignores malformed page URLs and caps large pages", () => {
  assert.equal(collect(makeDocument([{ href: "/a.zip" }]), "javascript:alert(1)").length, 0);
  const links = Array.from({ length: MAX_PAGE_LINKS + 30 }, (_, index) => ({
    href: `https://cdn.example.test/${index}.zip`,
  }));
  assert.equal(collect(makeDocument(links), "https://page.example.test/").length, MAX_PAGE_LINKS);
});
