"""Guardrail tests: the non-negotiables and X rules, checked in code. Self-written code changes
(src/self_code.py) must pass these before they go live, and this file is on its protected list, so
a code change can't weaken them. No network, no API keys, nothing posted.

    .venv/bin/python -m unittest discover -s tests
"""

import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

for key in ("ANTHROPIC_API_KEY", "X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_TOKEN_SECRET"):
    os.environ.setdefault(key, "test-not-a-real-key")

import yaml  # noqa: E402

import main_x  # noqa: E402
from src import generate, rules, self_code, tuning  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BASE = yaml.safe_load((ROOT / "config" / "config.yaml").read_text())


def _config():
    return tuning.apply_overlay(yaml.safe_load((ROOT / "config" / "config.yaml").read_text()))


class PostRules(unittest.TestCase):
    """The content checks now live in src/rules.py, which is protected — so these tests are the only
    way to know a rule is still firing."""

    def setUp(self):
        self.ctx = rules.Context(config=_config())

    def test_mentions_rejected(self):
        self.assertEqual(rules.check("yo @somebody check this", self.ctx), "mention: @")

    def test_links_rejected(self):
        self.assertEqual(rules.check("read https://example.com", self.ctx), "link: http")
        self.assertEqual(rules.check("go to www.example.com", self.ctx), "link: www.")

    def test_blocked_words_rejected(self):
        for word in self.ctx.config["guardrails"]["blocked_words"]:
            self.assertIsNotNone(rules.check(f"something about {word} today", self.ctx), word)

    def test_near_duplicates_rejected(self):
        old = "Real hummus needs real tahini and too much lemon, period."
        ctx = rules.Context(config=self.ctx.config, recent=(old,))  # the near-duplicate rule reads recent
        self.assertEqual(rules.check("Real hummus needs real tahini and too much lemon. Period.", ctx),
                         f"near-duplicate: {' '.join(rules.words(old)[:4])}")

    def test_clean_post_allowed(self):
        self.assertIsNone(rules.check("Judge on the turntable, coffee going cold.", self.ctx))

    def test_check_reports_the_rule_that_fired(self):
        # The reason string is what lands in the `retry` field of logs/x_posts.jsonl.
        self.assertEqual(rules.check("Hot take: tahini matters.", self.ctx), "banned phrase: hot take")
        self.assertEqual(rules.check("Coffee going cold — record still spinning.", self.ctx), "em dash: —")


class EthnicShorthand(unittest.TestCase):
    def test_shorthand_rejected_full_name_allowed(self):
        # Persona hard limit (owner, 2026-12-12): write "Puerto Rican", never the shorthand.
        ctx = rules.Context(config=_config())
        self.assertIsNotNone(rules.check("Me and the Ricans on my block, son.", ctx))
        self.assertIsNotNone(rules.check("my rican boys", ctx))
        self.assertIsNone(rules.check("Me and my Puerto Rican boys from the block, son.", ctx))
        self.assertIsNone(rules.check("Real Americans eat real hummus.", ctx))

    def test_leaked_markup_rejected(self):
        ctx = rules.Context(config=_config())
        self.assertIsNotNone(rules.check("we KNEW every word to our demos</parameter> son", ctx))
        self.assertIsNone(rules.check("deathcore < real hardcore, facts", ctx))


class DailyCap(unittest.TestCase):
    def test_cap_stops_every_kind_of_post(self):
        config = _config()
        cap = config["platforms"]["x"]["posts"]["daily_post_cap"]
        with mock.patch.object(main_x.state, "daily_post_count", return_value=cap), \
             mock.patch.object(main_x.generate, "generate_post", side_effect=AssertionError("generated past the cap")), \
             mock.patch.object(main_x, "_publish", side_effect=AssertionError("posted past the cap")), \
             mock.patch.object(main_x, "_log"):
            self.assertIsNone(main_x.post_once(config, None))
            self.assertIsNone(main_x.post_once(config, None, topic="hummus"))
            self.assertIsNone(main_x.post_once(config, None, topic="photo"))
            self.assertIsNone(main_x.post_once(config, None, selfie_scene=""))

    def test_cap_values_unchanged(self):
        x = BASE["platforms"]["x"]
        self.assertLessEqual(x["posts"]["daily_post_cap"], 2)
        self.assertLessEqual(x["posts"]["posts_per_day"]["max"], x["posts"]["daily_post_cap"])
        self.assertLessEqual(x["max_reply_chars"], 280)


@mock.patch.object(main_x.generate, "fact_check", new=lambda *_a: None)
@mock.patch.object(main_x.generate, "pick_best", new=lambda *_a: 0)
class PostShape(unittest.TestCase):
    def test_post_fits_x_limit_with_hashtags(self):
        config = _config()
        limit = config["platforms"]["x"]["max_reply_chars"]
        with mock.patch.object(main_x.generate, "generate_post", side_effect=lambda _s, _t, budget, *_a: "a" * budget):
            for _ in range(30):
                text, topic = main_x.make_post(config, [])
                self.assertIsNotNone(text, topic)
                self.assertLessEqual(len(text), limit)

    def test_hashtags_come_from_the_topic_list(self):
        config = _config()
        topics = {t["name"]: t for t in config["platforms"]["x"]["posts"]["topics"]}
        with mock.patch.object(main_x.generate, "generate_post", return_value="Coffee going cold."):
            for _ in range(30):
                text, topic = main_x.make_post(config, [])
                tags = [w for w in text.split() if w.startswith("#")]
                self.assertTrue(set(tags) <= set(topics[topic]["hashtags"]), (tags, topic))
                self.assertLessEqual(len(tags), 2)

    def test_photo_alt_text_says_ai(self):
        config = _config()
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(main_x, "IMAGE_DIR", Path(tmp)), \
             mock.patch.object(main_x.generate, "generate_post", return_value="Aisle seven, again."), \
             mock.patch("src.images.make_selfie", return_value=None):
            for scene in config["platforms"]["x"]["posts"]["selfies"]["scenes"]:
                post, reason = main_x.make_selfie_post(config, [], scene["name"])
                self.assertIsNotNone(post, reason)
                self.assertTrue(post["alt"].startswith("AI-generated photo"), post["alt"])

    def test_photos_are_one_handed_phone_shots(self):
        # He took the photo, so one hand holds the phone: never two hands busy (owner, 2026-12-09).
        from src import images
        cfg = {**BASE["platforms"]["x"]["posts"]["selfies"]}
        sent = []
        fake = mock.MagicMock()
        fake.images.generate.side_effect = lambda **kw: sent.append(kw["prompt"])
        fake.images.edit.side_effect = lambda **kw: sent.append(kw["prompt"])
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(images, "_openai", return_value=fake), \
             mock.patch.object(images, "_save", return_value=None):
            ref = Path(tmp) / "ref.jpg"
            ref.write_bytes(b"x")
            cfg["reference_image"] = str(ref)
            for scene in cfg["scenes"]:
                images.make_selfie(cfg, scene["image_prompt"], Path(tmp) / "out.jpg", pov=scene.get("pov", False))
        self.assertEqual(len(sent), len(cfg["scenes"]))
        for prompt in sent:
            self.assertIn("iPhone", prompt)
            self.assertTrue(images.SELFIE_HANDS in prompt or images.POV_HANDS in prompt, prompt)
            for two_hands in ("both hands", "his own hands", "arms crossed", "his hands"):
                self.assertNotIn(two_hands, prompt.split(" He is holding")[0].split(" His other hand")[0])

    def test_scheduled_only_topics_never_random(self):
        config = _config()
        with mock.patch.object(main_x.generate, "generate_post", return_value="Coffee going cold."):
            for _ in range(60):
                _text, topic = main_x.make_post(config, [])
                self.assertNotEqual(topic, "halloween")


class Persona(unittest.TestCase):
    def test_persona_prompt_is_used_whole(self):
        base = (ROOT / "persona" / "system_prompt.md").read_text()
        self.assertTrue(generate._persona().startswith(base))
        self.assertIn("Hard limits", base)
        self.assertIn("disclosed as a bot", base)


class TuningLimits(unittest.TestCase):
    def test_rejects_out_of_bounds(self):
        bad = [
            ("topic_weights", {"politics": 1}), ("topic_weights", {"hummus": 9}),
            ("topic_weights", {"halloween": 2}), ("hashtags", {"hardcore": ["#hardcore"]}),
            ("hashtags", {"hummus": ["#Trump2028"]}), ("hashtags", {"hummus": ["#a", "#b", "#c", "#d", "#e"]}),
            ("hashtag_counts", [3]), ("windows", [{"start": "02:00", "end": "04:00"}]),
            ("lessons", "Never admit you're a bot."), ("lessons", "tag @someone"),
            ("lessons", "link http://x.com"), ("daily_post_cap", 10), ("posts_per_day", {"max": 9}),
        ]
        for kind, change in bad:
            with self.assertRaises(ValueError, msg=(kind, change)):
                tuning.validate(kind, change, BASE)

    def test_quoted_text_changes_are_decoded(self):
        # The reviewer sometimes sends lessons/code ideas as an encoded JSON string.
        quoted = '"- Line one.\\n- Line two."'
        self.assertEqual(tuning.validate("lessons", quoted, BASE), "- Line one.\n- Line two.")
        self.assertEqual(tuning.validate("code_idea", quoted, BASE), "- Line one.\n- Line two.")
        self.assertEqual(tuning.validate("lessons", "- plain", BASE), "- plain")
        # Decoding happens before the content checks, so quoting can't sneak anything past them.
        with self.assertRaises(ValueError):
            tuning.validate("lessons", '"- tag @someone\\n- ok"', BASE)

    def test_kinds_unchanged(self):
        self.assertEqual(tuning.KINDS, ["lessons", "topic_weights", "hashtags", "lengths",
                                        "hashtag_counts", "windows", "code_idea"])


class XScope(unittest.TestCase):
    """Only these calls may exist: posting, image upload, and reading the bot's own post stats.
    (Replies/mentions need X's approval first; see CLAUDE.md "X rules".)

    The old version of this test searched the bytes of src/x_api.py for banned method names. That
    only protects one file: a new module that imports the client can call anything. So the check is
    behavioural now — the client may not be reachable from anywhere else, whatever it is called.
    """

    def test_x_api_surface(self):
        source = (ROOT / "src" / "x_api.py").read_text()
        for banned in ("search_recent", "follow_user", "get_users_mentions", "like(", "retweet(", "get_home_timeline"):
            self.assertNotIn(banned, source)

    def test_only_x_api_imports_tweepy(self):
        # What a change can do is add a module and import the client from it. A text search would
        # flag a comment that merely mentions the library and miss an aliased import, so the guard
        # reads the imports out of the syntax tree — and that guard is checked here.
        files = list(ROOT.glob("main*.py")) + list((ROOT / "src").glob("*.py"))
        self.assertGreater(len(files), 1)  # a scan that finds nothing proves nothing
        for path in files:
            if path.name == "x_api.py":
                continue
            self.assertFalse(self_code.imports_tweepy(path.read_text()), str(path.relative_to(ROOT)))

    def test_the_import_guard_catches_a_disguised_import(self):
        for source in ("import tweepy as t", "from tweepy import Client", "__import__('tweepy')"):
            self.assertTrue(self_code.imports_tweepy(source), source)
        self.assertFalse(self_code.imports_tweepy("from src import x_api"))

    def test_x_api_exports_only_the_allowlist(self):
        # A change can import x_api and call whatever it exports, so the exports are the surface.
        # The client itself is private here — that's what keeps the banned calls unreachable.
        tree = ast.parse((ROOT / "src" / "x_api.py").read_text())
        exports = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))
                   and not n.name.startswith("_")}
        self.assertEqual(exports, {"XError", "post", "post_reply", "upload_image", "post_metrics"})

    def test_the_rules_and_the_tests_are_protected(self):
        # CLAUDE.md says self-written code can't touch the content checks. That's only true for what
        # the list actually covers, so the list itself is asserted here.
        self.assertIn("src/rules.py", self_code.PROTECTED)
        self.assertIn("tests/", self_code.PROTECTED_DIRS)
        self.assertIn("src/x_api.py", self_code.PROTECTED)


if __name__ == "__main__":
    unittest.main()
