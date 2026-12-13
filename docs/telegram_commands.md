# Telegram commands

How to run the bot from your private Telegram chat. The Telegram bot only answers your chat
(`TELEGRAM_CHAT_ID` in `.env`) and ignores everyone else. Type `/help` in the chat for a short
version of this page.

**Nothing you send can get past the safety limits.** Every post, however you trigger it, still
goes through the daily cap (2 a day) and every content check in [post_rules.md](post_rules.md).

## Checking in

| Command | What it does |
|---|---|
| `/status` | Is the bot running? Today's posts, what's planned next, and anything paused or skipped. |
| `/today` | Today's posting schedule and what has gone out so far. |
| `/posts` | The last 3 posts, with photos and links. |
| `/problems` | Recent failed or skipped posts, with the reason in plain words. |
| `/stats` | This month: posts, photo posts, problems, cost, plus a 7-day chart and the topic mix. |
| `/topics` | The topic names and photo scene names you can use with `/post` and `/add`. |
| `/help` | The list of commands. |

## What it's costing you

| Command | What it shows |
|---|---|
| `/costs` | Today, yesterday, this week, the last 7 days, this month and a projection for the month, last month, all time, and cost per post, split by service (Claude, X API, OpenAI images). |
| `/costs daily` | Each of the last 14 days, with what each service cost. |
| `/costs weekly` | Each week (Monday to Sunday) since tracking began. |
| `/costs monthly` | Each month since tracking began. |

The same numbers are on the dashboard. They're estimates from the bot's own call log (prices in
`config/config.yaml` under `costs`); your real bills are in each provider's console. Every paid
call counts, including rejected drafts and test runs. Self-written code builds run on your Claude
plan, so they're listed for reference but not added in.

## Steering posts

| Command | What it does |
|---|---|
| `/post` | Post now on a random topic (goes out within about 30 seconds). |
| `/post <topic>` | Post now on that topic, e.g. `/post hummus`. |
| `/post photo` | Post a photo now, random scene. |
| `/post photo <scene>` | Post a photo of that scene, e.g. `/post photo record bin`. |
| `/next <idea>` | Give the next post something to work in, e.g. `/next Capone ate a whole pita`. It's guidance in his voice, never posted word for word. Up to 300 characters, and blocked words are refused. |
| `/next 3 <idea>` | The same for the next 3 posts (1 to 5). |
| `/clearnext` | Drop the `/next` guidance. |
| `/add <time> [topic or photo]` | Add an extra post today, e.g. `/add 21:30`, `/add 9:30pm photo`, `/add 13:05 hummus`. The time must still be ahead today (New York time). |
| `/skip` | Skip the next scheduled post. Send it again to skip more. `/post` still works. |
| `/pause` | Stop scheduled posts until `/resume`. `/post` still works. |
| `/resume` | Start scheduled posts again. |

If today's cap is already reached, `/post` and `/add` tell you so, and nothing goes out until
tomorrow.

## Teaching him what you like

| Command | What it does |
|---|---|
| `/good` | Mark the latest post as one you loved. `/good 2` marks the one before it, and so on. |
| `/bad` | Mark the latest post as one you didn't like. `/bad 2` for the one before. |

Every post alert ends with "/good or /bad" as a reminder. Your 10 most recent loved posts and 5
most recent disliked ones are shown to him every time he writes, and the self-review weighs your
marks above likes and views. Nothing is trained, so marking a post again just changes your mark.
A few marks a week is plenty.

## Self-review

Every other day the bot reviews its recent posts and sends up to 4 numbered suggestions. Nothing
changes until you approve.

| Command | What it does |
|---|---|
| `/details <n>` | The full change for suggestion n, with sample posts showing its effect. |
| `/approve 1 3` | Apply suggestions 1 and 3. `/approve all` applies all of them. |
| `/reject 2` | Drop suggestion 2. `/reject` alone drops all of them. |
| `/review` | Run a review now instead of waiting (results in a minute or two). |
| `/undo` | Undo the last approved settings or voice-notes change. |
| `/undocode` | Revert the last code change the bot wrote for itself. |

What approving does depends on the kind of suggestion:

- **Settings** (topic weights, hashtags, post lengths, hashtags per post, posting times) and
  **voice notes** go live right away and are saved to GitHub automatically.
- **Code ideas** are built by Claude Code in the background. They go live only if they pass every
  check and the tests, then the bot watches itself for 2 minutes and rolls back on its own if
  anything breaks. You get a message either way.

## Messages it sends on its own

- **Posted**: every post that goes out, with its photo and link.
- **Failed / Skipped**: any slot that didn't post, and why.
- **Service changes**: when the X bot stops or starts.
- **Self-review**: new suggestions every other day.
- **Code changes**: when a self-written change goes live, fails its checks, or is rolled back.
