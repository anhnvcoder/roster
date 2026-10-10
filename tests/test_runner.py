import contextlib
import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roster import card, cli, config, runner
from tests.test_config import World

# A stand-in for `claude -p`: it finds the card in its last argument and plays the scenario
# named by $FAKE_SCENARIO, printing stream-json like the real CLI.
FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
card = Path(sys.argv[-1].removeprefix("Card: "))
scenario = os.environ["FAKE_SCENARIO"]
print(json.dumps({"type": "system", "api_key_seen": "ANTHROPIC_API_KEY" in os.environ}))
if scenario == "silent":
    sys.exit(0)
text = card.read_text()
text = re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M)
text = re.sub(r"^updated: .*$", "updated: 2099-01-01T00:00:00Z", text, count=1, flags=re.M)
card.write_text(text.replace("## Result\n", "## Result\nDid it.\n"))
Path("src/a.py").write_text("changed\n")
if scenario == "outside":
    Path("README.md").write_text("touched\n")
reply = "STATUS: done — did it\nFILES: src/a.py\nOPEN: none"
if scenario == "badreply":
    reply = "All done!"
print(json.dumps({"type": "result", "result": reply, "total_cost_usd": 0.1234}))
'''

CARD = """---
id: T-1
role: dev
status: todo
updated: 2026-01-01T00:00:00Z
attempts: {attempts}
owns:
  - src/
---
# T-1

## Result

## Blockers / Questions
"""


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd,
                   check=True, capture_output=True)


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        p = self.w.project
        (p / "src" / "a.py").write_text("original\n")
        (p / "README.md").write_text("readme\n")
        (p / ".gitignore").write_text(".roster/\n")
        git(p, "init", "-q")
        git(p, "add", ".")
        git(p, "commit", "-qm", "init")
        self.card = p / ".roster" / "runs" / "r1" / "cards" / "T-1.md"
        self.card.parent.mkdir(parents=True)
        self.card.write_text(CARD.format(attempts=0))
        bin_dir = Path(self.w.tmp.name) / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                                           "ANTHROPIC_API_KEY": "must-not-reach-the-worker"})
        env.start()
        self.addCleanup(env.stop)
        patch = mock.patch.object(config, "GLOBAL_CONFIG", self.w.global_path)
        patch.start()
        self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(p)
        self.addCleanup(os.chdir, cwd)

    def run_card(self, scenario, *extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["run", "dev", str(self.card), *extra])
        return code, out.getvalue(), err.getvalue()

    def meta(self):
        return card.read(self.card)[0]

    def test_done(self):
        code, out, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("\n"), 1)
        self.assertRegex(out, r"^T-1 dev claude/max/sonnet:medium → done · reply ok · owns ok · \d+s · "
                              r"\$0\.12 · \.roster/runs/r1/logs/T-1\.log\n$")
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("done", "1"))
        self.assertRegex(self.meta()["updated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotEqual(self.meta()["updated"], "2099-01-01T00:00:00Z")
        log = (self.w.project / ".roster/runs/r1/logs/T-1.log").read_text()
        self.assertTrue(log.startswith("# roster run dev .roster/runs/r1/cards/T-1.md · claude/max/sonnet:medium"))
        self.assertIn('"api_key_seen": false', log)
        prompt = (self.w.project / ".roster/runs/r1/prompts/T-1.md").read_text()
        self.assertTrue(prompt.startswith("# Role: dev"))
        self.assertIn("# Rules for every roster worker", prompt)

    def test_worker_that_never_updates_the_card_fails_it(self):
        code, out, _ = self.run_card("silent")
        self.assertEqual(code, 1)
        self.assertIn("→ failed", out)
        self.assertIn("reply malformed", out)
        _, body = card.read(self.card)
        self.assertIn("without updating this card", card.section(body, "## Blockers / Questions"))
        self.assertEqual(self.meta()["status"], "failed")

    def test_change_outside_owns_fails_the_card(self):
        code, out, _ = self.run_card("outside")
        self.assertEqual(code, 1)
        self.assertIn("→ failed", out)
        self.assertIn("OUTSIDE owns: README.md", out)
        self.assertIn("reply says done, card says failed", out)
        _, body = card.read(self.card)
        self.assertIn("roster: changed outside owns: README.md", body)

    def test_a_file_already_dirty_before_the_run_is_not_blamed(self):
        (self.w.project / "README.md").write_text("my own edit\n")
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertIn("owns ok", out)

    def test_malformed_reply_is_reported_but_the_card_decides(self):
        code, out, _ = self.run_card("badreply")
        self.assertEqual(code, 0)
        self.assertIn("→ done · reply malformed", out)

    def test_two_fix_rounds_then_refuse(self):
        self.card.write_text(CARD.format(attempts=3).replace("status: todo", "status: failed"))
        before = self.card.read_text()
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 3)
        self.assertIn("fix rounds are used up", out)
        self.assertEqual(self.card.read_text(), before)
        self.card.write_text(CARD.format(attempts=2))
        self.assertEqual(self.run_card("done")[0], 0)
        self.assertEqual(self.meta()["attempts"], "3")

    def test_refused_runs_leave_the_card_alone(self):
        before = self.card.read_text()
        with mock.patch.dict(os.environ):
            os.environ.pop("GW_KEY", None)
            code, _, err = self.run_card("done", "--provider", "company", "--model", "sonnet")
        self.assertEqual(code, 2)
        self.assertIn("GW_KEY is not set", err)
        code, _, err = self.run_card("done", "--engine", "http", "--provider", "openrouter", "--model", "deepseek")
        self.assertEqual(code, 2)
        self.assertIn("use `roster ask`", err)
        self.assertEqual(self.card.read_text(), before)

    def test_card_without_owns_is_refused(self):
        self.card.write_text(CARD.format(attempts=0).replace("owns:\n  - src/\n", ""))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("has no `owns` list", err)


class OwnsTest(unittest.TestCase):
    def test_owned(self):
        self.assertTrue(runner.owned("src/a.py", "src/"))
        self.assertTrue(runner.owned("src/a.py", "src"))
        self.assertTrue(runner.owned("src/a.py", "./src/a.py"))
        self.assertTrue(runner.owned("src/x/y.py", "src/*.py"))
        self.assertFalse(runner.owned("srcx/a.py", "src"))
        self.assertFalse(runner.owned("README.md", "src/"))

    def test_changed_outside(self):
        before = {"a": "1", "b": "1"}
        after = {"a": "2", "b": "1", "c": "1", ".roster/x": "1", "card.md": "9"}
        self.assertEqual(runner.changed_outside(before, after, ["c"], "card.md"), ["a"])
        self.assertIsNone(runner.changed_outside(None, after, [], "card.md"))


class ReplyTest(unittest.TestCase):
    def test_check_reply(self):
        ok = "STATUS: done — x\nFILES: a\nOPEN: none"
        self.assertEqual(runner.check_reply(ok, "done"), "reply ok")
        self.assertEqual(runner.check_reply(ok, "blocked"), "reply says done, card says blocked")
        self.assertEqual(runner.check_reply("STATUS: done\nFILES: a", "done"), "reply malformed")
        self.assertEqual(runner.check_reply("", "done"), "reply malformed")

    def test_read_output_pi_and_codex(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = Path(tmp.name) / "T-1.log"
        log.write_text("# header\n" + "\n".join(json.dumps(e) for e in [
            {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "hi"}],
                                                "usage": {"cost": {"total": 0.5}}}},
            {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "STATUS: done"}],
                                                "usage": {"cost": {"total": 0.25}}}}]) + "\n")
        self.assertEqual(runner.read_output("pi", log, log), ("STATUS: done", "$0.75"))
        log.write_text(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}) + "\n")
        last = log.with_suffix(".last")
        last.write_text("STATUS: done\n")
        self.assertEqual(runner.read_output("codex", log, last), ("STATUS: done\n", "15 tokens"))


if __name__ == "__main__":
    unittest.main()
