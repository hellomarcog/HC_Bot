"""Tests for main_x._stale(): drafts reusing banned phrasings or recent openers get regenerated.

    .venv/bin/python -m unittest discover -s tests
"""

import os
import unittest
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402
from src import rules  # noqa: E402

CFG = {"guardrails": {"blocked_words": []}}


def ctx(recent=()):
    # check() runs every rule; with the other lists empty this is the phrasing rules on their own.
    return rules.Context(config=CFG, recent=tuple(recent), past=tuple(recent))


@mock.patch.object(main_x.generate, "fact_check", new=lambda *_a: None)
@mock.patch.object(main_x.generate, "pick_best", new=lambda *_a: 0)
class StaleDrafts(unittest.TestCase):
    def test_banned_patterns(self):
        self.assertIsNotNone(rules.check("That's not a breakdown, that's a nap.", ctx()))
        self.assertIsNotNone(rules.check("Store hummus isn’t food, it's paste.", ctx()))

    def test_banned_phrases(self):
        for text in ("Hot take: tahini matters.", "unpopular opinion, Rose was right", "Prove me wrong.", "FIGHT ME"):
            self.assertIsNotNone(rules.check(text, ctx()), text)

    def test_em_dash(self):
        self.assertIsNotNone(rules.check("Coffee going cold — record still spinning.", ctx()))

    def test_recent_opener(self):
        recent = ["Listen, nobody wanted that reissue."] + ["Filler post number %d here." % i for i in range(8)]
        self.assertIsNone(rules.check("Listen to the first Judge record.", ctx(recent)))  # 9 posts back
        self.assertIsNotNone(rules.check("Filler is a lifestyle.", ctx(recent)))

    def test_shared_phrase(self):
        recent = ["Picture it. Sicily, 1922. A man and his chickpeas."] + ["Other post %d." % i for i in range(30)]
        self.assertIsNotNone(rules.check("And now: picture it, Sicily 1922, again.", ctx(recent)))

    def test_clean_draft(self):
        self.assertIsNone(rules.check("Judge on the turntable, coffee going cold.", ctx(["Sophia would hate this pita."])))

    def test_retries_then_gives_up(self):
        drafts = iter(["Hot take one.", "Fight me two.", "Clean draft three."])
        with mock.patch.object(main_x.generate, "generate_post", side_effect=lambda *_a: next(drafts, None)), \
             mock.patch.object(main_x, "_log") as log:
            self.assertEqual(main_x._draft("topic", 200, ctx(), "short"), ("Clean draft three.", ""))
            self.assertEqual(log.call_count, 2)
        with mock.patch.object(main_x.generate, "generate_post", return_value="Hot take forever."), \
             mock.patch.object(main_x, "_log"):
            body, why = main_x._draft("topic", 200, ctx(), "short")
            self.assertIsNone(body)
            self.assertIn("hot take", why)


if __name__ == "__main__":
    unittest.main()
