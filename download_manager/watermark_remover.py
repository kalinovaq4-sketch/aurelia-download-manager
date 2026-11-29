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

import logging
import os
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v", ".ts"}
)


def _find_ffmpeg() -> str | None:
    """Locate the *ffmpeg* binary on the system."""
    installed = shutil.which("ffmpeg")
    if installed:
        return installed
    try:
        import imageio_ffmpeg

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        return None


def _find_ffprobe() -> str | None:
    """Locate the *ffprobe* binary on the system."""
    installed = shutil.which("ffprobe")
    if installed:
        return installed
    ffmpeg = _find_ffmpeg()
    if ffmpeg:
        candidate = Path(ffmpeg).with_name("ffprobe")
        if candidate.exists():
            return str(candidate)
    return None


def _video_dimensions(video_path: str | os.PathLike[str], ffprobe_path: str) -> tuple[int, int]:
    """Return ``(width, height)`` for the first video stream."""
    result = subprocess.run(
        [
            ffprobe_path,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    parts = result.stdout.strip().split(",")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return int(parts[0]), int(parts[1])
    return 0, 0


class WatermarkConfig:
    """Configuration for watermark removal parameters.

    ``position`` controls the default placement of the watermark area when
    no explicit coordinates are supplied.  Supported values are
    ``"top-left"``, ``"top-right"``, ``"bottom-left"``, and
    ``"bottom-right"`` (the most common location for online video
    watermarks).
    """

    def __init__(
        self,
        x: int = 0,
        y: int = 0,
        width: int = 0,
        height: int = 0,
        position: str = "bottom-right",
        area_ratio: float = 0.20,
    ) -> None:
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.position = position
        self.area_ratio = area_ratio

    def is_explicit(self) -> bool:
        """Return True when explicit pixel coordinates were provided."""
        return self.width > 0 and self.height > 0


class WatermarkRemover:
    """Removes watermarks from video files using FFmpeg's ``delogo`` filter.

    The ``delogo`` filter interpolates pixels from the surrounding area to
    cover the watermark region — a lightweight but effective technique for
    small, opaque overlays in a known position.
    """

    def __init__(
        self,
        enabled: bool = False,
        config: WatermarkConfig | None = None,
    ) -> None:
        self.enabled = enabled
        self.config = config or WatermarkConfig()

    @staticmethod
    def is_video_file(path: str | os.PathLike[str]) -> bool:
        """Return ``True`` when *path* has a recognised video extension."""
        return Path(path).suffix.lower() in VIDEO_EXTENSIONS

    def _resolve_ffmpeg(self) -> str | None:
        return _find_ffmpeg()

    def _resolve_ffprobe(self) -> str | None:
        return _find_ffprobe()

    def _compute_logo_area(self, video_path: str, ffmpeg_path: str) -> tuple[int, int, int, int]:
        """Compute ``(x, y, w, h)`` for the logo region.

        Falls back to a bottom-right quadrant when dimensions cannot be
        probed or when coordinates are not explicitly configured.
        """
        if self.config.is_explicit():
            return self.config.x, self.config.y, self.config.width, self.config.height

        ffprobe = self._resolve_ffprobe()
        width, height = 0, 0
        if ffprobe:
            width, height = _video_dimensions(video_path, ffprobe)

        if width <= 0 or height <= 0:
            return 0, 0, 0, 0

        ratio = self.config.area_ratio
        logo_w = max(1, int(width * ratio))
        logo_h = max(1, int(height * ratio))

        pos = self.config.position
        if pos == "top-left":
            x, y = 0, 0
        elif pos == "top-right":
            x, y = width - logo_w, 0
        elif pos == "bottom-left":
            x, y = 0, height - logo_h
        else:
            x, y = width - logo_w, height - logo_h

        return x, y, logo_w, logo_h

    def remove_watermark(
        self,
        video_path: str | os.PathLike[str],
        output_path: str | os.PathLike[str] | None = None,
    ) -> str:
        """Remove the watermark from *video_path* in-place (or to *output_path*).

        Returns the path to the processed video.  When *output_path* is
        ``None`` the original file is replaced with the watermark-free
        version.

        Raises:
            RuntimeError: if ffmpeg is not available or the operation fails.
        """
        ffmpeg_path = self._resolve_ffmpeg()
        if ffmpeg_path is None:
            raise RuntimeError("ffmpeg is required for watermark removal but was not found.")

        source = str(Path(video_path))
        src_path = Path(source)
        if output_path is not None:
            dest_path = Path(output_path)
        else:
            dest_path = src_path.with_name(src_path.stem + "_clean" + src_path.suffix)

        logo_x, logo_y, logo_w, logo_h = self._compute_logo_area(source, ffmpeg_path)
        if logo_w <= 0 or logo_h <= 0:
            logger.warning(
                "Could not determine watermark area for %s; skipping watermark removal.",
                source,
            )
            return source

        delogo_filter = f"delogo=x={logo_x}:y={logo_y}:w={logo_w}:h={logo_h}:band=4"
        cmd = [
            ffmpeg_path,
            "-y",
            "-i",
            source,
            "-vf",
            delogo_filter,
            "-c:v",
            "libx264",
            "-crf",
            "18",
            "-c:a",
            "copy",
            str(dest_path),
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            logger.error("Watermark removal failed for %s: %s", source, result.stderr.strip())
            raise RuntimeError(
                f"ffmpeg failed with code {result.returncode}: {result.stderr.strip()}"
            )

        if output_path is None:
            src_path.unlink()
            dest_path.rename(src_path)
            dest_path = src_path

        logger.info("Watermark removed from %s → %s", source, dest_path)
        return str(dest_path)

    def should_process(self, path: str | os.PathLike[str]) -> bool:
        """Return ``True`` when the file is eligible for watermark removal."""
        if not self.enabled:
            return False
        return self.is_video_file(path)
