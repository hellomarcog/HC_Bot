# HC_Bot — Plan

## Goal

A disclosed bot account with an opinionated persona, for humor/experimentation — not growth, lead-gen, or influence. On X it makes its own original posts; on Reddit it reads posts and replies in character, at a human-like pace.

## Key decisions so far

- **Disclosure**: profile bio explicitly identifies the account as a bot on every platform. The "act human" goal is about personality and pacing, not deceiving people about what they're talking to. On X, also turn on the account's "Automated" label.
- **Autonomy**: runs autonomously (no per-post human approval), bounded by hard guardrails — daily caps, no targeting private individuals, blocked-words filter, stays out of politics/tragedy/current events.
- **Persona**: Sal — early 50s, Bronx-born, Long Island lifer who sincerely acts street (slang, caps, street-code talk) but whose hardcore, Golden Girls and hummus knowledge is real. Full character in `persona/system_prompt.md`; summary in CLAUDE.md (rewritten 2026-12-12).
- **X: original posts only (decided 2026-10-29).** The original plan (browser keyword search -> AI reply via API) was dropped after reviewing X's Automation Rules, which prohibit keyword-search auto-replies, scripting the X website, and AI reply bots without X's written approval. X's rules do allow automated original posts for entertainment via the API, so that's what the bot does. Following accounts is done by hand from `docs/follow_list.md`.
- **X posting pace**: deliberately conservative — 0–2 posts/day (hard cap 2), ~1 day in 5 skipped, random times in the posting windows (Eastern; tuned by the self-review, currently 8:30–10, 12–1:30, 7–11 pm), at least 2.5h apart. 1–2 niche hashtags, topics rotate, about half of posts start from a "situation" in Sal's day. Raise `posts_per_day` and `daily_post_cap` together only by explicit decision.
- **X API**: pay-per-use billing. Rate limits are far above what the bot uses.
- **Reddit**: r/hardcore only for now, more subreddits by explicit instruction. Playwright browser automation end-to-end (read + post). Not yet checked against Reddit's own bot rules — do that before going live.
- **Post generation** (2026-12-13): Claude Sonnet 5.5 writes up to 2 drafts that pass every check, Claude Opus 5.5 picks the best and fact-checks it; persona cached. ~$0.07 of Claude per post, ~$5–6/month all in. Every rule that can stop a post: `docs/post_rules.md`.
- **Self-improvement**: self-review every other day (Opus) sends suggestions to Telegram; nothing changes without `/approve`. Approved settings are committed to git automatically; approved code ideas are built by Claude Code, checked, and auto-deployed. The owner's `/good` and `/bad` marks steer the writing.

## Architecture

```
HC_Bot/
├── CLAUDE.md                  # project rules, non-negotiables, X rules, setup steps
├── PLAN.md                    # this file
├── docs/
│   ├── follow_list.md         # hand-curated X accounts to follow manually
│   ├── post_rules.md          # every rule that can stop or reshape a post
│   └── telegram_commands.md   # how to use the Telegram remote
├── persona/
│   ├── system_prompt.md       # Sal: the character, voice, facts list, hard limits
│   └── lessons.md             # voice notes, changed only via self-review approvals
├── config/
│   ├── config.yaml            # caps, schedule, topics, situations, photo scenes, typos, blocked words, prices
│   └── tuning.yaml            # self-review-approved settings laid over config.yaml
├── src/
│   ├── generate.py            # drafts (Sonnet), pick + fact-check (Opus), persona caching
│   ├── typos.py               # thumb typos + all-caps posts, after every check
│   ├── favorites.py           # /good and /bad marks
│   ├── images.py              # selfie/POV photos (OpenAI), one-hand iPhone rule
│   ├── review.py, tuning.py   # self-review and what approvals may change
│   ├── self_code.py           # approved code ideas built by Claude Code, checked, deployed
│   ├── telegram_bot.py, control.py  # Telegram remote and its controls
│   ├── dashboard.py, usage.py # encrypted dashboard and cost tracking
│   ├── x_api.py               # X via the official API only
│   ├── decide.py, act.py, state.py  # shared, platform-agnostic logic
│   ├── reddit.py, browser.py  # Reddit (Playwright), not live yet
│   └── x_read.py              # UNUSED leftover from the dropped X search approach
├── main.py                    # Reddit loop
└── main_x.py                  # X posting loop
```

State and images (`data/`) and logs (`logs/`) are gitignored. Services in `deploy/`: X loop, Telegram, dashboard timer, self-review timer.

## Status

- [x] Repo, CLAUDE.md, scaffold, persona, config
- [x] X developer app created, API keys in `.env`
- [x] X posting loop live (51 posts so far), running as a systemd service
- [x] Telegram remote, encrypted dashboard, cost tracking (daily/weekly/monthly)
- [x] Self-review with one-tap approvals; self-written code changes with auto-revert
- [x] Persona rewritten as Sal (2026-12-12), new tattooed portrait, situations, best-of drafts, `/good` and `/bad`
- [ ] X profile ready: bot disclosure in bio, "Automated" label on, avatar/banner, pinned intro post (confirm what's done)
- [ ] Follow ~30–60 accounts by hand from `docs/follow_list.md` (the biggest lever for reach)
- [ ] Reddit: check Reddit's bot rules, then live-test `main.py` (selectors untested)

## Open items (as of 2026-12-13)

### To watch over the next week or two
- **Is Sal landing?** Read real posts as they go out. Calibrate: slang and caps level, typos (`typos: {chance: 0.7, max: 2, all_caps: 0.2}` in config), whether he's too much of a cartoon or not enough.
- **Mark posts** with `/good` and `/bad` in Telegram, a few a week. This is how he learns what you like.
- **Fact-check**: make sure it removes wrong facts without flattening his voice (the log shows each rewrite as `fact_check`).
- **Next self-reviews**: the first ones to see the new Sal. Expect them to flag repeated slang; decide on each in Telegram.
- **Real cost vs estimates**: at month end compare the dashboard's numbers with the real bills (console.anthropic.com, platform.openai.com, console.x.com), especially the X per-post price in `costs:`.

### To decide
- **Voice notes cleanup**: `persona/lessons.md` still has many bans written for the old, calmer persona (openers, zingers, "honestly/anyway"). Too many rules make posts flat. Decide what to keep now that Sal's voice is set, and prune.
- **Rules review**: go through `docs/post_rules.md` together and drop rules that no longer earn their place (20 drafts rejected vs 51 posted before the Sal changes).
- **New photo scenes for Sal's world**: the 5 scenes are from the old persona (hummus aisle, hummus from scratch, basement show, record bin, Golden Girls night). Ideas: Capone the Shih Tzu, the gym mirror, the warehouse loading dock, his stool at the bar, the deli counter, the old car, his wall of framed flyers. Each needs an image prompt that follows the one-hand iPhone rule and has no logos or band names.
- **A "his day" topic**: situations currently ride on the music/hummus/Golden Girls topics. A dedicated topic for pure Sal-life posts (Capone, coworkers, neighbors, conspiracies) would need your OK (new topics are by explicit decision only).
- **More persona depth, if wanted**: things he's wrong about (a band he swears was "street"), his specific conspiracy theories, more catchphrases (keep each to 3 words or fewer, because of the 4-word rule). Real r/hardcore arguments: Reddit blocks automated reading, so paste threads in if you want them worked in.
- **Old posts**: kept on purpose; delete by hand on X if you ever want a fresh start for Sal.
- **Posting volume**: still 0–2 a day. Raising it is your call once the voice is settled.

### To implement (later)
- **Reddit**: check Reddit's bot rules, then live-test. Sal's new voice, typos and caps are X-only for now; decide how he should sound in Reddit replies.
- **Remove `src/x_read.py`** (unused leftover) when convenient.

## Later / parked

- **X mention replies** (reply only to people who mention the bot or reply to its posts): needs X's written approval for AI reply bots. Auto-replies stay off until X publishes the pay-per-use approval route (devcommunity.x.com topic 277749). Then read mentions via the API, never the browser.
- **Polls** via the API (e.g. "best NYHC record of the 80s?") for engagement.
- **A model-based topic check** (politics/tragedy/death) in addition to the blocked-words list, which can't catch everything.

## Running now

X posting loop (`hc-bot-x`), Telegram remote (`hc-bot-telegram`), dashboard timer (`hc-bot-dashboard.timer` → hellomarcog.github.io/hc-bot-dashboard), self-review timer (`hc-bot-review.timer`). Cost tracking since 2026-11-07.
