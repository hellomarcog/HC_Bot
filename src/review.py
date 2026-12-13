"""Self-review: every other day the bot looks at its own recent posts and how they did, and sends
the owner up to MAX_SUGGESTIONS numbered improvements in Telegram. Nothing changes until the owner
approves (/approve in Telegram), and approved changes can only touch what src/tuning.py allows.

    python -m src.review            # review, if the last one was MIN_HOURS_BETWEEN+ hours ago
    python -m src.review --force    # review now
    python -m src.review --dry-run  # review and print it; don't send, save, or read X

Run daily by deploy/hc-bot-review.timer; the hour check makes it every other day. What it reads
from X: like/repost/reply/view counts for the bot's own posts, by id, through the official API —
nothing else (no search, no timelines, no other accounts).
"""

import argparse
import html
import json
import os
import re
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import anthropic
import yaml
from dotenv import load_dotenv

from src import favorites, tuning, usage

ROOT = Path(__file__).resolve().parent.parent
POST_LOG = ROOT / "logs" / "x_posts.jsonl"
METRICS_LOG = ROOT / "logs" / "x_metrics.jsonl"  # every stats read, for hashtag history
REVIEW_LOG = ROOT / "logs" / "reviews.jsonl"  # reviews and the owner's decisions on them
PENDING_PATH = ROOT / "data" / "review" / "pending.json"
CONFIG_PATH = ROOT / "config" / "config.yaml"
PERSONA_PATH = ROOT / "persona" / "system_prompt.md"

MODEL = "claude-opus-5-5"
MIN_HOURS_BETWEEN = 40  # the timer fires daily; this makes it every other day
METRICS_DAYS = 7  # re-read stats for posts this recent (engagement keeps coming in for days)
HISTORY_POSTS = 60  # past post texts shown for spotting repeated patterns
MAX_SUGGESTIONS = 4

load_dotenv(ROOT / ".env")

REVIEWER_SYSTEM = """You coach the writing for an X account run by a disclosed bot (its bio says it's a bot) that posts in character as the persona below. Your job is to make his posts better, judged by the owner's goals:

1. More human-like: reads like a real person typing, not a polished caption or an AI. His over-the-top street act (90s/2000s slang, cursing, occasional ALL CAPS, street-code talk) is the character, chosen by the owner: keep it and help it land, don't sand it off. Do flag it when the same few slang words or bits repeat. Watch for AI tells: tidy three-part lists, em dashes, "X isn't Y, it's Z" constructions, closing zingers on every post, "Prove me wrong" / "Unpopular opinion" crutches, too-even sentence rhythm.
2. More dynamic and less formulaic: varied openers, structures, lengths and energy. Compare against ALL the past posts given, not just the recent ones; name repeated patterns concretely.
3. More interesting: posts people would stop on, react to, or reply to. Use the engagement numbers, but they're small and noisy for a new account — weigh writing quality more than a 2-like difference.
4. Better hashtags for engagement and findability: real, established community tags (e.g. #NYHC), never trending/event tags, never spammy ones. Use the per-hashtag history.
5. More effective posting overall: topic mix, length mix, timing windows.

You can only suggest these kinds of change (the "change" field is a JSON string in exactly this shape):
- "lessons": the FULL new text of the lessons file, which is appended to the persona as voice notes (replaces the current lessons; keep what still works). Under 2500 characters. Concrete and specific ("vary openers: start mid-thought, with a fragment, or with what you're doing right now"), not generic advice. Don't mention bots, AI, or disclosure. Example: "- Stop opening with a genre name...\\n- ..."
- "topic_weights": {"<topic>": <0-5>, ...} for existing topics only (1 = normal). Example: {"hummus": 0.7, "debate": 1.5}
- "hashtags": {"<topic>": ["#Tag", ...]} — the full new list for each topic named, at most 4 tags. Example: {"hardcore": ["#NYHC", "#hxc", "#hardcorepunk"]}
- "lengths": {"short": n, "medium": n, "long": n} — relative weights 0-10.
- "hashtag_counts": [n, ...] — each post picks one at random; each 0-2. Example: [0, 1, 1, 2]
- "windows": [{"start": "HH:MM", "end": "HH:MM"}, ...] — 1-3 local (New York) windows inside 08:00-23:30, each at least an hour.
- "code_idea": a plain-language description of one small, specific code change that would help. If approved it is implemented automatically by Claude Code and must pass the guardrail tests; it can't touch guardrails, the approval/tuning code, X API access, Telegram, or the persona file, so don't propose changes that need those.

Off-limits — never suggest changing: the bot disclosure, the daily post cap or number of posts per day, blocked words or content rules, replying/mentioning/following (all banned by X's rules for this bot), trending-topic posting, or the persona's core identity and hard limits.

Give 0-4 suggestions, the highest-impact first; zero is fine if things are working. Each suggestion has two short sample posts written in his voice WITH that change applied (for "code_idea", samples may be empty), so the owner can see the effect. Samples must follow the persona's hard limits and contain no @mentions or links. Don't repeat a suggestion the owner rejected recently unless you have new evidence.

The persona:

"""

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "2-3 plain sentences: how the recent posts did and the main problem"},
        "best_post_id": {"type": "string", "description": "id of the strongest recent post, or empty"},
        "patterns": {"type": "array", "items": {"type": "string"}, "description": "formulaic patterns spotted, concretely"},
        "suggestions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": tuning.KINDS},
                    "title": {"type": "string", "description": "under 80 characters"},
                    "why": {"type": "string", "description": "one or two sentences, citing the evidence"},
                    "change": {"type": "string", "description": "JSON string in the shape for this kind"},
                    "samples": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["kind", "title", "why", "change", "samples"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "best_post_id", "patterns", "suggestions"],
    "additionalProperties": False,
}


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _append(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), **entry}) + "\n")


def _base_config() -> dict:
    return yaml.safe_load(CONFIG_PATH.read_text())


def _posted() -> list[dict]:
    return [e for e in _jsonl(POST_LOG) if e.get("posted") and e.get("id") and not e.get("dry_run")]


def _last_review() -> datetime | None:
    reviews = [e for e in _jsonl(REVIEW_LOG) if "review" in e]
    return datetime.fromisoformat(reviews[-1]["time"]) if reviews else None


def fetch_metrics(posts: list[dict]) -> None:
    """Reads current stats for the bot's posts from the last METRICS_DAYS days and logs them."""
    from src import x_api  # needs the X keys; dry runs skip it

    cutoff = (datetime.now() - timedelta(days=METRICS_DAYS)).isoformat()
    ids = [p["id"] for p in posts if p["time"] >= cutoff]
    for post_id, metrics in x_api.post_metrics(ids).items():
        _append(METRICS_LOG, {"id": post_id, **metrics})


def _latest_metrics() -> dict[str, dict]:
    latest = {}
    for e in _jsonl(METRICS_LOG):
        latest[e["id"]] = e  # later reads overwrite earlier ones
    return latest


def _stats_line(m: dict | None) -> str:
    if not m:
        return "no stats"
    return (f"{m.get('like_count', 0)} likes, {m.get('reply_count', 0)} replies, "
            f"{m.get('retweet_count', 0)} reposts, {m.get('impression_count', 0)} views")


def hashtag_stats(posts: list[dict], metrics: dict[str, dict]) -> list[str]:
    """Average likes and views per hashtag (and for no hashtag), over every post with stats."""
    by_tag = defaultdict(list)
    for p in posts:
        m = metrics.get(p["id"])
        if not m:
            continue
        for tag in re.findall(r"#\w+", p["text"]) or ["(no hashtag)"]:
            by_tag[tag].append(m)
    lines = []
    for tag, ms in sorted(by_tag.items(), key=lambda kv: -len(kv[1])):
        likes = sum(m.get("like_count", 0) for m in ms) / len(ms)
        views = sum(m.get("impression_count", 0) for m in ms) / len(ms)
        lines.append(f"{tag}: {len(ms)} posts, avg {likes:.1f} likes, {views:.0f} views")
    return lines


def _decisions() -> list[str]:
    """The owner's recent decisions, so the review doesn't re-pitch rejected ideas."""
    out = []
    for e in _jsonl(REVIEW_LOG)[-40:]:
        if "decision" in e:
            out.append(f"{e['time'][:10]} {e['decision']}: [{e['kind']}] {e['title']}")
    return out[-15:]


def build_prompt(posts: list[dict], metrics: dict[str, dict], since: datetime, config: dict) -> str:
    recent = [p for p in posts if p["time"] >= since.isoformat()]
    older = [p for p in posts if p["time"] < since.isoformat()][-HISTORY_POSTS:]
    fmt = lambda p: (f"- id {p['id']} | {p['time'][:16]} | {p.get('topic', '?')}"  # noqa: E731
                     f"{' | photo' if p.get('image') else ''} | {_stats_line(metrics.get(p['id']))}\n  {p['text']}")
    parts = [
        f"Today is {datetime.now():%A %Y-%m-%d}.",
        f"## Recent posts (since {since:%Y-%m-%d %H:%M}), with current stats\n" + ("\n".join(map(fmt, recent)) or "(none)"),
        "## Older posts, for spotting repeated patterns\n" + ("\n".join(map(fmt, older)) or "(none)"),
        "## Hashtag history (all posts with stats)\n" + ("\n".join(hashtag_stats(posts, metrics)) or "(no stats yet)"),
        "## Current tunable settings\n" + json.dumps(tuning.current(config), indent=1),
        "## The owner's recent decisions on past suggestions\n" + ("\n".join(_decisions()) or "(none yet)"),
        "## Posts the owner marked in Telegram (/good = loved, /bad = didn't like); the strongest signal"
        " of what they want, stronger than the engagement numbers\n"
        + ("\n".join(f"- {m['verdict']}: {m['text']}" for m in favorites.marks()[-30:]) or "(none yet)"),
        "Review these and give your suggestions.",
    ]
    return "\n\n".join(parts)


def run_review(dry_run: bool = False) -> dict | None:
    config = tuning.apply_overlay(_base_config())
    posts = _posted()
    if not dry_run:
        fetch_metrics(posts)
    metrics = _latest_metrics()
    since = _last_review() or datetime.now() - timedelta(days=2)
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # a refused review re-runs on Anthropic's recommended fallback model
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        system=REVIEWER_SYSTEM + PERSONA_PATH.read_text(),
        messages=[{"role": "user", "content": build_prompt(posts, metrics, since, config)}],
    )
    usage.record_claude(response.model, response.usage)
    if response.stop_reason != "end_turn":
        _append(REVIEW_LOG, {"review_failed": f"stop_reason={response.stop_reason}"})
        print(f"review failed: stop_reason={response.stop_reason}")
        return None
    result = json.loads(next(b.text for b in response.content if b.type == "text"))

    base = _base_config()
    suggestions, dropped = [], []
    for s in result["suggestions"][:MAX_SUGGESTIONS]:
        try:
            change = s["change"] if s["kind"] in ("lessons", "code_idea") else json.loads(s["change"])
            s["change"] = tuning.validate(s["kind"], change, base)
            suggestions.append(s)
        except (ValueError, TypeError, KeyError, AttributeError, json.JSONDecodeError) as e:
            dropped.append(f"[{s['kind']}] {s['title']}: {e}")
    for n, s in enumerate(suggestions, 1):
        s["n"] = n
    recent = [p for p in posts if p["time"] >= since.isoformat()]
    review = {
        "since": since.isoformat(timespec="minutes"),
        "posts": len(recent),
        "summary": result["summary"],
        "best": next((p for p in recent if p["id"] == result["best_post_id"]), None),
        "patterns": result["patterns"],
        "suggestions": suggestions,
        "dropped": dropped,
    }
    if dry_run:
        print(json.dumps(review, indent=1))
        return review
    _append(REVIEW_LOG, {"review": review})
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(review, indent=1))
    send_review(review, metrics)
    return review


# --- Telegram ---

def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _cut(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def format_review(review: dict, metrics: dict[str, dict] | None = None) -> str:
    metrics = metrics or _latest_metrics()
    since = datetime.fromisoformat(review["since"])
    lines = [f"<b>Self-review</b> · since {since:%a %b %-d} · {review['posts']} post(s)"]
    if review.get("best"):
        b = review["best"]
        lines.append(f"Best: “{_esc(_cut(b['text'], 90))}” ({_esc(_stats_line(metrics.get(b['id'])))})")
    lines += ["", _esc(review["summary"])]
    if review["patterns"]:
        lines += ["", "<b>Patterns</b>"] + [f"• {_esc(p)}" for p in review["patterns"][:4]]
    if not review["suggestions"]:
        lines += ["", "No changes suggested this time."]
    for s in review["suggestions"]:
        lines += ["", f"<b>{s['n']}. {_esc(s['title'])}</b> [{s['kind']}]", _esc(s["why"])]
        if s["samples"]:
            lines.append(f"<i>e.g. “{_esc(_cut(s['samples'][0], 200))}”</i>")
    if review["suggestions"]:
        nums = " ".join(str(s["n"]) for s in review["suggestions"])
        lines += ["", f"/approve {nums} · /reject · /details 1"]
    return "\n".join(lines)


def send_review(review: dict, metrics: dict[str, dict]) -> None:
    from src import telegram_bot

    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if chat_id:
        telegram_bot.send(int(chat_id), format_review(review, metrics))


def pending() -> dict | None:
    try:
        return json.loads(PENDING_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def details(n: int) -> str:
    review = pending()
    s = next((s for s in (review or {}).get("suggestions", []) if s["n"] == n), None)
    if not s:
        return "No pending suggestion with that number."
    change = s["change"] if isinstance(s["change"], str) else json.dumps(s["change"], indent=1)
    lines = [f"<b>{n}. {_esc(s['title'])}</b> [{s['kind']}]", _esc(s["why"]), "",
             "<b>Change</b>", f"<pre>{_esc(_cut(change, 2600))}</pre>"]
    for sample in s["samples"]:
        lines += ["", f"<i>“{_esc(sample)}”</i>"]
    return "\n".join(lines)


def decide_pending(numbers: list[int] | None, approve: bool) -> str:
    """Approves or rejects pending suggestions (None = all). Approved tuning changes are written
    (after a backup, for /undo) and the posting loop is restarted to pick them up."""
    review = pending()
    if not review or not review["suggestions"]:
        return "Nothing pending."
    chosen = [s for s in review["suggestions"] if numbers is None or s["n"] in numbers]
    if not chosen:
        return "No pending suggestion with that number."
    base = _base_config()
    done, building, tuned, code_ideas = [], [], [], []
    for s in chosen:
        entry = {"decision": "approved" if approve else "rejected", "kind": s["kind"], "title": s["title"]}
        if approve:
            value = tuning.validate(s["kind"], s["change"], base)  # re-checked at apply time
            entry["value"] = value  # exactly what was applied
            if s["kind"] == "code_idea":
                code_ideas.append((s["title"], value))  # launched after the tuning commit below
                building.append(s["n"])
            else:
                if not tuned:
                    tuning.backup()
                tuning.write(s["kind"], value)
                tuned.append(s)
        _append(REVIEW_LOG, entry)
        done.append(s["n"])
    git_result = None
    if tuned:
        # Every approved tuning change goes into git history, with its review date and titles.
        reviewed = _last_review()  # the pending review is always the newest one logged
        when = reviewed.strftime("%Y-%m-%d %H:%M") if reviewed else "latest"
        subject = tuned[0]["title"] if len(tuned) == 1 else f"{len(tuned)} changes from the {when[:10]} review"
        body = "\n".join(f"- [{s['kind']}] {s['title']}" for s in tuned)
        body += f"\n\nApproved in Telegram from the review of {when}."
        git_result = tuning.commit(subject, body)
    for title, value in code_ideas:
        # One tap (the owner's choice): Claude Code builds it, checks run, and it goes live in the
        # background (src/self_code.py), reporting back in Telegram. Launched after the tuning
        # commit so its worktree starts from the newest main.
        from src import self_code
        self_code.launch(self_code.enqueue(title, value))
    review["suggestions"] = [s for s in review["suggestions"] if s["n"] not in done]
    PENDING_PATH.write_text(json.dumps(review, indent=1))
    lines = [f"{'Approved' if approve else 'Rejected'} {len(done)} of {len(done) + len(review['suggestions'])}:"]
    for s in chosen:
        if not approve:
            lines.append(f"❌ {s['n']}. {s['title']}")
        elif s["n"] in building:
            lines.append(f"🔨 {s['n']}. {s['title']} (code change: building now, I'll message you with the result)")
        else:
            lines.append(f"✅ {s['n']}. {s['title']} ({s['kind'].replace('_', ' ')}: saved)")
    if tuned:
        restart = subprocess.run(["systemctl", "--user", "restart", "hc-bot-x"], capture_output=True, text=True)
        applied = ", ".join(str(n) for n in done if n not in building)
        lines += ["", f"Bot restarted, so {applied} {'is' if ',' not in applied else 'are'} live. /undo reverts {applied}."
                  if restart.returncode == 0 else
                  f"⚠️ {applied} saved, but the bot restart failed: {restart.stderr.strip()}\n/undo reverts {applied}."]
        if git_result not in ("pushed", "unchanged"):
            lines.append("⚠️ Saved, but " + ("couldn't push the record to GitHub (committed locally)."
                                            if git_result == "committed" else f"git record {git_result}"))
    if review["suggestions"]:
        lines += ["", "Still waiting: " + ", ".join(str(s["n"]) for s in review["suggestions"])]
    return "\n".join(lines)


def undo() -> str:
    name = tuning.undo()
    if not name:
        return "Nothing to undo."
    _append(REVIEW_LOG, {"decision": "undone", "kind": "backup", "title": name})
    tuning.commit(f"undo (restored the backup from {name})")
    subprocess.run(["systemctl", "--user", "restart", "hc-bot-x"], capture_output=True)
    return f"Undid the last approved change (from {name}) and restarted the bot."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="review now, however recent the last one")
    parser.add_argument("--dry-run", action="store_true", help="print the review; don't send/save/read X")
    args = parser.parse_args()
    last = _last_review()
    if not (args.force or args.dry_run) and last and datetime.now() - last < timedelta(hours=MIN_HOURS_BETWEEN):
        print(f"last review {last:%Y-%m-%d %H:%M}; next one after {MIN_HOURS_BETWEEN}h")
        return
    try:
        run_review(dry_run=args.dry_run)
    except Exception as e:  # tell the owner rather than fail silently on a timer
        _append(REVIEW_LOG, {"review_failed": f"{type(e).__name__}: {e}"})
        chat_id = os.environ.get("TELEGRAM_CHAT_ID")
        if chat_id and not args.dry_run:
            from src import telegram_bot
            telegram_bot.send(int(chat_id), f"⚠️ Self-review failed: {_esc(type(e).__name__)}: {_esc(str(e)[:300])}")
        raise


if __name__ == "__main__":
    main()
