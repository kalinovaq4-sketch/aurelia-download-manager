# Browser Integration

## Overview

Aurelia includes a browser extension (Manifest V3) that captures downloads from **Chrome, Edge, and Firefox**. When you click a download link, Aurelia intercepts it and downloads the file through its engine with resume, segmented downloads, and queue management.

## Installation

### Automatic Setup

```bash
aurelia-browser-setup
```

If you installed from the Windows installer, the same program is the
**Set up browser capture** entry in the Start menu. That shortcut ships with the
optional "Browser capture service and extension" component — if you chose *Core
only*, run `aurelia-browser-setup` from a terminal instead. You can also reach the
guide from **Settings → Browser** inside the app.

This command:
1. Copies the extension to `%LOCALAPPDATA%\Aurelia\browser_extension`
2. Starts the background capture bridge if it is not already running
3. Shows a step-by-step guide for every browser it detected

Browsers are detected by looking for `chrome.exe`, `msedge.exe`, and `firefox.exe`
in the standard install locations. The command never installs an extension for
you — no browser allows that — so it stops at instructions you follow yourself.

### Manual Installation

#### Chrome / Edge

Chrome and Edge load an unpacked extension from a folder and keep it across
restarts.

1. Open `chrome://extensions` (or `edge://extensions`)
2. Enable **Developer mode** (top right toggle)
3. Click **Load unpacked**
4. Select the `browser_extension` folder from the Aurelia installation

#### Firefox

Firefox has no permanent unpacked-extension equivalent. `about:debugging` only
accepts a **temporary** add-on that is discarded when the browser closes, and it
wants `manifest.json` rather than the folder:

1. Open `about:debugging#/runtime/this-firefox`
2. Click **Load Temporary Add-on…**
3. Select `browser_extension/manifest.json`

Aurelia deliberately does not auto-open this page for you — a tab you cannot
complete is worse than no tab. For a permanent Firefox installation, sign the
extension with `web-ext` and install the resulting `.xpi` (see
[Troubleshooting](#firefox-temporary-add-on)).

## How It Works

1. **Capture**: Extension monitors `chrome.downloads.onCreated` (or Firefox equivalent)
2. **Filter**: Only HTTP/HTTPS URLs are captured (excludes `blob:`, `data:`, `filesystem:`)
3. **Confirm**: Extension opens a confirmation tab (`capture.html`)
4. **Bridge**: Extension POSTs to local bridge `http://127.0.0.1:8765/capture`
5. **Download**: Aurelia adds URL to queue and starts download
6. **Cancel Browser**: Extension cancels the original browser download

## Bridge Server

The bridge is a local HTTP server started by Aurelia:

- **Address**: `http://127.0.0.1:8765` (configurable)
- **Endpoints**:
  - `GET /health` - Health check
  - `POST /capture` - Capture download URL
  - `POST /capture/batch` - Queue a validated batch of up to 250 page links
  - `POST /formats` - Probe media formats (for quality picker)
  - `GET /token` - Get authentication token (extension only)

### Security

- **Token Authentication**: All mutating endpoints require `X-Aurelia-Token` header
- **CORS Restrictions**: Only extension origins allowed (`chrome-extension://*`, `moz-extension://*`)
- **Payload Limit**: 64 KiB max request size
- **Loopback Only**: Binds to `127.0.0.1`, not accessible from network

## Extension Features

### Download Capture

- Intercepts all HTTP/HTTPS downloads
- Shows confirmation dialog with filename and size
- Option to "Keep browser download" if preferred

### One-Click Video Download

- Detects `<video>` elements on pages
- Injects "Download Video" button over player
- Opens quality picker with all available formats
- Streams directly to Aurelia queue

### Site Grabber

Open the extension popup and select **Grab links from this page**. Aurelia collects
unique HTTP(S) links and embedded media URLs from the active page, then queues them
as one batch. Relative URLs are resolved against the page address; fragments and
credential-bearing links are excluded. A page grab is limited to 250 links.

### Quality Picker

When you click "Download Video":

1. Extension calls `/formats` endpoint
2. Aurelia probes URL with yt-dlp
3. Returns formatted list: resolution, codec, container, size
4. Formats marked "needs modern player" for HEVC/H.265
5. Click format to start download

## Background Service

For browser integration without the main GUI:

```bash
# Start background service
aurelia-browser-service

# Enable auto-start at boot
aurelia-autostart enable
```

The service:
- Runs headless (no GUI)
- Starts bridge server
- Processes captured downloads
- Can be managed via system tray (Windows) or systemd (Linux)

## Configuration

### Bridge Address

The bridge address is **fixed at `http://127.0.0.1:8765`** and is not configurable.
Both ends hardcode it: the server binds loopback, and the extension ships the URL
as a constant in `popup.js`.

This is deliberate. The bridge hands out the shared secret at `GET /token`, so
binding it to a routable address would expose that secret to the network. If you
need to reach a remote machine, tunnel the port over SSH rather than rebinding it.

### Extension Settings

There is no options page — the extension's only controls live in its popup:

- **Enable / Disable capture**: Toggles `enabled` in the extension's local storage.
  Capture is **off until you turn it on**, and the state persists.
- **Grab links from this page**: Queues the links found on the active tab.

To narrow or change behaviour, adjust Aurelia itself in **Settings**, or edit the
extension's storage from the browser's developer tools.

### Token Handling

The popup fetches its token from `GET /token` when you enable capture and stores it
in the extension's local storage. Aurelia accepts a fixed token via the
`DOWNLOAD_MANAGER_BRIDGE_TOKEN` environment variable if you need to pin one
across restarts.

## Troubleshooting

### Extension Not Capturing

1. Check bridge is running: `curl http://127.0.0.1:8765/health`
2. Verify extension is enabled in browser
3. **Enable capture in the extension popup** — capture is off by default
4. Check browser console for errors (F12 → Console)
5. Ensure URL is HTTP/HTTPS (not blob:, data:, etc.)

### "Bridge Unreachable" Error

1. Check if Aurelia/background service is running
2. Verify port 8765 is not blocked by firewall
3. Restart browser after starting Aurelia

> The bridge address is fixed at `http://127.0.0.1:8765` — there is no port or
> host setting to change.

### Quality Picker Not Showing

1. Ensure yt-dlp is installed: `pip install "yt-dlp[default,curl-cffi]"`
2. Check FFmpeg is available: `ffmpeg -version`
3. Verify URL is a supported media site
4. Check bridge logs for `/formats` errors

### Firefox Temporary Add-on

For permanent Firefox installation:

```bash
# Install web-ext
npm install -g web-ext

# Build and sign (requires Mozilla account)
cd browser_extension
web-ext sign --api-key=$AMO_API_KEY --api-secret=$AMO_API_SECRET

# Install signed .xpi in Firefox
```

### Remote Bridge

Not supported. The bridge binds loopback only and has no host or port setting —
see [Bridge Address](#bridge-address). Tunnel the port over SSH if you need to
capture from another machine.

## Uninstalling

1. Remove extension from browser
2. Disable auto-start: `aurelia-autostart disable`
3. Stop background service: `aurelia-browser-service` (Ctrl+C)