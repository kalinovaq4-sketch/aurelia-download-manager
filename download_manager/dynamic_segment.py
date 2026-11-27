from __future__ import annotations


def rebalance(
    total_size: int,
    completed: set[int],
    segment_count: int,
) -> list[tuple[int, int]]:
    if total_size < 0:
        raise ValueError("Total size cannot be negative.")
    if segment_count <= 0:
        raise ValueError("Segment count must be greater than zero.")
    if not completed:
        return []
    unfinished = [i for i in range(segment_count) if i not in completed]
    if not unfinished:
        return []
    remaining = total_size
    q, r = divmod(remaining, len(unfinished))
    ranges: list[tuple[int, int]] = []
    cursor = 0
    for idx, _ in enumerate(unfinished):
        size = q + (1 if idx < r else 0)
        if size <= 0:
            continue
        end = cursor + size - 1
        ranges.append((cursor, min(end, total_size - 1)))
        cursor = end + 1
    if ranges and ranges[-1][1] < total_size - 1:
        start, _ = ranges[-1]
        ranges[-1] = (start, total_size - 1)
    return ranges
