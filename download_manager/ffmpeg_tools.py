# MIT License
#
# Copyright (c) 2025 AditSoft Technologies Ltd.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from .resources import resource_path

logger = logging.getLogger(__name__)

H264_ENCODER_PRIORITY = ("h264_nvenc", "h264_qsv", "h264_amf")
# Hardware encoder options for each encoder type
HW_ENCODER_OPTIONS = {
    "h264_nvenc": ["-preset", "p1", "-tune", "ll", "-rc", "constqp"],
    "h264_qsv": ["-preset", "veryfast", "-global_quality"],
    "h264_amf": ["-quality", "speed", "-qp_i", "-qp_p"],
}

# Cache for encoder detection
_encoder_cache: dict[str, frozenset[str]] = {}
_encoder_cache_lock = threading.Lock()


@lru_cache(maxsize=8)
def available_video_encoders(ffmpeg_path: str) -> frozenset[str]:
    """Return supported H.264 encoder names, querying each FFmpeg once."""
    with _encoder_cache_lock:
        if ffmpeg_path in _encoder_cache:
            return _encoder_cache[ffmpeg_path]

    try:
        result = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return frozenset()
    if result.returncode != 0:
        return frozenset()

    encoders = frozenset(
        fields[1]
        for line in result.stdout.splitlines()
        if len(fields := line.split()) > 1 and fields[1] in H264_ENCODER_PRIORITY
    )

    with _encoder_cache_lock:
        _encoder_cache[ffmpeg_path] = encoders
    return encoders


def preferred_h264_encoder(ffmpeg_path: str) -> str:
    """Choose the highest-priority available GPU encoder, or the CPU encoder."""
    supported = available_video_encoders(ffmpeg_path)
    return next((encoder for encoder in H264_ENCODER_PRIORITY if encoder in supported), "libx264")


def get_hw_encoder_options(encoder: str, crf: int) -> list[str]:
    """Get the optimized options for a hardware encoder."""
    if encoder == "h264_nvenc":
        return ["-preset", "p1", "-tune", "ll", "-rc", "constqp", "-cq", str(crf), "-b:v", "0"]
    elif encoder == "h264_qsv":
        return ["-preset", "veryfast", "-global_quality", str(crf)]
    elif encoder == "h264_amf":
        return ["-quality", "speed", "-qp_i", str(crf), "-qp_p", str(crf)]
    return []


#: Per-target-suffix FFmpeg codec/filter arguments. Keys are lowercase file
#: extensions (with the leading dot). Every catalog format the Media Converter
#: offers maps to a valid, muxer-compatible encoder configuration here so the
#: conversion never fails on an invalid codec, sample rate, or odd dimension.
MEDIA_ENCODE_ARGS: dict[str, list[str]] = {
    # ---- Audio (saved to Music) ----
    ".mp3": ["-vn", "-c:a", "libmp3lame", "-b:a", "192k"],
    ".wav": ["-vn", "-c:a", "pcm_s16le"],
    ".aac": ["-vn", "-c:a", "aac", "-b:a", "192k"],
    ".m4a": ["-vn", "-c:a", "aac", "-b:a", "192k"],
    ".flac": ["-vn", "-c:a", "flac"],
    ".ogg": ["-vn", "-c:a", "libvorbis", "-q:a", "5"],
    ".opus": ["-vn", "-c:a", "libopus", "-b:a", "128k"],
    ".wma": ["-vn", "-c:a", "wmav2", "-b:a", "192k"],
    ".amr": ["-vn", "-c:a", "libopencore_amrnb", "-ar", "8000", "-ac", "1", "-b:a", "12.2k"],
    ".aiff": ["-vn", "-c:a", "pcm_s16be"],
    ".ac3": ["-vn", "-c:a", "ac3", "-b:a", "192k"],
    ".dts": ["-vn", "-c:a", "dca", "-b:a", "192k"],
    ".mp2": ["-vn", "-c:a", "mp2", "-b:a", "192k"],
    ".mka": ["-vn", "-c:a", "libopus", "-b:a", "128k"],
    # ---- Video (saved to Video) ----
    ".mp4": [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "21",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
    ],
    ".mkv": ["-c:v", "libx264", "-crf", "21", "-c:a", "aac"],
    ".3gp": [
        "-vf",
        "scale=352:288",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "1",
    ],
    ".3g2": [
        "-vf",
        "scale=352:288",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "1",
    ],
    ".avi": ["-c:v", "mpeg4", "-q:v", "5", "-c:a", "libmp3lame"],
    ".mov": ["-c:v", "libx264", "-crf", "21", "-c:a", "aac"],
    ".wmv": ["-c:v", "wmv2", "-b:v", "1M", "-c:a", "wmav2", "-b:a", "192k"],
    ".flv": ["-c:v", "flv", "-q:v", "5", "-c:a", "libmp3lame"],
    ".webm": ["-c:v", "libvpx-vp9", "-c:a", "libopus"],
    ".mpeg": ["-c:v", "mpeg2video", "-q:v", "3", "-c:a", "mp2", "-b:a", "192k"],
    ".mpg": ["-c:v", "mpeg2video", "-q:v", "3", "-c:a", "mp2", "-b:a", "192k"],
    ".vob": ["-c:v", "mpeg2video", "-q:v", "3", "-c:a", "mp2", "-b:a", "192k"],
    ".ts": ["-c:v", "libx264", "-crf", "21", "-c:a", "aac", "-f", "mpegts"],
    ".m2ts": ["-c:v", "libx264", "-crf", "21", "-c:a", "aac", "-f", "mpegts"],
    ".m4v": ["-c:v", "libx264", "-crf", "21", "-c:a", "aac", "-movflags", "+faststart"],
    ".asf": ["-c:v", "wmv2", "-b:v", "1M", "-c:a", "wmav2", "-b:a", "192k"],
    ".f4v": ["-c:v", "libx264", "-crf", "21", "-c:a", "aac", "-movflags", "+faststart"],
    ".ogv": ["-c:v", "libtheora", "-q:v", "7", "-c:a", "libvorbis", "-q:a", "5"],
    ".gif": ["-vf", "fps=12,scale=640:-1:flags=lanczos", "-loop", "0"],
}


def build_media_encode_args(target_suffix: str) -> list[str]:
    """Return the FFmpeg codec/filter arguments for *target_suffix*.

    The returned list is appended after ``-i <source>`` and before the output
    path. Unknown suffixes yield an empty list so FFmpeg falls back to its
    default muxer/codec selection rather than failing on a bad flag.
    """
    return list(MEDIA_ENCODE_ARGS.get(target_suffix.lower(), []))


def probe_streams(source: Path, ffprobe_path: str | None) -> dict[str, dict[str, str]]:
    """Return the first audio/video stream metadata, or an empty mapping."""
    if not ffprobe_path:
        return {}
    try:
        result = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,bit_rate,sample_rate,channels,width,height,profile,level",
                "-of",
                "json",
                str(source),
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return {}
        streams: Any = json.loads(result.stdout).get("streams", [])
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, TypeError, ValueError):
        return {}

    metadata: dict[str, dict[str, str]] = {}
    for stream in streams:
        if not isinstance(stream, dict):
            continue
        kind = stream.get("codec_type")
        codec = stream.get("codec_name")
        if kind in {"audio", "video"} and isinstance(codec, str) and kind not in metadata:
            metadata[kind] = {str(key): str(value) for key, value in stream.items()}
    return metadata


def probe_format(source: Path, ffprobe_path: str | None) -> dict[str, Any]:
    """Return format-level metadata (duration, bitrate, etc.) for stream copy decisions."""
    if not ffprobe_path:
        return {}
    try:
        result = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-show_entries",
                "format=duration,bit_rate,format_name",
                "-of",
                "json",
                str(source),
            ],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return {}
        return json.loads(result.stdout).get("format", {})
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError, TypeError, ValueError):
        return {}


def find_ffmpeg() -> str | None:
    """Locate the *ffmpeg* binary.

    Search order matters for the packaged build: a frozen executable looks for
    FFmpeg next to itself first, because ``shutil.which`` only sees a
    ``PATH`` that a PyInstaller bundle does not necessarily have.
    """
    search_roots = [
        Path(resource_path("bin", "ffmpeg.exe")).resolve().parent,
        Path(resource_path("ffmpeg.exe")).resolve().parent,
        Path(sys.executable).resolve().parent,
        Path(getattr(sys, "_MEIPASS", sys.executable)).resolve(),
    ]
    # Prefer explicit bundle locations everywhere before searching a broad
    # source tree, which may contain an unrelated development-cache binary.
    for root in search_roots:
        if not root.exists():
            continue
        candidates = [root / "ffmpeg.exe", root / "bin" / "ffmpeg.exe"]
        for bundled in candidates:
            if bundled.is_file():
                return str(bundled)
    for root in search_roots:
        if not root.exists():
            continue
        for bundled in root.glob("**/*ffmpeg*.exe"):
            if bundled.is_file():
                return str(bundled)
    installed = shutil.which("ffmpeg")
    if installed:
        return installed
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        return None


def find_ffprobe() -> str | None:
    """Locate the *ffprobe* binary that accompanies *ffmpeg*."""
    installed = shutil.which("ffprobe")
    if installed:
        return installed
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        ffmpeg_path = Path(ffmpeg)
        candidates = [
            ffmpeg_path.with_name("ffprobe"),
            ffmpeg_path.with_name("ffprobe.exe"),
        ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)

        for root in (
            ffmpeg_path.parent,
            Path(getattr(sys, "_MEIPASS", ffmpeg_path.parent)).resolve(),
        ):
            if not root.exists():
                continue
            for candidate in root.glob("**/*ffprobe*.exe"):
                if candidate.is_file():
                    return str(candidate)
    return None
