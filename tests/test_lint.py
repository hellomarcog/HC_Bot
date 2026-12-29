"""Tests for the draft lint: band/record-name openers and thin slang (main_x._lint).

    .venv/bin/python -m unittest discover -s tests
"""

import os
import unittest

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402

LINT = main_x.load_config()["platforms"]["x"]["posts"]["lint"]
SLANGY = "deadass son, this is mad good"


class BandOpener(unittest.TestCase):
    def test_band_and_record_openers_flagged(self):
        facts = main_x._music_facts()
        for text in ["Agnostic Front still hits", "Leeway was robbed", "SSD forever",
                     "Age of Quarrel at 6am", "Victim in Pain on repeat", "Bad Brains, end of story"]:
            self.assertIsNotNone(main_x._band_opener(text, facts), text)

    def test_ordinary_openers_pass(self):
        facts = main_x._music_facts()
        for text in ["In the 90s we had real shows", "Long Island raised me", "The deli guy said",
                     "Capone ate my sandwich", "Nobody wants this", ""]:
            self.assertIsNone(main_x._band_opener(text, facts), text)


class Slang(unittest.TestCase):
    def test_counts_whole_words_only(self):
        self.assertEqual(main_x._slang("Word to mother, my man", LINT["slang"]), ["word", "word to mother", "my man"])
        self.assertEqual(main_x._slang("Madball and the sonic boom", LINT["slang"]), [])

    def test_thin_slang_flagged_except_golden_girls(self):
        plain = "Hummus without tahini is a crime against chickpeas"
        self.assertIn("slang", main_x._lint(plain, "hummus", LINT))
        self.assertIsNone(main_x._lint(plain, "golden girls", LINT))
        self.assertIsNone(main_x._lint(SLANGY, "hummus", LINT))

    def test_band_opener_flagged_on_any_topic(self):
        self.assertIn("band", main_x._lint("Judge, " + SLANGY, "golden girls", LINT))


if __name__ == "__main__":
    unittest.main()
