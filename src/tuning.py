"""The settings the self-review (src/review.py) is allowed to change, and the checks that keep it
inside them. Everything else — code, guardrails, the daily cap, the bio/disclosure, the hard limits
in persona/system_prompt.md — is out of its reach: it can only write the two files below, and only
values that pass validate().

    config/tuning.yaml   topic weights, hashtag lists, length mix, hashtags per post, post windows
    persona/lessons.md   voice notes appended to the persona prompt

load_config() in main_x.py lays tuning.yaml over config.yaml (re-checking every value, so a
hand-edited file can't sneak anything past either).
"""

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import yaml

from src import decide

ROOT = Path(__file__).resolve().parent.parent
TUNING_PATH = ROOT / "config" / "tuning.yaml"
LESSONS_PATH = ROOT / "persona" / "lessons.md"
BACKUP_DIR = ROOT / "data" / "review" / "backups"

KINDS = ["lessons", "topic_weights", "hashtags", "lengths", "hashtag_counts", "windows", "code_idea"]
MAX_LESSONS_CHARS = 2500
MAX_TAGS_PER_TOPIC = 4
TAG_RE = re.compile(r"^#[A-Za-z][A-Za-z0-9_]{1,29}$")
# Never allowed, whatever the review thinks: porn spam on X, or tags that trend on a date
# (automated posting on trending topics is against X's rules).
BANNED_TAGS = {"#hardcore", "#halloween", "#christmas", "#thanksgiving", "#newyear", "#nsfw"}
# Lessons can shape the voice, not his relationship to the disclosure or to other accounts.
LESSONS_FORBIDDEN = re.compile(r"\b(bot|ai|a\.i\.|artificial|disclos\w*)\b|@|https?://|www\.", re.I)
EARLIEST, LATEST = "08:00", "23:30"


def _hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _unquote(change) -> str:
    """The reviewer sends text changes as JSON strings, sometimes still encoded ('"- a\\n- b"').
    Decode that one layer so the file gets real lines, not one quoted line with literal \\n."""
    text = str(change).strip()
    if len(text) >= 2 and text[0] == text[-1] == '"':
        try:
            decoded = json.loads(text)
        except json.JSONDecodeError:
            return text
        if isinstance(decoded, str):
            return decoded.strip()
    return text


def validate(kind: str, change, config: dict):
    """Returns the cleaned value for `kind`, or raises ValueError saying why it's not allowed.
    `config` is the base config.yaml (topic names, blocked words)."""
    posts_cfg = config["platforms"]["x"]["posts"]
    blocked = config["guardrails"].get("blocked_words", [])
    topics = [t["name"] for t in posts_cfg["topics"] if not t.get("scheduled_only")]
    if kind == "lessons":
        text = _unquote(change)
        if not text or len(text) > MAX_LESSONS_CHARS:
            raise ValueError(f"lessons must be 1-{MAX_LESSONS_CHARS} characters")
        if m := LESSONS_FORBIDDEN.search(text):
            raise ValueError(f"lessons can't mention {m.group(0)!r}")
        if word := decide.blocked_word(text, blocked):
            raise ValueError(f"blocked word: {word}")
        return text
    if kind == "topic_weights":
        out = {}
        for name, weight in dict(change).items():
            if name not in topics:
                raise ValueError(f"unknown topic {name!r} (new topics need the owner)")
            weight = float(weight)
            if not 0 <= weight <= 5:
                raise ValueError(f"{name}: weight must be 0-5")
            out[name] = round(weight, 2)
        if not out:
            raise ValueError("no weights given")
        return out
    if kind == "hashtags":
        out = {}
        for name, tags in dict(change).items():
            if name not in topics:
                raise ValueError(f"unknown topic {name!r}")
            tags = list(dict.fromkeys(tags))  # drop duplicates, keep order
            if len(tags) > MAX_TAGS_PER_TOPIC:
                raise ValueError(f"{name}: at most {MAX_TAGS_PER_TOPIC} hashtags")
            for tag in tags:
                if not TAG_RE.match(tag):
                    raise ValueError(f"bad hashtag {tag!r}")
                if tag.lower() in BANNED_TAGS:
                    raise ValueError(f"{tag} is banned (spam or trending)")
                # Substring, not whole-word: hashtags run words together (#Trump2028).
                if word := next((w for w in blocked if w.lower().replace(" ", "") in tag.lower()), None):
                    raise ValueError(f"{tag}: blocked word {word}")
            out[name] = tags
        if not out:
            raise ValueError("no hashtags given")
        return out
    if kind == "lengths":
        out = {k: int(v) for k, v in dict(change).items()}
        if set(out) != {"short", "medium", "long"}:
            raise ValueError("lengths needs exactly short, medium, long")
        if any(not 0 <= v <= 10 for v in out.values()) or not sum(out.values()):
            raise ValueError("length weights must be 0-10, not all 0")
        return out
    if kind == "hashtag_counts":
        out = [int(n) for n in change]
        if not 1 <= len(out) <= 6 or any(not 0 <= n <= 2 for n in out):
            raise ValueError("hashtag_counts: 1-6 entries, each 0-2")
        return out
    if kind == "windows":
        out = []
        for w in change:
            start, end = str(w["start"]), str(w["end"])
            if not (re.fullmatch(r"\d\d:\d\d", start) and re.fullmatch(r"\d\d:\d\d", end)):
                raise ValueError("window times must be HH:MM")
            if not _hhmm(EARLIEST) <= _hhmm(start) < _hhmm(end) <= _hhmm(LATEST):
                raise ValueError(f"windows must be inside {EARLIEST}-{LATEST}, start before end")
            if _hhmm(end) - _hhmm(start) < 60:
                raise ValueError("each window must be at least an hour")
            out.append({"start": start, "end": end})
        if not 1 <= len(out) <= 3:
            raise ValueError("1-3 windows")
        return out
    if kind == "code_idea":
        text = _unquote(change)
        if not text:
            raise ValueError("empty code idea")
        return text[:1500]
    raise ValueError(f"unknown kind {kind!r}")


def load() -> dict:
    try:
        return yaml.safe_load(TUNING_PATH.read_text()) or {}
    except OSError:
        return {}


def apply_overlay(config: dict) -> dict:
    """Lays config/tuning.yaml over `config` (in place) and returns it. A value that fails
    validation is ignored with a warning, never applied."""
    tuning = load()
    posts_cfg = config["platforms"]["x"]["posts"]
    for kind in ("topic_weights", "hashtags", "lengths", "hashtag_counts", "windows"):
        if kind not in tuning:
            continue
        try:
            value = validate(kind, tuning[kind], config)
        except (ValueError, TypeError, KeyError, AttributeError) as e:
            print(f"tuning.yaml: ignoring {kind}: {e}")
            continue
        if kind == "topic_weights":
            for t in posts_cfg["topics"]:
                if t["name"] in value:
                    t["weight"] = value[t["name"]]
        elif kind == "hashtags":
            for t in posts_cfg["topics"]:
                if t["name"] in value:
                    t["hashtags"] = value[t["name"]]
        elif kind == "lengths":
            posts_cfg["length_weights"] = value
        else:
            posts_cfg[kind] = value
    return config


def lessons() -> str:
    try:
        return LESSONS_PATH.read_text().strip()
    except OSError:
        return ""


def current(config: dict) -> dict:
    """What the review sees as the current tunable values (config.yaml with the overlay applied)."""
    posts_cfg = config["platforms"]["x"]["posts"]
    pool = [t for t in posts_cfg["topics"] if not t.get("scheduled_only")]
    return {
        "topic_weights": {t["name"]: t.get("weight", 1) for t in pool},
        "hashtags": {t["name"]: t["hashtags"] for t in pool},
        "lengths": posts_cfg.get("length_weights", {"short": 3, "medium": 4, "long": 2}),
        "hashtag_counts": posts_cfg["hashtag_counts"],
        "windows": posts_cfg["windows"],
        "lessons": lessons(),
    }


def backup() -> Path:
    """Copies the two tunable files into a timestamped folder, for /undo."""
    folder = BACKUP_DIR / datetime.now().strftime("%Y%m%d-%H%M%S")
    folder.mkdir(parents=True)
    for path in (TUNING_PATH, LESSONS_PATH):
        if path.exists():
            shutil.copy(path, folder / path.name)
    (folder / "existed.json").write_text(json.dumps([p.name for p in (TUNING_PATH, LESSONS_PATH) if p.exists()]))
    return folder


COMMIT_PREFIX = "Self-review tuning:"  # not "Self-review change:", so /undocode never reverts these


def commit(subject: str, body: str = "") -> str:
    """Commits the two tuning files (only them, whatever else is uncommitted) and pushes, so git
    history holds every approved change with its exact diff. Returns "pushed", "committed"
    (push failed), "unchanged", or "failed: ..."."""
    paths = [str(TUNING_PATH.relative_to(ROOT)), str(LESSONS_PATH.relative_to(ROOT))]

    def git(*args):
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)

    git("add", "-A", "--", *paths)
    if git("diff", "--cached", "--quiet", "--", *paths).returncode == 0:
        return "unchanged"
    message = f"{COMMIT_PREFIX} {subject}" + (f"\n\n{body}" if body else "")
    r = git("commit", "-q", "-m", message, "--", *paths)
    if r.returncode:
        return f"failed: {(r.stderr or r.stdout).strip()[:200]}"
    return "pushed" if git("push", "-q").returncode == 0 else "committed"


def undo() -> str | None:
    """Restores the newest backup (and removes it). Returns its name, or None if there's none."""
    backups = sorted(BACKUP_DIR.glob("*")) if BACKUP_DIR.exists() else []
    if not backups:
        return None
    folder = backups[-1]
    existed = json.loads((folder / "existed.json").read_text())
    for path in (TUNING_PATH, LESSONS_PATH):
        if path.name in existed:
            shutil.copy(folder / path.name, path)
        elif path.exists():
            path.unlink()  # didn't exist before that change
    shutil.rmtree(folder)
    return folder.name


def write(kind: str, value) -> None:
    """Saves one validated change. Callers back up first (apply_changes in review.py does)."""
    if kind == "lessons":
        LESSONS_PATH.write_text(value + "\n")
        return
    tuning = load()
    if kind in ("topic_weights", "hashtags"):
        tuning[kind] = {**tuning.get(kind, {}), **value}  # only the topics it named change
    else:
        tuning[kind] = value
    header = ("# Written by the self-review (src/review.py) after owner approval in Telegram.\n"
              "# Laid over config.yaml by tuning.apply_overlay(); /undo in Telegram restores the last version.\n")
    TUNING_PATH.write_text(header + yaml.safe_dump(tuning, sort_keys=False, allow_unicode=True))
