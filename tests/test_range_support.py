import unittest

from download_manager.range_support import build_ranges, supports_range


class RangeSupportTests(unittest.TestCase):
    def test_detects_range_support(self):
        headers = {"Accept-Ranges": "bytes"}
        self.assertTrue(supports_range(headers))

    def test_rejects_none_range_support(self):
        headers = {"Accept-Ranges": "none"}
        self.assertFalse(supports_range(headers))

    def test_detects_range_support_via_content_range(self):
        headers = {"Content-Range": "bytes 0-499/1000"}
        self.assertTrue(supports_range(headers))

    def test_rejects_no_range_header(self):
        self.assertFalse(supports_range({}))

    def test_rejects_none_headers(self):
        self.assertFalse(supports_range(None))

    def test_build_ranges_for_download(self):
        ranges = build_ranges(1000, 4)
        self.assertEqual(len(ranges), 4)
        self.assertEqual(ranges[0], (0, 249))
        self.assertEqual(ranges[-1], (750, 999))

    def test_build_ranges_uneven_split(self):
        ranges = build_ranges(1001, 4)
        self.assertEqual(len(ranges), 4)
        self.assertEqual(ranges[0], (0, 250))
        self.assertEqual(ranges[1], (251, 500))
        self.assertEqual(ranges[2], (501, 750))
        self.assertEqual(ranges[3], (751, 1000))

    def test_build_ranges_single_segment(self):
        ranges = build_ranges(100, 1)
        self.assertEqual(ranges, [(0, 99)])

    def test_build_ranges_zero_size(self):
        ranges = build_ranges(0, 4)
        self.assertEqual(ranges, [(0, 0)] * 4)

    def test_build_ranges_negative_size_raises(self):
        with self.assertRaises(ValueError):
            build_ranges(-1, 4)

    def test_build_ranges_zero_parts_raises(self):
        with self.assertRaises(ValueError):
            build_ranges(100, 0)


if __name__ == "__main__":
    unittest.main()
