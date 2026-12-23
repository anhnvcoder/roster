import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

from roster import card, config, status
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

    def test_the_gate_shows_the_probability_of_the_question_that_decided(self):
        write_card(self.run / "cards" / "D-1.md", "D-1", "dev", "done",
                   "review: judgment\nreview_p: 0.04\nreview_on: failure\nreview_on_p: 0.70\n")
        lines = []
        status.status(self.cfg, "r1", lines.append)
        self.assertIn(" · gate judgment 0.70 · ", lines[1])

    def test_a_final_check_running_again_does_not_show_its_last_gate(self):
        for state, shown in (("done", True), ("doing", False)):
            write_card(self.run / "cards" / "D-1.md", "D-1", "tester", state)
            path = self.run / "cards" / "D-1.md"
            path.write_text(path.read_text().replace("## Result\n", "## Result\nGate: FAIL\n", 1))
            lines = []
            status.status(self.cfg, "r1", lines.append)
            self.assertEqual("gate FAIL" in lines[1], shown, state)

    def test_an_open_run_says_which_other_open_runs_can_run_beside_it(self):
        def run(name, owns, uses="[]", state="todo"):
            cards = self.root / ".roster" / "runs" / name / "cards"
            cards.mkdir(parents=True, exist_ok=True)
            (cards / "20-a.md").write_text(f"---\nid: 20-a\nrole: dev\nstatus: {state}\nuses: {uses}\nowns:\n"
                                           + "".join(f"  - {o}\n" for o in owns) + "---\n")
            return cards.parent
        mine = run("r1", ["backend/src/auth/", ".roster/runs/r1/evidence/20-a/"], "[port:3096]")
        run("r2", ["backend/src/auth/login.ts"])
        run("r3", ["worker/"], "[port:3096]")
        run("r4", ["docs/"])
        run("r5", ["backend/"], state="done")
        (run("r6", ["backend/"]) / "run.json").write_text('{"dropped": "done elsewhere"}')
        self.assertEqual(status.side_by_side(mine), [
            "other open runs (cards left; final steps still run one at a time):",
            "  r2: in sequence (backend/src/auth/ / backend/src/auth/login.ts)",
            "  r3: in sequence (uses port:3096)",
            "  r4: side by side (no common path or resource)"])
        self.assertEqual(status.side_by_side(run("r7", ["backend/"], state="done")), [])  # nothing left to run

    def test_a_dropped_run_says_so_and_why(self):
        (self.run / "run.json").write_text(json.dumps({"dropped": "done in another ticket"}))
        lines = []
        status.status(self.cfg, "r1", lines.append)
        self.assertEqual(lines[0], "run r1 · 3 cards · dropped: done in another ticket")

    def test_latest_run_by_default_and_unknown_run(self):
        lines = []
        status.status(self.cfg, None, lines.append)
        self.assertEqual(lines[0], "run r1 · 3 cards")
        with self.assertRaisesRegex(ConfigError, "no run 'nope'"):
            status.status(self.cfg, "nope", lines.append)


class BlockerLineTest(unittest.TestCase):
    def test_a_blocked_card_shows_the_open_line_of_its_worker_not_the_first_note(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name).resolve() / ".roster" / "runs" / "r1"
        (run / "cards").mkdir(parents=True)
        (run / "logs").mkdir()
        write_card(run / "cards" / "D-1.md", "D-1", "dev", "blocked",
                   blockers="- Main session: ADR-0014 is the standard for this card\n- BLOCKER: pdb.sh is outside owns\n")
        reply = "STATUS: blocked — the drill needs a file outside owns\nFILES: none\nOPEN: pdb.sh:105 reads a Deployment; add it to owns"
        (run / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-1.md · claude/max/opus:high (profile x) · 2026-10-10T09:00:00Z\n"
            + json.dumps({"type": "result", "result": reply, "total_cost_usd": 0.1}) + "\n# roster: blocked after 60s\n")
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertIn("blocker: pdb.sh:105 reads a Deployment; add it to owns", lines[1])

    def test_a_roster_failure_the_main_session_accepted_is_not_the_blocker(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name).resolve() / ".roster" / "runs" / "r1"
        (run / "cards").mkdir(parents=True)
        (run / "logs").mkdir()
        write_card(run / "cards" / "D-1.md", "D-1", "dev", "blocked",
                   blockers="- roster: changed outside owns: values.yaml\n"
                            "- roster: accepted by the main session as blocked: the note allowed it\n")
        reply = "STATUS: blocked — needs CI\nFILES: none\nOPEN: dispatch dev-k3d again"
        (run / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-1.md · claude/max/opus:high (profile x) · 2026-10-10T09:00:00Z\n"
            + json.dumps({"type": "result", "result": reply, "total_cost_usd": 0.1}) + "\n# roster: blocked after 60s\n")
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertIn("blocker: dispatch dev-k3d again", lines[1])


class CutOffTest(unittest.TestCase):
    def test_a_doing_card_no_run_holds_says_its_run_was_cut_off(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name).resolve() / ".roster" / "runs" / "r1"
        (run / "cards").mkdir(parents=True)
        (run / "logs").mkdir()
        write_card(run / "cards" / "D-1.md", "D-1", "dev", "doing")
        (run / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-1.md · claude/max/opus:high (profile x) · 2026-10-10T09:00:00Z\n")
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertIn("not running: its last run was cut off", lines[1])


class ChangesAskedTest(unittest.TestCase):
    def test_a_done_card_a_review_asked_changes_of_says_so_until_it_runs_again(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name).resolve() / ".roster" / "runs" / "r1"
        (run / "cards").mkdir(parents=True)
        (run / "logs").mkdir()
        write_card(run / "cards" / "D-1.md", "D-1", "dev", "done", "updated: 2026-10-10T09:10:00Z\n")
        write_card(run / "cards" / "D-1.review.md", "D-1.review", "reviewer", "done", "updated: 2026-10-10T09:20:00Z\n")
        write_card(run / "cards" / "D-1.review-cx.md", "D-1.review-cx", "reviewer", "done", "updated: 2026-10-10T09:30:00Z\n")
        review = run / "cards" / "D-1.review-cx.md"
        review.write_text(review.read_text().replace("## Result\n", "## Result\nVerdict: changes-requested\nP1 a.go:1 — x\n"))
        (run / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-1.md · claude/max/opus:high (profile x) · 2026-10-10T09:00:00Z\n")
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertIn("changes requested by D-1.review-cx, not run again", lines[1])
        self.assertNotIn("changes requested", lines[2])  # the review card itself
        dev = run / "cards" / "D-1.md"
        dev.write_text(dev.read_text().replace("2026-10-10T09:10:00Z", "2026-10-10T09:40:00Z"))
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertNotIn("changes requested", lines[1])

    def test_a_follow_up_card_written_after_the_review_takes_the_request(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name).resolve() / ".roster" / "runs" / "r1"
        (run / "cards").mkdir(parents=True)
        (run / "logs").mkdir()
        write_card(run / "cards" / "10-a.md", "10-a", "dev", "done", "updated: 2026-10-10T09:10:00Z\n")
        write_card(run / "cards" / "10-a.review.md", "10-a.review", "reviewer", "done", "updated: 2026-10-10T09:30:00Z\n")
        review = run / "cards" / "10-a.review.md"
        review.write_text(review.read_text().replace("## Result\n", "## Result\nVerdict: changes-requested\nP1 a.go:1 — x\n"))
        write_card(run / "cards" / "90a-followup.md", "90a-followup", "dev", "todo", "updated: 2026-10-10T09:50:00Z\n")
        (run / "logs" / "10-a.log").write_text(
            "# roster run dev .roster/runs/r1/cards/10-a.md · claude/max/opus:high (profile x) · 2026-10-10T09:00:00Z\n")
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertNotIn("changes requested", "\n".join(lines))


class CodexTokensTest(unittest.TestCase):
    def test_a_worker_without_a_price_shows_its_tokens(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name).resolve() / ".roster" / "runs" / "r1"
        (run / "cards").mkdir(parents=True)
        (run / "logs").mkdir()
        write_card(run / "cards" / "D-1.md", "D-1", "dev", "done")
        usage = {"input_tokens": 3_902_612, "cached_input_tokens": 3_715_840, "output_tokens": 12_321}
        (run / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r1/cards/D-1.md · codex/codex-sub/sol:xhigh (profile x) · 2026-10-10T09:00:00Z\n"
            + json.dumps({"type": "turn.completed", "usage": usage}) + "\n# roster: done after 60s\n"
            "# roster run dev .roster/runs/r1/cards/D-1.md · codex/codex-sub/sol:xhigh (profile x) · 2026-10-10T10:00:00Z\n"
            + json.dumps({"type": "turn.completed", "usage": usage}) + "\n# roster: done after 60s\n")
        lines = []
        status.status(config.Config({}, run.parents[2], None), "r1", lines.append)
        self.assertIn("2.0 min · $? · 7.8M in (7.4M cached), 25k out", lines[1])
        self.assertIn("$0.00 · 1 done · unpriced: 7.8M in (7.4M cached), 25k out", lines[2])


class OpenP2Test(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run = self.root / ".roster" / "runs" / "r1"
        (self.run / "cards").mkdir(parents=True)
        (self.run / "logs").mkdir()

    def review(self, cid: str, result: str, started: str):
        (self.run / "cards" / f"{cid}.md").write_text(
            f"---\nid: {cid}\nrole: reviewer\nstatus: done\nattempts: 1\nowns: []\n---\n## Result\n{result}\n"
            "## Blockers / Questions\n")
        (self.run / "logs" / f"{cid}.log").write_text(
            f"# roster run reviewer x · claude/max/opus:high (profile x) · {started}\n# roster: done after 60s\n")

    def dev(self, cid: str, started: str):
        write_card(self.run / "cards" / f"{cid}.md", cid, "dev", "done")
        (self.run / "logs" / f"{cid}.log").write_text(
            f"# roster run dev x · claude/max/opus:high (profile x) · {started}\n# roster: done after 60s\n")

    def lines(self):
        out = []
        status.status(config.Config({}, self.root, None), "r1", out.append)
        return out[out.index(next(ln for ln in out if ln.startswith("total "))) + 1:]

    def test_the_p2_findings_of_the_latest_reviews_are_listed_for_the_user(self):
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve\nP2 api.go:3 — a name\n"
                    "Previous review: P1 api.go:9 — resolved", "2026-10-10T09:10:00Z")
        self.review("10-api.review-codex-sub", "Verdict: approve\n- P2 api_test.go:7 — a flaky sleep",
                    "2026-10-10T09:20:00Z")
        self.assertEqual(self.lines(), ["P2 left in the latest reviews (the user decides):",
                                        "  10-api.review: P2 api.go:3 — a name",
                                        "  10-api.review-codex-sub: - P2 api_test.go:7 — a flaky sleep"])

    def test_once_a_follow_up_round_ran_only_its_and_later_reviews_count(self):
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve\nP2 api.go:3 — a name", "2026-10-10T09:10:00Z")
        self.dev("90-followup", "2026-10-10T10:00:00Z")
        self.review("90-followup.review", "Verdict: approve\nP2 db.go:1 — a comment", "2026-10-10T10:30:00Z")
        self.assertEqual(self.lines(), [
            "P2 left in the latest reviews (the user decides):",
            "  90-followup.review: P2 db.go:1 — a comment",
            "  (1 P2 of reviews before the follow-up round went into it or were left on purpose: "
            "its cards' Goal says which)"])

    def test_the_left_p2s_become_one_follow_up_card_that_owns_their_files(self):
        self.dev("10-api", "2026-10-10T09:00:00Z")
        (self.root / "api.go").write_text("package api\n")
        self.review("10-api.review", "Verdict: approve\nP2 [style] api.go:3 — a name\n"
                    "P2 gone.go:1 — a file that is not there", "2026-10-10T09:10:00Z")
        out = []
        status.followup(config.Config({}, self.root, None), "r1", out.append)
        self.assertEqual(out, ["wrote .roster/runs/r1/cards/90-p2-followup.md: 2 P2, owns 1 files"])
        meta, body = card.read(self.run / "cards" / "90-p2-followup.md")
        self.assertEqual((meta["role"], meta["status"], meta["owns"]), ("dev", "todo", ["api.go"]))
        self.assertIn("- 10-api.review: P2 [style] api.go:3 — a name", body)
        self.assertIn("say which and why\nin Result. review: pattern", body)
        out = []
        status.followup(config.Config({}, self.root, None), "r1", out.append)  # the next one takes 91
        self.assertTrue(out[0].startswith("wrote .roster/runs/r1/cards/91-p2-followup.md"))

    def test_a_follow_up_card_runs_where_the_cards_it_takes_files_from_ran(self):
        # 2026-12-04: the follow-up took an e2e spec from cards out of the sandbox
        # (Docker) and blocked twice on "the sandbox denied Docker"
        (self.root / "tests").mkdir()
        (self.root / "tests" / "a.spec.ts").write_text("x\n")
        (self.root / "api.go").write_text("package api\n")
        (self.run / "cards" / "48-e2e.md").write_text(
            "---\nid: 48-e2e\nrole: dev\nstatus: done\nattempts: 1\nsandbox: false\nuses: [port:4321]\n"
            "owns:\n  - tests/\n---\n## Result\n")
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("48-e2e.review", "Verdict: approve\nP2 tests/a.spec.ts:3 — a wait", "2026-10-10T09:10:00Z")
        self.review("10-api.review", "Verdict: approve\nP2 api.go:3 — a name", "2026-10-10T09:20:00Z")
        status.followup(config.Config({}, self.root, None), "r1", [].append)
        meta = card.read(self.run / "cards" / "90-p2-followup.md")[0]
        self.assertEqual((meta.get("sandbox"), meta.get("uses")), ("false", ["port:4321"]))
        for name in ("48-e2e.md", "48-e2e.review.md", "90-p2-followup.md"):
            (self.run / "cards" / name).unlink()
        status.followup(config.Config({}, self.root, None), "r1", [].append)  # api.go only: in the sandbox
        meta = card.read(self.run / "cards" / "90-p2-followup.md")[0]
        self.assertNotIn("sandbox", meta)
        self.assertNotIn("uses", meta)

    def test_a_note_about_earlier_p2s_is_not_a_finding(self):
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve\n- P2 of the last round resolved: the name is fixed\n"
                    "P2 api.go:3 — a name", "2026-10-10T09:10:00Z")
        self.assertEqual(self.lines(), ["P2 left in the latest reviews (the user decides):",
                                        "  10-api.review: P2 api.go:3 — a name"])

    def test_a_p2_whose_lines_changed_since_its_review_is_no_longer_left(self):
        git = lambda *a: subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        api, other = self.root / "api.go", self.root / "other.go"
        api.write_text("".join(f"line {n}\n" for n in range(1, 31)))
        other.write_text("a\nb\n")
        git("add", "api.go", "other.go")
        git("commit", "-qm", "old")
        old = git("rev-parse", "HEAD^{tree}")
        text = api.read_text().replace("line 3\n", "a better name\n").replace("line 20\n", "fixed\n")
        api.write_text(text.replace("line 10\n", "line 10\nnew\n"))
        git("add", "api.go")
        git("commit", "-qm", "new")
        new = git("rev-parse", "HEAD^{tree}")
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve\nP2 [style] api.go:3 — a name\n"
                    "P2 api.go:20, other.go:1 — the same slip twice\nP2 api.go:30 — a comment\n"
                    "P2 api.go:10-11 — a check is missing here\nP2 api.go:3, :20 — one pattern\n"
                    "P2 no line at all — a doc", "2026-10-10T09:10:00Z")
        review = self.run / "cards" / "10-api.review.md"
        card.set_fields(review, {"reviewed_tree": old, "updated": "2026-10-10T09:15:00Z"})
        dev = self.run / "cards" / "10-api.md"
        card.set_fields(dev, {"head_tree": old})
        self.assertEqual(len(self.lines()), 7)  # nothing changed since the review
        card.set_fields(dev, {"head_tree": new})
        card.set_section(dev, "## Main session fixes", "- 2026-10-10T09:05:00Z an older one\n"
                         "- 2026-10-10T09:30:00Z 3 P2 of the review: the names", before="## Result")
        note = " (main-session fix since: 3 P2 of the review: the names)"
        self.assertEqual(self.lines(), [
            "P2 left in the latest reviews (the user decides):",
            f"  10-api.review: P2 api.go:20, other.go:1 — the same slip twice{note}",
            f"  10-api.review: P2 api.go:30 — a comment{note}",
            f"  10-api.review: P2 no line at all — a doc{note}",
            "  (3 more P2 name lines that changed after their review: taken as fixed)"])

    def test_a_p2_that_names_its_path_from_the_worktree_is_found_there(self):
        # 2026-12-23: the project was a folder of repositories; the reviewer wrote `tests/a.php:2`
        repo = self.root / "trees" / "fix"
        repo.mkdir(parents=True)
        git = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q")
        trees = []
        for text in ("a\nold\nc\n", "a\nnew\nc\n"):
            (repo / "a.php").write_text(text)
            git("add", "a.php")
            git("commit", "-qm", "x")
            trees.append("trees/fix=" + git("rev-parse", "HEAD^{tree}"))
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve\nP2 a.php:2 — old\nP2 trees/fix/a.php:2 — old\n"
                    "P2 a.php:3 — c", "2026-10-10T09:10:00Z")
        card.set_fields(self.run / "cards" / "10-api.review.md", {"reviewed_tree": trees[0]})
        card.set_fields(self.run / "cards" / "10-api.md", {"head_tree": trees[1]})
        self.assertEqual(self.lines(), ["P2 left in the latest reviews (the user decides):",
                                        "  10-api.review: P2 a.php:3 — c",
                                        "  (2 more P2 name lines that changed after their review: taken as fixed)"])

    def test_a_p2_a_later_round_calls_resolved_is_not_left(self):
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve\nP2 resolved [style] api.go:3 — renamed\n"
                    "- P2 (the retry) resolved — a test now", "2026-10-10T09:10:00Z")
        self.assertEqual(self.lines(), [])

    def test_no_p2_no_section(self):
        self.dev("10-api", "2026-10-10T09:00:00Z")
        self.review("10-api.review", "Verdict: approve", "2026-10-10T09:10:00Z")
        self.assertEqual(self.lines(), [])


class FinalVerdictTest(unittest.TestCase):
    def test_the_run_takes_the_worst_verdict_of_its_final_review_round(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r3" / "cards"
        logs = cards.parent / "logs"
        logs.mkdir(parents=True)
        cards.mkdir()
        write_card(cards / "L-1.md", "L-1", "lead", "done")
        for name, verdict, start in (("L-1-final-review", "approve", "2026-12-13T10:00:00Z"),
                                     ("L-1-final-review-agy", "changes-requested", "2026-12-13T10:20:00Z")):
            (cards / f"{name}.md").write_text(f"---\nid: {name}\nrole: reviewer\nstatus: done\nowns: []\n---\n"
                                              f"## Result\nVerdict: {verdict}\n")
            (logs / f"{name}.log").write_text(f"# roster run reviewer x · claude/max/opus:high (profile x) · {start}\n")
        self.assertEqual(status.final_verdicts(cards), [("L-1", "changes-requested", [
            "L-1-final-review approve", "L-1-final-review-agy changes-requested"])])
        # a later round run with --no-cross: the cross card of the round before is not in it
        (logs / "L-1-final-review.log").write_text("# roster run reviewer x · claude/max/opus:high (profile x) · "
                                                   "2026-12-13T11:00:00Z\n")
        self.assertEqual(status.final_verdicts(cards), [("L-1", "approve", ["L-1-final-review approve"])])
        out = []
        status.status(config.Config({}, root, None), "r3", out.append)
        self.assertIn("final verdict of L-1: approve", out)

    def test_a_seat_beside_that_started_a_moment_before_the_main_one_is_in_its_round(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cards = Path(tmp.name) / "cards"
        logs = Path(tmp.name) / "logs"
        cards.mkdir()
        logs.mkdir()
        write_card(cards / "L-1.md", "L-1", "lead", "done")
        for name, verdict, start, end in (
                ("L-1.final-review", "approve", "2026-12-15T18:25:18Z", "2026-12-15T18:31:25Z"),
                ("L-1.final-review-codex-sub", "changes-requested", "2026-12-15T18:25:16Z", "2026-12-15T18:30:17Z")):
            (cards / f"{name}.md").write_text(f"---\nid: {name}\nrole: reviewer\nstatus: done\nowns: []\n"
                                              f"updated: {end}\n---\n## Result\nVerdict: {verdict}\n")
            (logs / f"{name}.log").write_text(f"# roster run reviewer x · agy/agy/neon:xhigh (profile x) · {start}\n")
        self.assertEqual(status.final_verdicts(cards)[0][1], "changes-requested")


class CrossFinalSmallRunTest(unittest.TestCase):
    def test_a_small_run_whose_lead_asks_for_a_cross_final_review_needs_its_final_review(self):
        # (an outside review) a lead that rated a failure as lost data wrote cross: [final], yet a run
        # of one card needed no final review, so the second family never read it
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r4" / "cards"
        cards.mkdir(parents=True)
        write_card(cards / "L-1.md", "L-1", "lead", "done")
        write_card(cards / "D-1.md", "D-1", "dev", "done")
        missing = lambda: status.final_review_missing(cards, root, {})
        self.assertEqual(missing(), [])  # one card: its own review read all of it
        (cards / "L-1.md").write_text((cards / "L-1.md").read_text().replace("role: lead", "role: lead\ncross: [final]"))
        self.assertEqual(missing(), [(Path(".roster/runs/r4/cards/L-1.md"), [])])
        (cards.parent / "run.json").write_text(json.dumps({"review": "codex-sub"}))  # the user picked the reviewer
        self.assertEqual(missing(), [])
        (cards.parent / "run.json").write_text(json.dumps({"cross": False}))
        self.assertEqual(missing(), [])
        (cards.parent / "run.json").write_text(json.dumps({"cross": ["final"]}))  # asked in run.json
        (cards / "L-1.md").write_text((cards / "L-1.md").read_text().replace("cross: [final]\n", ""))
        self.assertEqual(missing(), [(Path(".roster/runs/r4/cards/L-1.md"), [])])


class FinalReviewReminderTest(unittest.TestCase):
    def test_a_finished_run_without_its_final_review_says_so(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r2" / "cards"
        cards.mkdir(parents=True)
        write_card(cards / "L-1.md", "L-1", "lead", "done")
        write_card(cards / "L-1-review.md", "L-1-review", "advisor", "done")
        write_card(cards / "D-0.md", "D-0", "dev", "done")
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
        # a cross reviewer's card beside it does not stand in for the main final review
        write_card(cards / "L-1-final-review-agy.md", "L-1-final-review-agy", "reviewer", "done",
                   "updated: 2026-10-30T13:50:00Z\n")
        self.assertEqual(lines(), ["final review not run: roster review .roster/runs/r2/cards/L-1.md --final"])
        write_card(cards / "L-1-final-review.md", "L-1-final-review", "reviewer", "done",
                   "updated: 2026-10-30T13:50:00Z\n")
        self.assertEqual(lines(), [])
        write_card(cards / "D-3.md", "D-3", "dev", "done", "updated: 2026-10-30T18:00:00Z\n")
        write_card(cards / "T-4.md", "T-4", "tester", "done", "updated: 2026-10-30T18:30:00Z\n")
        write_card(cards / "91-final-fixes.md", "91-final-fixes", "dev", "done", "updated: 2026-10-30T19:00:00Z\n")
        self.assertEqual(lines(), ["final review older than D-3: roster review .roster/runs/r2/cards/L-1.md --final"])
        write_card(cards / "L-1-final-review.md", "L-1-final-review", "reviewer", "done",
                   "updated: 2026-10-30T18:10:00Z\n")
        self.assertEqual(lines(), [])
        (cards / "D-3.md").write_text("---\nid: D-3\nrole: dev\nstatus: done\nattempts: 1\n"
                                      "updated: 2026-10-30T18:20:00Z\nowns: []\n---\n## Main session fixes\n"
                                      "- 2026-10-30T18:20:00Z final review P2 a.md:3: fixed\n\n## Result\n")
        self.assertEqual(lines(), [])
        # a card that ran again after the final review still asks one, a fix after that run or not
        (root / ".roster" / "runs" / "r2" / "logs").mkdir()
        (root / ".roster" / "runs" / "r2" / "logs" / "D-3.log").write_text(
            "# roster run dev .roster/runs/r2/cards/D-3.md · claude/max/sonnet:medium (profile x) · 2026-10-30T18:15:00Z\n")
        self.assertEqual(lines(), ["final review older than D-3: roster review .roster/runs/r2/cards/L-1.md --final"])
        # a card that finished while the final review ran is not in what it read
        write_card(cards / "D-3.md", "D-3", "dev", "done", "updated: 2026-10-30T18:05:00Z\n")
        (root / ".roster" / "runs" / "r2" / "logs" / "D-3.log").unlink()
        self.assertEqual(lines(), [])
        (root / ".roster" / "runs" / "r2" / "logs" / "L-1-final-review.log").write_text(
            "# roster run reviewer .roster/runs/r2/cards/L-1-final-review.md · claude/max/opus:high (profile x) · "
            "2026-10-30T17:50:00Z\n# roster: done after 1200s\n")
        self.assertEqual(lines(), ["final review older than D-3: roster review .roster/runs/r2/cards/L-1.md --final"])

    def test_a_small_plan_needs_no_final_review(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r2" / "cards"
        cards.mkdir(parents=True)
        write_card(cards / "00-plan.md", "00-plan", "lead", "done")
        write_card(cards / "10-a.md", "10-a", "dev", "done", "tags: [security]\n")
        cfg = config.Config({}, root, None)

        def lines():
            out = []
            status.status(cfg, "r2", out.append)
            return [line for line in out if line.startswith("final review")]

        self.assertEqual(lines(), [])  # one card: its own review saw everything
        write_card(cards / "20-b.md", "20-b", "dev", "done")
        self.assertEqual(len(lines()), 1)  # two cards, one of them security
        write_card(cards / "10-a.md", "10-a", "dev", "done")
        self.assertEqual(lines(), [])  # two pattern cards
        # a run that left its cards' reviews to the final one needs it however small
        (cards.parent / "run.json").write_text('{"card_reviews": "none"}')
        self.assertEqual(len(lines()), 1)

    def test_a_small_lite_run_needs_no_final_review(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r2" / "cards"
        cards.mkdir(parents=True)
        write_card(cards / "00-plan.md", "00-plan", "lead", "done")
        for cid in ("10-a", "20-b", "30-c"):
            write_card(cards / f"{cid}.md", cid, "dev", "done", "tags: [security]\n")
        write_card(cards / "80-final-check.md", "80-final-check", "tester", "done")

        def lines(data):
            out = []
            status.status(config.Config(data, root, None), "r2", out.append)
            return [line for line in out if line.startswith("final review")]

        self.assertEqual(len(lines({})), 1)
        self.assertEqual(lines({"lite": True}), [])  # three dev cards, each reviewed on its own
        out = []
        status.status(config.Config({"lite": True}, root, None), "r2", out.append)
        self.assertTrue(out[0].endswith("· lite"), out[0])
        write_card(cards / "40-d.md", "40-d", "dev", "done")
        self.assertEqual(len(lines({"lite": True})), 1)


class UnreviewedTest(unittest.TestCase):
    def test_a_finished_dev_card_no_review_read_is_named(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        cards = root / ".roster" / "runs" / "r4" / "cards"
        cards.mkdir(parents=True)
        write_card(cards / "10-a.md", "10-a", "dev", "done", "review: judgment\nreview_p: 0.90\n")
        (cards / "20-b.md").write_text("---\nid: 20-b\nrole: dev\nstatus: done\nattempts: 1\nowns: []\n---\n"
                                       "## Goal\nA typo. Review: none\n\n## Result\n")  # the lead's decision
        write_card(cards / "30-c.md", "30-c", "dev", "todo")
        write_card(cards / "40-d.md", "40-d", "dev", "done", "review: pattern\n")
        write_card(cards / "40-d.review.md", "40-d.review", "reviewer", "done")
        cfg = config.Config({}, root, None)

        def lines():
            out = []
            status.status(cfg, "r4", out.append)
            return [line for line in out if line.startswith("not reviewed")]

        self.assertEqual(lines(), ["not reviewed: 10-a (judgment): roster review .roster/runs/r4/cards/<card>.md"])
        self.assertIn("Not reviewed: 10-a (judgment)", (root / ".roster/runs/r4/README.md").read_text())
        write_card(cards / "10-a.review.md", "10-a.review", "reviewer", "doing")
        self.assertEqual(lines(), [])


class ChangedAfterRunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        self.run_dir = self.root / ".roster" / "runs" / "r3"
        (self.run_dir / "cards").mkdir(parents=True)
        (self.run_dir / "logs").mkdir()
        write_card(self.run_dir / "cards" / "D-1.md", "D-1", "dev", "done")
        started = datetime.now(timezone.utc).timestamp() - 600
        self.ended = started + 60
        (self.run_dir / "logs" / "D-1.log").write_text(
            "# roster run dev .roster/runs/r3/cards/D-1.md · claude/max/opus:high (profile default) · "
            + datetime.fromtimestamp(started, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            + "\n{}\n# roster: done after 60s\n")

    def touch(self, rel, when):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n")
        os.utime(path, (when, when))

    def test_files_changed_after_the_last_card_are_named(self):
        self.touch("src/by_the_card.go", self.ended - 30)
        self.touch("src/after.go", self.ended + 120)
        review = self.run_dir / "cards" / "D-1-review.md"  # roster's own files are not product changes
        write_card(review, "D-1-review", "reviewer", "done")
        os.utime(review, (self.ended + 120, self.ended + 120))
        self.assertEqual(status.changed_after_run(self.root, self.run_dir), ["src/after.go"])
        out = []
        status.status(config.Config({}, self.root, None), "r3", out.append)
        self.assertIn("changed after the run's last card ended (no card, no review): src/after.go", out)

    def test_files_a_card_recorded_done_outside_roster_owns_count_as_its_work(self):
        recorded = self.ended + 200
        (self.run_dir / "cards" / "D-2.md").write_text(
            "---\nid: D-2\nrole: dev\nstatus: done\nupdated: "
            + datetime.fromtimestamp(recorded, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            + "\nowns:\n  - src/merged.go\n  - src/later.go\n---\n# D-2\n\n"
            "## Done outside roster\n- merged by hand\n")
        self.touch("src/merged.go", self.ended + 120)  # before the record: the card's work
        self.touch("src/later.go", recorded + 120)  # after it: no card did it
        self.touch("src/other.go", self.ended + 120)  # not the card's
        self.assertEqual(status.changed_after_run(self.root, self.run_dir), ["src/later.go", "src/other.go"])

    def test_the_work_of_another_run_still_open_is_not_named(self):
        self.touch("src/after.go", self.ended + 120)
        self.touch("docs/adr/0025.md", self.ended + 120)
        other = self.root / ".roster" / "runs" / "r4" / "cards"
        other.mkdir(parents=True)
        (other / "A-1.md").write_text("---\nid: A-1\nrole: dev\nstatus: todo\nowns:\n  - docs/adr/0025.md\n---\n")
        self.assertEqual(status.changed_after_run(self.root, self.run_dir), ["src/after.go"])

    def test_nothing_is_named_while_a_card_of_the_run_runs(self):
        self.touch("src/after.go", self.ended + 120)
        (self.root / ".roster" / "active").mkdir()
        (self.root / ".roster" / "active" / "r3--D-2.json").write_text(json.dumps(
            {"card": ".roster/runs/r3/cards/D-2.md", "owns": [], "pid": os.getpid(), "start": time.time(), "end": None}))
        self.assertEqual(status.changed_after_run(self.root, self.run_dir), [])

    def test_a_folder_of_repositories_looks_only_where_the_run_owns(self):
        shutil.rmtree(self.root / ".git")
        for name in ("app-2525", "app-2548", "plans"):  # the run's worktree, another ticket's, task records
            subprocess.run(["git", "init", "-q", name], cwd=self.root, check=True)
        for rel in ("app-2525/src/after.go", "app-2548/after.go", "plans/smoke.ts", "plans/plan.md"):
            self.touch(rel, self.ended + 120)
        dev = self.run_dir / "cards" / "D-1.md"
        dev.write_text(dev.read_text().replace("owns: []", "owns:\n  - app-2525/src/\n  - plans/smoke.ts"))
        self.assertEqual(status.changed_after_run(self.root, self.run_dir), ["app-2525/src/after.go", "plans/smoke.ts"])
        self.assertEqual(status.changed_after_run(self.root, self.run_dir, ["plans/"]), ["app-2525/src/after.go"])


class RunIndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.run_dir = self.root / ".roster" / "runs" / "261012-feed"
        self.cards = self.run_dir / "cards"
        self.cards.mkdir(parents=True)
        (self.run_dir / "logs").mkdir()
        self.cfg = config.Config({}, self.root, None)

    def card(self, cid, role, state, attempts=1, result=""):
        (self.cards / f"{cid}.md").write_text(
            f"---\nid: {cid}\nrole: {role}\nstatus: {state}\nattempts: {attempts}\nowns: []\n---\n"
            f"# {cid} — title of {cid}\n\n## Result\n{result}\n## Blockers / Questions\n")

    def test_a_run_named_by_phase_gets_an_index(self):
        self.card("00-plan", "lead", "done")
        self.card("00-plan-review", "advisor", "done", result="Verdict: approve\n")
        self.card("01-adr", "dev", "done")
        self.card("01-adr-review", "reviewer", "done", attempts=2, result="Verdict: approve\n")
        self.card("02-review-page", "dev", "todo")  # a dev card whose name has "-review-" in it
        (self.run_dir / "logs" / "01-adr.log").write_text(
            "# roster run dev .roster/runs/261012-feed/cards/01-adr.md · claude/max/opus:high (profile default) · "
            "2026-10-12T01:00:00Z\n" + json.dumps({"type": "result", "total_cost_usd": 1.5}) + "\n# roster: done after 120s\n")
        (self.run_dir / "logs" / "01-adr-review.log").write_text(
            "# roster run reviewer .roster/runs/261012-feed/cards/01-adr-review.md · agy/agy/neon:high (profile default) · "
            "2026-10-12T01:05:00Z\n# roster: done after 180s\n"
            '# roster: quota agy {"5h": 4, "week": 0, "left_5h": 90, "left_week": 96, "alone": true}\n')
        out = []
        status.status(self.cfg, "261012-feed", out.append)
        self.assertIn("agy 5h −4% week <1%", next(line for line in out if "01-adr-review" in line))
        text = (self.run_dir / "README.md").read_text()
        self.assertTrue(text.startswith("# 261012-feed — title of 00-plan\n"))
        self.assertIn("| [00-plan](cards/00-plan.md) | lead | done | — | 0.0 min | — | "
                      "[review: approve](cards/00-plan-review.md) | 0.0 min | — |", text)
        self.assertIn("| [01-adr](cards/01-adr.md) | dev | done | opus high (max) | 2.0 min | $1.50 | "
                      "[review: approve (round 2)](cards/01-adr-review.md) by neon high (agy) | 3.0 min | "
                      "agy 5h −4% week <1% |", text)
        self.assertIn("| [02-review-page](cards/02-review-page.md) | dev | todo | — | 0.0 min | — | — | — | — |", text)
        self.assertNotIn("[00-plan-review](", text)  # review cards are columns, not rows
        self.assertIn("- Work: 2.0 min · review: 3.0 min", text)
        self.assertIn("- Spent: $1.50 · agy 5h −4% week <1%", text)
        self.assertNotIn("Lite run", text)
        (self.run_dir / "run.json").write_text('{"lite": true}')
        status.status(self.cfg, "261012-feed", out.append)
        self.assertIn("- Lite run: every seat one effort lower, judgment review from gate p 0.7, at most 2 plan "
                      "critiques, no final review for 3 dev cards or fewer", (self.run_dir / "README.md").read_text())

    def test_a_seat_shows_its_model_version_and_the_final_review_has_its_own_row(self):
        self.card("00-plan", "lead", "done")
        self.card("00-plan.review-codex-sub", "advisor", "done", result="Verdict: approve\n")
        self.card("00-plan.final-review-codex-sub", "reviewer", "done", result="Verdict: changes-requested\n")
        for cid, model in (("00-plan.review-codex-sub", "astra:high"), ("00-plan.final-review-codex-sub", "sol:xhigh")):
            (self.run_dir / "logs" / f"{cid}.log").write_text(
                f"# roster run reviewer .roster/runs/261012-feed/cards/{cid}.md · codex/codex-sub/{model} (profile codex-sub) · "
                "2026-10-12T01:05:00Z\n# roster: done after 60s\n")
        self.cfg.data["providers"] = {"codex-sub": {"models": {"astra": "gpt-6.3-astra", "sol": "gpt-6.2-sol"}}}
        status.status(self.cfg, "261012-feed", [].append)
        text = (self.run_dir / "README.md").read_text()
        self.assertIn("| [00-plan](cards/00-plan.md) | lead | done | — | 0.0 min | — | [review-codex-sub: approve]"
                      "(cards/00-plan.review-codex-sub.md) by astra 6.3 high (codex-sub) | 1.0 min | — |", text)
        self.assertIn("| final review of 00-plan | reviewer | — | — | — | — | [final-review-codex-sub: changes-requested]"
                      "(cards/00-plan.final-review-codex-sub.md) by sol 6.2 xhigh (codex-sub) | 1.0 min | — |", text)
        self.assertEqual(status.who("claude/claude-sub/opus:high", {"claude-sub": {"models": {"opus": "claude-opus-5-5"}}}),
                         "opus 5.5 high (claude-sub)")
        self.assertEqual(status.who("claude/r/jev:high", {"r": {"models": {"jev": "typesafe/jev-1.13-20260917"}}}),
                         "jev 1.13 high (r)")  # the date after the version is not one

    def test_a_cost_the_engine_does_not_give_is_estimated_by_prices(self):
        self.card("01-adr", "dev", "done")
        self.card("01-adr-review", "reviewer", "done", result="Verdict: approve\n")
        guessed = {"type": "result", "total_cost_usd": 0.22, "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000},
                   "modelUsage": {"ds": {"costBasis": "unknown"}}}
        (self.run_dir / "logs" / "01-adr.log").write_text(
            "# roster run dev .roster/runs/261012-feed/cards/01-adr.md · claude/deep/ds:medium (profile deepseek) · "
            "2026-10-12T01:00:00Z\n" + json.dumps(guessed) + "\n# roster: done after 60s\n")
        (self.run_dir / "logs" / "01-adr-review.log").write_text(
            "# roster run reviewer .roster/runs/261012-feed/cards/01-adr-review.md · claude/max/opus:high (profile default) · "
            "2026-10-12T01:05:00Z\n" + json.dumps({"type": "result", "total_cost_usd": 1.0}) + "\n# roster: done after 60s\n")
        self.cfg.data["prices"] = {"deep/ds": {"input": 0.3, "output": 1.2}}
        out = []
        status.status(self.cfg, "261012-feed", out.append)
        self.assertIn("~$0.42", next(line for line in out if line.strip().startswith("01-adr ")))
        self.assertIn("· ~$1.42 ·", out[-1] if out[-1].startswith("total") else next(l for l in out if l.startswith("total")))
        text = (self.run_dir / "README.md").read_text()
        self.assertIn("| 1.0 min | ~$0.42 | [review: approve](cards/01-adr-review.md)", text)
        self.assertIn("| 1.0 min | $1.00 |", text)  # the review's own cost stays exact
        self.assertIn("- Spent: ~$1.42", text)
        del self.cfg.data["prices"]
        out = []
        status.status(self.cfg, "261012-feed", out.append)
        self.assertIn("$?", next(line for line in out if line.strip().startswith("01-adr ")))

    def test_runs_named_the_old_way_get_none(self):
        self.card("L-1", "lead", "done")
        self.card("A-1", "dev", "todo")
        status.status(self.cfg, "261012-feed", [].append)
        self.assertFalse((self.run_dir / "README.md").exists())


class SessionNoticeTest(unittest.TestCase):
    def test_a_guide_changed_after_the_run_started_is_announced_once_per_change(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        guide = base / "docs" / "session-flow.md"
        guide.parent.mkdir()
        guide.write_text("guide\n")
        run_dir = base / "run"
        (run_dir / "logs").mkdir(parents=True)
        (run_dir / "cards").mkdir()
        write_card(run_dir / "cards" / "D-1.md", "D-1", "dev", "todo")
        started = datetime.now(timezone.utc).timestamp() - 3600
        (run_dir / "logs" / "L-1.log").write_text(
            "# roster run lead .roster/runs/r/cards/L-1.md · claude/max/opus:high (profile default) · "
            + datetime.fromtimestamp(started, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") + "\n")
        with mock.patch.object(config, "ROOT", base):
            os.utime(guide, (started - 60, started - 60))
            self.assertIsNone(status.session_notice(run_dir))  # loaded before the run began
            os.utime(guide, (started + 600, started + 600))
            self.assertIn("changed at", status.session_notice(run_dir))
            self.assertIsNone(status.session_notice(run_dir))  # said once
            os.utime(guide, (started + 1200, started + 1200))
            self.assertIn("read it again", status.session_notice(run_dir))
            write_card(run_dir / "cards" / "D-1.md", "D-1", "dev", "done")
            os.utime(guide, (started + 1800, started + 1800))
            self.assertIsNone(status.session_notice(run_dir))  # a finished run has nothing left to follow


if __name__ == "__main__":
    unittest.main()


class CardOrderTest(unittest.TestCase):
    def test_each_card_comes_before_its_review_cards(self):
        names = ["00-plan.final-review.md", "10-a.md", "00-plan.review.md", "00-plan.md", "10-a.review.md"]
        self.assertEqual([p.name for p in sorted(map(Path, names), key=status.card_order)],
                         ["00-plan.md", "00-plan.final-review.md", "00-plan.review.md", "10-a.md", "10-a.review.md"])
