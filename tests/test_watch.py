import json
import os
import select
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from roster import active, config, watch


def write(path: Path, cid: str, role: str, status: str, result: str = "", blockers: str = ""):
    path.write_text(f"---\nid: {cid}\nrole: {role}\nstatus: {status}\nattempts: 1\nowns: []\n---\n"
                    f"## Result\n{result}\n## Blockers / Questions\n{blockers}")


class WatchTest(unittest.TestCase):
    def test_each_change_and_what_a_running_card_does(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        run = root / ".roster" / "runs" / "r1"
        cards, logs = run / "cards", run / "logs"
        cards.mkdir(parents=True)
        logs.mkdir()
        write(cards / "10-a.md", "10-a", "dev", "doing")
        write(cards / "20-b.md", "20-b", "dev", "todo")
        call = {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "go test ./services/feed/..."}}]}}
        (logs / "10-a.log").write_text(json.dumps(call) + "\n")
        (root / ".roster" / "active").mkdir()
        (root / ".roster" / "active" / "r1--10-a.json").write_text(json.dumps({"start": 0, "end": None}))
        steps = iter([
            lambda: None,  # nothing changed: only the progress line
            lambda: (write(cards / "10-a.md", "10-a", "dev", "done"),
                     write(cards / "10-a.review.md", "10-a.review", "reviewer", "done",
                           "Verdict: changes-requested\nP1 a.go:1 — wrong\n"),
                     write(cards / "20-b.md", "20-b", "dev", "blocked", blockers="- port 3002 is taken\n")),
        ])
        clock = iter([0, 700, 700, 800])
        out = []
        watch.watch(config.Config({}, root, None), "r1", every=600, out=out.append, rounds=2,
                    clock=lambda: next(clock), sleep=lambda _: next(steps)())
        self.assertEqual(out[0], "watching r1: 1 doing, 1 todo")
        self.assertRegex(out[1], r"^10-a still running · \d+ min · now: Bash go test ./services/feed/\.\.\.$")
        self.assertIn("10-a done", out)
        self.assertIn("10-a.review done: changes-requested, 1 P0/P1", out)
        self.assertIn("20-b blocked: port 3002 is taken", out)

    def test_a_card_is_done_only_once_its_run_has_ended(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r1" / "cards"
        cards.mkdir(parents=True)
        write(cards / "10-a.md", "10-a", "dev", "doing")
        entry = active.register(root, "r1", ".roster/runs/r1/cards/10-a.md", [])
        steps = iter([lambda: write(cards / "10-a.md", "10-a", "dev", "done"),  # roster counts its limits now
                      lambda: write(cards / "10-a.md", "10-a", "dev", "doing"),  # and sends it back once
                      lambda: write(cards / "10-a.md", "10-a", "dev", "done"),
                      lambda: active.finish(entry)])
        out, polls = [], []
        watch.watch(config.Config({}, root, None), "r1", out=out.append, rounds=4, clock=lambda: 0,
                    sleep=lambda _: (polls.append(len(out)), next(steps)()))
        self.assertEqual(out, ["watching r1: 1 doing", "10-a done"])
        self.assertEqual(polls, [1, 1, 1, 1])

    def test_a_final_check_that_wrote_its_gate_is_reported_once_when_its_run_ends(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        path = root / ".roster" / "runs" / "r1" / "cards" / "80-c.md"
        path.parent.mkdir(parents=True)
        write(path, "80-c", "tester", "doing")
        steps = iter([lambda: write(path, "80-c", "tester", "doing", "Gate: PASS"),
                      lambda: write(path, "80-c", "tester", "done", "Gate: PASS")])
        out = []
        watch.watch(config.Config({}, root, None), "r1", out=out.append, rounds=2, clock=lambda: 0,
                    sleep=lambda _: next(steps)())
        self.assertEqual(out, ["watching r1: 1 doing", "80-c done: gate PASS"])

    def test_a_line_reaches_a_pipe_as_it_is_printed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r1" / "cards"
        cards.mkdir(parents=True)
        (root / ".roster.json").write_text("{}")
        write(cards / "10-a.md", "10-a", "dev", "todo")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
        proc = subprocess.Popen([sys.executable, str(config.ROOT / "bin" / "roster"), "watch", "r1"], cwd=root,
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            ready = select.select([proc.stdout], [], [], 15)[0]
            self.assertTrue(ready, "nothing came through the pipe")
            self.assertEqual(proc.stdout.readline(), b"watching r1: 1 todo\n")
        finally:
            proc.kill()
            proc.wait()
            proc.stdout.close()

    def test_a_reader_that_leaves_ends_neither_a_command_nor_its_exit_code(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r1" / "cards"
        cards.mkdir(parents=True)
        (root / ".roster.json").write_text("{}")
        write(cards / "10-a.md", "10-a", "dev", "todo")
        for command in ("status", "watch"):  # a watch would go on for ever with nobody reading
            read, write_end = os.pipe()
            os.close(read)
            try:
                done = subprocess.run([sys.executable, str(config.ROOT / "bin" / "roster"), command, "r1"], cwd=root,
                                      stdout=write_end, stderr=subprocess.PIPE, text=True, timeout=30)
            finally:
                os.close(write_end)
            self.assertEqual((command, done.returncode, done.stderr), (command, 0, ""))
