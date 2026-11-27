from __future__ import annotations

import logging
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from download_manager.ffmpeg_tools import find_ffmpeg

logger = logging.getLogger(__name__)

AUDIO_EXTENSIONS = frozenset({".webm", ".m4a", ".opus", ".ogg", ".aac", ".mp3"})


def normalize_mp3_quality(quality: str | None) -> str:
    value = str(quality or "192k").strip().lower()
    digits = "".join(character for character in value if character.isdigit())
    if digits not in {"128", "192", "320"}:
        return "192k"
    return f"{digits}k"


def convert_to_mp3(
    source: str | Path,
    quality: str | None = "192k",
    cancel_event: threading.Event | None = None,
) -> Path:
    """Convert an audio source to a verified, hardware-compatible MP3 file."""
    source_path = Path(source)
    if not source_path.is_file():
        raise FileNotFoundError(f"Audio source does not exist: {source_path}")

    if source_path.stat().st_size <= 0:
        raise RuntimeError("Audio source is empty")

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("FFmpeg was not found. Install FFmpeg or include it in the app bundle.")

    final_path = source_path.with_suffix(".mp3")
    if final_path != source_path and final_path.exists():
        suffix = 1
        while True:
            candidate = final_path.with_name(f"{final_path.stem} ({suffix}){final_path.suffix}")
            if not candidate.exists():
                final_path = candidate
                break
            suffix += 1
    bitrate = normalize_mp3_quality(quality)
    with tempfile.NamedTemporaryFile(
        prefix=".aurelia-audio-", suffix=".mp3", dir=source_path.parent, delete=False
    ) as temporary:
        staging_path = Path(temporary.name)
    staging_path.unlink()
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(source_path),
        "-map",
        "0:a:0?",
        "-vn",
        "-sn",
        "-dn",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-threads",
        "0",
        "-compression_level",
        "2",
        "-b:a",
        bitrate,
        "-id3v2_version",
        "3",
        str(staging_path),
    ]

    try:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Download cancelled")
        with tempfile.TemporaryFile(mode="w+b") as diagnostics:
            process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=diagnostics,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + 3600
            while process.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    process.kill()
                    process.wait()
                    raise InterruptedError("Download cancelled")
                if time.monotonic() >= deadline:
                    process.kill()
                    process.wait()
                    raise TimeoutError("FFmpeg audio conversion timed out")
                time.sleep(0.1)
            return_code = process.wait()
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Download cancelled")
            if return_code != 0:
                diagnostics.seek(0)
                detail = diagnostics.read().decode("utf-8", "replace").strip()
                raise RuntimeError(detail[-4000:] if detail else "FFmpeg conversion failed")
        if not staging_path.is_file() or staging_path.stat().st_size <= 0:
            raise RuntimeError("FFmpeg did not produce a valid MP3 file")
        staging_path.replace(final_path)
        if source_path.exists() and source_path.resolve() != final_path.resolve():
            try:
                source_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Could not remove normalized audio source %s: %s", source_path, exc)
        return final_path
    finally:
        staging_path.unlink(missing_ok=True)
