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
from src import rules  # noqa: E402

CFG = {"guardrails": {"blocked_words": []}}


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
                since = datetime.now() - rules.NAME_LOOKBACK
                self.assertEqual(main_x._past_posts("hardcore", since=since), ["Minor Threat said it all."])

    def test_reused_name(self):
        earlier = ["Minor Threat said it all.", "Blanche on The Golden Girls was right."]
        prompt = "a Golden Girls take"
        ctx = rules.Context(config=CFG, names=tuple(earlier), topic_prompt=prompt)
        self.assertEqual(rules.reused_name("Nobody tops Minor Threat.", ctx), "Minor Threat")
        self.assertIsNone(rules.reused_name("Cro-Mags Age Of Quarrel rules.", ctx))
        self.assertIsNone(rules.reused_name("The Golden Girls never missed.", ctx))
        self.assertIsNone(rules.reused_name("Then I left. Real hummus wins.", ctx))


if __name__ == "__main__":
    unittest.main()
