import unittest

from download_manager.progress import calculate_eta, calculate_progress, format_bytes, format_speed


class ProgressTests(unittest.TestCase):
    def test_calculates_progress(self):
        self.assertEqual(calculate_progress(250, 1000), 25.0)

    def test_calculates_progress_unknown_total(self):
        self.assertEqual(calculate_progress(250, 0), 0.0)

    def test_formats_speed_bytes_per_second(self):
        self.assertEqual(format_speed(512), "512 B/s")

    def test_formats_speed_kilobytes_per_second(self):
        self.assertEqual(format_speed(1024), "1.00 KB/s")

    def test_formats_speed_megabytes_per_second(self):
        self.assertEqual(format_speed(1024 * 1024), "1.00 MB/s")

    def test_formats_speed_zero(self):
        self.assertEqual(format_speed(0), "0 B/s")

    def test_calculates_eta(self):
        self.assertEqual(calculate_eta(500, 1000, 100.0), 5.0)

    def test_calculates_eta_no_speed(self):
        self.assertEqual(calculate_eta(500, 1000, 0), 0.0)

    def test_formats_bytes_small(self):
        self.assertEqual(format_bytes(0), "0 B")

    def test_formats_bytes_megabytes(self):
        self.assertEqual(format_bytes(10 * 1024 * 1024), "10.0 MB")


if __name__ == "__main__":
    unittest.main()
