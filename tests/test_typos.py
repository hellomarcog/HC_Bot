"""Typos never touch names, hashtags, mentions or links, and never push a post over the limit."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import typos  # noqa: E402

CFG = {"chance": 1, "max": 2}


class Typos(unittest.TestCase):
    def test_protected_tokens_untouched(self):
        text = "YO Agnostic Front Victim in Pain still slaps #hardcorepunk https://example.com @someone"
        for seed in range(200):
            out = typos.add(text, CFG, 280, random.Random(seed))
            for keep in ("YO", "Agnostic", "Front", "Victim", "Pain", "#hardcorepunk",
                         "https://example.com", "@someone"):
                self.assertIn(keep, out)

    def test_changes_something_and_respects_length(self):
        text = "these deathcore kids always wildin about nothing"
        changed = 0
        for seed in range(200):
            out = typos.add(text, CFG, len(text), random.Random(seed))
            self.assertLessEqual(len(out), len(text))
            changed += out != text
        self.assertGreater(changed, 100)

    def test_lowercase_names_untouched(self):
        for seed in range(100):
            out = typos.add("dorothy and stan in the kitchen again", CFG, 280, random.Random(seed))
            self.assertIn("dorothy", out)
            self.assertIn("stan", out)

    def test_all_caps_sometimes(self):
        cfg = {"chance": 0, "all_caps": 0.5}
        outs = [typos.add("real ones knows", cfg, 280, random.Random(seed)) for seed in range(200)]
        self.assertTrue(40 < outs.count("REAL ONES KNOWS") < 160)
        self.assertEqual(set(outs), {"REAL ONES KNOWS", "real ones knows"})

    def test_off_when_unset(self):
        self.assertEqual(typos.add("never married never will", None, 280), "never married never will")
        self.assertEqual(typos.add("never married never will", {"chance": 0}, 280), "never married never will")


if __name__ == "__main__":
    unittest.main()
