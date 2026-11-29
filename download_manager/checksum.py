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

import hashlib
import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Literal, Protocol

logger = logging.getLogger(__name__)

ChecksumAlgorithm = Literal["md5", "sha1", "sha256", "sha512", "blake2b", "blake2s"]


class _Hasher(Protocol):
    def update(self, data: bytes, /) -> None: ...

    def hexdigest(self) -> str: ...


ALGORITHMS: dict[ChecksumAlgorithm, Callable[[], _Hasher]] = {
    "md5": hashlib.md5,
    "sha1": hashlib.sha1,
    "sha256": hashlib.sha256,
    "sha512": hashlib.sha512,
    "blake2b": lambda: hashlib.blake2b(digest_size=64),
    "blake2s": lambda: hashlib.blake2s(digest_size=32),
}


def calculate_checksum(
    file_path: str | Path,
    algorithm: ChecksumAlgorithm = "sha256",
    chunk_size: int = 8 * 1024 * 1024,
) -> str:
    """Calculate the checksum of a file."""
    hasher = ALGORITHMS[algorithm]()
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def verify_checksum(
    file_path: str | Path,
    expected_checksum: str,
    algorithm: ChecksumAlgorithm = "sha256",
) -> bool:
    """Verify the checksum of a file against an expected value."""
    actual = calculate_checksum(file_path, algorithm)
    return actual.lower() == expected_checksum.lower()


def calculate_checksum_streaming(
    data_iter: Iterable[bytes],
    algorithm: ChecksumAlgorithm = "sha256",
) -> str:
    """Calculate checksum from an iterator of byte chunks."""
    hasher = ALGORITHMS[algorithm]()
    for chunk in data_iter:
        hasher.update(chunk)
    return hasher.hexdigest()


class ChecksumVerifier:
    """Verifies downloads against expected checksums."""

    def __init__(self, algorithm: ChecksumAlgorithm = "sha256"):
        self.algorithm: ChecksumAlgorithm = algorithm

    def verify_file(self, file_path: str | Path, expected: str) -> bool:
        return verify_checksum(file_path, expected, self.algorithm)

    def verify_and_log(self, file_path: str | Path, expected: str) -> bool:
        result = self.verify_file(file_path, expected)
        if result:
            logger.info("Checksum verification passed for %s", file_path)
        else:
            logger.error("Checksum verification FAILED for %s", file_path)
        return result


def get_checksum_algorithm_name(algorithm: ChecksumAlgorithm) -> str:
    """Get human-readable name for algorithm."""
    names = {
        "md5": "MD5",
        "sha1": "SHA-1",
        "sha256": "SHA-256",
        "sha512": "SHA-512",
        "blake2b": "BLAKE2b-512",
        "blake2s": "BLAKE2s-256",
    }
    return names.get(algorithm, algorithm.upper())
