import json
import tempfile
import unittest
from pathlib import Path

from roster import config, watch


def write(path: Path, cid: str, role: str, status: str, result: str = "", blockers: str = ""):
    path.write_text(f"---\nid: {cid}\nrole: {role}\nstatus: {status}\nattempts: 1\nowns: []\n---\n"
                    f"## Result\n{result}\n## Blockers / Questions\n{blockers}")


class WatchTest(unittest.TestCase):
    def test_each_change_and_what_a_running_card_does(self):
        # the user, 2026-11-04: a Acme run went quiet for half an hour at a time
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
