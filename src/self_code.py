"""Implements an approved self-review code idea with Claude Code, checks it, and deploys it — no
further approval (the owner chose one-tap on 2026-11-29). Started by /approve in Telegram, as its
own systemd unit so it survives restarting the services it updates.

    python -m src.self_code <idea-id>   # an id from data/review/code_queue.json
    python -m src.self_code --undo      # revert the last self-written change and restart
    python -m src.self_code --dry-run "<idea>"   # build and check only; print the diff, deploy nothing

Steps, each one able to stop the change:
1. Claude Code edits a separate git worktree (never the live checkout), with a restricted tool set.
2. Reject if it touched a protected file, added files outside src/ tests/ docs/, or changed any
   existing config.yaml value (new keys are fine).
3. The guardrail tests (tests/, protected) and an import check must pass.
4. Commit, fast-forward main, restart the bots, push.
5. Watch the bots for HEALTH_SECONDS; if either fails, revert, restart, and say so.
Every step is reported to Telegram and logged to logs/self_code.jsonl.
"""

import argparse
import ast
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent.parent
QUEUE_PATH = ROOT / "data" / "review" / "code_queue.json"
WORK_DIR = Path.home() / ".cache" / "hc-bot-selfcode"  # worktrees, outside the repo and its secrets
LOCK_PATH = WORK_DIR / "lock"
LOG = ROOT / "logs" / "self_code.jsonl"
PYTHON = str(ROOT / ".venv" / "bin" / "python")
CLAUDE = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")
SERVICES = ["hc-bot-x", "hc-bot-telegram"]
HEALTH_SECONDS = 120
CLAUDE_TIMEOUT = 30 * 60
BRANCH_PREFIX = "selfcode/"

# Files a self-written change may never touch: the guardrails, the approval path, the tests that
# check them, secrets, services, the persona, and the abandoned/paused platforms.
PROTECTED = {
    "CLAUDE.md", ".env", ".env.example", ".gitignore", "requirements.txt",
    "config/tuning.yaml", "persona/system_prompt.md", "persona/lessons.md",
    "src/tuning.py", "src/review.py", "src/self_code.py", "src/decide.py", "src/state.py",
    "src/rules.py", "src/x_api.py", "src/telegram_bot.py", "src/dashboard.py", "src/images.py",
    "src/control.py", "src/act.py", "src/browser.py", "src/x_read.py", "main.py",
    "dashboard/index.html",
}
# Every existing test file counts too: a change that rewrites the test for a rule is the same as
# changing the rule. New tests are still welcome — that's what ALLOWED_NEW is for.
PROTECTED_DIRS = ("deploy/", ".github/", "persona/", "tests/")
ALLOWED_NEW = ("src/", "tests/", "docs/")

load_dotenv(ROOT / ".env")
# Claude Code and the tests run without the bot's keys: Claude Code uses the account `claude` is
# logged into, and never sees the X/Telegram/OpenAI secrets.
CLEAN_ENV = {k: v for k, v in os.environ.items() if k not in dotenv_values(ROOT / ".env")}
CLEAN_ENV["PYTHONDONTWRITEBYTECODE"] = "1"
# The checks import the bot's modules, which read keys at import time: placeholders, never real ones.
CHECK_ENV = {**CLEAN_ENV, **{k: "check-not-a-real-key" for k in dotenv_values(ROOT / ".env")}}

INSTRUCTIONS = """You are making one small, approved code change to this bot's repository (HC_Bot: a disclosed bot that posts in character on X). Read CLAUDE.md first; its non-negotiables and X rules are absolute.

The change the owner approved:
{title}

{idea}

Rules:
- Implement only this change, as small and simple as the surrounding code. Match its style and comment density.
- Do NOT edit these protected files at all: {protected}, or anything under {protected_dirs}. New files are allowed only under {allowed_new} — adding a test is fine, changing an existing one is not. If the change can't be done without them, change nothing and say why.
- Nothing outside src/x_api.py may import tweepy: that module is protected and is the bot's whole X surface.
- Don't change any existing value in config/config.yaml (you may add new keys if the change needs a setting).
- Never add replies, @mentions, following, likes, searching or reading other accounts, links in posts, or anything that loosens the daily cap or the content checks.
- No new dependencies. Don't run the bot, post anything, call any API, or use the network. Don't commit — that happens after checks.
- When done, run: {python} -m unittest discover -s tests   (all tests must pass; you may add tests in tests/ for your change).
- Finish with 2-3 plain-English sentences for the owner saying what you changed and how it changes the bot's posts. No code in that summary."""


def _log(entry: dict) -> None:
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), **entry}) + "\n")


def _tell(text: str) -> None:
    from src import telegram_bot

    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if chat_id:
        try:
            telegram_bot.send(int(chat_id), text)
        except Exception as e:  # Telegram down: the log still has it
            print(f"telegram send failed: {e}")


def _esc(text: str) -> str:
    import html
    return html.escape(text, quote=False)


def _git(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)


# --- queue (written by review.decide_pending) ---

def enqueue(title: str, idea: str) -> str:
    QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    queue = json.loads(QUEUE_PATH.read_text()) if QUEUE_PATH.exists() else {}
    idea_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    queue[idea_id] = {"title": title, "idea": idea}
    QUEUE_PATH.write_text(json.dumps(queue, indent=1))
    return idea_id


def launch(idea_id: str) -> None:
    """Runs this module as a transient systemd unit, so restarting hc-bot-telegram (which started
    it) doesn't kill it halfway through."""
    subprocess.run(
        ["systemd-run", "--user", "--collect", f"--unit=hc-bot-selfcode-{idea_id}",
         f"--working-directory={ROOT}", PYTHON, "-m", "src.self_code", idea_id],
        check=True, capture_output=True, text=True,
    )


# --- checks ---

def _changed_files(wt: Path) -> tuple[list[str], list[str]]:
    """(modified or deleted tracked files, new untracked files) in the worktree."""
    modified = _git("diff", "--name-only", "HEAD", cwd=wt).stdout.split()
    new = _git("ls-files", "--others", "--exclude-standard", cwd=wt).stdout.split()
    return modified, new


def _leaves(value, path=()):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaves(v, (*path, k))
    else:
        yield path, value


def _get(value, path):
    for k in path:
        if not isinstance(value, dict) or k not in value:
            return KeyError
        value = value[k]
    return value


def imports_tweepy(source: str) -> bool:
    """True if this source pulls in the X client, however it's spelled or renamed."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "tweepy" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "tweepy":
            return True
        if isinstance(node, ast.Call) and getattr(node.func, "name", getattr(node.func, "id", "")) in (
            "__import__", "import_module"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and arg.value == "tweepy":
                    return True
    return False


def check(wt: Path) -> str | None:
    """Why this worktree's change can't ship, or None if it passes every check."""
    modified, new = _changed_files(wt)
    if not modified and not new:
        return "Claude Code made no changes"
    for f in modified:
        if f in PROTECTED or f.startswith(PROTECTED_DIRS):
            return f"touched protected file {f}"
    for f in new:
        if not f.startswith(ALLOWED_NEW):
            return f"added a file outside src/, tests/, docs/: {f}"
        if f.endswith(".py") and imports_tweepy((wt / f).read_text()):
            # src/x_api.py is protected, so the API surface is fixed. A new module that imports the
            # client can call whatever it wants, including the calls this repo decided against.
            return f"{f}: imports tweepy — X access goes through src/x_api.py"
    old_cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text())
    try:
        new_cfg = yaml.safe_load((wt / "config" / "config.yaml").read_text())
    except yaml.YAMLError as e:
        return f"config.yaml no longer parses: {e}"
    for path, value in _leaves(old_cfg):
        if _get(new_cfg, path) != value:
            return f"changed existing config value {'.'.join(map(str, path))}"
    env = CHECK_ENV
    imports = subprocess.run(
        [PYTHON, "-c", "import main_x, src.generate, src.review, src.telegram_bot, src.dashboard"],
        cwd=wt, capture_output=True, text=True, env=env,
    )
    if imports.returncode:
        return f"import check failed: {imports.stderr.strip()[-400:]}"
    tests = subprocess.run([PYTHON, "-m", "unittest", "discover", "-s", "tests"],
                           cwd=wt, capture_output=True, text=True, env=env)
    if tests.returncode:
        return f"tests failed: {tests.stderr.strip()[-600:]}"
    return None


def _healthy(restarts_before: dict[str, int]) -> str | None:
    """None if both services stay up (no new restarts) for HEALTH_SECONDS, else what went wrong."""
    deadline = time.time() + HEALTH_SECONDS
    while time.time() < deadline:
        time.sleep(10)
        for svc in SERVICES:
            state = _service_prop(svc, "ActiveState")
            if state != "active":
                return f"{svc} is {state}"
            if int(_service_prop(svc, "NRestarts") or 0) > restarts_before[svc]:
                return f"{svc} crashed and restarted"
    return None


def _service_prop(svc: str, prop: str) -> str:
    out = subprocess.run(["systemctl", "--user", "show", svc, "-p", prop, "--value"], capture_output=True, text=True)
    return out.stdout.strip()


def _restart() -> dict[str, int]:
    subprocess.run(["systemctl", "--user", "restart", *SERVICES], capture_output=True)
    return {svc: int(_service_prop(svc, "NRestarts") or 0) for svc in SERVICES}


# --- the run ---

def implement(idea_id: str) -> None:
    queue = json.loads(QUEUE_PATH.read_text())
    item = queue.pop(idea_id)
    QUEUE_PATH.write_text(json.dumps(queue, indent=1))
    title, idea = item["title"], item["idea"]
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_PATH, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # one change at a time; a second approval waits its turn
        _run(idea_id, title, idea)


def _run(idea_id: str, title: str, idea: str, dry_run: bool = False) -> None:
    branch = BRANCH_PREFIX + idea_id
    wt = WORK_DIR / idea_id
    base = _git("rev-parse", "HEAD").stdout.strip()
    _log({"id": idea_id, "step": "start", "title": title, "base": base})
    if not dry_run:
        _tell(f"🛠 Building: <b>{_esc(title)}</b> — I'll message you when it's live or if it fails.")
    r = _git("worktree", "add", "-q", "-b", branch, str(wt), "HEAD")
    if r.returncode:
        return _fail(idea_id, title, f"couldn't create worktree: {r.stderr.strip()}", None, branch)
    try:
        prompt = INSTRUCTIONS.format(title=title, idea=idea, python=PYTHON,
                                     protected=", ".join(sorted(PROTECTED)), protected_dirs=", ".join(PROTECTED_DIRS),
                                     allowed_new=", ".join(ALLOWED_NEW))
        # Restricted Claude Code: file tools plus running the tests and reading git state. No
        # web, no other shell commands, no commits; .env is outside the worktree anyway.
        cc = subprocess.run(
            [CLAUDE, "-p", prompt, "--output-format", "json", "--permission-mode", "acceptEdits",
             "--allowedTools", "Read", "Edit", "Write", "Glob", "Grep",
             f"Bash({PYTHON} -m unittest:*)", "Bash(git diff:*)", "Bash(git status:*)",
             "--disallowedTools", "WebFetch", "WebSearch", "Bash(git commit:*)", "Bash(git push:*)",
             f"Read(/{ROOT}/.env)", f"Read(/{ROOT}/data/**)", "Read(~/.ssh/**)"],
            cwd=wt, capture_output=True, text=True, timeout=CLAUDE_TIMEOUT, env=CLEAN_ENV,
        )
        try:
            result = json.loads(cc.stdout)
        except json.JSONDecodeError:
            return _fail(idea_id, title, f"Claude Code failed: {(cc.stderr or cc.stdout).strip()[-400:]}", wt, branch)
        summary = (result.get("result") or "").strip()
        _log({"id": idea_id, "step": "claude", "cost_usd": result.get("total_cost_usd"), "summary": summary[-2000:]})
        if result.get("is_error"):
            return _fail(idea_id, title, f"Claude Code error: {summary[-400:]}", wt, branch)
        problem = check(wt)
        if dry_run:
            print(f"summary: {summary}\ncheck: {problem or 'passed'}\n")
            print(_git("diff", "HEAD", cwd=wt).stdout, _changed_files(wt))
            _git("worktree", "remove", "--force", str(wt))
            _git("branch", "-q", "-D", branch)
            return
        if problem:
            return _fail(idea_id, title, problem, wt, branch, summary)
        modified, new = _changed_files(wt)
        files = sorted(set(modified + new))
        _git("add", "-A", cwd=wt)
        r = _git("commit", "-q", "-m", f"Self-review change: {title}\n\n{summary}\n\nApproved in Telegram; "
                 f"implemented by Claude Code via src/self_code.py.\n\nCo-Authored-By: Claude Code <noreply@anthropic.com>", cwd=wt)
        if r.returncode:
            return _fail(idea_id, title, f"commit failed: {r.stderr.strip()}", wt, branch, summary)
        stat = _git("diff", "--shortstat", "HEAD~1", "HEAD", cwd=wt).stdout.strip()
        # Fast-forward only: if main moved while this ran, stop rather than merge blind. The one
        # exception: if main moved only by approved tuning commits (config/tuning.yaml,
        # persona/lessons.md, files this change can't touch), replay this commit on top of them.
        r = _git("merge", "--ff-only", "-q", branch)
        if r.returncode and _only_tuning_moved(branch):
            if _git("rebase", "-q", "main", cwd=wt).returncode == 0:
                r = _git("merge", "--ff-only", "-q", branch)
            else:
                _git("rebase", "--abort", cwd=wt)
        if r.returncode:
            return _fail(idea_id, title, f"main changed while building; not merged: {r.stderr.strip()}", wt, branch, summary)
    finally:
        if wt.exists():
            _git("worktree", "remove", "--force", str(wt))
    restarts = _restart()
    problem = _healthy(restarts)
    if problem:
        _git("revert", "--no-edit", "HEAD")
        _restart()
        _log({"id": idea_id, "step": "rolled_back", "reason": problem})
        _tell(f"↩️ <b>{_esc(title)}</b> went live but {_esc(problem)}, so I rolled it back and restarted. "
              "Nothing else changed.")
        _git("push", "-q")
        return
    _git("branch", "-q", "-D", branch)
    pushed = _git("push", "-q").returncode == 0
    _log({"id": idea_id, "step": "live", "files": files, "stat": stat, "pushed": pushed})
    _tell(f"✅ Live: <b>{_esc(title)}</b>\n\n{_esc(summary[-1200:])}\n\n"
          f"Files: {_esc(', '.join(files))} ({_esc(stat)})" + ("" if pushed else "\n(Couldn't push to GitHub; it's committed locally.)")
          + "\n/undocode reverts it.")


def _fail(idea_id: str, title: str, reason: str, wt: Path | None, branch: str, summary: str = "") -> None:
    if wt and wt.exists():
        _git("worktree", "remove", "--force", str(wt))
    _git("branch", "-q", "-D", branch)
    _log({"id": idea_id, "step": "failed", "reason": reason, "summary": summary[-1000:]})
    _tell(f"❌ Didn't ship <b>{_esc(title)}</b>: {_esc(reason[:600])}\nThe live bot is unchanged.")


TUNING_FILES = {"config/tuning.yaml", "persona/lessons.md"}


def _only_tuning_moved(branch: str) -> bool:
    """True if every commit on main since this branch split off touches only the tuning files."""
    base = _git("merge-base", "main", branch).stdout.strip()
    if not base:
        return False
    moved = set(_git("diff", "--name-only", base, "main").stdout.split())
    return bool(moved) and moved <= TUNING_FILES


def undo_last() -> str:
    """Reverts the newest self-written commit on main, restarts, and pushes."""
    log = _git("log", "-n", "30", "--format=%H %s").stdout.splitlines()
    commit = next((line.split(" ", 1) for line in log if line.split(" ", 1)[1].startswith("Self-review change:")), None)
    if not commit:
        return "No self-written change to undo."
    r = _git("revert", "--no-edit", commit[0])
    if r.returncode:
        _git("revert", "--abort")
        return f"Couldn't revert cleanly ({r.stderr.strip()[:200]}); left as is — fix it in a Claude Code session."
    _git("push", "-q")
    _log({"step": "undone", "commit": commit[0], "title": commit[1]})
    _restart()  # also restarts hc-bot-telegram; run from a transient unit, see main()
    return f"Reverted “{commit[1]}” and restarted the bots."


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("idea_id", nargs="?")
    parser.add_argument("--undo", action="store_true")
    parser.add_argument("--dry-run", metavar="IDEA")
    args = parser.parse_args()
    if args.dry_run:
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        _run(datetime.now().strftime("dry-%Y%m%d-%H%M%S"), "dry run", args.dry_run, dry_run=True)
    elif args.undo:
        _tell(_esc(undo_last()))
    elif args.idea_id:
        try:
            implement(args.idea_id)
        except Exception as e:  # tell the owner instead of dying silently in a background unit
            _log({"id": args.idea_id, "step": "crashed", "reason": f"{type(e).__name__}: {e}"})
            _tell(f"❌ Code change crashed: {_esc(type(e).__name__)}: {_esc(str(e)[:300])}. Check /status.")
            raise
    else:
        sys.exit("usage: python -m src.self_code <idea-id> | --undo")


if __name__ == "__main__":
    main()
