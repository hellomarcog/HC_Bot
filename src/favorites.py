"""The owner's /good and /bad marks on posted posts (Telegram), kept in data/favorites.jsonl.

generate.py shows the latest loved posts (energy to aim for) and disliked ones (what to avoid) to
the model with the persona, and the self-review sees them too. Nothing is trained: it's examples
in the prompt, so it improves as more posts get marked.
"""
import json
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FAVORITES_PATH = ROOT / "data" / "favorites.jsonl"
POST_LOG = ROOT / "logs" / "x_posts.jsonl"
SHOWN_GOOD = 10  # loved posts shown to the model
SHOWN_BAD = 5  # disliked posts shown to the model


def _posted() -> list[dict]:
    if not POST_LOG.exists():
        return []
    out = []
    for line in POST_LOG.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("posted") and e.get("text") and not e.get("dry_run"):
            out.append(e)
    return out


def mark(verdict: str, n: int = 1) -> dict | None:
    """Marks the n-th most recent post (1 = latest) "good" or "bad". Returns the entry, or None
    if there's no such post. Marking a post again replaces the earlier mark."""
    assert verdict in ("good", "bad")
    posts = _posted()
    if not 1 <= n <= len(posts):
        return None
    post = posts[-n]
    entry = {"time": datetime.now().isoformat(timespec="seconds"), "verdict": verdict,
             "id": post.get("id"), "topic": post.get("topic"), "text": post["text"]}
    FAVORITES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with FAVORITES_PATH.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def marks() -> list[dict]:
    """Latest mark per post, oldest first."""
    if not FAVORITES_PATH.exists():
        return []
    latest = {}
    for line in FAVORITES_PATH.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        latest.pop(e.get("id") or e["text"], None)  # re-marking moves it to the end
        latest[e.get("id") or e["text"]] = e
    return list(latest.values())


def examples() -> tuple[list[str], list[str]]:
    """(loved post texts, disliked post texts), most recent marks, capped at SHOWN_GOOD/SHOWN_BAD."""
    all_marks = marks()
    good = [e["text"] for e in all_marks if e["verdict"] == "good"][-SHOWN_GOOD:]
    bad = [e["text"] for e in all_marks if e["verdict"] == "bad"][-SHOWN_BAD:]
    return good, bad
