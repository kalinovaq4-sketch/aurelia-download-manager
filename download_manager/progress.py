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


def calculate_progress(downloaded: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return round((downloaded / total) * 100.0, 2)


def format_speed(bytes_per_second: float) -> str:
    if bytes_per_second <= 0:
        return "0 B/s"
    value = bytes_per_second
    for unit in ("B/s", "KB/s", "MB/s", "GB/s", "TB/s"):
        if value < 1024 or unit == "TB/s":
            if unit == "B/s":
                return f"{value:.0f} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024
    return f"{value:.0f} TB/s"


def format_speed_full(bytes_per_second: float) -> str:
    """Render speed as ``MB/s (Mbps)`` matching Fast.com / Speedtest.net units.

    Uses a 1-second exponential moving average-friendly precision: two decimal
    places for MB/s and one for Mbps.
    """
    if bytes_per_second <= 0:
        return "0 B/s (0.0 Mbps)"
    mbs = bytes_per_second / (1024 * 1024)
    mbps = bytes_per_second * 8 / 1_000_000
    if mbs < 1:
        return f"{bytes_per_second:.0f} B/s ({mbps:.1f} Mbps)"
    return f"{mbs:.2f} MB/s ({mbps:.1f} Mbps)"


def format_bytes(size: float) -> str:
    if size <= 0:
        return "0 B"
    value = size
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            if unit == "B":
                return f"{value:.0f} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.0f} TB"


def calculate_eta(downloaded: float, total: float, speed: float) -> float:
    remaining = max(0.0, total - downloaded)
    if speed <= 0:
        return 0.0
    return round(remaining / speed, 2)


def format_eta(seconds: float) -> str:
    """Render a duration as a compact ``M:SS`` / ``H:MM:SS`` string."""
    if seconds <= 0:
        return "—"
    if seconds < 60:
        return f"{int(seconds)} s"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    if minutes < 60:
        return f"{minutes}:{secs:02d}"
    hours = int(minutes // 60)
    minutes = int(minutes % 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"
