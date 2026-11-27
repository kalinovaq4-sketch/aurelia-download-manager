import hashlib
import tempfile
import unittest
from pathlib import Path

from download_manager.checksum import (
    calculate_checksum,
    calculate_checksum_streaming,
    get_checksum_algorithm_name,
    verify_checksum,
)


class ChecksumTests(unittest.TestCase):
    def test_calculate_and_verify_file_checksum(self):
        data = b"checksum test data"
        expected = hashlib.sha256(data).hexdigest()

        with tempfile.TemporaryDirectory() as directory:
            file_path = Path(directory) / "download.bin"
            file_path.write_bytes(data)

            self.assertEqual(calculate_checksum(file_path), expected)
            self.assertTrue(verify_checksum(file_path, expected))
            self.assertFalse(verify_checksum(file_path, "0" * 64))

    def test_calculate_streaming_checksum(self):
        chunks = (chunk for chunk in (b"checksum ", b"test data"))

        self.assertEqual(
            calculate_checksum_streaming(chunks),
            hashlib.sha256(b"checksum test data").hexdigest(),
        )
        self.assertEqual(get_checksum_algorithm_name("blake2b"), "BLAKE2b-512")

    def test_supported_algorithms_match_standard_library_digests(self):
        data = b"all checksum algorithms"
        expected = {
            "md5": hashlib.md5(data).hexdigest(),
            "sha1": hashlib.sha1(data).hexdigest(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "sha512": hashlib.sha512(data).hexdigest(),
            "blake2b": hashlib.blake2b(data, digest_size=64).hexdigest(),
            "blake2s": hashlib.blake2s(data, digest_size=32).hexdigest(),
        }

        for algorithm, digest in expected.items():
            with self.subTest(algorithm=algorithm):
                self.assertEqual(calculate_checksum_streaming([data], algorithm), digest)

    def test_missing_file_raises_file_not_found(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                calculate_checksum(Path(directory) / "missing.bin")


if __name__ == "__main__":
    unittest.main()
