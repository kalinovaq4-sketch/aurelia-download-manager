import unittest

from download_manager.url_validation import validate_url


class ValidateUrlTests(unittest.TestCase):
    def test_accepts_https_url(self):
        self.assertEqual(
            validate_url("https://example.com/file.zip"), "https://example.com/file.zip"
        )

    def test_accepts_http_url(self):
        self.assertEqual(
            validate_url("http://example.com/file.tar.gz"), "http://example.com/file.tar.gz"
        )

    def test_rejects_invalid_scheme(self):
        with self.assertRaises(ValueError):
            validate_url("ftp://example.com/file.zip")

    def test_rejects_missing_host(self):
        with self.assertRaises(ValueError):
            validate_url("https:///missing-host")

    def test_rejects_non_string(self):
        with self.assertRaises(ValueError):
            validate_url(123)  # type: ignore[arg-type]

    def test_rejects_empty_url(self):
        with self.assertRaises(ValueError):
            validate_url("")

    def test_rejects_whitespace_only_url(self):
        with self.assertRaises(ValueError):
            validate_url("   ")

    def test_strips_whitespace(self):
        self.assertEqual(
            validate_url("  https://example.com/file.zip  "), "https://example.com/file.zip"
        )

    def test_rejects_loopback_hostname(self):
        with self.assertRaises(ValueError):
            validate_url("http://localhost/file.zip")

    def test_rejects_loopback_ipv4(self):
        with self.assertRaises(ValueError):
            validate_url("http://127.0.0.1/file.zip")

    def test_rejects_private_ipv4_ranges(self):
        for blocked in (
            "http://10.0.0.1/file.zip",
            "http://172.16.0.1/file.zip",
            "http://192.168.1.1/file.zip",
            "http://169.254.169.254/metadata",
        ):
            with self.subTest(url=blocked), self.assertRaises(ValueError):
                validate_url(blocked)

    def test_rejects_ipv6_loopback(self):
        with self.assertRaises(ValueError):
            validate_url("http://[::1]/file.zip")

    def test_rejects_zero_address(self):
        with self.assertRaises(ValueError):
            validate_url("http://0.0.0.0/file.zip")


if __name__ == "__main__":
    unittest.main()
