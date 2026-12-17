"""Every rule that can stop a post, in one place.

Content checks are the boundary a self-written change cannot cross, and that boundary only holds if
the code implementing it lives where the change cannot edit it. While these rules lived in main_x.py,
the claim in CLAUDE.md was an instruction in a prompt rather than an enforced one: an approved change
could rewrite a rule, and the tests that check the rules were editable too. So the rules are here, on
src/self_code.py's protected list, as data — a name and a predicate — and each one is exercised by
tests/test_rules.py, which lives in tests/, also protected.

A rule is (name, fn): fn(text, ctx) returns the thing that made it fire, or None when the text is
fine. check() returns the first reason as "rule: thing" — the string logged as `retry`, so a rule's
hit rate can be counted straight out of logs/x_posts.jsonl. Order decides which reason gets reported,
not whether a post is allowed: every rule runs against every draft.

Rules read only from Context, the lists they are allowed to look at. A rule with an empty list can't
fire, which is how the caption path leaves the reused-name rule out of play. Lookbacks that hold for
every path live here; the same-start window is path-dependent (two words for topic posts, three for
captions), so the caller supplies that window.
"""

import difflib
import re
from dataclasses import dataclass
from datetime import timedelta

from src import decide

OPENER_LOOKBACK = 8  # no reusing the first word of this many recent posts
PHRASE_LOOKBACK = 40  # no 4-word phrase shared with this many past posts
SAME_TOPIC_OPENERS = 10  # no starting with the same words as this many same-topic posts
NAME_LOOKBACK = timedelta(days=30)  # no reusing a name from a same-topic post this recent
NEAR_DUPLICATE_RATIO = 0.6  # X bans duplicate and near-duplicate posts
TOPIC_START_WORDS = 2  # topic posts: same first two words
CAPTION_START_WORDS = 3  # captions: same first three words

BANNED_PATTERNS = [r"that's not .+?, that's", r"isn't .+?, it's",
                   r"(?<!puerto )\bricans?\b",  # ethnic shorthand: the persona writes "Puerto Rican"
                   r"</?[a-z_]+[^>]*>"]  # leaked markup like </parameter>, never part of a real post
BANNED_PHRASES = ["hot take", "unpopular opinion", "prove me wrong", "fight me"]


@dataclass(frozen=True)
class Context:
    """What the rules are allowed to look at, built once per post by the caller."""

    config: dict
    recent: tuple = ()  # recent posts, oldest first
    past: tuple = ()  # every past post, for the copied-phrase rule
    same_topic: tuple = ()  # same-topic posts the same-start rule should see
    names: tuple = ()  # same-topic posts inside NAME_LOOKBACK, for the reused-name rule
    topic_prompt: str = ""
    start_words: int = CAPTION_START_WORDS


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", lower(text).replace("’", "'"))


def lower(text: str) -> str:
    return text.lower().replace("’", "'")


def grams(text: str) -> set[tuple[str, ...]]:
    """Every 4-word sequence in the text, lowercased, hashtags and punctuation ignored."""
    w = words(re.sub(r"#\S+", " ", text))
    return {tuple(w[i : i + 4]) for i in range(len(w) - 3)}


def mention(text: str, ctx: Context) -> str | None:
    return "@" if "@" in text else None


def link(text: str, ctx: Context) -> str | None:
    for marker in ("http", "www."):
        if marker in text:
            return marker
    return None


def blocked_word(text: str, ctx: Context) -> str | None:
    return decide.blocked_word(text, ctx.config["guardrails"].get("blocked_words", []))


def near_duplicate(text: str, ctx: Context) -> str | None:
    for old in ctx.recent:
        if difflib.SequenceMatcher(None, lower(text), lower(old)).ratio() > NEAR_DUPLICATE_RATIO:
            return " ".join(words(old)[:4])
    return None


def banned_pattern(text: str, ctx: Context) -> str | None:
    for pattern in BANNED_PATTERNS:
        if re.search(pattern, lower(text)):
            return pattern
    return None


def banned_phrase(text: str, ctx: Context) -> str | None:
    for phrase in BANNED_PHRASES:
        if phrase in lower(text):
            return phrase
    return None


def em_dash(text: str, ctx: Context) -> str | None:
    return "—" if "—" in text else None


def reused_opener(text: str, ctx: Context) -> str | None:
    w = words(text)
    if w and w[0] in {(words(old) or [""])[0] for old in ctx.recent[-OPENER_LOOKBACK:]}:
        return w[0]
    return None


def copied_phrase(text: str, ctx: Context) -> str | None:
    """A 4-word phrase this draft shares with any past post."""
    mine = grams(text)
    for old in ctx.past:
        shared = mine & grams(old)
        if shared:
            return " ".join(min(shared))
    return None


def same_start(text: str, ctx: Context) -> str | None:
    """The first ctx.start_words words, if a post in ctx.same_topic starts with the same ones."""
    start = words(text)[: ctx.start_words]
    if len(start) == ctx.start_words and any(words(old)[: ctx.start_words] == start for old in ctx.same_topic):
        return " ".join(start)
    return None


def reused_name(text: str, ctx: Context) -> str | None:
    """A capitalized multi-word name (band, album, episode) in this draft that an earlier post also
    has. Names from the topic's own prompt (e.g. "Golden Girls") don't count."""
    for name in re.findall(r"[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)+", text):
        name = re.sub(r"^The\s+", "", name)  # "The Golden Girls" counts as "Golden Girls"
        if " " not in name or name.lower() in ctx.topic_prompt.lower():
            continue
        if any(name.lower() in old.lower() for old in ctx.names):
            return name
    return None


# The order a draft meets the rules. First four are the hard guardrails; the rest are the voice rules
# that keep posts from sounding canned.
RULES = [
    ("mention", mention),  # automated mentions need opt-in under X's rules
    ("link", link),
    ("blocked word", blocked_word),
    ("near-duplicate", near_duplicate),
    ("banned pattern", banned_pattern),
    ("banned phrase", banned_phrase),
    ("em dash", em_dash),
    ("reused opener", reused_opener),
    ("copied phrase", copied_phrase),
    ("same start", same_start),
    ("reused name", reused_name),
]


def check(text: str, ctx: Context) -> str | None:
    """The first rule this text breaks, as "rule: thing", or None if it passes them all."""
    for name, rule in RULES:
        match = rule(text, ctx)
        if match:
            return f"{name}: {match}"
    return None
