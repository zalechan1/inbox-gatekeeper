"""Config / .env loader tests.

Regression: the Day 3 fresh-clone rehearsal found that a judge who
appends ``AUTO_REPLY_ALLOWLIST=...`` below the empty default copied
from .env.example got an empty allowlist (first definition won), so
the demo run booked/replied nothing instead of the README's
1 booked / 1 replied. Later definitions must win inside the file.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import load_settings  # noqa: E402


class TestDotenv(unittest.TestCase):
    def _write_env(self, text):
        tmp = tempfile.NamedTemporaryFile(
            "w", suffix=".env", delete=False, encoding="utf-8")
        tmp.write(text)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        return tmp.name

    def test_duplicate_key_last_wins(self):
        path = self._write_env(
            "AUTO_REPLY_ALLOWLIST=\n"
            "# judge appends the real list below the empty default\n"
            "AUTO_REPLY_ALLOWLIST=alice@acme.example,bob@acme.example\n")
        with mock.patch.dict(os.environ, {}, clear=True):
            settings = load_settings(path)
        self.assertEqual(settings.auto_reply_allowlist,
                         {"alice@acme.example", "bob@acme.example"})

    def test_real_environment_beats_dotenv(self):
        path = self._write_env(
            "AUTO_REPLY_ALLOWLIST=alice@acme.example\n")
        with mock.patch.dict(
                os.environ,
                {"AUTO_REPLY_ALLOWLIST": "carol@acme.example"},
                clear=True):
            settings = load_settings(path)
        self.assertEqual(settings.auto_reply_allowlist,
                         {"carol@acme.example"})

    def test_comments_and_blank_lines_ignored(self):
        path = self._write_env(
            "# comment\n\n"
            "MAILBOX_MODE=mock\n"
            "NOT_A_SETTING\n")
        with mock.patch.dict(os.environ, {}, clear=True):
            settings = load_settings(path)
        self.assertEqual(settings.mailbox_mode, "mock")
        self.assertEqual(settings.auto_reply_allowlist, set())


if __name__ == "__main__":
    unittest.main()
