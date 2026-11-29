from __future__ import annotations

import asyncio
import os
import tempfile
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, TypeVar
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Isolate the suite from the developer's real Aurelia profile. Must run before
# any download_manager import so module-level defaults pick up the env vars.
_SANDBOX = Path(tempfile.gettempdir()) / "aurelia_test_sandbox"
_SANDBOX.mkdir(parents=True, exist_ok=True)
(_SANDBOX / "downloads").mkdir(parents=True, exist_ok=True)
os.environ.setdefault("DOWNLOAD_MANAGER_DIR", str(_SANDBOX / "downloads"))
os.environ.setdefault("DOWNLOAD_MANAGER_QUEUE_PATH", str(_SANDBOX / "queue.json"))
os.environ.setdefault("DOWNLOAD_MANAGER_COOKIE_JAR", str(_SANDBOX / "cookies.sqlite"))

from download_manager.config_v2 import DownloadSettings, NetworkSettings, YtDlpSettings  # noqa: E402
from download_manager.domain.models import DownloadItem, DownloadState  # noqa: E402
from download_manager.protocols import (  # noqa: E402
    DownloadResult,
    FormatChoice,
    FormatProbeResult,
)
from download_manager.structured_logging import StructuredLogger, get_logger  # noqa: E402

T = TypeVar("T")


# ============================================================================
# Pytest Configuration
# ============================================================================


def pytest_configure(config: pytest.Config) -> None:
    """Configure pytest with custom markers."""
    import os
    import tempfile

    # Isolate the suite from the developer's real Aurelia profile so tests
    # never write into ~/.download_manager or the real Downloads folder.
    sandbox = Path(tempfile.gettempdir()) / "aurelia_test_sandbox"
    sandbox.mkdir(parents=True, exist_ok=True)
    (sandbox / "downloads").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("DOWNLOAD_MANAGER_DIR", str(sandbox / "downloads"))
    os.environ.setdefault("DOWNLOAD_MANAGER_QUEUE_PATH", str(sandbox / "queue.json"))
    os.environ.setdefault("DOWNLOAD_MANAGER_COOKIE_JAR", str(sandbox / "cookies.sqlite"))

    config.addinivalue_line("markers", "unit: Unit tests")
    config.addinivalue_line("markers", "integration: Integration tests")
    config.addinivalue_line("markers", "slow: Slow tests")
    config.addinivalue_line("markers", "network: Tests requiring network")
    config.addinivalue_line("markers", "ffmpeg: Tests requiring FFmpeg")


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture(scope="session")
def event_loop() -> asyncio.AbstractEventLoop:
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def temp_dir() -> Iterator[Path]:
    """Create temporary directory."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture
def temp_file(temp_dir: Path) -> Iterator[Path]:
    """Create temporary file."""
    file_path = temp_dir / "test_file.txt"
    file_path.write_text("test content")
    yield file_path


@pytest.fixture
def mock_logger() -> StructuredLogger:
    """Mock structured logger."""
    logger = get_logger("test")
    logger._logger.setLevel("DEBUG")
    return logger


@pytest.fixture
def test_settings(temp_dir: Path) -> DownloadSettings:
    """Create test settings with temporary directories."""
    return DownloadSettings(
        network=NetworkSettings(
            timeout=5,
            chunk_size=1024,
            max_workers=2,
            default_workers=1,
        ),
        yt_dlp=YtDlpSettings(
            concurrent_fragments=1,
            buffer_size=1024,
            http_chunk_size=1024,
            retries=0,
        ),
        output_directory=temp_dir / "downloads",
        queue_path=temp_dir / "queue.json",
        cookie_jar_path=temp_dir / "cookies.sqlite",
    )


@pytest.fixture
def sample_download_item() -> DownloadItem:
    """Create a sample download item."""
    return DownloadItem(
        id="test-123",
        url="https://example.com/file.zip",
        destination=None,
        state=DownloadState.QUEUED,
        total_size=1024 * 1024,
        downloaded=0,
        priority=0,
        category="General",
    )


@pytest.fixture
def sample_download_result(temp_dir: Path) -> DownloadResult:
    """Create a sample download result."""
    file_path = temp_dir / "result.zip"
    file_path.write_bytes(b"x" * 1024)
    return DownloadResult(path=file_path, size=1024, url="https://example.com/file.zip")


@pytest.fixture
def format_probe_result() -> FormatProbeResult:
    """Create sample format probe result."""
    return FormatProbeResult(
        title="Test Video",
        duration=120.0,
        thumbnail="https://example.com/thumb.jpg",
        extractor="youtube",
        formats=[
            FormatChoice(
                format_id="137",
                label="1080p H.264",
                ext="mp4",
                height=1080,
                vcodec="avc1",
                acodec="none",
                has_video=True,
                filesize=50 * 1024 * 1024,
                size_is_approximate=False,
                selector="137+bestaudio",
                compatible=True,
            ),
            FormatChoice(
                format_id="140",
                label="Audio only",
                ext="m4a",
                height=None,
                vcodec="none",
                acodec="mp4a",
                has_video=False,
                filesize=5 * 1024 * 1024,
                size_is_approximate=False,
                selector="140",
                compatible=True,
            ),
        ],
    )


# ============================================================================
# Mock Factories
# ============================================================================


class MockHttpDownloader:
    """Mock HTTP downloader for testing."""

    def __init__(self):
        self.calls: list[dict] = []
        self.responses: dict[str, bytes] = {}
        self.errors: dict[str, Exception] = {}
        self.delay: float = 0

    async def download(
        self,
        url: str,
        destination: Path,
        progress: Callable[[int, int], None] | None = None,
        cancel: Any | None = None,
        resume_from: int = 0,
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult:
        self.calls.append(
            {
                "url": url,
                "destination": destination,
                "resume_from": resume_from,
                "request_headers": request_headers,
            }
        )

        if self.delay:
            await asyncio.sleep(self.delay)

        if url in self.errors:
            raise self.errors[url]

        content = self.responses.get(url, b"mock content")
        destination.write_bytes(content)

        if progress:
            progress(len(content), len(content))

        return DownloadResult(path=destination, size=len(content), url=url)

    def set_response(self, url: str, content: bytes) -> None:
        self.responses[url] = content

    def set_error(self, url: str, error: Exception) -> None:
        self.errors[url] = error


class MockMediaExtractor:
    """Mock media extractor for testing."""

    def __init__(self):
        self.calls: list[dict] = []
        self.results: dict[str, DownloadResult] = {}
        self.errors: dict[str, Exception] = {}
        self.probe_results: dict[str, FormatProbeResult] = {}

    async def extract(
        self,
        url: str,
        destination: Path,
        format_selector: str | None = None,
        progress: Callable[[int, int], None] | None = None,
        cancel: Any | None = None,
        convert_profile: str | None = None,
        convert_quality: str | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> DownloadResult:
        self.calls.append(
            {
                "url": url,
                "destination": destination,
                "format_selector": format_selector,
                "convert_profile": convert_profile,
            }
        )

        if url in self.errors:
            raise self.errors[url]

        if url in self.results:
            result = self.results[url]
            # Copy to destination
            destination.write_bytes(result.path.read_bytes())
            return DownloadResult(path=destination, size=result.size, url=url)

        content = b"mock media content"
        destination.write_bytes(content)
        return DownloadResult(path=destination, size=len(content), url=url)

    async def probe_formats(self, url: str) -> FormatProbeResult:
        self.calls.append({"url": url, "action": "probe"})

        if url in self.errors:
            raise self.errors[url]

        if url in self.probe_results:
            return self.probe_results[url]

        return FormatProbeResult(
            title="Mock Video",
            duration=100.0,
            thumbnail="",
            extractor="mock",
            formats=[],
        )

    def set_result(self, url: str, result: DownloadResult) -> None:
        self.results[url] = result

    def set_error(self, url: str, error: Exception) -> None:
        self.errors[url] = error

    def set_probe_result(self, url: str, result: FormatProbeResult) -> None:
        self.probe_results[url] = result


class MockConverter:
    """Mock converter for testing."""

    def __init__(self):
        self.calls: list[dict] = []
        self.results: dict[str, Path] = {}
        self.errors: dict[str, Exception] = {}
        self.available = True

    async def convert(
        self,
        source: Path,
        profile: str,
        progress: Callable[[float], None] | None = None,
        cancel: Any | None = None,
        audio_bitrate: str | None = None,
    ) -> Path:
        self.calls.append(
            {
                "source": source,
                "profile": profile,
                "audio_bitrate": audio_bitrate,
            }
        )

        if not self.available:
            raise RuntimeError("FFmpeg not available")

        key = f"{source}:{profile}"
        if key in self.errors:
            raise self.errors[key]

        if key in self.results:
            return self.results[key]

        # Create mock output
        output = source.with_name(f"{source.stem}_{profile}{source.suffix}")
        output.write_bytes(b"converted")
        return output

    def is_available(self) -> bool:
        return self.available

    def suggest_profiles(self, source: Path) -> list[str]:
        return ["mp4", "mp3", "mkv"]

    def set_result(self, source: Path, profile: str, result: Path) -> None:
        self.results[f"{source}:{profile}"] = result

    def set_error(self, source: Path, profile: str, error: Exception) -> None:
        self.errors[f"{source}:{profile}"] = error


# ============================================================================
# Async Context Managers
# ============================================================================


@asynccontextmanager
async def mock_http_server(responses: dict[str, bytes] | None = None) -> AsyncIterator[str]:
    """Create mock HTTP server for testing."""
    from aiohttp import web

    responses = responses or {}

    async def handler(request: web.Request) -> web.Response:
        path = request.path
        if path in responses:
            return web.Response(body=responses[path])
        return web.Response(status=404, text="Not Found")

    app = web.Application()
    app.router.add_get("/{path:.*}", handler)
    app.router.add_head("/{path:.*}", handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "localhost", 0)
    await site.start()

    port = site._server.sockets[0].getsockname()[1]
    base_url = f"http://localhost:{port}"

    try:
        yield base_url
    finally:
        await runner.cleanup()


@contextmanager
def patch_network() -> Iterator[None]:
    """Patch network calls to prevent real network access."""
    with (
        patch("urllib.request.urlopen") as mock_urlopen,
        patch("aiohttp.ClientSession.get") as mock_get,
        patch("aiohttp.ClientSession.head") as mock_head,
    ):
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.headers = {"Content-Length": "100", "Accept-Ranges": "bytes"}
        mock_response.read = AsyncMock(return_value=b"x" * 100)
        mock_response.__aenter__ = AsyncMock(return_value=mock_response)
        mock_response.__aexit__ = AsyncMock(return_value=None)

        mock_get.return_value = mock_response
        mock_head.return_value = mock_response

        mock_urlopen.return_value.__enter__.return_value = mock_response

        yield


# ============================================================================
# Test Helpers
# ============================================================================


def assert_download_result(result: DownloadResult, expected_size: int | None = None) -> None:
    """Assert download result is valid."""
    assert result.path.exists(), "Download file should exist"
    assert result.size > 0, "Download size should be positive"
    if expected_size:
        assert result.size == expected_size, f"Expected size {expected_size}, got {result.size}"


def create_mock_response(
    status: int = 200,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> MagicMock:
    """Create mock HTTP response."""
    response = MagicMock()
    response.status = status
    response.headers = headers or {"Content-Length": str(len(body))}
    response.read = MagicMock(return_value=body)
    response.__enter__ = MagicMock(return_value=response)
    response.__exit__ = MagicMock(return_value=None)
    return response


async def run_async(coro: Any) -> Any:
    """Run async coroutine in test."""
    return await coro


# ============================================================================
# Parameterized Test Data
# ============================================================================

VALID_URLS = [
    "https://example.com/file.zip",
    "http://example.com/video.mp4",
    "https://sub.example.com/path/to/file.pdf",
    "https://example.com:8080/file.txt",
]

INVALID_URLS = [
    "ftp://example.com/file.zip",  # Wrong scheme
    "https://localhost/file.zip",  # Blocked host
    "https://127.0.0.1/file.zip",  # Blocked IP
    "https://192.168.1.1/file.zip",  # Private IP
    "https://10.0.0.1/file.zip",  # Private IP
    "not-a-url",  # Invalid format
    "",  # Empty
    "https://" + "x" * 9000,  # Too long
]

SAMPLE_FILENAMES = [
    ("normal_file.txt", "normal_file.txt"),
    ("file with spaces.txt", "file with spaces.txt"),
    ("file<>:/.txt", "file_____.txt"),
    ("CON.txt", "_CON.txt"),  # Windows reserved
    ("a" * 300 + ".txt", "a" * 251 + ".txt"),  # Too long
]


# ============================================================================
# Export for easy importing
# ============================================================================

__all__ = [
    # Fixtures
    "temp_dir",
    "temp_file",
    "mock_logger",
    "test_settings",
    "sample_download_item",
    "sample_download_result",
    "format_probe_result",
    # Mocks
    "MockHttpDownloader",
    "MockMediaExtractor",
    "MockConverter",
    # Context managers
    "mock_http_server",
    "patch_network",
    # Helpers
    "assert_download_result",
    "create_mock_response",
    "run_async",
    # Test data
    "VALID_URLS",
    "INVALID_URLS",
    "SAMPLE_FILENAMES",
]
# UI teardown safety net


@pytest.fixture(autouse=True)
def _ui_teardown_cleanup(request):
    yield
    if "test_ui" not in str(request.fspath):
        return
    try:
        from PySide6.QtCore import QEvent, QThreadPool
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is None:
            return
        # Do not call widget.close() or deleteLater() here: tests clean up their
        # own windows in tearDown (close + deleteLater + processEvents). Calling
        # methods on PySide6 wrappers whose C++ objects were already deleted by
        # tearDown causes hard access violations that try/except cannot catch.
        QThreadPool.globalInstance().waitForDone(1000)
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        app.processEvents()
    except Exception:
        pass
