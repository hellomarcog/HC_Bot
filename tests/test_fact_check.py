"""Tests for the fact-check pass: the rewrite of a draft is used only if it passes every content
check the draft would; otherwise the original draft stays. No network, nothing posted.

    .venv/bin/python -m unittest discover -s tests
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402
from src import generate, rules  # noqa: E402

DRAFT = "Judge on the turntable, coffee going cold."
CTX = rules.Context(config={"guardrails": {"blocked_words": []}})


class GeneratorSide(unittest.TestCase):
    def test_fact_check_parses_rewrite_and_length(self):
        reply = "Claims:\n- Judge exists\nREWRITE: Judge on the turntable."
        with mock.patch.object(generate, "_complete", return_value=reply):
            self.assertEqual(generate.fact_check(DRAFT, 200), "Judge on the turntable.")
            self.assertIsNone(generate.fact_check(DRAFT, 10))
        with mock.patch.object(generate, "_complete", return_value="no marker here"):
            self.assertIsNone(generate.fact_check(DRAFT, 200))

    def test_pick_best_reads_the_number(self):
        for answer, want in (("2", 1), ("Draft 3.", 2), ("nope", 0), ("9", 0), (None, 0)):
            with mock.patch.object(generate, "_complete", return_value=answer):
                self.assertEqual(generate.pick_best(["a", "b", "c"]), want, answer)


@mock.patch.object(main_x.generate, "pick_best", new=lambda *_a: 0)
class ChecksOnTheRewrite(unittest.TestCase):
    def _draft(self, rewrite):
        seen = []

        def fake_check(_draft, _budget):
            seen.append(rewrite)
            return rewrite

        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(main_x, "POST_LOG", Path(d) / "none.jsonl"), \
             mock.patch.object(main_x.generate, "generate_post", return_value=DRAFT), \
             mock.patch.object(main_x.generate, "fact_check", side_effect=fake_check):
            body, _why = main_x._draft("topic", 200, CTX, "short")
        return body, body == rewrite

    def test_clean_rewrite_is_used(self):
        self.assertEqual(self._draft("Judge on the turntable."), ("Judge on the turntable.", True))

    def test_rewrite_breaking_a_check_keeps_the_draft(self):
        for bad in ("Hot take: Judge rules.", "Judge rules #hardcore", "Judge — on the turntable."):
            self.assertEqual(self._draft(bad), (DRAFT, False), bad)

    def test_callers_checks_apply_to_the_rewrite(self):
        # There is no caller-specific check any more: one rule table, judged the same way for a draft
        # and for its rewrite.
        self.assertEqual(self._draft("yo @somebody, Judge rules."), (DRAFT, False))
        self.assertEqual(self._draft("Judge rules, see www.example.com"), (DRAFT, False))


if __name__ == "__main__":
    unittest.main()
