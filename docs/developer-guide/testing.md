# Testing

## Test Structure

```
tests/
├── test_auto_start.py          # Auto-start functionality
├── test_browser_bridge.py      # HTTP bridge server
├── test_config.py              # Configuration
├── test_download_manager.py    # Core download logic
├── test_download_manager_edge.py # Edge cases
├── test_download_segmented.py  # Segmented downloads
├── test_download_worker.py     # Worker threads
├── test_filename.py            # Filename sanitization
├── test_format_picker.py       # Media format selection
├── test_media_download.py      # yt-dlp integration
├── test_models_edge.py         # Queue edge cases
├── test_models.py              # Queue models
├── test_progress.py            # Progress/speed/ETA
├── test_range_support.py       # Range utilities
├── test_release_readiness.py   # Packaging guards
├── test_resume.py              # Resume metadata
├── test_url_validation.py      # URL validation
└── test_watermark_remover.py   # FFmpeg watermark removal
```

## Running Tests

### All Tests

```bash
pytest tests/ -v
```

### With Coverage

```bash
pytest tests/ --cov=download_manager --cov-report=term-missing --cov-report=html
```

### Specific Tests

```bash
# By file
pytest tests/test_download_manager.py -v

# By class
pytest tests/test_download_manager.py::DownloadManagerTests -v

# By test name
pytest tests/test_download_manager.py::DownloadManagerTests::test_download_manager_creates_destination_file -v

# By marker
pytest tests/ -m "not integration" -v
```

### Parallel Execution

```bash
# Requires pytest-xdist
pytest tests/ -n auto -v
```

## Test Patterns

### Mocking Network Calls

All network calls MUST be mocked:

```python
from unittest.mock import patch, MagicMock
from io import BytesIO


def _make_response(data: bytes, headers: dict = None, status: int = 200):
    """Create a mock HTTP response."""
    response = MagicMock()
    response.status = status
    response.headers = headers or {}
    response.read.return_value = data
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    response.getcode.return_value = status
    return response


@patch("download_manager.download_manager.urlopen")
def test_download(mock_urlopen):
    # Setup mock
    mock_response = _make_response(b"test data", {"Content-Length": "9"})
    mock_urlopen.return_value = mock_response

    # Test
    result = manager.download("https://example.com/file")

    # Assert
    assert result.read_bytes() == b"test data"
    mock_urlopen.assert_called_once()
```

### Multi-threaded Tests

Use `side_effect` for thread-safe mocks:

```python
@patch("download_manager.download_worker.urlopen")
def test_segmented_download(mock_urlopen):
    # Each call returns fresh response
    def make_response(*args, **kwargs):
        return _make_response(b"segment data")
    
    mock_urlopen.side_effect = make_response
    
    # Test with multiple workers
    manager.download("https://example.com/large", workers=4)
```

### Testing Async/Threaded Code

```python
import threading
import time


def test_worker_cancellation():
    cancel_event = threading.Event()
    worker = DownloadWorker(url, start, end, cancel_event)

    worker.start()
    time.sleep(0.1)  # Let it start
    cancel_event.set()
    worker.join(timeout=1.0)

    assert not worker.is_alive()
```

### Temp Directory Fixtures

```python
import tempfile
from pathlib import Path


def test_with_temp_dir():
    with tempfile.TemporaryDirectory() as tmpdir:
        output = Path(tmpdir) / "output"
        # Test with output
```

## Coverage Requirements

- **Minimum**: 80% (enforced in CI)
- **Target**: 90%+ for core modules
- **Excluded**: UI code, entry points, test files

```bash
# Check coverage
pytest tests/ --cov=download_manager --cov-fail-under=80

# HTML report
pytest tests/ --cov=download_manager --cov-report=html
open htmlcov/index.html
```

## CI Integration

GitHub Actions runs:
1. `ruff check .` - Linting
2. `ruff format --check .` - Formatting
3. `mypy download_manager` - Type checking
4. `pytest tests/ --cov=download_manager --cov-fail-under=80` - Tests with coverage

## Debugging Tests

### Verbose Output

```bash
pytest tests/ -v --tb=long
```

### Drop into Debugger

```bash
pytest tests/ --pdb  # On failure
pytest tests/ --trace  # On start
```

### Print Debugging

```python
def test_something():
    import sys

    print("DEBUG: value =", value, file=sys.stderr)
    # or use logging
    import logging

    logging.basicConfig(level=logging.DEBUG)
```

## Test Data

### Fixtures

```python
# conftest.py (if needed)
import pytest


@pytest.fixture
def sample_url():
    return "https://example.com/file.zip"


@pytest.fixture
def mock_response():
    return _make_response(b"data", {"Content-Length": "4"})
```

### Parametrized Tests

```python
@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://example.com/file.zip", True),
        ("http://example.com/file.zip", True),
        ("ftp://example.com/file.zip", False),
        ("not-a-url", False),
    ],
)
def test_url_validation(url, expected):
    assert validate_url(url) == expected
```

## Performance Tests

Mark slow tests:

```python
import pytest


@pytest.mark.slow
def test_large_download():
    # Runs only with --run-slow
    ...
```

Run with:
```bash
pytest tests/ --run-slow -v
```

## Common Issues

### Flaky Tests

- Use `pytest-rerunfailures` for network tests
- Avoid timing-dependent assertions
- Mock `time.time()` for ETA tests

### Shared State

- Each test gets fresh mocks
- Don't modify global state
- Use `tmp_path` fixture for filesystem

### Import Errors

```bash
# Ensure package installed
pip install -e .

# Or set PYTHONPATH
PYTHONPATH=. pytest tests/
```