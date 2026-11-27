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


def supports_range(headers: dict | None) -> bool:
    if not headers:
        return False
    accepted = str(headers.get("Accept-Ranges", "")).lower()
    if accepted in {"bytes", "none"}:
        return accepted == "bytes"
    return "Content-Range" in headers


def build_ranges(total_size: int, part_count: int) -> list[tuple[int, int]]:
    if total_size < 0:
        raise ValueError("Total size cannot be negative.")
    if part_count <= 0:
        raise ValueError("Part count must be greater than zero.")
    if total_size == 0:
        return [(0, 0)] * part_count

    quotient, remainder = divmod(total_size, part_count)
    ranges: list[tuple[int, int]] = []
    start = 0
    for index in range(part_count):
        segment_size = quotient + (1 if index < remainder else 0)
        end = start + segment_size - 1
        ranges.append((start, end))
        start = end + 1
    return ranges
