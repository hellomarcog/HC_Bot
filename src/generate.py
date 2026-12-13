"""Generates in-character replies and original posts via the Claude API."""

import re
import os
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from src import favorites, tuning, usage

load_dotenv()

PERSONA_PATH = Path(__file__).resolve().parent.parent / "persona" / "system_prompt.md"
# Owner's choice 2026-12-13: Sonnet writes the drafts (several per post, so the cheap part), Opus
# picks the best one and fact-checks it (better judgment on comedy, voice, and facts).
DRAFT_MODEL = "claude-sonnet-5-5"
JUDGE_MODEL = "claude-opus-5-5"

_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
_base_persona = PERSONA_PATH.read_text()


def _persona() -> str:
    """The persona plus the voice notes the self-review has learned (persona/lessons.md) and the
    owner's /good and /bad marks (src/favorites.py), read fresh each call so changes apply to the
    next post."""
    out = _base_persona
    notes = tuning.lessons()
    if notes:
        out += f"\n\n## Lessons from reviewing your past posts\n\n{notes}\n"
    good, bad = favorites.examples()
    if good:
        out += ("\n\n## Posts of yours the owner loved\n\nThe energy and kind of joke to aim for."
                " Never copy or rework them.\n\n" + "\n".join(f"- {t}" for t in good) + "\n")
    if bad:
        out += ("\n\n## Posts of yours the owner didn't like\n\nAvoid whatever made these flat.\n\n"
                + "\n".join(f"- {t}" for t in bad) + "\n")
    return out


def generate_reply(source_description: str, post_text: str, max_chars: int | None = None) -> str | None:
    """Returns the reply text, or None if the model refused, produced no usable reply, or went
    over max_chars (the platform's hard length limit, if it has one)."""
    instruction = "Write your reply."
    if max_chars:
        # Ask for a bit under the hard limit so near-misses still fit.
        instruction += (
            f" It must fit in a single post: {max_chars - 30} characters or fewer, one paragraph,"
            " no line breaks."
        )
    content = f"Here's a post from {source_description}:\n\n{post_text.strip()}\n\n{instruction}"
    return _complete(content, DRAFT_MODEL, effort="low", max_chars=max_chars)


LENGTHS = {
    "short": "a short one-liner, under 100 characters",
    "medium": "a couple of sentences, roughly 120-180 characters",
}


def generate_post(
    source_description: str,
    topic: str,
    max_chars: int,
    recent_posts: list[str],
    length: str,
) -> str | None:
    """An original (non-reply) post about `topic`, in character. Returns None if refused, empty,
    or over max_chars. `recent_posts` are shown so the model doesn't repeat itself. `length` is
    "short", "medium", or "long" — mixing them keeps the feed from looking machine-made.
    Callers pick among several drafts (pick_best) and fact-check the winner (fact_check)."""
    recent = "\n".join(f"- {p}" for p in recent_posts) or "(none yet)"
    # "long" asks well under the hard limit: the model tends to overshoot by 10-30 characters.
    size = LENGTHS.get(length, f"{max_chars - 50} characters or fewer")
    content = (
        f"Write an original post for your account on {source_description}. Topic: {topic}\n\n"
        f"Your recent posts — don't repeat their takes, jokes, bands, or phrasing. Older ones may"
        f" sound tamer than you do now: write in the voice described above, not theirs:\n{recent}\n\n"
        f"Rules for this post: {size}, one paragraph, no line"
        " breaks. Write it the way a real person posts, not a polished caption. No hashtags,"
        " no @mentions, no links — hashtags get added separately. Only"
        " state facts (band names, records, episodes, cast) you're sure are accurate. Just the"
        " post text, nothing else."
    )
    # Medium effort: only a few posts a day, and accuracy on names/trivia matters more here.
    return _complete(content, DRAFT_MODEL, effort="medium", max_chars=max_chars)


def pick_best(drafts: list[str]) -> int:
    """Index of the draft the model would post: funniest, most in voice, most specific. Falls
    back to 0 if the answer can't be read."""
    listed = "\n".join(f"{i + 1}. {d}" for i, d in enumerate(drafts))
    content = (
        f"Here are {len(drafts)} drafts for your next post:\n\n{listed}\n\n"
        "Pick the one you'd actually post: the funniest, the most like you, the most specific, the"
        " one people would stop on and react to. If the owner marked posts they loved, lean toward"
        " that energy. Answer with just the number."
    )
    text = _complete(content, JUDGE_MODEL, effort="low", max_chars=None) or ""
    m = re.search(r"\d+", text)
    n = int(m.group(0)) - 1 if m else 0
    return n if 0 <= n < len(drafts) else 0


def fact_check(draft: str, max_chars: int) -> str | None:
    """A second pass over a finished draft: lists its specific factual claims and rewrites it to
    drop or soften any the model isn't highly confident of. Returns the rewrite, or None if
    refused, unparseable, or over max_chars (the caller then keeps the original draft)."""
    content = (
        f"Here's a draft post of yours:\n\n{draft.strip()}\n\n"
        "First list every specific factual claim in it: cast, characters, band members, release"
        " years, episode origins, record and track names, venues, dates. Then rewrite the draft,"
        " dropping or softening any claim you're not highly confident is correct. Keep everything"
        " else as it is: same voice, same opinions, about the same length, one paragraph, no line"
        " breaks. Don't add hashtags, @mentions, or links. If every claim holds up, repeat the draft"
        " unchanged.\n\nEnd with a line that says REWRITE: followed by the post text and nothing after it."
    )
    text = _complete(content, JUDGE_MODEL, effort="medium", max_chars=None)
    if not text or "REWRITE:" not in text:
        return None
    text = text.rsplit("REWRITE:", 1)[1].strip()
    if len(text) > max_chars:
        print(f"fact_check: dropped, {len(text)} chars > {max_chars}: {text!r}")
        return None
    return text or None


def _complete(user_content: str, model: str, effort: str, max_chars: int | None) -> str | None:
    response = _client.beta.messages.create(
        model=model,
        # Thinking is always on for these models and counts toward max_tokens, so leave headroom
        # beyond the short text itself.
        max_tokens=4000,
        output_config={"effort": effort},
        # The persona (several thousand tokens) is the same for every call while a post is being
        # made, so it's cached: one write per model, then reads at a twentieth of the price.
        system=[{"type": "text", "text": _persona(), "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user_content}],
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # a refused call re-runs on Anthropic's recommended fallback model
    )
    usage.record_claude(response.model, response.usage)  # every call costs, even dropped ones
    if response.stop_reason != "end_turn":  # refusal or cut off — don't post partial text
        print(f"generate: dropped, stop_reason={response.stop_reason} {response.stop_details or ''}")
        return None
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if max_chars and len(text) > max_chars:
        # Never post text the platform would reject or truncate.
        print(f"generate: dropped, {len(text)} chars > {max_chars}: {text!r}")
        return None
    return text or None
