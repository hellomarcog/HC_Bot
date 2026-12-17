"""Tests for the rule registry in src/rules.py — the checks a self-written change can't touch, which
is why every rule here has to be able to fire. The reason string is what lands in the `retry` field of
logs/x_posts.jsonl, so rule hit rates are countable straight out of the log.

    .venv/bin/python -m unittest discover -s tests
"""

import unittest

from src import rules

CFG = {"guardrails": {"blocked_words": ["nazi", "condolence"]}}
CTX = rules.Context(
    config=CFG,
    recent=("Capone ate my pita again?", "Listen, nobody wanted that reissue."),
    past=("Real hardcore never needed a breakdown.",),
    same_topic=("picture it, a tub of paste.",),
    names=("Minor Threat said it all.",),
    start_words=rules.TOPIC_START_WORDS,
)

SAMPLES = {  # one draft that trips exactly one rule, so each rule can be checked on its own
    "mention": "yo @somebody, check this",
    "link": "Judge rules, see www.example.com",
    "blocked word": "the whole nazi thing",
    "near-duplicate": "Capone ate my pita again",
    "banned pattern": "That's not a breakdown, that's a nap.",
    "banned phrase": "Hot take: tahini matters.",
    "em dash": "Coffee going cold — record still spinning.",
    "reused opener": "Listen to the first Judge record.",
    "copied phrase": "REAL hardcore, never needed it",
    "same start": "picture it: Rose with pita.",
    "reused name": "Nobody tops Minor Threat.",
}


class RuleRegistry(unittest.TestCase):
    def test_registry_matches_the_documented_rules(self):
        # docs/post_rules.md section 3 lists these by name. A rule that disappears from the table
        # would otherwise go unnoticed, since the file itself is protected.
        self.assertEqual({name for name, _ in rules.RULES}, set(SAMPLES))

    def test_every_rule_can_still_fire(self):
        table = dict(rules.RULES)
        for name, sample in SAMPLES.items():
            self.assertIsNotNone(table[name](sample, CTX), f"{name} no longer fires")
            self.assertEqual(rules.check(sample, CTX), f"{name}: {table[name](sample, CTX)}", sample)

    def test_order_decides_the_reason_not_the_verdict(self):
        # A draft that trips a later rule is still rejected, even if the earlier rules are clean.
        self.assertEqual(rules.check("Listen to the first Judge record.",
                                    rules.Context(config=CFG, recent=("Listen, nobody wanted that reissue.",))),
                         "reused opener: listen")
        self.assertIsNone(rules.check("Judge on the turntable, coffee going cold.", rules.Context(config=CFG)))

    def test_a_rule_with_an_empty_list_cannot_fire(self):
        # That's how the caption path leaves the reused-name rule out of play: names=().
        self.assertIsNone(rules.reused_name("Nobody tops Minor Threat.", rules.Context(config=CFG)))
        self.assertEqual(rules.reused_name("Nobody tops Minor Threat.", CTX), "Minor Threat")


if __name__ == "__main__":
    unittest.main()
