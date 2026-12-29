# Post rules: everything that can stop or reshape an X post

Every rule that decides whether a post goes out, in the order a post meets them. "Rewritten" means
the draft is thrown away and a new one is generated; "skipped" means no post goes out in that slot.
The code is the final word: each section names where its rule lives.

Last updated 2026-12-13 (drafts by Sonnet, pick and fact-check by Opus). When you add, remove, or change a rule, update this page.

## 1. Before anything is written

| Rule | What happens | Where |
|---|---|---|
| Daily post cap (`daily_post_cap`, now 2) | Skipped. Hard stop, applies to every post however triggered (schedule, /post, /add). | `main_x.py` `post_once`; `config/config.yaml` |
| Paused (`/pause`) | Scheduled slots skipped until `/resume`. | `src/control.py` |

## 2. What the model is told (persona, not checks)

These shape what gets written, but nothing in code enforces them.

- **Hard limits** in `persona/system_prompt.md`: no snark at private people's posts; no politics,
  tragedies or current events; the joke is always on Sal, never on ethnic groups (no group traits,
  accents or slurs); conspiracy theories only about music, food and TV; no crime or violence
  bragging; no real people as exes or enemies.
- **Facts**: use the "Facts you can count on" list; never invent an episode, quote or show.
- **Voice notes** in `persona/lessons.md` (changed only through self-review approvals): banned
  framings ("Hot take:", "Unpopular opinion", "that's not X, that's Y"), opener rules, bands and
  bits to rest for now, and so on.
- **Owner's marks**: posts marked `/good` (aim for this) and `/bad` (avoid this) in Telegram.
- **Per-post prompt**: don't repeat recent takes, jokes or bands; no hashtags, @mentions or links;
  stay under the length.
- **Post time**: the post's New York weekday and time (e.g. "It is Sunday, 9:08 in the morning").
  A situation that doesn't fit that time (see the time-of-day rule below) isn't used.

## 3. Each draft (failures are rewritten, up to 5 drafts per post)

| Rule | Where |
|---|---|
| Over the length budget (280 minus the hashtags), refused, or empty: dropped, never cut short | `src/generate.py` `_complete` |
| Banned phrases: "hot take", "unpopular opinion", "prove me wrong", "fight me" | `main_x.py` `BANNED_PHRASES` |
| Banned patterns: "that's not X, that's Y", "isn't X, it's Y", the ethnic shorthand "Rican(s)" (write "Puerto Rican"), leaked markup like `</parameter>` | `main_x.py` `BANNED_PATTERNS` |
| Em dash (—) | `main_x.py` `_stale` |
| Same first word as any of the last 8 posts | `main_x.py` `OPENER_LOOKBACK` |
| Shares any 4-word phrase with any past post, ever (the phrase is fed back as "do not reuse") | `main_x.py` `_copied` |
| Same first two words as one of the last 10 posts on the same topic (or, for photos, any earlier caption for that scene) | `main_x.py` `_same_start` |
| Text posts: names a band, record or episode (capitalized multi-word name) used in a same-topic post in the last 30 days | `main_x.py` `_reused_name` |
| Wrong time of day: "tonight", "tonite", "this evening" or "last call" before 16:00; "this morning", "6am" or "coffee" from 14:00 on (New York time) | `main_x.py` `_wrong_time` |
| Contains `@` (no automated mentions, X rules) | `main_x.py` `_rejection` |
| Contains a link (`http`, `www.`) | `main_x.py` `_rejection` |
| Contains a blocked word (whole word, plurals too): politics, Middle East conflict terms, "nazi", death/condolence phrases | `config/config.yaml` `guardrails.blocked_words`; `src/decide.py` |
| Over 60% similar to a recent post (X bans near-duplicates) | `main_x.py` `_rejection` |

If no draft passes after 5 tries, the slot is **skipped**.

**Lint (text posts, after the picked draft is fact-checked)**: if the post opens with a band or
record name from the persona's music facts (NYHC, Elsewhere, Long Island lines), or, except on
golden girls posts, uses fewer than 2 terms from the slang list, the whole draft step runs once more
with a note naming the problem. The second draft is kept either way; if none passes, the first one
goes out, so this never skips a slot (`main_x.py` `_lint`; `platforms.x.posts.lint` in config).

## 4. Choosing and checking the winner

1. Up to **2 passing drafts** are collected (written by Claude Sonnet 5.5), and Claude Opus 5.5 picks the best one (`generate.pick_best`).
2. **Fact-check** (Claude Opus 5.5): a second pass removes or softens specific claims it isn't sure of
   (`generate.fact_check`). The rewrite is used only if it passes every check in section 3 and adds
   no hashtag; otherwise the picked draft goes out as written.

## 5. Finishing touches (after every check, so they can't help anything slip through)

- **Typos**: 1–2 in about 70% of posts, never in names, hashtags, @ or links (`src/typos.py`,
  `platforms.x.posts.typos`).
- **All caps**: about 1 post in 5 (`typos.all_caps`).
- **Hashtags**: 1–2 picked in code from the topic's own list, never by the model. No trending or
  event tags (X rules).
- **Photos**: image prompts come from config scenes, never the model; no readable text except his
  LOYALTY tattoo, no logos, band names or real people; always a one-hand iPhone shot; alt text says
  "AI-generated photo".
- **Photo scene cooldown**: a randomly picked scene skips any scene from the last 3 photo posts or
  the last 4 days, whichever covers more; if every scene is out, the least recently used one goes
  (`main_x.py` `_pick_scene`). A scene asked for by name (`/post photo <scene>`) skips this.

## 6. What can change these rules

- **You, by hand**: anything here. Guardrails, the cap and the bio disclosure need your explicit
  sign-off (see CLAUDE.md "Non-negotiables").
- **Self-review approvals**: only `persona/lessons.md` and the tunable settings in
  `config/tuning.yaml`. Self-written code can add checks but can't touch the guardrail files or
  tests (`src/self_code.py` `PROTECTED`).
