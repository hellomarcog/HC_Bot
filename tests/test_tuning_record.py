"""Approved tuning changes are recorded in git, and only the tuning files go into that commit."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import self_code, tuning  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


class TuningCommit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "test@example.com")
        git(self.repo, "config", "user.name", "test")
        (self.repo / "config").mkdir()
        (self.repo / "persona").mkdir()
        (self.repo / "config" / "tuning.yaml").write_text("a: 1\n")
        (self.repo / "persona" / "lessons.md").write_text("- old\n")
        (self.repo / "other.py").write_text("x = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "init")
        self.patches = [
            mock.patch.object(tuning, "ROOT", self.repo),
            mock.patch.object(tuning, "TUNING_PATH", self.repo / "config" / "tuning.yaml"),
            mock.patch.object(tuning, "LESSONS_PATH", self.repo / "persona" / "lessons.md"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_commits_only_tuning_files(self):
        (self.repo / "persona" / "lessons.md").write_text("- new\n")
        (self.repo / "other.py").write_text("x = 2\n")  # unrelated uncommitted work stays out
        self.assertEqual(tuning.commit("New voice notes", "- [lessons] New voice notes"), "committed")  # no remote
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s").strip(),
                         "Self-review tuning: New voice notes")
        self.assertEqual(git(self.repo, "show", "--name-only", "--format=", "HEAD").split(),
                         ["persona/lessons.md"])
        self.assertIn("other.py", git(self.repo, "status", "--porcelain"))

    def test_nothing_to_commit(self):
        self.assertEqual(tuning.commit("noop"), "unchanged")

    def test_undocode_never_picks_tuning_commits(self):
        self.assertFalse(tuning.COMMIT_PREFIX.startswith("Self-review change:"))

    def test_code_build_can_rebase_over_tuning_only(self):
        git(self.repo, "branch", "build")
        (self.repo / "config" / "tuning.yaml").write_text("a: 2\n")
        tuning.commit("tweak")
        real_git = self_code._git
        with mock.patch.object(self_code, "_git", lambda *a, cwd=self.repo: real_git(*a, cwd=cwd)):
            self.assertTrue(self_code._only_tuning_moved("build"))
            (self.repo / "other.py").write_text("x = 3\n")
            git(self.repo, "commit", "-qam", "code")
            self.assertFalse(self_code._only_tuning_moved("build"))


if __name__ == "__main__":
    unittest.main()
