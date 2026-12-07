"""Tests for same-topic post lookup and the reused-name check on regular posts.

    .venv/bin/python -m unittest discover -s tests
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402


class TopicNames(unittest.TestCase):
    def test_past_posts_by_topic_and_time(self):
        old = (datetime.now() - timedelta(days=45)).isoformat(timespec="seconds")
        new = datetime.now().isoformat(timespec="seconds")
        entries = [
            {"time": old, "posted": True, "topic": "hardcore", "text": "Bad Brains forever. #hxc"},
            {"time": new, "posted": True, "topic": "hummus", "text": "Tahini or bust."},
            {"time": new, "posted": False, "topic": "hardcore", "text": "Never went out."},
            {"time": new, "posted": True, "topic": "hardcore", "text": "Minor Threat said it all."},
        ]
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "x_posts.jsonl"
            log.write_text("".join(json.dumps(e) + "\n" for e in entries))
            with mock.patch.object(main_x, "POST_LOG", log):
                self.assertEqual(
                    main_x._past_posts("hardcore"), ["Bad Brains forever.", "Minor Threat said it all."]
                )
                since = datetime.now() - main_x.NAME_LOOKBACK
                self.assertEqual(main_x._past_posts("hardcore", since=since), ["Minor Threat said it all."])

    def test_reused_name(self):
        earlier = ["Minor Threat said it all.", "Blanche on The Golden Girls was right."]
        prompt = "a Golden Girls take"
        self.assertEqual(main_x._reused_name("Nobody tops Minor Threat.", earlier, prompt), "Minor Threat")
        self.assertIsNone(main_x._reused_name("Cro-Mags Age Of Quarrel rules.", earlier, prompt))
        self.assertIsNone(main_x._reused_name("The Golden Girls never missed.", earlier, prompt))
        self.assertIsNone(main_x._reused_name("Then I left. Real hummus wins.", earlier, prompt))


if __name__ == "__main__":
    unittest.main()
