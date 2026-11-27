import unittest

from download_manager.filename import filename_from_url, sanitize_filename


class FilenameTests(unittest.TestCase):
    def test_sanitizes_spaces_and_slashes(self):
        self.assertEqual(sanitize_filename("My File?.zip"), "My_File_.zip")

    def test_sanitizes_path_separators(self):
        self.assertEqual(sanitize_filename("dir/sub\\file.txt"), "dir_sub_file.txt")

    def test_sanitizes_empty_name(self):
        self.assertEqual(sanitize_filename(""), "download")

    def test_sanitizes_none_name(self):
        self.assertEqual(sanitize_filename(None), "download")  # type: ignore[arg-type]

    def test_builds_filename_from_url(self):
        self.assertEqual(filename_from_url("https://example.com/files/report.pdf"), "report.pdf")

    def test_builds_filename_from_url_without_path(self):
        self.assertEqual(filename_from_url("https://example.com/"), "download")

    def test_strips_leading_dots_and_underscores(self):
        self.assertEqual(sanitize_filename("...file..."), "file")

    def test_handles_special_chars(self):
        self.assertEqual(sanitize_filename("file:name|con.txt"), "file_name_con.txt")


if __name__ == "__main__":
    unittest.main()
