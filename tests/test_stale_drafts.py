"""Tests for main_x._stale(): drafts reusing banned phrasings or recent openers get regenerated.

    .venv/bin/python -m unittest discover -s tests
"""

import os
import unittest
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402


@mock.patch.object(main_x.generate, "fact_check", new=lambda *_a: None)
@mock.patch.object(main_x.generate, "pick_best", new=lambda *_a: 0)
class StaleDrafts(unittest.TestCase):
    def test_banned_patterns(self):
        self.assertIsNotNone(main_x._stale("That's not a breakdown, that's a nap.", []))
        self.assertIsNotNone(main_x._stale("Store hummus isn’t food, it's paste.", []))

    def test_banned_phrases(self):
        for text in ("Hot take: tahini matters.", "unpopular opinion, Rose was right", "Prove me wrong.", "FIGHT ME"):
            self.assertIsNotNone(main_x._stale(text, []), text)

    def test_em_dash(self):
        self.assertIsNotNone(main_x._stale("Coffee going cold — record still spinning.", []))

    def test_recent_opener(self):
        recent = ["Listen, nobody wanted that reissue."] + ["Filler post number %d here." % i for i in range(8)]
        self.assertIsNone(main_x._stale("Listen to the first Judge record.", recent))  # 9 posts back
        self.assertIsNotNone(main_x._stale("Filler is a lifestyle.", recent))

    def test_shared_phrase(self):
        recent = ["Picture it. Sicily, 1922. A man and his chickpeas."] + ["Other post %d." % i for i in range(30)]
        self.assertIsNotNone(main_x._stale("And now: picture it, Sicily 1922, again.", recent))

    def test_clean_draft(self):
        self.assertIsNone(main_x._stale("Judge on the turntable, coffee going cold.", ["Sophia would hate this pita."]))

    def test_retries_then_gives_up(self):
        drafts = iter(["Hot take one.", "Fight me two.", "Clean draft three."])
        with mock.patch.object(main_x.generate, "generate_post", side_effect=lambda *_a: next(drafts, None)), \
             mock.patch.object(main_x, "_log") as log:
            self.assertEqual(main_x._draft("topic", 200, [], "short"), ("Clean draft three.", ""))
            self.assertEqual(log.call_count, 2)
        with mock.patch.object(main_x.generate, "generate_post", return_value="Hot take forever."), \
             mock.patch.object(main_x, "_log"):
            body, why = main_x._draft("topic", 200, [], "short")
            self.assertIsNone(body)
            self.assertIn("hot take", why)


if __name__ == "__main__":
    unittest.main()
