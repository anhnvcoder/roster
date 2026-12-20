import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from unittest import mock

from roster import active


class ActiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def entry(self, name, owns, pid=None, start=None, end=None):
        path = active.directory(self.root) / f"r1--{name}.json"
        path.write_text(json.dumps({"card": f".roster/runs/r1/cards/{name}.md", "owns": owns,
                                    "pid": pid or os.getpid(), "start": start or time.time(), "end": end}))
        return path

    def test_an_entry_being_rewritten_is_never_seen_half_written(self):
        # a card alongside that reads .roster/active/ while this one ends must still find it, or
        # what this card changed under its owns is blamed on that card (CI, 2026-11-27)
        path = active.register(self.root, "r1", ".roster/runs/r1/cards/T-1.md", ["src/"])
        seen = []
        real = os.replace

        def replace(src, dst):
            seen.append([e["card"] for _, e in active._entries(self.root)])
            real(src, dst)

        with mock.patch("roster.active.os.replace", side_effect=replace):
            active.finish(path)
        self.assertEqual(seen, [[".roster/runs/r1/cards/T-1.md"]])
        self.assertIsNotNone(json.loads(path.read_text())["end"])
        self.assertEqual([p.name for p in active.directory(self.root).iterdir() if p.name != ".lock"],
                         ["r1--T-1.json"])  # no temporary file left

    def test_overlap(self):
        self.assertTrue(active.overlap("src/", "src/a.py"))
        self.assertTrue(active.overlap("src/a.py", "./src/a.py"))
        self.assertTrue(active.overlap("src/*.py", "src/a.py"))
        self.assertFalse(active.overlap("src/a/", "src/ab.py"))
        self.assertFalse(active.overlap("src/a.py", "tests/"))

    def test_a_running_card_holds_its_paths_and_itself(self):
        self.entry("T-1", ["src/"])
        self.assertIn("overlap .roster/runs/r1/cards/T-1.md", active.conflict(self.root, "c/T-2.md", ["src/x.py"]))
        self.assertIsNone(active.conflict(self.root, "c/T-2.md", ["tests/"]))
        self.assertEqual(active.conflict(self.root, ".roster/runs/r1/cards/T-1.md", []),
                         ".roster/runs/r1/cards/T-1.md is already running")

    def test_a_plan_critique_and_its_lead_never_run_at_once(self):
        cards = ".roster/runs/r1/cards"
        active.register(self.root, "r1", f"{cards}/00-plan.review.md", [], [cards])
        self.assertIn("overlap", active.conflict(self.root, f"{cards}/00-plan.md", [cards]))
        self.assertIsNone(active.conflict(self.root, f"{cards}/10-a.md", ["src/"]))
        for path in active.directory(self.root).glob("*.json"):
            path.unlink()
        self.entry("00-plan", [cards])
        self.assertIn("overlap", active.conflict(self.root, f"{cards}/00-plan.review.md", [], [cards]))

    def test_a_final_step_runs_alone_among_the_other_runs(self):
        # a run's final check ran its tests while another run's dev card edited the tree (2026-12-20)
        r1, r2 = ".roster/runs/r1/cards", ".roster/runs/r2/cards"
        dev = active.register(self.root, "r2", f"{r2}/30a-lock.md", ["backend/src/pay.ts"])
        self.assertIn("a final step runs alone", active.conflict(self.root, f"{r1}/80-final-check.md", [f"{r1}/x"]))
        self.assertIn("a final step runs alone", active.conflict(self.root, f"{r1}/00-plan.final-review.md", []))
        self.assertIsNone(active.conflict(self.root, f"{r2}/80-final-check.md", []))  # its own run: as before
        active.finish(dev)
        check = active.register(self.root, "r1", f"{r1}/80-final-check.md", [f"{r1}/x"])
        self.assertIn("another run's final step", active.conflict(self.root, f"{r2}/40-docs.md", ["docs/a.md"]))
        self.assertIn("a final step runs alone", active.conflict(self.root, f"{r2}/00-plan.final-review-astra.md", []))
        self.assertIsNone(active.conflict(self.root, f"{r2}/40-docs.review.md", []))  # a review changes nothing
        self.assertIsNone(active.conflict(self.root, f"{r2}/00-plan.md", [r2]))  # a lead writes only its cards
        self.assertIsNone(active.conflict(self.root, f"{r1}/75a-fix.md", ["backend/src/pay.ts"]))
        active.finish(check)
        self.assertIsNone(active.conflict(self.root, f"{r2}/40-docs.md", ["docs/a.md"]))

    def test_a_finished_or_dead_run_holds_nothing(self):
        self.entry("T-1", ["src/"], end=time.time())
        dead = subprocess.Popen(["true"])
        dead.wait()
        self.entry("T-3", ["src/"], pid=dead.pid)
        self.assertIsNone(active.conflict(self.root, "c/T-2.md", ["src/"]))

    def test_a_run_registered_before_the_machine_started_holds_nothing(self):
        # 2026-12-13: the machine hung and restarted with cards running; their entries kept a pid
        # that a new process may get after the restart, which would read as the card still running
        booted = time.time() - 60
        with mock.patch.object(active, "_booted", return_value=booted):
            self.entry("T-1", ["src/"], start=booted - 600)  # this test's own pid: alive, but older
            self.assertIsNone(active.conflict(self.root, "c/T-2.md", ["src/"]))
            self.assertFalse(active.running(self.root, ".roster/runs/r1/cards/T-1.md"))
            self.entry("T-3", ["src/"], start=booted + 1)
            self.assertIn("T-3", active.conflict(self.root, "c/T-2.md", ["src/"]))

    def test_the_boot_time_is_known_on_this_machine(self):
        self.assertTrue(0 < active._booted() <= time.time())

    def test_alongside_is_every_run_that_overlapped_in_time(self):
        mine = self.entry("T-1", ["a/"], start=100.0)
        self.entry("T-2", ["b/"], start=110.0, end=120.0)  # started and ended during mine
        self.entry("T-3", ["c/"], start=50.0, end=90.0)  # ended before mine started
        self.entry("T-4", ["d/"], start=150.0)  # still running
        found = sorted(e["owns"][0] for e in active.alongside(self.root, mine, 100.0, 200.0))
        self.assertEqual(found, ["b/", "d/"])

    def test_old_finished_entries_are_pruned(self):
        old = self.entry("T-1", ["a/"], start=1.0, end=2.0)
        mine = active.register(self.root, "r1", ".roster/runs/r1/cards/T-2.md", ["b/"])
        self.assertFalse(old.exists())
        active.finish(mine)
        self.assertIsNotNone(json.loads(mine.read_text())["end"])


if __name__ == "__main__":
    unittest.main()


class MachineTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_a_resource_is_held_machine_wide_until_its_run_ends(self):
        other = Path("/elsewhere/proj-web/.roster/runs/w1/cards/20-web.md")
        held = active.hold(["k3d-dev", "compose"], other)
        mine = Path("/elsewhere/proj/.roster/runs/r1/cards/80-drill.md")
        self.assertEqual(active.in_use(["k3d-dev"], mine),
                         f"k3d-dev is in use by {other}, which is running; run it after that one")
        self.assertIsNone(active.in_use(["docker-build"], mine))
        held.unlink()
        self.assertIsNone(active.in_use(["k3d-dev"], mine))

    def test_a_dead_holder_holds_nothing(self):
        dead = subprocess.Popen(["true"])
        dead.wait()
        path = active.machine_directory() / f"{dead.pid}.json"
        path.write_text(json.dumps({"card": "/x/c.md", "uses": ["k3d-dev"], "pid": dead.pid, "start": 1.0}))
        self.assertIsNone(active.in_use(["k3d-dev"], Path("/y/d.md")))
        self.assertFalse(path.exists())
