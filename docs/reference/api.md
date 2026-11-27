# API Reference

## DownloadManager

Main class for downloading files.

```python
from download_manager import DownloadManager

manager = DownloadManager()
```

### Methods

#### `download(url, output_dir=None, workers=4, progress_callback=None, resume_from=None, headers=None, media_format=None, **kwargs)`

Download a single URL.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `url` | `str` | Required | HTTP/HTTPS URL to download |
| `output_dir` | `Path \| str \| None` | `None` | Output directory (default: `~/Downloads`) |
| `workers` | `int` | `4` | Number of parallel segments (1-16) |
| `progress_callback` | `Callable[[int, int], None] \| None` | `None` | Callback(downloaded, total) |
| `resume_from` | `int \| None` | `None` | Resume from byte offset |
| `headers` | `dict \| None` | `None` | Custom HTTP headers |
| `media_format` | `str \| None` | `None` | yt-dlp format selector |

**Returns:** `Path` - Path to downloaded file

**Raises:**
- `ValueError` - Invalid URL
- `DownloadError` - Download failed
- `MediaExtractionError` - Media extraction failed

**Example:**
```python
def progress(downloaded, total):
    print(f"{downloaded}/{total}")


path = manager.download(
    "https://example.com/file.zip",
    output_dir=Path("~/Downloads"),
    workers=8,
    progress_callback=progress,
)
```

#### `download_many(urls, output_dir=None, workers=4, max_concurrent=3, progress_callback=None)`

Download multiple URLs concurrently.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `urls` | `list[str]` | Required | List of URLs |
| `output_dir` | `Path \| str \| None` | `None` | Output directory |
| `workers` | `int` | `4` | Segments per download |
| `max_concurrent` | `int` | `3` | Max parallel downloads |
| `progress_callback` | `Callable[[str, int, int], None] \| None` | `None` | Callback(url, downloaded, total) |

**Returns:** `list[Path]` - List of downloaded file paths

#### `probe_formats(url)`

Probe available media formats without downloading.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `url` | `str` | Required | Media URL |

**Returns:** `dict` - Format information:
```python
{
    "title": "Video Title",
    "formats": [
        {
            "format_id": "137",
            "resolution": "1080p",
            "vcodec": "avc1",
            "acodec": "none",
            "container": "mp4",
            "filesize": 45200000,
            "note": "video only",
        },
        ...,
    ],
}
```

**Raises:** `MediaExtractionError` - If probing fails

#### `download_to_path(url, destination, progress_callback=None, resume_from=None, headers=None)`

Low-level single-stream download with resume.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `url` | `str` | Required | URL to download |
| `destination` | `Path` | Required | Full output path |
| `progress_callback` | `Callable[[int, int], None] \| None` | `None` | Progress callback |
| `resume_from` | `int \| None` | `None` | Resume offset |
| `headers` | `dict \| None` | `None` | Custom headers |

**Returns:** `Path` - Destination path

## DownloadQueue

Manages a queue of downloads with persistence.

```python
from download_manager.models import DownloadQueue, DownloadStatus

queue = DownloadQueue()
```

### Methods

#### `add_url(url, destination="", priority=0, max_retries=3, media_format="", scheduled_at=0)`

Add URL to queue.

`scheduled_at` is an optional Unix timestamp in local system time. Future starts are persisted
with the queue and remain ineligible until their scheduled time.

**Returns:** `DownloadStatus` - Created status object

#### `remove_item(index)`

Remove item by index.

**Returns:** `DownloadStatus \| None` - Removed item or None

#### `pause_item(index)`

Pause a running download.

**Returns:** `bool` - True if paused

#### `resume_item(index)`

Resume a paused download.

**Returns:** `bool` - True if resumed

#### `start_all(manager, output_dir=None, include_scheduled=False)`

Start all currently eligible downloads. Future-scheduled items are skipped unless
`include_scheduled=True`, which starts them immediately.

**Parameters:**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `manager` | `DownloadManager` | Required | Manager instance |
| `output_dir` | path-like string or None | `None` | Destination for items without an explicit destination |
| `include_scheduled` | `bool` | `False` | Start future-scheduled items immediately |

#### `save_to_file(path=None)`

Persist queue to JSON file.

#### `load_from_file(path=None)`

Load queue from JSON file.

#### `clear()`

Remove all items.

#### `requeue_failed()`

Re-queue failed items for retry.

#### Properties

| Property | Type | Description |
|----------|------|-------------|
| `items` | `list[DownloadStatus]` | All queue items |
| `pending` | `list[DownloadStatus]` | Items waiting to start |
| `running` | `list[DownloadStatus]` | Active downloads |
| `completed` | `list[DownloadStatus]` | Finished downloads |
| `failed` | `list[DownloadStatus]` | Failed downloads |
| `paused` | `list[DownloadStatus]` | Paused downloads |

## DownloadStatus

Represents a single download in the queue.

```python
from download_manager.models import DownloadStatus, DownloadState
```

### Attributes

| Attribute | Type | Description |
|-----------|------|-------------|
| `url` | `str` | Source URL |
| `output_dir` | `Path` | Output directory |
| `filename` | `str` | Final filename |
| `state` | `DownloadState` | Current state |
| `priority` | `int` | Priority (0=high, 100=low) |
| `retries` | `int` | Remaining retries |
| `attempt` | `int` | Current attempt number |
| `total_size` | `int \| None` | Total bytes |
| `downloaded` | `int` | Bytes downloaded |
| `speed` | `float` | Current speed (B/s) |
| `eta` | `float \| None` | Seconds remaining |
| `error` | `str \| None` | Error message if failed |
| `media_format` | `str \| None` | Selected media format |
| `segments` | `list[SegmentStatus]` | Segment progress |

### Methods

#### `progress` (property)

Download progress as float 0.0-1.0.

#### `is_complete` (property)

True if state is COMPLETED.

#### `is_active` (property)

True if state is DOWNLOADING.

#### `can_retry` (property)

True if failed and retries remain.

## Enums

### `DownloadState`

```python
class DownloadState(Enum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
```

### `SegmentStatus`

```python
@dataclass
class SegmentStatus:
    index: int
    start: int
    end: int
    downloaded: int
    state: DownloadState
    speed: float
```

## Utility Functions

### `validate_url(url: str) -> bool`

Validate HTTP/HTTPS URL.

### `sanitize_filename(name: str) -> str`

Sanitize filename for filesystem.

### `format_bytes(bytes: int) -> str`

Human-readable byte format (e.g., "1.5 MB").

### `format_speed(bytes_per_sec: float) -> str`

Human-readable speed (e.g., "1.2 MB/s").

### `format_eta(seconds: float) -> str`

Human-readable ETA (e.g., "2m 30s").

## Exceptions

```python
from download_manager import (
    DownloadError,
    MediaExtractionError,
    ValidationError,
    ResumeError,
    QueueError,
)
```

| Exception | Description |
|-----------|-------------|
| `DownloadError` | General download failure |
| `MediaExtractionError` | yt-dlp/FFmpeg failure |
| `ValidationError` | Invalid URL/filename |
| `ResumeError` | Resume metadata corrupted |
| `QueueError` | Queue operation failed |