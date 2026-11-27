# Browser Extension Reference

## Overview

Manifest V3 extension for Chrome, Edge, Firefox, and Chromium-based browsers.

## Installation

### Automatic
```bash
aurelia-browser-setup
```

### Manual
1. Open browser extensions page:
   - Chrome: `chrome://extensions`
   - Edge: `edge://extensions`
   - Firefox: `about:debugging`
2. Enable Developer Mode
3. Click **Load unpacked** and select the folder that directly contains `manifest.json`:
  - From the source checkout: `browser_extension`
  - From an installed copy: `%LOCALAPPDATA%\Aurelia\browser_extension`

Do not select the repository root or the `manifest.json` file itself. Chrome must show
**Aurelia Download Capture** in the extensions list after loading.

## Architecture

```
┌─────────────┐     POST /capture      ┌──────────────┐
│  Browser    │ ─────────────────────▶ │  Bridge      │
│  Extension  │                        │  (127.0.0.1:  │
│             │ ◀───────────────────── │   8765)      │
└─────────────┘   200 OK + downloadId  └──────────────┘
       │                                        │
       ▼                                        ▼
┌─────────────┐                         ┌──────────────┐
│  Service    │                         │  Download    │
│  Worker     │                         │  Manager     │
└─────────────┘                         └──────────────┘
```

## Files

| File | Purpose |
|------|---------|
| `manifest.json` | Extension manifest |
| `service_worker.js` | Background script |
| `content.js` | Page content script |
| `capture.html` | Capture confirmation page |
| `popup.html` | Extension popup |
| `onboarding.html` | First-run guide |

## Permissions

```json
{
  "permissions": ["downloads", "storage"],
  "host_permissions": ["http://127.0.0.1:8765/*"]
}
```

| Permission | Purpose |
|------------|---------|
| `downloads` | Intercept and cancel browser downloads |
| `storage` | Save settings, token |
| `host_permissions` | Access local bridge |

## Bridge API

### `GET /health`

Health check.

**Response:** `200 OK`
```json
{"status": "ok", "version": "0.2.0"}
```

### `POST /capture`

Capture a download URL.

**Request:**
```json
{
  "url": "https://example.com/file.zip",
  "referrer": "https://example.com/page.html",
  "filename": "file.zip"
}
```

**Headers:**
- `X-Aurelia-Token`: Authentication token
- `Origin`: Extension origin (e.g., `chrome-extension://abc123`)

**Response:** `200 OK`
```json
{
  "success": true,
  "download_id": "uuid",
  "message": "Download added to queue"
}
```

### `POST /formats`

Probe media formats for quality picker.

**Request:**
```json
{"url": "https://youtube.com/watch?v=VIDEO_ID"}
```

**Response:** `200 OK`
```json
{
  "title": "Video Title",
  "formats": [
    {
      "format_id": "137+140",
      "label": "1080p H.264 (MP4)",
      "resolution": "1080p",
      "vcodec": "avc1",
      "acodec": "mp4a",
      "container": "mp4",
      "filesize": 48400000,
      "compatibility": "universal"
    }
  ]
}
```

### `GET /token`

Get authentication token (extension only).

**Response:** `200 OK`
```json
{"token": "secret-token", "expires": 86400}
```

## Security

### Token Authentication

1. Extension requests token via `/token` on startup
2. Token stored in extension storage
3. All mutating requests include `X-Aurelia-Token` header
4. Bridge validates token before processing

### CORS Policy

- Only extension origins allowed
- `Access-Control-Allow-Origin` reflects request `Origin`
- No wildcard (`*`) ever sent
- Preflight (`OPTIONS`) handled for all endpoints

### Payload Limits

- Maximum request size: 64 KiB
- Rejects oversized payloads with `413`

## Content Script

Injected into all HTTP/HTTPS pages (`matches: ["http://*/*", "https://*/*"]`).

### Features

1. **Download Capture**: Monitors `chrome.downloads.onCreated`
2. **Video Detection**: Finds `<video>` elements
3. **Overlay Injection**: Adds "Download Video" button
4. **Quality Picker**: Fetches formats via `/formats`

### Video Detection

```javascript
// Detects video elements
const videos = document.querySelectorAll('video[src], video source[src]');

// Injects button over player
video.parentElement.style.position = 'relative';
const btn = createDownloadButton(video);
video.parentElement.appendChild(btn);
```

## Service Worker

Background script handles:
- Download interception
- Bridge communication
- Token management
- Context menus
- Keyboard shortcuts

### Events Handled

```javascript
// Download interception
chrome.downloads.onCreated.addListener(handleDownload);

// Bridge communication
fetch('http://127.0.0.1:8765/capture', {
  method: 'POST',
  headers: {'X-Aurelia-Token': token, 'Content-Type': 'application/json'},
  body: JSON.stringify({url, referrer, filename})
});

// Token refresh
chrome.runtime.onStartup.addListener(refreshToken);
```

## Settings

There is no options page — `manifest.json` declares no `options_ui` or
`options_page`. The extension's only controls are in its toolbar popup.

| Popup Control | Effect |
|---------------|--------|
| Enable / Disable capture | Toggles `enabled`; capture is **off by default** |
| Grab links from this page | Scans the active tab and queues up to 250 links |

### Storage Keys

State is kept in `chrome.storage.local` (not `sync`), so it stays on the local
machine and is not uploaded:

```javascript
// chrome.storage.local
{
  "enabled": true,
  "token": "secret-token"
}
```

`token` is fetched from `GET /token` on the bridge the first time capture is
enabled, then reused until the browser restarts.

## Keyboard Shortcuts

None. `manifest.json` declares no `commands` block and the extension registers
no `chrome.commands` handlers, so there is nothing to configure under
`chrome://extensions/shortcuts`.

## Context Menus

None. The extension does not request the `contextMenus` permission and registers
no menu items. Capture happens through the toolbar popup and the injected
in-page buttons.

## Troubleshooting

### Extension Not Loading

1. Check Developer Mode enabled
2. Verify folder contains `manifest.json`
3. Check browser console for errors

### Bridge Connection Failed

1. Ensure Aurelia/background service running
2. Check port 8765 not blocked
3. Confirm capture is enabled in the extension popup

The bridge address is fixed at `http://127.0.0.1:8765`; there is no port or
host setting to change.

### Quality Picker Empty

1. Check yt-dlp installed: `pip install "yt-dlp[default,curl-cffi]"`
2. Check FFmpeg available
3. Verify URL is supported site

### Firefox Temporary Add-on

For permanent install:
```bash
npm install -g web-ext
cd browser_extension
web-ext sign --api-key=$KEY --api-secret=$SECRET
```

## Development

### Reload Extension

Chrome/Edge: Extensions page → Refresh button
Firefox: `about:debugging` → Reload

### Debugging

1. Open extension popup → Right-click → Inspect
2. Service Worker: `chrome://extensions` → Background page → Inspect
3. Content Script: Page DevTools → Console → Filter by extension

### Building for Production

```bash
# Zip for Chrome Web Store
cd browser_extension
zip -r ../aurelia-extension.zip . -x "*.git*" "*.DS_Store"

# Firefox (requires signing)
web-ext build --source-dir=browser_extension --artifacts-dir=dist
```

## Manifest V3 Details

```json
{
  "manifest_version": 3,
  "name": "Aurelia Download Capture",
  "version": "2.0.0",
  "background": {"service_worker": "service_worker.js"},
  "content_scripts": [{
    "matches": ["http://*/*", "https://*/*"],
    "js": ["content.js"],
    "run_at": "document_idle",
    "all_frames": true
  }],
  "action": {
    "default_popup": "popup.html",
    "default_icon": {"16": "icons/icon16.svg", ...}
  },
  "icons": {"16": "icons/icon16.svg", "32": "...", "48": "...", "128": "..."}
}
```