(function (root) {
  "use strict";

  // Extensions that identify a directly downloadable media file. Adaptive
  // manifests are included: Aurelia hands HLS/DASH to yt-dlp/ffmpeg.
  const MEDIA_EXTENSIONS = [
    "mp4", "m4v", "webm", "mkv", "mov", "avi", "flv", "ts", "3gp", "ogv",
    "mp3", "m4a", "aac", "opus", "ogg", "oga", "wav", "flac", "aiff",
    "m3u8", "mpd",
  ];

  // Smallest element we treat as a player rather than an avatar, sticker or
  // background loop.
  const MIN_WIDTH = 200;
  const MIN_HEIGHT = 120;

  // Guard rail against pathological pages with hundreds of players.
  const MAX_CANDIDATES = 40;

  /**
   * Return the lowercase file extension of a URL path, or "" when there is
   * none. Query strings and fragments are ignored so that
   * "clip.mp4?token=abc#t=10" is still recognised as MP4.
   */
  function extensionOf(rawUrl) {
    if (typeof rawUrl !== "string" || !rawUrl) return "";
    let path = rawUrl;
    const query = path.indexOf("?");
    if (query !== -1) path = path.slice(0, query);
    const hash = path.indexOf("#");
    if (hash !== -1) path = path.slice(0, hash);
    const dot = path.lastIndexOf(".");
    const slash = path.lastIndexOf("/");
    if (dot === -1 || dot < slash) return "";
    return path.slice(dot + 1).toLowerCase();
  }

  /** True when the URL points straight at a media file. */
  function isDirectMedia(rawUrl) {
    return MEDIA_EXTENSIONS.indexOf(extensionOf(rawUrl)) !== -1;
  }

  /**
   * True for blob: URLs and MediaSource objects.
   *
   * These are what YouTube, Twitter and most modern players actually stream
   * from: the bytes arrive in fragments via MSE, so the element exposes no
   * usable URL. For those the page URL has to be probed instead, which is the
   * one case where yt-dlp is genuinely necessary.
   */
  function isOpaqueStream(rawUrl) {
    return typeof rawUrl === "string" && rawUrl.indexOf("blob:") === 0;
  }

  /** Human label for a direct file, e.g. "MP4 video" or "MP3 audio". */
  function describeDirect(rawUrl) {
    const ext = extensionOf(rawUrl).toUpperCase();
    const audio = ["MP3", "M4A", "AAC", "OPUS", "OGG", "WAV", "FLAC", "AIFF"];
    return audio.indexOf(ext) === -1 ? ext + " file" : ext + " audio";
  }

  /**
   * Decide whether a <video>/<audio> element is worth offering a download for.
   *
   * Web pages are full of decorative players -- avatars, background loops,
   * one-second stings -- and offering those is the fastest way to make an
   * extension feel broken.
   */
  function isWorthOffering(element, width, height) {
    if (!element) return false;
    if (width < MIN_WIDTH || height < MIN_HEIGHT) return false;
    const loop = element.getAttribute && element.getAttribute("loop") !== null;
    const muted = element.muted === true || element.hasAttribute && element.hasAttribute("muted");
    const noControls = !element.controls;
    // A silent, looping, control-less player is decoration, not content.
    if (loop && muted && noControls) return false;
    return true;
  }

  /**
   * Pick the best target for a page: a direct file if one exists, otherwise
   * the page URL so the extension can offer extracted qualities.
   */
  function chooseTarget(directUrls, pageUrl) {
    if (directUrls && directUrls.length) {
      return { url: directUrls[0], kind: "direct", label: describeDirect(directUrls[0]) };
    }
    return { url: pageUrl, kind: "page", label: "Extracted quality" };
  }

  /** Return a canonical watch URL for any supported YouTube video URL. */
  function canonicalVideoUrl(rawUrl) {
    let url;
    try {
      url = new URL(rawUrl);
    } catch (_) {
      return "";
    }
    const host = url.hostname.toLowerCase().replace(/^www\./, "");
    let videoId = "";
    if (host === "youtu.be") {
      videoId = url.pathname.split("/").filter(Boolean)[0] || "";
    } else if (host === "youtube.com" || host.endsWith(".youtube.com")) {
      videoId = url.searchParams.get("v") || "";
      if (!videoId) {
        const pathMatch = url.pathname.match(/^\/(?:shorts|embed|live)\/([^/?#]+)/);
        videoId = pathMatch ? pathMatch[1] : "";
      }
    }
    return videoId
      ? `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`
      : url.href;
  }

  function createUrlChangeObserver(initialUrl, onChange) {
    let lastUrl = initialUrl;
    return function observeUrl(currentUrl) {
      if (currentUrl === lastUrl) return false;
      lastUrl = currentUrl;
      onChange(currentUrl);
      return true;
    };
  }

  root.AureliaMediaDetector = {
    MEDIA_EXTENSIONS,
    MIN_WIDTH,
    MIN_HEIGHT,
    MAX_CANDIDATES,
    extensionOf,
    isDirectMedia,
    isOpaqueStream,
    describeDirect,
    isWorthOffering,
    chooseTarget,
    canonicalVideoUrl,
    createUrlChangeObserver,
  };
})(globalThis);