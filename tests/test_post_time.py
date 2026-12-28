"""Tests for the post-time line in the prompt and the time-of-day draft check.

    .venv/bin/python -m unittest discover -s tests
"""

import os
import unittest
from datetime import datetime

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402

SUNDAY_MORNING = datetime(2026, 12, 27, 9, 8)
SUNDAY_EVENING = datetime(2026, 12, 27, 19, 30)


class PostTime(unittest.TestCase):
    def test_clock(self):
        self.assertEqual(main_x._clock(SUNDAY_MORNING).strip(), "It is Sunday, 9:08 in the morning.")
        self.assertEqual(main_x._clock(datetime(2026, 12, 27, 0, 5)).strip(), "It is Sunday, 12:05 at night.")

    def test_late_words_before_four(self):
        for text in ["Golden Girls TONIGHT", "tonite we ride", "this evening I eat", "last call at the bar"]:
            self.assertIsNotNone(main_x._wrong_time(text, SUNDAY_MORNING), text)
            self.assertIsNone(main_x._wrong_time(text, SUNDAY_EVENING), text)
        self.assertIsNone(main_x._wrong_time("tonight", datetime(2026, 12, 27, 16, 0)))

    def test_early_words_after_two(self):
        for text in ["this morning was rough", "up at 6am", "6 a.m. shift", "COFFEE first"]:
            self.assertIsNotNone(main_x._wrong_time(text, SUNDAY_EVENING), text)
            self.assertIsNone(main_x._wrong_time(text, SUNDAY_MORNING), text)
        self.assertIsNone(main_x._wrong_time("coffee", datetime(2026, 12, 27, 13, 59)))

    def test_plain_text_passes(self):
        self.assertIsNone(main_x._wrong_time("Hummus with no tahini is a crime", SUNDAY_MORNING))
        self.assertIsNone(main_x._wrong_time("Hummus with no tahini is a crime", SUNDAY_EVENING))


if __name__ == "__main__":
    unittest.main()
