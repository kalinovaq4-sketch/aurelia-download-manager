(function (root) {
  "use strict";

  const MAX_PAGE_LINKS = 250;
  const LINK_SELECTOR = "a[href], area[href], img[src], video[src], audio[src], source[src], track[src]";

  function collect(document, pageUrl) {
    const urls = new Set();
    let baseUrl;
    try {
      baseUrl = new URL(pageUrl);
    } catch (_) {
      return [];
    }
    if (baseUrl.protocol !== "http:" && baseUrl.protocol !== "https:") return [];

    for (const element of document.querySelectorAll(LINK_SELECTOR)) {
      const rawUrl = element.href || element.src || element.getAttribute("href") || element.getAttribute("src");
      if (!rawUrl) continue;
      try {
        const resolved = new URL(rawUrl, baseUrl);
        if (
          (resolved.protocol !== "http:" && resolved.protocol !== "https:") ||
          resolved.username ||
          resolved.password
        ) {
          continue;
        }
        resolved.hash = "";
        urls.add(resolved.href);
        if (urls.size >= MAX_PAGE_LINKS) break;
      } catch (_) {
        // Ignore malformed links and continue collecting the rest of the page.
      }
    }

    return Array.from(urls);
  }

  root.AureliaPageGrabber = { collect, MAX_PAGE_LINKS };
})(globalThis);
