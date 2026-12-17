"""Tests for drafts that copy a 4-word phrase from any past post or reuse a same-topic opener.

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


@mock.patch.object(main_x.generate, "fact_check", new=lambda *_a: None)
@mock.patch.object(main_x.generate, "pick_best", new=lambda *_a: 0)
class CopiedPhrases(unittest.TestCase):
    def test_copied_ignores_case_punctuation_and_hashtags(self):
        earlier = ["Real hardcore never needed a breakdown. #hardcore #punk"]
        ctx = rules.Context(config=CFG, past=tuple(earlier))
        self.assertEqual(rules.copied_phrase("REAL hardcore, never needed it", ctx), "real hardcore never needed")
        self.assertIsNone(rules.copied_phrase("Breakdown #hardcore #punk forever", ctx))
        self.assertIsNone(rules.copied_phrase("Real hardcore is a feeling.", ctx))

    def test_draft_checks_whole_history_and_feeds_phrase_back(self):
        entries = [{"time": "2026-01-01T12:00:00", "posted": True, "topic": "hummus", "text": "Store tahini is a crime against chickpeas."}]
        entries += [{"time": "2026-12-01T12:00:00", "posted": True, "topic": "misc", "text": f"Filler post {i}."} for i in range(60)]
        drafts = iter(["Honestly store tahini is a crime.", "Chickpeas deserve better."])
        prompts = []

        def fake(_source, prompt, *_a):
            prompts.append(prompt)
            return next(drafts, None)

        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "x_posts.jsonl"
            log.write_text("".join(json.dumps(e) + "\n" for e in entries))
            with mock.patch.object(main_x, "POST_LOG", log), \
                 mock.patch.object(main_x.generate, "generate_post", side_effect=fake), \
                 mock.patch.object(main_x, "_log"):
                ctx = rules.Context(config=CFG, past=tuple(main_x._past_posts(None)))
                self.assertEqual(main_x._draft("topic", 200, ctx, "short"), ("Chickpeas deserve better.", ""))
        self.assertNotIn("do not reuse", prompts[0])
        self.assertIn("do not reuse: store tahini is a", prompts[1])

    def test_same_two_word_opener_in_topic(self):
        same_topic = ["Picture it, a tub of paste."] + ["Other post %d." % i for i in range(10)]
        drafts = iter(["Other post about tahini today.", "picture it: Rose with pita."])
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(main_x, "POST_LOG", Path(d) / "none.jsonl"), \
             mock.patch.object(main_x.generate, "generate_post", side_effect=lambda *_a: next(drafts, None)), \
             mock.patch.object(main_x, "_log") as log:
            # "Picture it" is 11 posts back, so only the "Other post" opener counts.
            ctx = rules.Context(config=CFG, same_topic=tuple(same_topic[-rules.SAME_TOPIC_OPENERS:]),
                                start_words=rules.TOPIC_START_WORDS)
            self.assertEqual(main_x._draft("topic", 200, ctx, "short"), ("picture it: Rose with pita.", ""))
            self.assertEqual(log.call_count, 1)


if __name__ == "__main__":
    unittest.main()
