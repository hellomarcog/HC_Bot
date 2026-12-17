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
from src import rules  # noqa: E402

CFG = {"guardrails": {"blocked_words": []}}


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
        ctx = rules.Context(config=CFG, same_topic=tuple(earlier))
        self.assertEqual(rules.same_start("store tahini AGAIN? come on", ctx), "store tahini again")
        self.assertIsNone(rules.same_start("Store tahini is a crime.", ctx))
        self.assertIsNone(rules.same_start("Rose would", ctx))  # under three words


if __name__ == "__main__":
    unittest.main()
