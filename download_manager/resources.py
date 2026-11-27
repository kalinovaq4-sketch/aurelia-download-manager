from __future__ import annotations

import sys
from pathlib import Path


def resource_root() -> Path:
    """Return the directory containing bundled application resources."""
    if getattr(sys, "frozen", False):
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            return Path(bundle)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def resource_path(*parts: str) -> Path:
    """Resolve a resource in both source runs and PyInstaller bundles."""
    relative = Path(*parts)
    candidates: list[Path] = []

    if getattr(sys, "frozen", False):
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            candidates.append(Path(bundle) / relative)
        executable_root = Path(sys.executable).resolve().parent
        candidates.append(executable_root / relative)
        candidates.append(executable_root / ".." / relative)

    candidates.append(Path(__file__).resolve().parents[1] / relative)

    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.exists():
            return resolved
    return candidates[-1].resolve()


def bundled_font_paths() -> tuple[Path, ...]:
    """Return bundled application fonts in preferred load order."""
    font_dir = resource_path("download_manager", "assets", "fonts")
    names = ("SegoeUI.ttf", "SegoeUI-Bold.ttf")
    return tuple(path for name in names if (path := font_dir / name).is_file())


def completion_sound_path() -> Path:
    """Return the bundled completion chime in source and frozen builds."""
    return resource_path("download_manager", "assets", "sounds", "complete.wav")
