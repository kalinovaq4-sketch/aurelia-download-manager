# Contributing

Thank you for your interest in contributing to Aurelia Download Manager!

## Getting Started

### Prerequisites

- Python 3.10+
- Git
- GitHub account

### Development Setup

```bash
# Fork and clone
git clone https://github.com/YOUR_USERNAME/aurelia-download-manager
cd aurelia-download-manager

# Create virtual environment (recommended)
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
.venv\Scripts\activate     # Windows

# Install in development mode with all extras
pip install -e ".[dev]"

# Install pre-commit hooks
pre-commit install
```

### Running Tests

```bash
# All tests
pytest tests/ -v

# With coverage
pytest tests/ --cov=download_manager --cov-report=term-missing

# Specific test file
pytest tests/test_download_manager.py -v

# Watch mode (requires pytest-watch)
ptw tests/
```

### Code Quality

```bash
# Linting
ruff check .

# Formatting
ruff format .

# Type checking
mypy download_manager

# All checks (run by pre-commit)
pre-commit run --all-files
```

## Contribution Workflow

1. **Find or create an issue** - Discuss major changes before implementing
2. **Create a branch** - `git checkout -b feature/your-feature-name`
3. **Make changes** - Follow coding standards below
4. **Add tests** - New features need tests; bugs need regression tests
5. **Run quality checks** - `pre-commit run --all-files && pytest tests/`
6. **Commit** - Use conventional commits
7. **Push and open PR** - Reference the issue

## Coding Standards

### Python Style

- **Formatter**: Ruff (Black-compatible)
- **Line length**: 100 characters
- **Imports**: Absolute, grouped (stdlib → third-party → local)
- **Type hints**: Required on all public functions
- **Docstrings**: Google style for public APIs

### Type Hints

```python
# Good
def download(url: str, output_dir: Path, workers: int = 4) -> Path: ...


# Avoid
def download(url, output_dir, workers=4): ...


# Use Protocol for callbacks
from typing import Protocol


class ProgressCallback(Protocol):
    def __call__(self, downloaded: int, total: int) -> None: ...
```

### Naming Conventions

| Type | Convention | Example |
|------|------------|---------|
| Modules | snake_case | `download_manager.py` |
| Classes | PascalCase | `DownloadManager` |
| Functions | snake_case | `download_to_path` |
| Constants | UPPER_SNAKE | `MAX_WORKERS` |
| Private | _leading_underscore | `_internal_method` |

### Error Handling

- Use specific exceptions, not bare `except:`
- Define custom exceptions in `exceptions.py`
- Log errors with context before raising
- Never silently swallow exceptions

```python
# Good
try:
    response = urlopen(request)
except HTTPError as e:
    logger.error(f"HTTP {e.code} for {url}: {e.reason}")
    raise DownloadError(f"Failed to download {url}") from e

# Bad
try:
    response = urlopen(request)
except:
    pass
```

### Concurrency

- Use `ThreadPoolExecutor` for I/O-bound work
- Each download owns its `threading.Event` for cancellation
- Queue operations are thread-safe (use `DownloadQueue` methods)
- Avoid shared mutable state between threads

## Testing Guidelines

### Unit Tests

- Mock all external dependencies (network, filesystem, time)
- Use `unittest.mock.patch` for patching
- Test files in `tests/` mirror package structure
- Fresh `BytesIO` buffers per test (no shared state)

```python
# Good test pattern
@patch("download_manager.download_manager.urlopen")
def test_download_success(mock_urlopen):
    mock_response = _make_response(b"data", headers={"Content-Length": "4"})
    mock_urlopen.return_value.__enter__.return_value = mock_response
    
    result = manager.download("https://example.com/file")
    assert result.exists()
```

### Integration Tests

- Mark with `@pytest.mark.integration`
- Run separately in CI
- Test real HTTP endpoints (optional)

### Test Coverage

- Target: 80% minimum (enforced in CI)
- Focus on business logic, not boilerplate
- Cover edge cases: empty input, errors, boundaries

## Pull Request Process

### PR Requirements

- [ ] All tests pass
- [ ] Pre-commit checks pass
- [ ] Type checking passes
- [ ] Coverage ≥ 80%
- [ ] Documentation updated
- [ ] Changelog entry added (for features/fixes)

### Commit Messages

Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
feat: add support for X
fix: handle Y error case
docs: update CLI reference
refactor: simplify download logic
test: add regression test for Z
chore: update dependencies
```

### Review Process

1. Automated checks run (lint, type, test, build)
2. Maintainer reviews code
3. Address feedback (push new commits)
4. Squash and merge (maintainer handles)

## Project Structure

```
download_manager/
├── __init__.py          # Package exports
├── __main__.py          # GUI entry point
├── app.py               # CLI entry point
├── config.py            # Configuration
├── download_manager.py  # Core orchestration
├── download_worker.py   # Segment worker
├── range_support.py     # Range utilities
├── resume.py            # Resume metadata
├── url_validation.py    # URL validation
├── filename.py          # Filename sanitization
├── progress.py          # Progress/speed/ETA
├── models.py            # Queue & status models
├── browser_bridge.py    # HTTP bridge server
├── browser_service.py   # Background service
├── browser_setup.py     # Extension installer
├── auto_start.py        # OS auto-start
├── watermark_remover.py # FFmpeg watermark removal
├── py.typed             # PEP 561 marker
├── ui/
│   ├── __init__.py
│   ├── main_window.py   # Main QMainWindow
│   ├── download_row.py  # Download row widget
│   └── theme.py         # Theme management
├── assets/              # SVG icons
tests/                   # Unit tests
installer/               # Windows installer
browser_extension/       # Manifest V3 extension
.github/workflows/       # CI/CD
docs/                    # MkDocs documentation
```

## Release Process

Maintainers only:

1. Update version in `pyproject.toml` and `download_manager/__version__.py`
2. Update `CHANGELOG.md`
3. Create and push tag: `git tag v0.3.0 && git push origin v0.3.0`
4. GitHub Actions builds and publishes to PyPI
5. GitHub Release created automatically

## Code of Conduct

See [CODE_OF_CONDUCT.md](../../CODE_OF_CONDUCT.md). We follow the Contributor Covenant.

## Getting Help

- **Discussions**: GitHub Discussions for questions
- **Issues**: Bug reports and feature requests
- **Security**: Email security@aditsoft.com for vulnerabilities

## Recognition

Contributors are recognized in:
- `AUTHORS.md` (auto-generated from commits)
- Release notes
- GitHub contributor graph