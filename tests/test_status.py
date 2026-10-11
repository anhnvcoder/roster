import json
import os
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path

from roster import config, status
from roster.config import ConfigError


def write_card(path: Path, cid: str, role: str, state: str, extra: str = "", blockers: str = ""):
    path.write_text(f"---\nid: {cid}\nrole: {role}\nstatus: {state}\nattempts: 1\n{extra}owns: []\n---\n"
                    f"## Result\n\n## Blockers / Questions\n{blockers}")


class StatusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run = self.root / ".roster" / "runs" / "r1"
        (self.run / "cards").mkdir(parents=True)
        (self.run / "logs").mkdir()
        write_card(self.run / "cards" / "D-1.md", "D-1", "dev", "done",
                   "staffing: staffed junior (jev 0.83)\nreview: pattern\nreview_p: 0.02\n")
        (self.run / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-1.md · claude/max/haiku:medium (profile default) · 2026-10-10T09:00:00Z\n"
            + json.dumps({"type": "result", "result": "STATUS: done", "total_cost_usd": 0.06}) + "\n")
        started = datetime(2026, 10, 10, 9, 0, tzinfo=timezone.utc).timestamp()
        os.utime(self.run / "logs" / "D-1.log", (started, started + 90))  # finished 1.5 minutes later
        write_card(self.run / "cards" / "D-2.md", "D-2", "dev", "failed",
                   blockers="- Assumed: the port is free\n- roster: changed outside owns: README.md\n")
        (self.run / "logs" / "D-2.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-2.md · claude/max/fable:high (profile fable) · 2026-10-10T09:00:00Z\n"
            "# fallback: claude/max/fable:high → claude/max/opus:high · reason: rate limit or quota\n"
            + json.dumps({"type": "result", "total_cost_usd": 0.5}) + "\n")
        write_card(self.run / "cards" / "D-3.md", "D-3", "dev", "todo")
        self.cfg = config.Config({}, self.root, None)

    def test_one_line_per_card_and_totals(self):
        lines = []
        self.assertEqual(status.status(self.cfg, "r1", lines.append), 0)
        self.assertEqual(lines[0], "run r1 · 3 cards")
        self.assertEqual(lines[1], "  D-1              dev      done    attempts 1 · claude/max/haiku:medium · "
                                   "staffed junior (jev 0.83) · gate pattern 0.02 · 1.5 min · $0.06")
        self.assertIn("D-2              dev      failed  attempts 1 · claude/max/opus:high", lines[2])
        self.assertIn("blocker: roster: changed outside owns: README.md", lines[2])
        self.assertIn("D-3              dev      todo    attempts 1 · not run", lines[3])
        self.assertTrue(lines[4].startswith("total ") and "$0.56 · 1 done, 1 failed, 1 todo" in lines[4])

    def test_latest_run_by_default_and_unknown_run(self):
        lines = []
        status.status(self.cfg, None, lines.append)
        self.assertEqual(lines[0], "run r1 · 3 cards")
        with self.assertRaisesRegex(ConfigError, "no run 'nope'"):
            status.status(self.cfg, "nope", lines.append)


class FinalReviewReminderTest(unittest.TestCase):
    def test_a_finished_run_without_its_final_review_says_so(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r2" / "cards"
        cards.mkdir(parents=True)
        write_card(cards / "L-1.md", "L-1", "lead", "done")
        write_card(cards / "L-1-review.md", "L-1-review", "advisor", "done")
        write_card(cards / "D-1.md", "D-1", "dev", "done")
        write_card(cards / "D-2.md", "D-2", "dev", "todo")
        cfg = config.Config({}, root, None)

        def lines():
            out = []
            status.status(cfg, "r2", out.append)
            return [line for line in out if line.startswith("final review")]

        self.assertEqual(lines(), [])  # D-2 is not done yet
        write_card(cards / "D-2.md", "D-2", "dev", "done")
        self.assertEqual(lines(), ["final review not run: roster review .roster/runs/r2/cards/L-1.md --final"])
        write_card(cards / "L-1-final-review.md", "L-1-final-review", "reviewer", "done")
        self.assertEqual(lines(), [])


if __name__ == "__main__":
    unittest.main()
