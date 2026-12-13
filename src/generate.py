"""Generates in-character replies and original posts via the Claude API."""

import os
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from src import tuning, usage

load_dotenv()

PERSONA_PATH = Path(__file__).resolve().parent.parent / "persona" / "system_prompt.md"
MODEL = "claude-sonnet-5-5"

_client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
_base_persona = PERSONA_PATH.read_text()


def _persona() -> str:
    """The persona plus the voice notes the self-review has learned (persona/lessons.md), read
    fresh each call so an approved change applies to the next post."""
    notes = tuning.lessons()
    if not notes:
        return _base_persona
    return f"{_base_persona}\n\n## Lessons from reviewing your past posts\n\n{notes}\n"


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
    return _complete(content, effort="low", max_chars=max_chars)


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
    accept=None,
) -> str | None:
    """An original (non-reply) post about `topic`, in character. Returns None if refused, empty,
    or over max_chars. `recent_posts` are shown so the model doesn't repeat itself. `length` is
    "short", "medium", or "long" — mixing them keeps the feed from looking machine-made.
    The draft then gets one fact_check() pass; the rewrite replaces it only if `accept(rewrite)`
    (the caller's content checks) says so."""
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
    draft = _complete(content, effort="medium", max_chars=max_chars)
    if draft is None or accept is None:
        return draft
    checked = fact_check(draft, max_chars)
    if checked is None or checked == draft or not accept(checked):
        return draft
    print(f"fact_check: rewrote {draft!r} -> {checked!r}")
    return checked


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
    text = _complete(content, effort="medium", max_chars=None)
    if not text or "REWRITE:" not in text:
        return None
    text = text.rsplit("REWRITE:", 1)[1].strip()
    if len(text) > max_chars:
        print(f"fact_check: dropped, {len(text)} chars > {max_chars}: {text!r}")
        return None
    return text or None


def _complete(user_content: str, effort: str, max_chars: int | None) -> str | None:
    response = _client.messages.create(
        model=MODEL,
        # Thinking is always on for this model and counts toward max_tokens, so leave headroom
        # beyond the short text itself.
        max_tokens=4000,
        output_config={"effort": effort},
        system=_persona(),
        messages=[{"role": "user", "content": user_content}],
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
