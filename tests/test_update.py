import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from roster import update


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class UpdateTest(unittest.TestCase):
    """A published repo and a clone of it standing in for roster's install."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.origin, self.clone = base / "origin", base / "clone"
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "main")
        (self.origin / "a.txt").write_text("1\n")
        git(self.origin, "add", "a.txt")
        git(self.origin, "commit", "-qm", "one")
        git(base, "clone", "-q", str(self.origin), str(self.clone))
        self.real_running = update._running
        for patch in (mock.patch.object(update, "ROOT", self.clone),
                      mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(base / "state")}),
                      mock.patch.object(update, "_running", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)

    def publish(self, text):
        (self.origin / "a.txt").write_text(text)
        git(self.origin, "commit", "-qam", text.strip())

    def test_doctor_counts_the_commits_waiting_and_asks_the_remote_once_a_day(self):
        self.assertIn("up to date", update.doctor_line())
        self.assertIn(update.__version__, update.doctor_line())
        self.publish("2\n")
        self.assertEqual(update.behind(), 0)  # fetched less than a day ago: not asked again
        self.assertEqual(update.behind(now=update.time.time() + update.CHECK_EVERY), 1)
        self.assertIn("1 commit behind: `roster update`", update.doctor_line())

    def test_no_remote_is_not_an_error(self):
        git(self.clone, "remote", "remove", "origin")
        self.assertIsNone(update.behind())
        self.assertIn("cannot tell whether a newer one is out", update.doctor_line())

    def test_update_fast_forwards_the_clone(self):
        self.publish("2\n")
        before = git(self.clone, "rev-parse", "--short", "HEAD")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(update.update(), 0)
        self.assertEqual((self.clone / "a.txt").read_text(), "2\n")
        self.assertIn(f"({before}) → ", out.getvalue())
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(update.update(), 0)
        self.assertIn("already the latest", out.getvalue())

    def test_update_is_refused_over_local_changes_or_while_runs_work(self):
        self.publish("2\n")
        (self.clone / "a.txt").write_text("mine\n")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(update.update(), 2)
        self.assertIn("has changes of its own", out.getvalue())
        self.assertEqual((self.clone / "a.txt").read_text(), "mine\n")  # untouched
        with mock.patch.object(update, "_running", return_value=["123 python3 /x/bin/roster run dev c.md"]), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(update.update(), 2)
        self.assertIn("1 roster run(s) are working", out.getvalue())

    def test_running_finds_roster_runs_and_reviews_only(self):
        ps = ("  101 python3 /h/bin/roster run dev .roster/runs/r/cards/10.md\n"
              "  102 /h/.local/bin/roster review .roster/runs/r/cards/10.md\n"
              "  103 python3 /h/bin/roster status\n"
              "  104 vim roster run notes.txt\n")
        with mock.patch.object(update.subprocess, "run", return_value=mock.Mock(stdout=ps)):
            found = self.real_running()
        self.assertEqual([ln.split()[0] for ln in found], ["101", "102"])


if __name__ == "__main__":
    unittest.main()
