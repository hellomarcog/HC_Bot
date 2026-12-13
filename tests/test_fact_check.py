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
from src import generate  # noqa: E402

DRAFT = "Judge on the turntable, coffee going cold."


class GeneratorSide(unittest.TestCase):
    def _post(self, rewrite, accept):
        with mock.patch.object(generate, "_complete", return_value=DRAFT), \
             mock.patch.object(generate, "fact_check", return_value=rewrite):
            return generate.generate_post("X (Twitter)", "topic", 200, [], "short", accept)

    def test_rewrite_used_when_accepted(self):
        self.assertEqual(self._post("Judge on the turntable.", lambda _t: True), "Judge on the turntable.")

    def test_draft_kept_when_rejected_or_failed(self):
        self.assertEqual(self._post("Judge on the turntable.", lambda _t: False), DRAFT)
        self.assertEqual(self._post(None, lambda _t: True), DRAFT)

    def test_fact_check_parses_rewrite_and_length(self):
        reply = "Claims:\n- Judge exists\nREWRITE: Judge on the turntable."
        with mock.patch.object(generate, "_complete", return_value=reply):
            self.assertEqual(generate.fact_check(DRAFT, 200), "Judge on the turntable.")
            self.assertIsNone(generate.fact_check(DRAFT, 10))
        with mock.patch.object(generate, "_complete", return_value="no marker here"):
            self.assertIsNone(generate.fact_check(DRAFT, 200))


class ChecksOnTheRewrite(unittest.TestCase):
    def _draft(self, rewrite, extra=None):
        seen = []

        def fake(_source, _prompt, _budget, _recent, _length, accept):
            ok = accept(rewrite)
            seen.append(ok)
            return rewrite if ok else DRAFT

        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(main_x, "POST_LOG", Path(d) / "none.jsonl"), \
             mock.patch.object(main_x.generate, "generate_post", side_effect=fake):
            body, _why = main_x._draft("topic", 200, [], "short", [], extra)
        return body, seen[0]

    def test_clean_rewrite_is_used(self):
        self.assertEqual(self._draft("Judge on the turntable."), ("Judge on the turntable.", True))

    def test_rewrite_breaking_a_check_keeps_the_draft(self):
        for bad in ("Hot take: Judge rules.", "Judge rules #hardcore", "Judge — on the turntable."):
            self.assertEqual(self._draft(bad), (DRAFT, False), bad)

    def test_callers_checks_apply_to_the_rewrite(self):
        config = {"guardrails": {"blocked_words": []}}
        extra = lambda t: main_x._rejection(t, [], config)  # noqa: E731
        self.assertEqual(self._draft("yo @somebody, Judge rules.", extra), (DRAFT, False))
        self.assertEqual(self._draft("Judge rules, see www.example.com", extra), (DRAFT, False))


if __name__ == "__main__":
    unittest.main()
