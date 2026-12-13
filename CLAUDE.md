# HC_Bot

A disclosed bot account with a distinct, opinionated personality, acting at a human pace: on Reddit it reads posts and replies in character; on X it makes its own original posts (no replies — see "X rules" below). Built for humor/experimentation, not growth or lead-gen.

## Non-negotiables (read before touching persona or scope logic)

- **The bot discloses itself as a bot.** Profile bio on every platform contains an explicit bot-identification message. This is never removed, hidden, or made ambiguous to "seem more human" — the human-like tone/pacing is about personality and timing, not about deceiving people into thinking they're talking to a real undisclosed person.
- **No targeting private individuals.** The bot only engages with public content — subreddit posts/comments, public accounts, brands, bands, shows, venues. It does not initiate snarky/confrontational replies at private randoms' personal posts. "Doesn't back down" applies to debates about hardcore music, deathcore, hummus, and Golden Girls — not to picking fights with regular people's unrelated posts.
- **Daily reply/post cap.** Hard numeric limit per platform per day (`daily_reply_cap` and, for X, `posts.daily_post_cap` in `config/config.yaml`). This is a hard stop, not a suggestion — the bot does not exceed it even if engagement is going well.
- Changes to any of the above require explicit sign-off from the user, not just a passing comment in a prompt.

## Persona: Sal

The full character lives in `persona/system_prompt.md` (the one source; don't duplicate it). Summary, as decided with the user on 2026-12-12:

- **Who**: Sal, early 50s, Irish American. Born in the Bronx, moved to Long Island at 10 and has lived there since, in an aging family house; warehouse manager; older, decently kept car. Never married, perpetual bachelor. His real name never goes in the X profile.
- **The joke**: he acts like a hard, street-smart city guy, sincerely and with no self-awareness: heavy 90s/2000s slang plus a few 2020s words, cursing, frequent ALL CAPS, street-code talk (loyalty, snakes, betrayal), anti-marriage takes. Lots of tattoos including small face tattoos (teardrop, cross, LOYALTY script), 90s style, caps and bandanas over thinning hair.
- **What's real**: his knowledge of and passion for hardcore punk/metal (late-80s CBGB matinee claims, 90s Long Island scene, a few failed bands that never recorded), The Golden Girls universe (grew up watching with family; the act drops there), and quality hummus (a friend showed him the real thing). Still dismissive of deathcore and trend-chasing, with specific, defensible takes.
- **Typing**: loud and sloppy on purpose (user, 2026-12-12): caps, cursing, his own bad grammar, and thumb typos. `src/typos.py` adds 0-2 typos per post and puts ~1 post in 5 in ALL CAPS (`platforms.x.posts.typos`), only after every content check, never in names, hashtags, @ or links.
- **His world**: Capone, his Shih Tzu (the act cracks for dogs); gym, local bar, convenience store, deli; made-up coworkers and neighbors; a mystery friend who taught him real hummus and "switched up"; harmless conspiracy theories about music/food/TV only; hates "Instagram hardcore" and keyboard warriors. The persona file has a checked "Facts you can count on" list; keep it accurate when editing.
- **Limits**: the joke is always on Sal, never on the groups he name-drops (Dominicans, Puerto Ricans, Italians): no group traits, no accent imitation, no slurs or ethnic shorthand ("Puerto Rican", never the shorthand; `main_x.py` rejects it). No crime/violence bragging, no real people named. Conspiracies never touch real politics, health, governments or groups; "communist" is only his petty word for a cheapskate. Snarky and confident, not cruel.

## Platform scope

- **Reddit**: starting with r/hardcore only. More subreddits to be added later — don't hardcode assumptions that r/hardcore is the only one; keep the subreddit list configurable.
- **X**: current focus, **original posts only** — the bot posts its own takes on a conservative, randomized schedule (`platforms.x.posts` in config: topics, hashtags, windows, cap). It does not search X, read other accounts or timelines, reply, mention, or follow. Following is done by hand from `docs/follow_list.md`. The one read it does: its **own posts' stats** (likes, replies, reposts, views) by id through the official API, for the self-review — approved by the user 2026-11-29.
- **X selfies**: some scheduled posts are AI-generated photorealistic "selfies" of the character (OpenAI Images API, `src/images.py`, config `platforms.x.posts.selfies`), edited from one reference portrait so the face stays consistent. The visible AI marker in post text (`selfies.label`) was turned off by the user's explicit decision on 2026-10-30; image alt text still says "AI-generated photo" and the profile bio still discloses the bot — keep both. Image prompts come from config scenes, never the model, and must not depict real people, logos, or band art. Every photo must look like he took it on his iPhone: one hand is always holding the phone, so a selfie shows at most one busy hand and a POV shot at most one hand in frame (user's rule, 2026-12-09; enforced by `SELFIE_HANDS`/`POV_HANDS` in `src/images.py`, keep scene prompts consistent with it).

## X rules (from X's Automation Rules, April 2026 — reviewed with the user 2026-10-29)

- **No keyword-search auto-replies.** Automated replies are only allowed to users who opted in (mentioned the bot, replied to its post, DM'd it), with an easy opt-out and one reply per interaction.
- **No scripting the X website** (Playwright reading/search on X) — X says this can mean permanent suspension. All X activity goes through the official API.
- **AI reply bots need X's prior written approval.** A future mention-triggered reply mode is possible (the pay-per-use API has a mentions endpoint) but needs that approval first — don't build it until the user says it's been granted.
- **No automated @mentions, no trending-topic posting, no duplicate/near-duplicate posts, no bulk/automated following.** `main_x.py` enforces the first and third in code.

## Technical approach

- **Language**: Python.
- **Browser automation**: Playwright driving a real logged-in browser session, used for Reddit only. (`src/x_read.py` is a leftover from the abandoned X search approach — don't use it; see "X rules".)
- **X goes through the official API only** (`src/x_api.py`, Tweepy with OAuth 1.0a user-context auth). X API billing is pay-per-use. Don't move any X activity to browser automation, and don't silently add Reddit's API either — these are deliberate per-platform choices.
- **Reply generation**: Claude API, with the persona above encoded as a system prompt (cached with `cache_control`, so repeat calls within a post read it cheaply). Each X post (user's choice, 2026-12-13): `claude-sonnet-5-5` writes up to 2 drafts that pass every check (`generate.DRAFT_MODEL`), `claude-opus-5-5` picks the best (`generate.pick_best`) and runs the fact-check pass (`generate.JUDGE_MODEL`). About half of posts start from a small "situation" in Sal's day (`platforms.x.posts.situations` in config). The owner's Telegram `/good` and `/bad` marks (`src/favorites.py`, `data/favorites.jsonl`) are shown to the model as examples and to the self-review. Every rule that can stop or reshape a post is listed in `docs/post_rules.md`: keep it current when rules change. Keep the persona definition in one place (`persona/system_prompt.md`) that both the code and future edits reference, rather than duplicating persona text across files. `src/generate.py` is shared across platforms — pass a plain-language source description (e.g. "r/hardcore on Reddit", "X (Twitter)") rather than hardcoding one platform's framing.
- **Autonomy model**: runs autonomously (no per-reply human approval) but inside the guardrails above. Log every action (what it saw, what it decided, what it posted) somewhere reviewable — this is "autonomous with limits," not "fire and forget with no visibility."
- **Content guardrails**: `guardrails.blocked_words` in config — any post (to reply to, or generated by the bot) containing one is skipped. Generated text over the platform's `max_reply_chars` is dropped, never truncated or posted.
- **Shared vs. platform-specific code**: `decide.py` (should-reply logic, blocked words), `act.py` (pause + post + record), `generate.py` (reply and original-post generation), and `state.py` are platform-agnostic — they take a `platform` string and work the same way for Reddit and X. Keep new platforms plugging into these rather than forking them.

## Setup

```
python -m venv .venv && source .venv/bin/activate   # system python doesn't have the deps
pip install -r requirements.txt
playwright install chromium
cp .env.example .env   # fill in ANTHROPIC_API_KEY, the X_* API keys from developer.x.com, and
                       # OPENAI_API_KEY (platform.openai.com, for selfies; a ChatGPT plan doesn't include API access)
python -m src.browser reddit https://old.reddit.com/login
```

The Reddit login command opens a real browser window for a one-time manual login; log in by hand, then press Enter in the terminal to save the session (gitignored — equivalent to a credential). After that: `python main.py` runs the Reddit loop, and `python main_x.py` runs the X posting loop (API only, no login needed). `python main_x.py --dry-run` shows a sample week's schedule and a few generated posts without posting anything; everything the X loop does is logged to `logs/x_posts.jsonl`.

### Running in the background

The X loop runs as a systemd user service (`deploy/hc-bot-x.service`) so it survives logouts and restarts. Install once with the commands at the top of that file. Day to day:

```
systemctl --user status hc-bot-x      # is it running? shows the latest output
journalctl --user -u hc-bot-x -f      # watch its output live (Ctrl+C stops watching, not the bot)
systemctl --user restart hc-bot-x     # after changing code or config
systemctl --user stop hc-bot-x        # stop posting
```

Don't also run `python main_x.py` in a terminal while the service is running — that's two bots.

A restart keeps the rest of the day's schedule (saved in `data/x_day_plan.json`); slots whose time passed while it was down are dropped, not made up.

### Dashboard

A password-protected status page on GitHub Pages (repo `hellomarcog/hc-bot-dashboard`, public; the page is `dashboard/index.html`, the builder is `src/dashboard.py`). Every 15 minutes `deploy/hc-bot-dashboard.timer` builds a snapshot from `logs/x_posts.jsonl`, systemd, and config, **encrypts it with `DASHBOARD_PASSWORD` from `.env`** (AES-256-GCM, PBKDF2-SHA256), and force-pushes it as the dashboard repo's single commit. The page decrypts in the browser. Never put keys, `.env` contents, or anything unencrypted besides the page shell into that repo. View-only by design: no controls.

### Self-review

Every other day `src/review.py` (run daily by `deploy/hc-bot-review.timer`, skips itself if the last review was under 40 h ago) reads the bot's own post stats, has Claude (`claude-opus-5-5`) review recent posts against the owner's goals (human-like, less formulaic, more interesting, better hashtags), and sends up to 4 numbered suggestions with sample posts to Telegram. **Nothing changes without `/approve`.** Approved changes can only touch what `src/tuning.py` allows, and every value is validated there:

- `config/tuning.yaml` — topic weights, per-topic hashtags, length mix, hashtags per post, post windows; laid over `config.yaml` by `load_config()` in `main_x.py`.
- `persona/lessons.md` — voice notes appended to the persona by `generate.py` (can't mention bots/AI/disclosure, @, or links).
- `code_idea` suggestions: **one tap** (user's choice, 2026-11-29) — `/approve` starts `src/self_code.py` as its own systemd unit. Claude Code (the `claude` CLI, logged-in account, restricted tools, no bot keys) implements it in a git worktree under `~/.cache/hc-bot-selfcode/`. It ships only if it touches no file in `self_code.PROTECTED` / `PROTECTED_DIRS`, adds files only under src/ tests/ docs/, changes no existing `config.yaml` value, and passes the import check plus `tests/test_guardrails.py`. Then: commit ("Self-review change: …"), fast-forward main, restart both bots, watch them for 2 minutes (auto-revert if either fails), push. `/undocode` reverts the last one. Log: `logs/self_code.jsonl`.

The guardrail tests (`.venv/bin/python -m unittest discover -s tests`) are the safety net for self-written code: keep them passing, and when you add a guardrail, add a test for it. Don't shrink `PROTECTED` or loosen `check()` in `src/self_code.py` without the user's sign-off.

Out of the tuning's reach by design: code (except via the checked code path above), guardrails, the daily cap and posts per day, the bio/disclosure, `persona/system_prompt.md`, new topics, banned/trending hashtags. Don't widen `tuning.KINDS` or loosen `tuning.validate()` without the user's sign-off. Each approval backs up the two files first; `/undo` restores the last backup. Approved tuning (and each `/undo`) is committed and pushed right away as "Self-review tuning: …" (only those two files), and the decision log entry records the exact value applied, so git history holds every approved change; `/undocode` only reverts "Self-review change:" commits. A code build whose main moved only by tuning commits rebases over them instead of failing. Logs: `logs/reviews.jsonl` (reviews and decisions), `logs/x_metrics.jsonl` (stats reads).

### Telegram remote

A private Telegram bot (`src/telegram_bot.py`, service `deploy/hc-bot-telegram.service`) for status, commands, and alerts. It answers only `TELEGRAM_CHAT_ID` and silently ignores everyone else. Info commands (`/status`, `/today`, `/posts`, `/problems`, `/stats`, `/costs`) reuse `dashboard.build_snapshot()`. Cost breakdowns (today/week/month/all time, daily, weekly, monthly, projection) come from `logs/usage.jsonl` via `dashboard._costs()` and show on the dashboard and in `/costs`. Every command is explained for the owner in `docs/telegram_commands.md`: keep it current when commands change. Self-review commands: `/approve`, `/reject`, `/details`, `/undo`, `/undocode`, `/review` (see "Self-review"). Control commands (`/post`, `/next`, `/add`, `/skip`, `/pause`, `/resume`) go through `src/control.py` (`data/control.json`, file-locked); `main_x.py` checks it every 30 s. **Commands never bypass the daily cap or content checks** — every post, however triggered, goes through `post_once`. `/next` guidance is screened for blocked words and only steers generation; it's never posted verbatim. Alerts: each new posted/failed/skipped entry in `logs/x_posts.jsonl`, and changes in the `hc-bot-x` service state.

## Working conventions

- Don't add platforms, subreddits, or accounts to the active scope without the user explicitly naming them — scope grows by instruction, not by assumption.
- Don't loosen any of the Non-negotiables above as a side effect of an unrelated change (e.g. don't bump the daily cap while refactoring the scheduler).
- Favor simple, inspectable logic for "should I reply to this post" over clever heuristics — this bot's behavior needs to be easy to reason about and tune by hand.
