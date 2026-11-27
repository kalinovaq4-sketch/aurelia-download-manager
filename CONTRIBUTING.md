# Contributing to Aurelia Download Manager

Thank you for your interest in contributing! This document outlines the process
for submitting changes.

## Prerequisites

- Python 3.10 or later
- Git
- (Optional) Pre-commit: `pip install pre-commit`

## Development Setup

```bash
git clone <repo-url>
cd <project-directory>
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

## Workflow

1. Fork the repository and create a feature branch.
2. Make your changes.
3. Run the full quality gate:

   ```bash
   pre-commit run --all-files
   pytest tests/ -v
   mypy download_manager
   ```

4. Add tests for any new functionality.
5. Update documentation as needed.
6. Commit with a clear, conventional message.
7. Push and open a pull request.

## Code Standards

- **Linting:** `ruff` enforces formatting and linting rules.
- **Type checking:** `mypy` must pass with no errors.
- **Testing:** All tests must pass with 80%+ coverage.
- **Imports:** Use absolute imports; follow `isort` ordering.
- **Type hints:** Required on all public functions and methods.

## Pull Request Process

1. Reference the issue your PR addresses.
2. Ensure all CI checks pass.
3. Code must be reviewed by at least one maintainer.
4. Squash commits before merging (maintainer will handle if needed).

## Reporting Issues

Use the GitHub issue tracker. Include:
- Operating system and Python version
- Steps to reproduce
- Expected vs actual behavior
- Relevant log output
