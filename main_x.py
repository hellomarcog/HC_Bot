"""Main run loop for X: in-character original posts via the official API, on a human-ish schedule.

    python main_x.py                        # run for real (posts to X)
    python main_x.py --dry-run              # sample week's schedule + a few posts; post nothing
    python main_x.py --make-reference       # generate the selfie character's reference face
    python main_x.py --selfie "hummus aisle" --dry-run  # make a selfie post, save it, don't post
    python main_x.py --selfie "hummus aisle"            # make a selfie post and post it now

The bot does not read X or reply to anyone: X's Automation Rules ban keyword-search
auto-replies and scripting the X website, and AI reply bots need X's written approval.

Some scheduled posts are AI-generated "selfies" of the character with a caption (see
`platforms.x.posts.selfies` in config and src/images.py); every one carries the configured label.

Scheduling: each day the bot decides up front how many posts to make (sometimes none) and
picks random times for them inside the configured windows, at least min_gap_minutes apart.
"""

import argparse
import difflib
import json
import os
import random
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from src import control, decide, generate, state, tuning, typos

CONFIG_PATH = "config/config.yaml"
POST_LOG = Path("logs/x_posts.jsonl")
IMAGE_DIR = Path("data/images/posts")
DAY_PLAN = Path("data/x_day_plan.json")  # today's remaining slots, reloaded after a restart
DRY_RUN_POSTS = 3
LENGTH_WEIGHTS = {"short": 3, "medium": 4, "long": 2}
MAX_LATENESS = timedelta(minutes=30)  # skip a slot rather than post this long after it
RETRIES = 3  # attempts per slot when an API can't be reached (e.g. Wi-Fi/DNS drops)
RETRY_DELAY = timedelta(minutes=5)
POLL_SECONDS = 30  # how often the loop checks for Telegram commands (src/control.py)


def load_config() -> dict:
    """config.yaml with the self-review's approved tuning (config/tuning.yaml) laid over it."""
    with open(CONFIG_PATH) as f:
        return tuning.apply_overlay(yaml.safe_load(f))


def _log(entry: dict) -> None:
    POST_LOG.parent.mkdir(exist_ok=True)
    entry = {"time": datetime.now().isoformat(timespec="seconds"), **entry}
    with POST_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def plan_day(posts_cfg: dict, day: date) -> list[datetime]:
    """Random post times for `day`, or [] on a skip day."""
    if random.random() < posts_cfg["skip_day_chance"]:
        return []
    tz = ZoneInfo(posts_cfg["timezone"])
    windows = []
    for w in posts_cfg["windows"]:
        start = datetime.combine(day, datetime.strptime(w["start"], "%H:%M").time(), tz)
        end = datetime.combine(day, datetime.strptime(w["end"], "%H:%M").time(), tz)
        windows.append((start, end))
    total = sum((end - start).total_seconds() for start, end in windows)
    count = random.randint(posts_cfg["posts_per_day"]["min"], posts_cfg["posts_per_day"]["max"])
    gap = timedelta(minutes=posts_cfg["min_gap_minutes"])
    for _ in range(100):  # retry until the gaps work out
        times = []
        for _ in range(count):
            # Pick a window weighted by its length, then a random second within it.
            start, end = random.choices(windows, weights=[(e - s).total_seconds() / total for s, e in windows])[0]
            times.append(start + timedelta(seconds=random.uniform(0, (end - start).total_seconds())))
        times.sort()
        if all(b - a >= gap for a, b in zip(times, times[1:])):
            return times
    return times[:1]  # couldn't fit them all with the gap; post once instead


def special_day(posts_cfg: dict, day: date) -> list[tuple[datetime, str | None]] | None:
    """Fixed (time, topic) slots for `day` from `special_days` in config, or None if it's a normal
    day. These replace the random plan for that day (no skip-day roll); the cap still applies."""
    days = {str(k): v for k, v in (posts_cfg.get("special_days") or {}).items()}
    if day.isoformat() not in days:
        return None
    tz = ZoneInfo(posts_cfg["timezone"])
    return [
        (datetime.combine(day, datetime.strptime(slot["time"], "%H:%M").time(), tz), slot.get("topic"))
        for slot in days[day.isoformat()]
    ]


def _rejection(text: str, recent: list[str], config: dict) -> str | None:
    """Why this post must not go out, or None if it's fine. Simple checks, easy to tune."""
    if "@" in text:
        return "contains an @mention"  # automated mentions need opt-in under X's rules
    if "http" in text or "www." in text:
        return "contains a link"
    word = decide.blocked_word(text, config["guardrails"].get("blocked_words", []))
    if word:
        return f"blocked word: {word}"
    for old in recent:
        if difflib.SequenceMatcher(None, text.lower(), old.lower()).ratio() > 0.6:
            return "too similar to a recent post"  # X bans duplicate/near-duplicate posts
    return None


BANNED_PATTERNS = [r"that's not .+?, that's", r"isn't .+?, it's",
                   r"(?<!puerto )\bricans?\b",  # ethnic shorthand: the persona writes "Puerto Rican"
                   r"</?[a-z_]+[^>]*>"]  # leaked markup like </parameter>, never part of a real post
BANNED_PHRASES = ["hot take", "unpopular opinion", "prove me wrong", "fight me"]
OPENER_LOOKBACK = 8  # no reusing the first word of this many recent posts
PHRASE_LOOKBACK = 40  # no 4-word phrase shared with this many recent posts


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def _stale(text: str, recent: list[str]) -> str | None:
    """Which tired-phrasing rule this draft breaks, or None. Rejected drafts get regenerated."""
    lower = text.lower().replace("’", "'")
    for pattern in BANNED_PATTERNS:
        if re.search(pattern, lower):
            return f"banned pattern: {pattern}"
    for phrase in BANNED_PHRASES:
        if phrase in lower:
            return f"banned phrase: {phrase}"
    if "—" in text:
        return "em dash"
    words = _words(text)
    if words and words[0] in {(_words(old) or [""])[0] for old in recent[-OPENER_LOOKBACK:]}:
        return f"same opener as a recent post: {words[0]}"
    phrase = _copied(text, recent[-PHRASE_LOOKBACK:])
    if phrase:
        return f"4-word phrase from a recent post: {phrase}"
    return None


def _grams(text: str) -> set[tuple[str, ...]]:
    """Every 4-word sequence in the text, lowercased, hashtags and punctuation ignored."""
    words = _words(re.sub(r"#\S+", " ", text))
    return {tuple(words[i : i + 4]) for i in range(len(words) - 3)}


def _copied(text: str, earlier: list[str]) -> str | None:
    """A 4-word phrase this draft shares with any of `earlier`, or None."""
    grams = _grams(text)
    for old in earlier:
        shared = grams & _grams(old)
        if shared:
            return " ".join(min(shared))
    return None


SAME_TOPIC_OPENERS = 10  # no starting with the same two words as this many same-topic posts


CANDIDATES = 2  # drafts that pass every check; the best one is picked (generate.pick_best)
MAX_DRAFTS = 5  # generation calls per post at most, passing or not


def _draft(
    topic: str, budget: int, recent: list[str], length: str, same_topic: list[str] = [], extra=None
) -> tuple[str | None, str]:
    """Generates up to CANDIDATES drafts that pass every check (_stale(), no 4-word phrase copied
    from any past post, not the same first two words as one of the last SAME_TOPIC_OPENERS
    `same_topic` posts, and `extra`: the caller's own checks, text -> reason or None), trying at
    most MAX_DRAFTS times. Copied phrases are fed back as "do not reuse". The model then picks the
    best candidate, and that one gets the fact-check rewrite if the rewrite passes the same
    checks. Returns (body, "") or (None, reason)."""
    history = _past_posts(None) + list(recent)

    def check(text: str) -> tuple[str | None, str | None]:
        """(rule the text breaks or None, phrase it copies or None)."""
        phrase = _copied(text, history)
        start = _same_start(text, same_topic[-SAME_TOPIC_OPENERS:], 2)
        rule = _stale(text, recent)
        if rule is None and phrase:
            rule = f"4-word phrase from a past post: {phrase}"
        if rule is None and start:
            rule = f"same first two words as a recent same-topic post: {start}"
        if rule is None and extra:
            rule = extra(text)
        return rule, phrase

    passing, avoid, rule, body = [], [], "no usable text (refused, empty, or too long)", None
    for attempt in range(MAX_DRAFTS):
        if len(passing) >= CANDIDATES:
            break
        prompt = topic + "".join(f"\n\ndo not reuse: {p}" for p in avoid)
        body = generate.generate_post("X (Twitter)", prompt, budget, recent[-20:], length)
        if body is None:
            continue
        rule, phrase = check(body)
        if rule is None:
            if body not in passing:
                passing.append(body)
            continue
        if phrase:
            avoid.append(phrase)
        print(f"draft rejected ({rule}): {body!r}")
        _log({"retry": rule, "attempt": attempt + 1, "text": body})
    if not passing:
        return None, f"no draft passed after {MAX_DRAFTS} tries, last: {rule} — {body!r}"
    best = passing[0] if len(passing) == 1 else passing[generate.pick_best(passing)]
    if len(passing) > 1:
        _log({"picked": best, "from": passing})
    checked = generate.fact_check(best, budget)
    if checked and checked != best:
        why = ("added a hashtag" if "#" in checked else None) or check(checked)[0]
        _log({"fact_check": f"kept the draft: {why}" if why else "used the rewrite", "text": checked})
        if why is None:
            print(f"fact_check: rewrote {best!r} -> {checked!r}")
            best = checked
    return best, ""


TOPIC_LOOKBACK = 15  # earlier posts on the same topic shown to the model
NAME_LOOKBACK = timedelta(days=30)  # no reusing a capitalized name from same-topic posts this recent


def _past_posts(topic: str | None, since: datetime | None = None) -> list[str]:
    """Posts already made under this log topic (e.g. "hummus" or "selfie: hummus aisle"; None = every
    topic), oldest first, trailing hashtags stripped. `since` keeps only posts logged after that time."""
    if not POST_LOG.exists():
        return []
    posts = []
    with POST_LOG.open() as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not (e.get("posted") and topic in (None, e.get("topic")) and e.get("text")):
                continue
            if since and datetime.fromisoformat(e["time"]) < since:
                continue
            posts.append(re.sub(r"(\s+#\S+)+\s*$", "", e["text"]))
    return posts


def _reused_name(text: str, earlier: list[str], topic_prompt: str) -> str | None:
    """A capitalized multi-word name (band, album, episode) in this draft that an earlier post also
    has, or None. Names from the topic's own prompt (e.g. "Golden Girls") don't count."""
    for name in re.findall(r"[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)+", text):
        name = re.sub(r"^The\s+", "", name)  # "The Golden Girls" counts as "Golden Girls"
        if " " not in name or name.lower() in topic_prompt.lower():
            continue
        if any(name.lower() in old.lower() for old in earlier):
            return name
    return None


def _with_hint(prompt: str, hint: str | None) -> str:
    """Adds the owner's guidance from Telegram (/next) to a topic prompt."""
    if not hint:
        return prompt
    return (
        f"{prompt}\n\nThe account owner asked for this post to work in: {hint}\n"
        "Make it yours — your voice and opinions, not a quote of this note. Only state facts you're sure of."
    )


def _situation(posts_cfg: dict, topic: str, rng=random) -> str | None:
    """One random situation from config that fits `topic`, with probability situations.chance."""
    cfg = posts_cfg.get("situations") or {}
    if not cfg.get("list") or rng.random() >= cfg.get("chance", 0):
        return None
    fits = [s["text"] for s in cfg["list"] if topic in s.get("topics", [topic])]
    return rng.choice(fits) if fits else None


LATE_WORDS = re.compile(r"\b(tonight|tonite|this evening|last call)\b", re.I)  # not before 16:00
EARLY_WORDS = re.compile(r"\b(this morning|6\s?a\.?m\b|coffee)", re.I)  # not after 14:00


def _clock(now: datetime) -> str:
    """The post's local time for the prompt, e.g. "It is Sunday, 9:08 in the morning."."""
    h = now.hour
    part = "in the morning" if 5 <= h < 12 else "in the afternoon" if 12 <= h < 17 else "in the evening"
    part = "at night" if h < 5 or h >= 21 else part
    return f"\n\nIt is {now:%A}, {h % 12 or 12}:{now.minute:02d} {part}."


def _wrong_time(text: str, now: datetime) -> str | None:
    """Why the text doesn't fit the post's time of day (e.g. "tonight" at 9am), or None."""
    late = LATE_WORDS.search(text) if now.hour < 16 else None
    early = EARLY_WORDS.search(text) if now.hour >= 14 else None
    hit = late or early
    return f"says {hit.group(0)!r} at {now:%H:%M}" if hit else None


MUSIC_FACTS = ("NYHC", "Elsewhere", "Long Island")  # band/record lines of the persona's facts list


def _music_facts() -> str:
    """The band and record lines of "Facts you can count on" in the persona, labels cut off."""
    lines = generate.PERSONA_PATH.read_text().splitlines()
    return "\n".join(l.split(":", 1)[1] for l in lines if l.startswith(tuple(f"- {m}" for m in MUSIC_FACTS)))


def _band_opener(text: str, facts: str) -> str | None:
    """The band or record name the draft opens with, or None. A match is the first two words as a
    capitalized phrase in the facts, or the first word alone where the facts list it as a name
    (followed by a comma or a parenthesis, e.g. "Leeway," or "SSD (Boston)")."""
    words = re.findall(r"[\w'’-]+", text)[:2]
    if not words:
        return None
    edge = r"(?<![\w'’-])"
    tries = [(" ".join(words), r"(?![\w'’-])")] if len(words) == 2 else []
    tries.append((words[0], r"(?=,| \()"))
    for phrase, end in tries:
        for m in re.finditer(edge + re.escape(phrase) + end, facts, re.I):
            if m.group(0)[0].isupper():  # "in the 80s" in the facts isn't a name
                return phrase
    return None


def _slang(text: str, terms: list[str]) -> list[str]:
    """The slang terms (whole words, any case) that appear in the text."""
    return [t for t in terms if re.search(rf"(?<![\w']){re.escape(t)}(?![\w'])", text, re.I)]


def _lint(text: str, topic: str, lint_cfg: dict) -> str | None:
    """A note naming what makes this draft weak, or None. Weak drafts get one regeneration."""
    name = _band_opener(text, _music_facts())
    if name:
        return f"Don't open with a band or record name like {name!r}; start somewhere else."
    if topic in lint_cfg.get("skip_slang_topics", []):
        return None
    terms = lint_cfg.get("slang", [])
    if len(_slang(text, terms)) < lint_cfg.get("min_slang", 0):
        return "Too little of your slang; work in a couple of your words naturally (like " + ", ".join(terms[:6]) + ")."
    return None


def make_post(
    config: dict,
    recent: list[str],
    last_topic: str | None = None,
    topic_name: str | None = None,
    hint: str | None = None,
) -> tuple[str, str] | tuple[None, str]:
    """Returns (post text with hashtags, topic name), or (None, reason) if nothing usable.
    `topic_name` forces a topic; otherwise one is picked at random (never a scheduled_only one).
    `hint` is the owner's guidance from Telegram, if any."""
    x_cfg = config["platforms"]["x"]
    posts_cfg = x_cfg["posts"]
    if topic_name:
        topics = [t for t in posts_cfg["topics"] if t["name"] == topic_name]
        if not topics:
            return None, f"no topic named {topic_name!r}"
    else:
        pool = [t for t in posts_cfg["topics"] if not t.get("scheduled_only")]
        topics = [t for t in pool if t["name"] != last_topic] or pool
    # Weights come from config/tuning.yaml (1 if unset); all-zero falls back to an even pick.
    weights = [t.get("weight", 1) for t in topics]
    topic = random.choices(topics, weights=weights)[0] if sum(weights) else random.choice(topics)
    n_tags = min(random.choice(posts_cfg["hashtag_counts"]), len(topic["hashtags"]))
    tags = random.sample(topic["hashtags"], k=n_tags)
    suffix = (" " + " ".join(tags)) if tags else ""
    length_weights = posts_cfg.get("length_weights", LENGTH_WEIGHTS)
    length = random.choices(list(length_weights), weights=list(length_weights.values()))[0]
    budget = x_cfg["max_reply_chars"] - len(suffix)
    prompt = topic["prompt"]
    earlier = _past_posts(topic["name"])
    if earlier:
        prompt += (
            "\n\nYour last posts on this same topic:\n"
            + "\n".join(f"- {p}" for p in earlier[-TOPIC_LOOKBACK:])
            + "\nDon't reuse any band, record, episode, character bit, or joke from these."
        )
    now = datetime.now(ZoneInfo(posts_cfg["timezone"]))  # posts are made at their slot time
    situation = _situation(posts_cfg, topic["name"])
    if situation and _wrong_time(situation, now):  # e.g. "Golden Girls rerun on tonight" at 9am
        situation = None
    if situation:
        prompt += (
            f"\n\nWhat's going on with you right now: {situation}. Start from that, in your own"
            " words, and get to the topic from there. Don't quote this note."
        )
        _log({"situation": situation, "topic": topic["name"]})
    prompt += _clock(now)
    month = _past_posts(topic["name"], since=datetime.now() - NAME_LOOKBACK)
    checks = lambda t: _reused_name(t, month, topic["prompt"]) or _wrong_time(t, now) or _rejection(t, recent, config)
    for attempt in range(2):  # one regeneration if it names something a recent same-topic post did
        body, why = _draft(_with_hint(prompt, hint), budget, recent, length, earlier, checks)
        if body is None:
            return None, f"{topic['name']}: {why}"
        name = _reused_name(body, month, topic["prompt"])
        if name is None:
            break
        print(f"draft rejected (name from a recent {topic['name']} post: {name}): {body!r}")
        _log({"retry": f"name from a recent same-topic post: {name}", "attempt": attempt + 1, "text": body})
    else:
        return None, f"{topic['name']}: still names {name!r} from a recent post — {body!r}"
    note = _lint(body, topic["name"], posts_cfg.get("lint") or {})
    if note:  # one regeneration; the second draft is kept either way (falls back to the first)
        print(f"draft linted ({note}): {body!r}")
        _log({"retry": f"lint: {note}", "text": body})
        noted = _with_hint(prompt + f"\n\nNote on your last draft: {note}", hint)
        second, _ = _draft(noted, budget, recent, length, earlier, checks)
        body = second or body
    reason = _rejection(body, recent, config)
    if reason:
        return None, f"{topic['name']}: {reason} — {body!r}"
    body = typos.add(body, posts_cfg.get("typos"), budget)  # after every check, see src/typos.py
    return body + suffix, topic["name"]


def selfies_ready(selfie_cfg: dict) -> bool:
    return bool(
        selfie_cfg.get("enabled")
        and Path(selfie_cfg["reference_image"]).exists()
        and os.environ.get("OPENAI_API_KEY")
    )


CAPTION_LOOKBACK = 10  # earlier captions for the same scene shown to the model


def _past_captions(scene_name: str) -> list[str]:
    """Captions already posted for this selfie scene, oldest first, trailing hashtags stripped."""
    return _past_posts(f"selfie: {scene_name}")


SCENE_COOLDOWN_POSTS = 3  # a scene sits out after being in any of the last 3 selfie posts...
SCENE_COOLDOWN = timedelta(days=4)  # ...or any selfie post in the last 4 days, whichever covers more


def _scene_history() -> list[tuple[datetime, str]]:
    """(time, scene name) of every posted selfie, oldest first."""
    if not POST_LOG.exists():
        return []
    history = []
    with POST_LOG.open() as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("posted") and str(e.get("topic", "")).startswith("selfie: ") and e.get("time"):
                history.append((datetime.fromisoformat(e["time"]), e["topic"][len("selfie: "):]))
    return history


def _pick_scene(scenes: list[dict], history: list[tuple[datetime, str]], now: datetime) -> dict:
    """A random scene not used recently (see SCENE_COOLDOWN*); if all were, the least recently used."""
    recent = {name for _, name in history[-SCENE_COOLDOWN_POSTS:]}
    recent |= {name for t, name in history if t >= now - SCENE_COOLDOWN}
    fresh = [s for s in scenes if s["name"] not in recent]
    if fresh:
        return random.choice(fresh)
    last_used = {name: t for t, name in history}  # later entries overwrite earlier ones
    return min(scenes, key=lambda s: last_used.get(s["name"], datetime.min))


def _same_start(text: str, earlier: list[str], n: int = 3) -> str | None:
    """The first n words, if an earlier post starts with the same n."""
    start = _words(text)[:n]
    if len(start) == n and any(_words(old)[:n] == start for old in earlier):
        return " ".join(start)
    return None


def make_selfie_post(
    config: dict, recent: list[str], scene_name: str | None = None, hint: str | None = None
) -> tuple[dict | None, str]:
    """Caption + image for a selfie post. Returns ({text, topic, image, alt}, "") or (None, reason).
    The caption is made and checked first, so a rejected caption doesn't cost an image."""
    from src import images  # imported here so text-only runs don't need the OpenAI SDK/key

    x_cfg = config["platforms"]["x"]
    selfie_cfg = x_cfg["posts"]["selfies"]
    scenes = selfie_cfg["scenes"]
    if scene_name:
        scenes = [s for s in scenes if s["name"] == scene_name]
        if not scenes:
            return None, f"no scene named {scene_name!r}"
        scene = scenes[0]  # an asked-for scene skips the cooldown
    else:
        scene = _pick_scene(scenes, _scene_history(), datetime.now())
    n_tags = min(random.choice(x_cfg["posts"]["hashtag_counts"]), len(scene["hashtags"]))
    tags = random.sample(scene["hashtags"], k=n_tags)
    parts = [p for p in [selfie_cfg.get("label", ""), *tags] if p]  # label "" = no label
    suffix = (" " + " ".join(parts)) if parts else ""
    budget = x_cfg["max_reply_chars"] - len(suffix)
    pov = scene.get("pov", False)  # first-person shot (his hands, his counter), not a selfie
    shown = "you took, from your point of view," if pov else "you're posting of yourself"
    topic = (
        f"{scene['caption']}. This is the caption for a photo {shown}"
        f" {scene['image_prompt']}. Don't describe the photo; react to the moment."
    )
    earlier = _past_captions(scene["name"])
    if earlier:
        topic += (
            "\n\nCaptions you already posted for this same photo setup:\n"
            + "\n".join(f"- {c}" for c in earlier[-CAPTION_LOOKBACK:])
            + "\nTake a different angle this time. Don't reuse their openers or jokes."
        )
    now = datetime.now(ZoneInfo(x_cfg["posts"]["timezone"]))
    topic += _clock(now)
    length = random.choice(["short", "medium"])  # captions stay brief
    for attempt in range(2):  # one regeneration if it starts like an earlier caption
        body, why = _draft(
            _with_hint(topic, hint), budget, recent, length, earlier,
            lambda t: _same_start(t, earlier) or _wrong_time(t, now) or _rejection(t, recent, config),
        )
        if body is None:
            return None, f"selfie {scene['name']}: {why}"
        start = _same_start(body, earlier)
        if start is None:
            break
        print(f"caption rejected (same start as an earlier one: {start}): {body!r}")
        _log({"retry": f"same start as an earlier caption: {start}", "attempt": attempt + 1, "text": body})
    else:
        return None, f"selfie {scene['name']}: still starts like an earlier caption — {body!r}"
    reason = _rejection(body, recent, config)
    if reason:
        return None, f"selfie {scene['name']}: {reason} — {body!r}"
    body = typos.add(body, x_cfg["posts"].get("typos"), budget)  # after every check, see src/typos.py
    out = IMAGE_DIR / f"{datetime.now():%Y%m%d-%H%M%S}-{scene['name'].replace(' ', '-')}.jpg"
    try:
        images.make_selfie(selfie_cfg, scene["image_prompt"], out, pov=pov)
    except Exception as e:  # OpenAI errors (billing, moderation, bad model name) — don't crash the loop
        return None, f"selfie {scene['name']}: image failed: {e}"
    if pov:
        alt = f"AI-generated photo: {scene['image_prompt']}."
    else:
        alt = f"AI-generated photo of the bot's character, a man {scene['image_prompt']}."
    return {"text": body + suffix, "topic": f"selfie: {scene['name']}", "image": str(out), "alt": alt}, ""


def _publish(post: dict) -> str | None:
    """Sends one post to X. Returns its id, or None if X refused it (logged)."""
    import tweepy

    from src import x_api  # imported here so dry runs never touch the X API

    try:
        media_ids = [x_api.upload_image(post["image"], post["alt"])] if post.get("image") else None
        post_id = x_api.post(post["text"], media_ids)
    except tweepy.TweepyException as e:
        # Rate limit (429), billing/permission (402/403), duplicate post, etc. Not recorded as a
        # post, so it doesn't count toward the cap.
        print(f"post failed: {e}")
        _log({"posted": False, "failed": str(e), **post})
        return None
    state.record_post("x", post["text"])
    _log({"posted": True, **post, "id": post_id})
    print(f"posted {post_id}: {post['text']}" + (f" [{post['image']}]" if post.get("image") else ""))
    return post_id


def post_once(
    config: dict, last_topic: str | None, selfie_scene: str | None = None, topic: str | None = None
) -> str | None:
    """Makes and publishes one post, unless the daily cap is hit. Returns the topic posted.
    Sometimes (selfies.chance) it's a selfie; `selfie_scene` forces one ("" = any scene).
    `topic` forces a text post on that topic (special_days); "photo" or "photo: <scene>" forces a
    photo post instead (falls back to text if the image fails)."""
    posts_cfg = config["platforms"]["x"]["posts"]
    if state.daily_post_count("x") >= posts_cfg["daily_post_cap"]:
        print("daily post cap reached")
        _log({"posted": False, "skipped": "daily post cap reached"})
        return None
    recent = state.recent_posts("x", PHRASE_LOOKBACK)
    hint = control.hint()
    selfie_cfg = posts_cfg.get("selfies", {})
    photo_scene = None
    if topic and topic.split(":")[0].strip() == "photo":
        photo_scene, topic = topic.partition(":")[2].strip(), None
    roll_selfie = topic is None and selfies_ready(selfie_cfg) and random.random() < selfie_cfg["chance"]
    if selfie_scene is not None or photo_scene is not None or roll_selfie:
        post, reason = make_selfie_post(config, recent, selfie_scene or photo_scene or None, hint)
        if post:
            return _published(post, hint)
        print(f"selfie skipped — {reason}")
        _log({"posted": False, "skipped": reason})
        if selfie_scene is not None:
            return None  # asked for a selfie specifically; don't swap in a text post
    text, topic_or_reason = make_post(config, recent, last_topic, topic, hint)
    if text is None:
        print(f"skipped — {topic_or_reason}")
        _log({"posted": False, "skipped": topic_or_reason})
        return None
    return _published({"text": text, "topic": topic_or_reason}, hint)


def _published(post: dict, hint: str | None) -> str | None:
    """Publishes; if it went out, counts it against the Telegram hint. Returns the topic or None."""
    if hint:
        post["hint"] = hint
    if not _publish(post):
        return None
    if hint:
        control.used_hint()
    return post["topic"]


def dry_run(config: dict) -> None:
    """Prints a sample week of schedules and a few posts. Posts nothing; doesn't touch state."""
    posts_cfg = config["platforms"]["x"]["posts"]
    today = datetime.now(ZoneInfo(posts_cfg["timezone"])).date()
    print("Sample schedule (re-rolled each run):")
    for i in range(7):
        day = today + timedelta(days=i)
        plan = special_day(posts_cfg, day) or [(t, None) for t in plan_day(posts_cfg, day)]
        print(f"  {day:%a %b %d}: " + (", ".join(f"{t:%-I:%M %p}" + (f" ({topic})" if topic else "") for t, topic in plan) or "no posts"))
    print()
    recent = list(state.recent_posts("x", PHRASE_LOOKBACK))
    last_topic = None
    for _ in range(DRY_RUN_POSTS):
        text, topic_or_reason = make_post(config, recent, last_topic)
        if text is None:
            print(f"skipped — {topic_or_reason}\n")
            _log({"posted": False, "dry_run": True, "skipped": topic_or_reason})
            continue
        print(f"[{topic_or_reason}] ({len(text)} chars)\n  {text}\n")
        _log({"posted": False, "dry_run": True, "topic": topic_or_reason, "text": text})
        recent.append(text)  # so later dry-run posts avoid repeating earlier ones
        last_topic = topic_or_reason
    print(f"Dry run done. Logged to {POST_LOG}")


def selfie_dry_run(config: dict, scene: str | None) -> None:
    """Makes one selfie post (image costs money) and saves it, but doesn't post or touch state."""
    post, reason = make_selfie_post(config, state.recent_posts("x", PHRASE_LOOKBACK), scene)
    if post is None:
        print(f"skipped — {reason}")
        return
    print(f"[{post['topic']}] ({len(post['text'])} chars)\n  {post['text']}\n  image: {post['image']}")
    _log({"posted": False, "dry_run": True, **post})


def make_reference(config: dict) -> None:
    from src import images

    selfie_cfg = config["platforms"]["x"]["posts"]["selfies"]
    ref = Path(selfie_cfg["reference_image"])
    # Never overwrite the current face; the user swaps it in by hand if they like the new one.
    out = ref.with_name(ref.stem + "-candidate" + ref.suffix) if ref.exists() else ref
    images.make_reference(selfie_cfg, out)
    print(f"saved {out}" + (f" — rename it to {ref.name} to use it" if out != ref else ""))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--make-reference", action="store_true")
    parser.add_argument("--selfie", nargs="?", const="", metavar="SCENE", help="post a selfie now")
    args = parser.parse_args()
    config = load_config()
    if args.make_reference:
        make_reference(config)
        return
    if args.selfie is not None:
        if args.dry_run:
            selfie_dry_run(config, args.selfie or None)
        else:
            post_once(config, None, selfie_scene=args.selfie)
        return
    if args.dry_run:
        dry_run(config)
        return
    posts_cfg = config["platforms"]["x"]["posts"]
    tz = ZoneInfo(posts_cfg["timezone"])
    last_topic = None
    while True:
        last_topic = run_day(config, tz, last_topic)


def run_day(config: dict, tz: ZoneInfo, last_topic: str | None) -> str | None:
    """Plans today, then posts at each slot — checking every POLL_SECONDS for Telegram commands
    (post now, added slots, skip, pause) — until a random few minutes after midnight."""
    posts_cfg = config["platforms"]["x"]["posts"]
    now = datetime.now(tz)
    day = now.date()
    # After a restart, pick up today's saved plan; otherwise plan fresh. Either way, times already
    # past are dropped, not made up.
    plan = _saved_plan(day)
    if plan is None:
        plan = special_day(posts_cfg, day)
        if plan is None:
            plan = [(t, None) for t in plan_day(posts_cfg, day)]
        if state.daily_post_count("x") > 0:
            plan = []  # no saved plan, but today already has a post (e.g. a manual one); leave it there
    plan = [(t, topic) for t, topic in plan if t > now]
    _announce_plan(day, plan)
    day_end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tz)
    day_end += timedelta(seconds=random.uniform(60, 1800))
    while datetime.now(tz) < day_end:
        added = control.take_slots(day.isoformat())
        for slot in added:
            when = datetime.combine(day, datetime.strptime(slot["time"], "%H:%M").time(), tz)
            plan.append((when, slot["topic"]))
        if added:
            plan.sort(key=lambda p: p[0])
            _announce_plan(day, plan)
        fresh, expired = control.take_post_requests()
        for req in expired:
            _log({"posted": False, "skipped": f"post-now request from {req['requested']} expired"})
        for req in fresh:
            print(f"post now (Telegram): {req['topic'] or 'any topic'}")
            last_topic = _post_with_retry(config, last_topic, req["topic"]) or last_topic
        now = datetime.now(tz)
        while plan and plan[0][0] <= now:
            when, topic = plan.pop(0)
            late = now - when
            if late > MAX_LATENESS:
                # Computer was asleep/suspended past the slot; don't post at an odd hour.
                print(f"skipped {when:%-I:%M %p} slot — {late} late (computer asleep?)")
                _log({"posted": False, "skipped": f"missed {when.isoformat(timespec='minutes')} slot, {late} late"})
            elif control.read()["paused"]:
                print(f"skipped {when:%-I:%M %p} slot — paused")
                _log({"posted": False, "skipped": f"{when:%-I:%M %p} slot: posting paused"})
            elif control.take_skip():
                print(f"skipped {when:%-I:%M %p} slot — skip requested")
                _log({"posted": False, "skipped": f"{when:%-I:%M %p} slot: skipped by request"})
            else:
                last_topic = _post_with_retry(config, last_topic, topic) or last_topic
            now = datetime.now(tz)
        # Short sleeps against the wall clock: a long time.sleep() doesn't count time the computer
        # spends suspended, and commands should be picked up quickly.
        time.sleep(POLL_SECONDS)
    return last_topic


def _announce_plan(day: date, plan: list[tuple[datetime, str | None]]) -> None:
    print(f"{day:%a %b %d}: " + (", ".join(f"{t:%-I:%M %p}" + (f" ({topic})" if topic else "") for t, topic in plan) or "no posts"))
    slots = [[t.isoformat(timespec="minutes"), topic] for t, topic in plan]
    _log({"plan": slots})
    DAY_PLAN.write_text(json.dumps({"date": day.isoformat(), "plan": slots}))


def _saved_plan(day: date) -> list[tuple[datetime, str | None]] | None:
    """Today's plan as last announced, so a restart (config change, reboot) keeps the rest of the
    day's slots. None if there's no saved plan for `day`. The daily cap still applies at post time."""
    try:
        saved = json.loads(DAY_PLAN.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if saved.get("date") != day.isoformat():
        return None
    return [(datetime.fromisoformat(t), topic) for t, topic in saved["plan"]]


def _post_with_retry(config: dict, last_topic: str | None, topic: str | None) -> str | None:
    """post_once, but a network error (Claude/OpenAI/X unreachable) retries a few times and then
    skips the slot instead of crashing the bot — a crash restarts it with a new plan for the day."""
    for attempt in range(1, RETRIES + 1):
        try:
            return post_once(config, last_topic, topic=topic)
        except Exception as e:  # X refusals are already handled inside post_once
            print(f"post attempt {attempt}/{RETRIES} failed: {type(e).__name__}: {e}")
            _log({"posted": False, "failed": f"attempt {attempt}: {type(e).__name__}: {e}"})
            if attempt < RETRIES:
                time.sleep(RETRY_DELAY.total_seconds())
    return None


if __name__ == "__main__":
    main()
