"""Best-of-several drafts, situations, and the owner's /good and /bad marks. No network."""
import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import main_x  # noqa: E402
from src import favorites, generate, rules  # noqa: E402

CFG = {"guardrails": {"blocked_words": []}}
CTX = rules.Context(config=CFG)


class BestOf(unittest.TestCase):
    def _run(self, drafts, pick=0, rewrite=None):
        it = iter(drafts)
        seen = {}

        def fake_pick(cands):
            seen["candidates"] = list(cands)
            return pick

        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(main_x, "POST_LOG", Path(d) / "none.jsonl"), \
             mock.patch.object(main_x, "_log"), \
             mock.patch.object(main_x.generate, "generate_post", side_effect=lambda *_a: next(it, None)), \
             mock.patch.object(main_x.generate, "pick_best", side_effect=fake_pick), \
             mock.patch.object(main_x.generate, "fact_check", return_value=rewrite):
            body, _why = main_x._draft("topic", 200, CTX, "short")
        return body, seen.get("candidates")

    def test_picks_among_passing_drafts_only(self):
        body, cands = self._run(["Hot take one.", "Capone ate my pita.", "Fight me two.",
                                 "Gym kid filming again.", "Deli out of pita."], pick=1)
        self.assertEqual(cands, ["Capone ate my pita.", "Gym kid filming again."])  # CANDIDATES = 2
        self.assertEqual(body, "Gym kid filming again.")

    def test_single_passing_draft_skips_the_pick(self):
        body, cands = self._run(["Hot take one.", "Capone ate my pita."])
        self.assertEqual(body, "Capone ate my pita.")
        self.assertIsNone(cands)

    def test_fact_check_rewrite_must_pass_checks(self):
        drafts = ["Capone ate my pita.", "Gym kid filming again.", "Deli out of pita."]
        self.assertEqual(self._run(drafts, rewrite="Capone ate the pita.")[0], "Capone ate the pita.")
        self.assertEqual(self._run(drafts, rewrite="Hot take: Capone.")[0], "Capone ate my pita.")

    def test_bounded_attempts(self):
        calls = []
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(main_x, "POST_LOG", Path(d) / "none.jsonl"), \
             mock.patch.object(main_x, "_log"), \
             mock.patch.object(main_x.generate, "generate_post",
                               side_effect=lambda *_a: calls.append(1) or "Hot take forever."):
            body, why = main_x._draft("topic", 200, CTX, "short")
        self.assertIsNone(body)
        self.assertEqual(len(calls), main_x.MAX_DRAFTS)


class Situations(unittest.TestCase):
    CFG = {"situations": {"chance": 1, "list": [
        {"text": "any topic"}, {"text": "hummus only", "topics": ["hummus"]}]}}

    def test_topic_filter(self):
        seen = {main_x._situation(self.CFG, "deathcore", random.Random(i)) for i in range(50)}
        self.assertEqual(seen, {"any topic"})
        seen = {main_x._situation(self.CFG, "hummus", random.Random(i)) for i in range(50)}
        self.assertEqual(seen, {"any topic", "hummus only"})

    def test_off(self):
        self.assertIsNone(main_x._situation({}, "hummus"))
        cfg = {"situations": {"chance": 0, "list": [{"text": "x"}]}}
        self.assertIsNone(main_x._situation(cfg, "hummus"))


class Models(unittest.TestCase):
    def test_sonnet_drafts_opus_judges_persona_cached(self):
        sent = []
        fake = mock.MagicMock()
        fake.beta.messages.create.side_effect = lambda **kw: sent.append(kw) or mock.MagicMock(
            stop_reason="end_turn", content=[mock.MagicMock(type="text", text="1")], model=kw["model"])
        with mock.patch.object(generate, "_client", fake), mock.patch.object(generate.usage, "record_claude"):
            generate.generate_post("X (Twitter)", "topic", 200, [], "short")
            generate.pick_best(["a", "b"])
            generate.fact_check("a", 200)
        self.assertEqual([k["model"] for k in sent],
                         ["claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5-5"])
        for k in sent:
            self.assertEqual(k["system"][0]["cache_control"], {"type": "ephemeral"})


class Favorites(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        log = d / "x_posts.jsonl"
        posts = [{"posted": True, "id": str(i), "topic": "t", "text": f"post {i}"} for i in range(1, 4)]
        posts.insert(1, {"posted": True, "id": "dry", "text": "dry run", "dry_run": True})
        log.write_text("".join(json.dumps(p) + "\n" for p in posts))
        self.patches = [mock.patch.object(favorites, "POST_LOG", log),
                        mock.patch.object(favorites, "FAVORITES_PATH", d / "favorites.jsonl")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_mark_latest_and_earlier(self):
        self.assertEqual(favorites.mark("good")["text"], "post 3")
        self.assertEqual(favorites.mark("bad", 3)["text"], "post 1")  # dry runs don't count
        self.assertIsNone(favorites.mark("good", 9))
        self.assertEqual(favorites.examples(), (["post 3"], ["post 1"]))

    def test_remark_replaces(self):
        favorites.mark("good", 2)
        favorites.mark("bad", 2)
        self.assertEqual(favorites.examples(), ([], ["post 2"]))

    def test_marks_reach_the_persona(self):
        favorites.mark("good")
        with mock.patch.object(generate.tuning, "lessons", return_value=""):
            persona = generate._persona()
        self.assertIn("Posts of yours the owner loved", persona)
        self.assertIn("- post 3", persona)


if __name__ == "__main__":
    unittest.main()
