import os
import tempfile
import unittest

from download_manager.resume import load_resume_state, save_resume_state


class ResumeTests(unittest.TestCase):
    def test_save_and_load_resume_state(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "resume.json")
            save_resume_state(path, 625)
            self.assertEqual(load_resume_state(path), 625)

    def test_load_nonexistent_resume_state_returns_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "nonexistent.json")
            self.assertEqual(load_resume_state(path), 0)

    def test_load_corrupt_resume_state_returns_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "corrupt.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("not valid json{")
            self.assertEqual(load_resume_state(path), 0)

    def test_save_creates_parent_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "sub", "nested", "resume.json")
            result = save_resume_state(path, 100)
            self.assertEqual(result, 100)
            self.assertTrue(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
