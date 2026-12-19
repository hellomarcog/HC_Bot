"""Tests for past-caption lookup per selfie scene and the same-first-three-words check.

    .venv/bin/python -m unittest discover -s tests
"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402


class SceneCaptions(unittest.TestCase):
    def test_past_captions_for_scene_only(self):
        entries = [
            {"posted": True, "topic": "selfie: hummus aisle", "text": "Store tahini again. #hummus #hardcore"},
            {"posted": True, "topic": "selfie: record store", "text": "Crate dig. #vinyl"},
            {"posted": False, "topic": "selfie: hummus aisle", "text": "Never went out."},
            {"posted": True, "topic": "selfie: hummus aisle", "text": "Rose would cry at this price."},
        ]
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "x_posts.jsonl"
            log.write_text("".join(json.dumps(e) + "\n" for e in entries) + "not json\n")
            with mock.patch.object(main_x, "POST_LOG", log):
                self.assertEqual(
                    main_x._past_captions("hummus aisle"),
                    ["Store tahini again.", "Rose would cry at this price."],
                )
            with mock.patch.object(main_x, "POST_LOG", Path(d) / "missing.jsonl"):
                self.assertEqual(main_x._past_captions("hummus aisle"), [])

    def test_same_start(self):
        earlier = ["Store tahini again, folks.", "Rose would cry."]
        self.assertEqual(main_x._same_start("store tahini AGAIN? come on", earlier), "store tahini again")
        self.assertIsNone(main_x._same_start("Store tahini is a crime.", earlier))
        self.assertIsNone(main_x._same_start("Rose would", earlier))  # under three words


class SceneCooldown(unittest.TestCase):
    SCENES = [{"name": n} for n in ("gym", "deli", "bar", "capone", "car")]
    NOW = main_x.datetime(2026, 12, 19, 12, 0)

    def _ago(self, days):
        return self.NOW - main_x.timedelta(days=days)

    def test_last_three_posts_excluded_even_if_old(self):
        history = [(self._ago(30), "gym"), (self._ago(20), "deli"), (self._ago(10), "bar")]
        for _ in range(50):
            self.assertIn(main_x._pick_scene(self.SCENES, history, self.NOW)["name"], {"capone", "car"})

    def test_last_four_days_excluded_beyond_three_posts(self):
        history = [(self._ago(3.5), "gym"), (self._ago(3), "deli"), (self._ago(2), "bar"), (self._ago(1), "bar")]
        for _ in range(50):
            self.assertIn(main_x._pick_scene(self.SCENES, history, self.NOW)["name"], {"capone", "car"})

    def test_all_excluded_picks_least_recently_used(self):
        history = [(self._ago(3.9), "deli"), (self._ago(3.5), "gym"), (self._ago(3), "deli"),
                   (self._ago(2), "bar"), (self._ago(1.5), "capone"), (self._ago(1), "car")]
        self.assertEqual(main_x._pick_scene(self.SCENES, history, self.NOW)["name"], "gym")

    def test_scene_history_reads_posted_selfies(self):
        entries = [
            {"time": "2026-12-17T10:00:00", "posted": True, "topic": "selfie: gym", "text": "x"},
            {"time": "2026-12-18T10:00:00", "posted": False, "topic": "selfie: deli", "text": "x"},
            {"time": "2026-12-18T11:00:00", "posted": True, "topic": "hummus", "text": "x"},
        ]
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "x_posts.jsonl"
            log.write_text("".join(json.dumps(e) + "\n" for e in entries))
            with mock.patch.object(main_x, "POST_LOG", log):
                self.assertEqual(main_x._scene_history(), [(main_x.datetime(2026, 12, 17, 10), "gym")])


if __name__ == "__main__":
    unittest.main()
