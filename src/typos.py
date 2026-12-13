"""Thumb typos for the persona (Sal types fast and never proofreads; owner's call, 2026-12-12).

Applied to a finished post body AFTER every content check, so a typo can never help text slip past
the blocked-words, mention, link or duplicate checks. Only plain lowercase words get touched: never
capitalized words (band, record and Golden Girls names), hashtags, @, links, numbers, or ALL CAPS.
"""
import random
import re

# Names he types in lowercase sometimes ("dorothy", "stan"); these never get a typo either.
NAMES = {
    "dorothy", "rose", "blanche", "sophia", "stan", "miles", "harry", "weston", "barbara",
    "carol", "laverne", "charley", "roland", "chuy", "olaf", "zbornak", "petrillo", "devereaux",
    "nylund", "bronx", "queens", "brooklyn", "manhattan", "island", "hardcore", "hummus", "tahini",
    "deathcore", "golden", "girls", "nest", "palace", "cbgb",
}

_WORD = re.compile(r"(?<![#@/\w'])[a-z]{4,}(?![\w'])")


def _mangle(word: str, rng: random.Random) -> str:
    i = rng.randrange(1, len(word) - 1)  # keep the first and last letter, so it still reads
    kind = rng.choice(["drop", "double", "swap"])
    if kind == "drop":
        return word[:i] + word[i + 1:]
    if kind == "double":
        return word[:i] + word[i] + word[i:]
    if word[i] == word[i + 1]:
        return word[:i] + word[i + 1:]  # swapping two equal letters does nothing; drop one instead
    return word[:i] + word[i + 1] + word[i] + word[i + 2:]


def add(text: str, cfg: dict | None, max_len: int, rng: random.Random | None = None) -> str:
    """`text` with up to cfg["max"] typos, with probability cfg["chance"]; never longer than
    max_len. Then, with probability cfg["all_caps"], the whole thing in caps (he's yelling).
    cfg None or empty = unchanged."""
    if not cfg:
        return text
    rng = rng or random.Random()
    text = _typos(text, cfg, max_len, rng)
    if rng.random() < cfg.get("all_caps", 0):
        text = text.upper()
    return text


def _typos(text: str, cfg: dict, max_len: int, rng: random.Random) -> str:
    if not cfg.get("chance") or rng.random() >= cfg["chance"]:
        return text
    spots = [m for m in _WORD.finditer(text) if m.group(0) not in NAMES and not text[m.start():].startswith(("http", "www"))]
    rng.shuffle(spots)
    chosen = sorted(spots[: rng.randint(1, max(1, int(cfg.get("max", 1))))], key=lambda m: m.start(), reverse=True)
    for m in chosen:  # right to left so earlier offsets stay valid
        new = text[: m.start()] + _mangle(m.group(0), rng) + text[m.end():]
        if len(new) <= max_len:
            text = new
    return text
