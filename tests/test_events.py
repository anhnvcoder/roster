import contextlib
import io
import json
import os
from unittest import mock

from roster import cli, events
from tests.test_runner import RunnerBase


class EventsTest(RunnerBase):
    def ledger(self, kind=None):
        return [e for e in events.read() if kind is None or e["kind"] == kind]

    def stats(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["stats", *args])
        return code, out.getvalue()

    def test_a_run_is_recorded_in_the_machine_ledger(self):
        self.assertTrue(str(events.path()).startswith(self.w.tmp.name))  # tests keep off the real one
        self.run_card("done")
        [e] = self.ledger("run")
        self.assertEqual((e["project"], e["run"], e["card"], e["role"]), (str(self.w.project.resolve()), "r1", "T-1", "dev"))
        self.assertEqual((e["engine"], e["provider"], e["model"], e["effort"]), ("claude", "max", "sonnet", "medium"))
        self.assertEqual((e["status"], e["attempts"], e["cost"]), ("done", 1, 0.1234))
        self.assertIn("owns ok", e["owns"])
        self.assertRegex(e["start"], r"^\d{4}-\d\d-\d\dT")

    def test_a_review_run_records_its_verdict_and_findings(self):
        self.run_card("done")
        review = self.card.with_name("T-1.review.md")
        review.write_text("---\nid: T-1.review\nrole: reviewer\nstatus: todo\nattempts: 0\nowns: []\n---\n"
                          "## Result\n\n## Blockers / Questions\n")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                self.scenario("review-ok"):
            cli.main(["run", "reviewer", str(review)])
        e = self.ledger("run")[-1]
        self.assertEqual((e["card"], e["role"], e["verdict"]), ("T-1.review", "reviewer", "approve"))
        self.assertEqual(events.findings("Verdict: changes-requested\nP1 a.go:3 — x\n- P2 b.go:1 — y\nP2 c\n"),
                         {"verdict": "changes-requested", "p0": 0, "p1": 1, "p2": 2,
                          "findings": [{"severity": "P1", "path": "a.go", "line": 3},
                                       {"severity": "P2", "path": "b.go", "line": 1}, {"severity": "P2"}]})

    def test_each_finding_keeps_its_kind_and_a_plain_relative_path_but_not_its_words(self):
        found = events.findings("Verdict: changes-requested\n"
                                "P1 [logic] api/x.go:12 — token=abc leaks\n"
                                "- P2 [weird] `web/a.ts:3-9` — y\n"
                                "P0 [security] /etc/app.conf:1 — z\n"
                                "P1 [docs] ../other/README.md:2 — w\n"
                                "P2 [docs] ~/notes.md — v\n"
                                "P1 [errors] Missing check on the handler\n"
                                "P1 [plan-card] 10a-api — card\n")
        self.assertEqual(found["findings"], [
            {"severity": "P1", "label": "logic", "path": "api/x.go", "line": 12},
            {"severity": "P2", "label": "other", "path": "web/a.ts", "line": 3},
            {"severity": "P0", "label": "security"},
            {"severity": "P1", "label": "docs"},
            {"severity": "P2", "label": "docs"},
            {"severity": "P1", "label": "errors"},
            {"severity": "P1", "label": "plan-card", "path": "10a-api"}])
        self.assertEqual(len(found["findings"]), found["p0"] + found["p1"] + found["p2"])
        self.assertNotIn("abc", json.dumps(found))
        self.assertNotIn("findings", events.findings("Verdict: approve\n"))

    def test_a_line_on_an_earlier_findings_status_is_no_new_finding(self):
        # a review wrote "P1 cũ … đã sửa" (fixed) under its two new findings: the ledger counted 4 P1
        found = events.findings("Verdict: changes-requested\n"
                                "P1 [errors] capture.py:1151 — wait() interrupted\n"
                                "P1 [test] tests/test_capture.py:2556 — depends on machine speed\n"
                                "P1 cũ khi Popen vừa tạo con đã sửa.\n"
                                "P2 old join finding resolved.\n"
                                "P1 resolved [plan-card] 10a-api — scoped to the exception.\n")
        self.assertEqual((found["p0"], found["p1"], found["p2"]), (0, 2, 0))
        self.assertEqual([f.get("label") for f in found["findings"]], ["errors", "test"])

    def test_a_numbered_reference_to_a_finding_the_card_fixed_is_no_finding(self):
        # an approving review of a fix card listed "- P1 #1 (path): fixed …": the ledger counted 2 P1
        found = events.findings("Verdict: approve\n"
                                "- P1 #1 (`service.write.ts`): persists the id before the gateway call.\n"
                                "- P1 #2 (`aws/service.ts`): deletes every version.\n")
        self.assertEqual((found["verdict"], found["p0"], found["p1"], found["p2"]), ("approve", 0, 0, 0))
        self.assertNotIn("findings", found)

    def test_the_gate_table_takes_each_cards_first_gate_and_the_level_its_review_ran_at(self):
        root = str(self.w.project.resolve())

        def gate(card, ts, p, level):
            return {"kind": "gate", "project": root, "run": "r", "card": card, "ts": ts, "p": p, "level": level}

        def review(card, ts, verdict, staffing):
            return {"kind": "run", "project": root, "run": "r", "card": card, "ts": ts, "role": "reviewer",
                    "verdict": verdict, "staffing": staffing, "status": "done", "seconds": 60}
        ledger = [gate("a", "1", 0.1, "pattern"), gate("a", "3", 0.9, "judgment"),  # gated again after a fix
                  review("a.review", "2", "changes-requested", "review judgment (gate 0.10 auth; card said pattern)"),
                  review("a.review", "4", "approve", "review judgment (gate 0.90 auth)"),
                  gate("b", "1", 0.3, "pattern"), review("b.review", "2", "approve", "review pattern (gate 0.30)"),
                  gate("c", "1", 0.9, "judgment"),  # never reviewed: left to the final review
                  gate("d", "1", 0.5, "judgment")]  # an old ledger line: no review either
        with mock.patch.object(events, "read", lambda: ledger):
            _, text = self.stats()
        table = text.split("gate risk")[1].split("\n\n")[0]
        self.assertIn("not the same as needing a judgment review", table)
        self.assertRegex(table, r"0\.0-0\.2\s+pattern\s+judgment\s+1\s+1 \(100%\)")
        self.assertRegex(table, r"0\.2-0\.4\s+pattern\s+pattern\s+1\s+0 \(0%\)")
        self.assertRegex(table, r"0\.8-1\.0\s+judgment\s+no review\s+1\s+-")
        self.assertRegex(table, r"0\.4-0\.6\s+judgment\s+no review\s+1\s+-")
        self.assertNotRegex(table, r"0\.8-1\.0\s+judgment\s+judgment")

    def test_a_blocked_run_records_why_and_stats_group_the_reasons(self):
        self.run_card("blocked")  # STATUS: blocked — x
        e = self.ledger("run")[-1]
        self.assertEqual((e["status"], e["why"]), ("blocked", "x"))
        self.assertEqual(events.blocked_kind("waiting on CI run 42"), "waiting")
        self.assertEqual(events.blocked_kind("which table should the job read?"), "question")
        self.assertEqual(events.blocked_kind("the dev cluster is not running"), "environment")
        self.assertEqual(events.blocked_kind(None), "unknown")
        _, text = self.stats()
        self.assertIn("blocked runs, by why", text)
        self.assertRegex(text, r"other\s+1\s+\S+\s+x")

    def test_a_run_without_a_cost_gets_one_from_its_tokens_when_prices_name_it(self):
        runs = [{"provider": "codex-sub", "model": "sol", "cost": None,
                 "tokens": {"input": 3_000_000, "cache_read": 2_000_000, "output": 100_000}},
                {"provider": "codex-sub", "model": "luna", "cost": None, "tokens": {"input": 5}},
                {"provider": "max", "model": "opus", "cost": 2.0, "tokens": {"input": 1}}]
        events.estimate(runs, {"codex-sub/sol": {"input": 1.0, "output": 10.0, "cache_read": 0.1}})
        self.assertAlmostEqual(runs[0]["cost"], 1.0 + 1.0 + 0.2)
        self.assertTrue(runs[0]["estimated"])
        self.assertIsNone(runs[1]["cost"])  # no price for luna: still unpriced
        self.assertEqual(runs[2]["cost"], 2.0)  # an engine's own cost is kept
        self.assertEqual(events._money(runs), "$4.20 (~$2.20 from tokens) (+1 unpriced)")

    def test_claude_code_counts_cached_tokens_apart_from_its_input(self):
        runs = [{"engine": "claude", "provider": "or", "model": "ds", "cost": None,
                 "tokens": {"input": 1_000_000, "cache_read": 2_000_000, "cache_write": 1_000_000, "output": 100_000}}]
        events.estimate(runs, {"or/ds": {"input": 1.0, "output": 10.0, "cache_read": 0.1, "cache_write": 2.0}})
        self.assertAlmostEqual(runs[0]["cost"], 1.0 + 1.0 + 0.2 + 2.0)

    def test_accept_and_fixed_are_recorded(self):
        self.run_card("done")
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["fixed", str(self.card), "P2 a.py:1 typo: fixed"])
        [e] = self.ledger("fixed")
        self.assertEqual((e["card"], e["what"]), ("T-1", "P2 a.py:1 typo: fixed"))

    def test_import_adds_the_runs_a_project_kept_once(self):
        # the runs before the ledger: their logs and cards hold what each run did
        logs = self.w.project / ".roster/runs/r0/logs"
        cards = self.w.project / ".roster/runs/r0/cards"
        logs.mkdir(parents=True)
        cards.mkdir(parents=True)
        result = json.dumps({"type": "result", "session_id": "s1", "total_cost_usd": 1.5, "result": "STATUS: done"})
        (logs / "D-1.log").write_text(
            "# roster run dev .roster/runs/r0/cards/D-1.md · claude/claude-sub/opus:high (profile p) · "
            f"2026-10-20T01:00:00Z\n{result}\n\n# roster: done after 600s\n")
        (cards / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: done\nattempts: 1\nreview: judgment\n"
                                      "review_p: 0.85\nreview_on: infra\nowns: []\n---\n## Main session fixes\n"
                                      "- 2026-10-20T04:00:00Z P2 a.go:3 typo: fixed\n\n## Result\n\n"
                                      "## Blockers / Questions\n- roster: accepted by the main session as done: "
                                      "a lock file make check rewrote\n")
        head = "# roster run reviewer .roster/runs/r0/cards/D-1.review.md · claude/claude-sub/opus:xhigh (profile p) · "
        (logs / "D-1.review.log").write_text(
            f"{head}2026-10-20T02:00:00Z\n{result}\n# roster: done after 300s\n"
            f"{head}2026-10-20T03:00:00Z\n{result}\n# roster: done after 200s\n")
        (cards / "D-1.review.md").write_text(
            "---\nid: D-1.review\nrole: reviewer\nstatus: done\nattempts: 2\nowns: []\n---\n"
            "## Previous review\nVerdict: changes-requested\nP1 a.go:1 — wrong\n\n"
            "## Result\nVerdict: approve\nP2 b.go:2 — a name\n")
        code, out = self.stats("--import")
        self.assertEqual(code, 0)
        self.assertIn("imported 6 events", out)
        dev, first, second = self.ledger("run")
        self.assertEqual((dev["card"], dev["seconds"], dev["cost"], dev["model"], dev["effort"]),
                         ("D-1", 600, 1.5, "opus", "high"))
        self.assertEqual((first["verdict"], first["p1"]), ("changes-requested", 1))
        self.assertEqual((second["verdict"], second["p2"]), ("approve", 1))
        [gate] = self.ledger("gate")
        self.assertEqual((gate["card"], gate["p"], gate["on"]), ("D-1", 0.85, "infra"))
        self.assertEqual(self.ledger("fixed")[0]["what"], "P2 a.go:3 typo: fixed")
        self.assertEqual(self.ledger("accept")[0]["why"], "a lock file make check rewrote")
        self.assertEqual(first["staffing"], "review judgment")
        self.assertIn("imported 0 events", self.stats("--import")[1])
        self.assertRegex(out, r"0\.8-1\.0\s+judgment\s+judgment\s+1\s+1 \(100%\)")
        self.assertIn("claude/claude-sub/opus:xhigh", out)

    def test_import_leaves_out_a_run_still_going(self):
        # its log has no end yet; the run records itself when it ends, and an import now would count it twice
        from roster import active
        logs = self.w.project / ".roster/runs/r0/logs"
        logs.mkdir(parents=True)
        (self.w.project / ".roster/runs/r0/cards").mkdir()
        (logs / "D-1.log").write_text(
            "# roster run dev .roster/runs/r0/cards/D-1.md · claude/claude-sub/opus:high (profile p) · "
            "2026-10-20T01:00:00Z\n")
        entry = active.register(self.w.project.resolve(), "r0", ".roster/runs/r0/cards/D-1.md", [])
        self.addCleanup(active.finish, entry)
        self.assertIn("imported 0 events", self.stats("--import")[1])
        active.finish(entry)
        self.assertIn("imported 1 events", self.stats("--import")[1])  # a run that stopped without an end

    def test_import_keeps_the_trees_of_cards_the_ledger_has_none_for(self):
        cards = self.w.project / ".roster/runs/r0/cards"
        cards.mkdir(parents=True)
        (cards / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: done\nupdated: 2026-10-20T04:00:00Z\n"
                                      "base_tree: aaa\nhead_tree: bbb\nowns:\n  - src/\n  - tests/a_test.py\n---\n")
        (cards / "D-2.md").write_text("---\nid: D-2\nrole: dev\nstatus: done\nbase_tree: ccc\nhead_tree: ddd\n"
                                      "owns: []\n---\n")
        (cards / "D-3.md").write_text("---\nid: D-3\nrole: dev\nstatus: todo\nowns: []\n---\n")  # never ran
        # a run recorded since the ledger keeps trees already: no second record of the same change
        events.record("run", self.w.project.resolve(), "r0", "D-2", role="dev", trees={"base": "ccc", "head": "ddd"})
        code, out = self.stats("--import")
        self.assertEqual(code, 0)
        [e] = self.ledger("trees")
        self.assertEqual((e["card"], e["trees"], e["paths"], e["ts"], e["imported"]),
                         ("D-1", {"base": "aaa", "head": "bbb"}, ["src/", "tests/a_test.py"],
                          "2026-10-20T04:00:00Z", True))
        self.assertIn("imported 0 events", self.stats("--import")[1])

    def test_stats_tell_how_often_a_cards_first_seat_needed_a_fix_round(self):
        # the measure of how a profile describes the seats: a card seated too low comes back
        def run(card, tier, profile, staffing, cost):
            events.record("run", self.w.project, "r1", card, role="dev", tier=tier, profile=profile,
                          staffing=staffing, status="done", seconds=60, cost=cost)
        run("A", "senior", "claude-sub", "staffed senior (jev 0.80)", 2.0)
        run("B", "mid", "claude-sub", "staffed mid (jev 0.70)", 0.5)
        run("B", "senior", "claude-sub", "escalated mid → senior (fix round 1)", 2.0)
        run("C", "mid", "claude-sub-lean", "staffed mid (jev 0.60)", 0.5)
        run("C", "mid", "claude-sub-lean", "tier mid again (a finished card checked again)", 0.5)
        out = self.stats()[1]
        self.assertIn("dev and tester cards by the seat they started in", out)
        self.assertRegex(out, r"claude-sub +mid +1 +1 \(100%\) +\$2\.50")
        self.assertRegex(out, r"claude-sub +senior +1 +0 \(0%\) +\$2\.00")
        self.assertRegex(out, r"claude-sub-lean +mid +1 +0 \(0%\) +\$1\.00")

    def test_stats_by_run_and_week_tell_cost_and_first_review_approval(self):
        def run(run_id, card, role, ts, cost, verdict=None):
            events.record("run", self.w.project, run_id, card, role=role, status="done", seconds=600,
                          cost=cost, ts=ts, **({"verdict": verdict} if verdict else {}))
        run("r1", "A", "dev", "2026-11-02T01:00:00Z", 2.0)
        run("r1", "A.review", "reviewer", "2026-11-02T02:00:00Z", 1.0, "changes-requested")
        run("r1", "A", "dev", "2026-11-02T03:00:00Z", 1.0)
        run("r1", "A.review", "reviewer", "2026-11-02T04:00:00Z", 1.0, "approve")  # not its first review
        run("r2", "B", "dev", "2026-11-10T01:00:00Z", 1.0)
        run("r2", "B.review", "reviewer", "2026-11-10T02:00:00Z", 0.5, "approve")
        out = self.stats("--by", "run")[1]
        self.assertRegex(out, r"/r1 +1 +4 +0\.7 +\$5\.00 +- +- +0/1 \(0%\)")
        self.assertRegex(out, r"/r2 +1 +2 +0\.3 +\$1\.50 +- +- +1/1 \(100%\)")
        out = self.stats("--by", "week")[1]
        self.assertRegex(out, r"2026-W45 +1 +4 .* 0/1 \(0%\)")
        self.assertRegex(out, r"2026-W46 +1 +2 .* 1/1 \(100%\)")

    def test_stats_tell_what_agy_runs_spent_of_the_quota(self):
        def run(card, five, week, alone, ts):
            events.record("run", self.w.project, "r1", card, role="dev", engine="agy", provider="agy",
                          model="neon", status="done", seconds=600, cost=None, ts=ts,
                          quota={"5h": five, "week": week, "left_5h": 50, "left_week": 80, "alone": alone})
        run("A", 4, 1, True, "2026-12-06T01:00:00Z")
        run("B", 8, 3, True, "2026-12-06T02:00:00Z")
        run("C", 20, 5, False, "2026-12-06T03:00:00Z")
        out = self.stats()[1]
        self.assertIn("subscription quota", out)
        self.assertRegex(out, r"dev +agy/agy/neon +3 +2 +6\.0% +2\.0% +32% +9%")
        self.assertRegex(self.stats("--by", "run")[1], r"/r1 +3 +3 .* 32% / 9% +- +-")

    def test_stats_without_runs_says_how_to_fill_the_ledger(self):
        code, out = self.stats()
        self.assertEqual(code, 0)
        self.assertIn("`roster stats --import`", out)

    def scenario(self, name):
        return mock.patch.dict(os.environ, {"FAKE_SCENARIO": name})
