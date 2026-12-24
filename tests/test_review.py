import contextlib
import io
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from roster import active, card, cli, config, events, quota, review, runner
from tests.test_runner import CARD, RunnerBase

SEATS = {"judgment": {"engine": "claude", "provider": "max", "model": "opus", "effort": "high"},
         "pattern": {"engine": "claude", "provider": "max", "model": "sonnet", "effort": "medium"},
         "plan": {"engine": "claude", "provider": "max", "model": "fable", "effort": "high"},
         "security": {"engine": "claude", "provider": "max", "model": "opus", "effort": "xhigh"},
         "final": {"engine": "claude", "provider": "max", "model": "opus", "effort": "max"},
         "borderline": [0.35, 0.65]}


# A stand-in for `codex exec`: it reads the card line from stdin, approves, or plays out of quota.
FAKE_CODEX = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
if "login" in sys.argv:
    print("Logged in using ChatGPT")
    sys.exit(0)
card = Path(re.search(r"Card: (\S+)", sys.stdin.read()).group(1))
if os.environ.get("FAKE_CODEX") == "blocked":  # stops on a question of its own: a real outcome
    card.write_text(re.sub(r"^status: .*$", "status: blocked", card.read_text(), count=1, flags=re.M)
                    .replace("## Blockers / Questions\n", "## Blockers / Questions\n- Can't run the integration tests offline\n"))
    Path(sys.argv[sys.argv.index("-o") + 1]).write_text("STATUS: blocked — needs a test DB\nFILES: none\nOPEN: none")
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}))
    sys.exit(0)
if os.environ.get("FAKE_CODEX") == "quota":
    if os.environ.get("FAKE_CODEX_CUT"):  # a write that cut its card's Result before the stop
        card.write_text(card.read_text().replace("## Result\n", ""))
    print(json.dumps({"type": "turn.failed", "error": {"message": "429 Too Many Requests: usage limit reached"}}))
    sys.exit(1)
text = card.read_text()
card.write_text(re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M)
                .replace("## Result\n", "## Result\nVerdict: approve\n"))
Path(sys.argv[sys.argv.index("-o") + 1]).write_text("STATUS: done — approve\nFILES: none\nOPEN: none")
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}))
'''


class LevelTest(unittest.TestCase):
    data = {"review": SEATS}

    def level(self, body="", **meta):
        return review.level_of(self.data, meta, body)

    def test_order_of_evidence(self):
        self.assertEqual(self.level(tags=["security"], review="pattern", review_p="0.02"),
                         ("judgment", "review judgment (tag security)"))
        self.assertEqual(self.level(review="pattern", review_p="0.02"), ("pattern", "review pattern (gate 0.02)"))
        self.assertEqual(self.level(tags=["docs"], review="pattern", review_p="0.02"),
                         ("judgment", "review judgment (tag docs)"))
        self.assertEqual(self.level(review="pattern", review_p="0.49"),
                         ("judgment", "review judgment (gate 0.49 is borderline)"))
        self.assertEqual(self.level(review="judgment", review_p="0.97"), ("judgment", "review judgment (gate 0.97)"))
        self.assertEqual(self.level("Goal ... review: pattern (copy only)"), ("pattern", "review pattern (card)"))
        self.assertEqual(self.level("review: none"), ("none", "review none (card)"))
        self.assertEqual(self.level(), ("judgment", "review judgment (no decision on the card)"))

    def test_the_gate_raises_a_review_but_never_lowers_one(self):
        # opus55 D-1: the card said judgment (facts for a public video), the gate 0.14 said pattern
        self.assertEqual(self.level("review: judgment — every fact rests on this card", review="pattern", review_p="0.14"),
                         ("judgment", "review judgment (card; gate 0.14 said pattern)"))
        self.assertEqual(self.level("review: pattern", review="judgment", review_p="0.91"),
                         ("judgment", "review judgment (gate 0.91; card said pattern)"))
        self.assertEqual(self.level("review: none", review="pattern", review_p="0.10"),
                         ("pattern", "review pattern (gate 0.10; card said none)"))
        self.assertEqual(self.level("review: pattern", review="pattern", review_p="0.10"),
                         ("pattern", "review pattern (gate 0.10; card)"))


class ReviewCommandTest(RunnerBase):
    def setUp(self):
        super().setUp()
        (self.w.project / ".roster.json").write_text(json.dumps({"review": SEATS, "roles": {"advisor": "judgment"}}))
        self.card.write_text(CARD.format(attempts=1).replace("status: todo", "status: done")
                             .replace("owns:", "review: pattern\nreview_p: 0.02\nowns:"))
        self.review_card = self.card.with_name("T-1.review.md")

    def roster(self, *argv, scenario="review-ok"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_writes_a_reviewer_card_and_runs_it_on_the_gate_seat(self):
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.review reviewer claude/max/sonnet:medium → done · review pattern (gate 0.02) · reply ok", out)
        meta, body = card.read(self.review_card)
        self.assertEqual((meta["role"], meta["owns"], meta["status"]), ("reviewer", [], "done"))
        self.assertIn("- `src/`", body)
        self.assertIn("T-1.md` (the dev card", body)

    def test_the_review_of_work_done_outside_roster_reads_its_commits_and_merge_resolutions(self):
        self.card.write_text(self.card.read_text() + "\n## Done outside roster\n- merged main, commit abc123\n")
        code, _, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        body = card.read(self.review_card)[1]
        self.assertIn("not the diff above", body)
        self.assertIn("`git show --cc <commit>`", body)

    def test_borderline_gate_gets_the_judgment_seat(self):
        self.card.write_text(self.card.read_text().replace("review_p: 0.02", "review_p: 0.49"))
        _, out, _ = self.roster("review", str(self.card))
        self.assertIn("claude/max/opus:high → done · review judgment (gate 0.49 is borderline)", out)

    def test_a_card_that_has_not_run_is_not_reviewed(self):
        self.card.write_text(CARD.format(attempts=0))
        code, _, err = self.roster("review", str(self.card))
        self.assertEqual(code, 2)
        self.assertIn("T-1 has not run yet", err)
        self.assertFalse(self.review_card.exists())

    def test_a_card_blocked_on_its_blockers_is_not_reviewed(self):
        self.card.write_text(self.card.read_text().replace("status: done", "status: blocked"))
        asks = "STATUS: blocked — docs/a.md is outside owns\nFILES: src/a.go\nOPEN: widen owns"
        with mock.patch.object(runner, "last_reply", return_value=asks):
            code, _, err = self.roster("review", str(self.card))
        self.assertEqual(code, 2)
        self.assertIn("T-1 stopped blocked on its Blockers (a question, a path outside its owns)", err)
        self.assertFalse(self.review_card.exists())
        waits = "STATUS: blocked — waiting on CI run 41\nFILES: src/a.go\nOPEN: none"
        with mock.patch.object(runner, "last_reply", return_value=waits):
            code, _, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)  # its work is done; the wait is outside

    def test_no_line_limit_holds_a_serious_finding_back(self):
        # 2026-12-24: 26 of 61 plan critiques by one model stopped at exactly 14 findings, the 15 lines
        # the card allowed less its verdict; the rest came out in the rounds after
        self.roster("review", str(self.card))
        self.assertIn("every P0 and P1, one line each, however many", self.review_card.read_text())
        self.assertNotIn("<!-- worker: at most 15 lines -->", self.review_card.read_text())

    def test_a_round_on_a_card_from_before_drops_its_old_placeholder(self):
        self.roster("review", str(self.card))
        self.review_card.write_text(self.review_card.read_text().replace(
            review.PLACEHOLDER, "<!-- worker: at most 15 lines -->"))
        self.roster("review", str(self.card))
        self.assertEqual(card.section(card.read(self.review_card)[1], "## Previous review"), "Verdict: approve")

    def test_a_second_review_reuses_the_card(self):
        self.roster("review", str(self.card))
        self.roster("review", str(self.card))
        meta, body = card.read(self.review_card)
        self.assertEqual(meta["attempts"], "2")
        # the first verdict moved aside; this round wrote its own (opus55: it ended up in the DoD)
        self.assertEqual(card.section(body, "## Previous review"), "Verdict: approve")
        self.assertEqual(card.section(body, "## Result"), "Verdict: approve\n" + review.PLACEHOLDER)
        self.assertNotIn("## Result", card.section(body, "## Definition of Done"))

    def test_review_follows_the_projects_review_profile_unless_the_run_names_one(self):
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["profiles"] = {"cheap": {"extends": "default", "review": {"pattern": {"model": "opus"}}}}
        data["review_profile"] = "cheap"
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("→ claude/max/opus:medium (profile cheap)", out)
        (self.card.parent.parent / "run.json").write_text(json.dumps({"review": "default"}))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertNotIn("(profile cheap)", out)

    def test_review_follows_the_runs_profile(self):
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["profiles"] = {"cheap": {"extends": "default", "review": {"pattern": {"model": "opus"}}}}
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        (self.card.parent.parent / "run.json").write_text(json.dumps({"profile": "cheap"}))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("→ claude/max/opus:medium (profile cheap)", out)

    def test_reviews_follow_the_runs_review_profile_and_cards_keep_the_runs_profile(self):
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["profiles"] = {"cheap": {"extends": "default", "review": {"pattern": {"model": "opus"}}}}
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        (self.card.parent.parent / "run.json").write_text(json.dumps({"review": "cheap"}))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("→ claude/max/opus:medium (profile cheap)", out)
        self.assertIsNone(runner.run_profile(self.card))  # `roster run` of the card keeps the run's own

    def test_the_user_can_name_the_reviewer_model(self):
        self.card.write_text(self.card.read_text().replace("owns:", "tags: [security]\nowns:"))
        _, out, _ = self.roster("review", str(self.card), "--model", "fable", "--dry-run")
        self.assertIn("reviewer → claude/max/fable:xhigh", out)  # named outright: the guard steps aside, on the security seat

    def test_the_user_can_name_who_reviews_and_who_critiques(self):
        os.environ["GW_KEY"] = "k"
        self.addCleanup(os.environ.pop, "GW_KEY", None)
        _, out, _ = self.roster("review", str(self.card), "--engine", "codex", "--provider", "company-codex",
                                "--model", "sol", "--dry-run")
        self.assertIn("reviewer → codex/company-codex/sol:", out)
        lead = self.card.with_name("L-1.md")
        lead.write_text(CARD.format(attempts=1).replace("role: dev", "role: lead").replace("id: T-1", "id: L-1"))
        _, out, _ = self.roster("review", str(lead), "--provider", "company", "--dry-run")
        self.assertIn("advisor → claude/company/opus", out)

    def test_a_card_still_running_is_not_reviewed(self):
        # its status says done while roster still sends it back over its limits or asks the gate
        rel = self.card.resolve().relative_to(self.w.project.resolve()).as_posix()
        entry = active.register(self.w.project.resolve(), "r1", rel, ["src/"])
        code, _, err = self.roster("review", str(self.card), "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("still runs", err)
        active.finish(entry)
        self.assertEqual(self.roster("review", str(self.card), "--dry-run")[0], 0)

    def test_dry_run_leaves_nothing_behind(self):
        code, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("# would write T-1.review.md", out)
        self.assertIn("claude -p --model sonnet", out)
        self.assertFalse(self.review_card.exists())

    def test_none_skips_unless_a_level_is_asked(self):
        self.card.write_text(self.card.read_text().replace("review: pattern\nreview_p: 0.02\n", "")
                             .replace("# T-1", "# T-1\nreview: none"))
        code, out, _ = self.roster("review", str(self.card))
        self.assertEqual(code, 0)
        self.assertIn("review none (card), so no review runs", out)
        self.assertFalse(self.review_card.exists())
        _, out, _ = self.roster("review", str(self.card), "--level", "pattern")
        self.assertIn("claude/max/sonnet:medium → done · review pattern (asked)", out)

    def test_only_dev_and_lead_cards_are_reviewed(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: tester"))
        code, _, err = self.roster("review", str(self.card))
        self.assertEqual(code, 2)
        self.assertIn("review takes a dev or lead card", err)

    def test_a_dev_cards_tags_follow_it_into_review(self):
        self.card.write_text(self.card.read_text().replace("owns:", "tags: [security]\nowns:"))
        _, out, _ = self.roster("review", str(self.card))
        self.assertIn("claude/max/opus:xhigh → done · review judgment (tag security)", out)  # the security seat
        self.assertEqual(card.read(self.review_card)[0]["tags"], ["security"])
        _, out, _ = self.roster("review", str(self.card), "--level", "pattern", "--dry-run")
        self.assertIn("reviewer → claude/max/sonnet:medium", out)  # a level asked outright is kept

    def test_a_review_holds_what_its_dev_card_uses(self):
        data = json.loads((self.w.project / ".roster.json").read_text())
        (self.w.project / ".roster.json").write_text(json.dumps({**data, "resources": {"k3d-dev": "the cluster"}}))
        self.card.write_text(self.card.read_text().replace("owns:", "uses: [k3d-dev]\nowns:"))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("# uses: k3d-dev (held machine-wide while it runs)", out)
        code, _, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertEqual(card.read(self.review_card)[0]["uses"], ["k3d-dev"])

    def test_a_security_risk_the_gate_found_gets_the_security_seat(self):
        meta = self.card.read_text()
        self.card.write_text(meta.replace("review: pattern\nreview_p: 0.02\n",
                                          "review: judgment\nreview_p: 0.58\nreview_on: untrusted\n"))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("reviewer → claude/max/opus:xhigh", out)
        self.card.write_text(meta.replace("review: pattern\nreview_p: 0.02\n",
                                          "review: judgment\nreview_p: 0.99\nreview_on: schema\n"))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertNotIn("opus:xhigh", out)  # schema is judgment, not security

    def test_the_advisor_critiques_a_lead_plan_on_the_plan_seat(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.review advisor claude/max/fable:high → done · plan review · reply ok", out)
        meta, body = card.read(self.review_card)
        self.assertEqual(meta["role"], "advisor")
        self.assertIn("D-1.md`", body)

    def test_an_advisor_has_no_fix_round_limit(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        for _ in range(4):  # the plan changed three times after the first critique
            code, out, err = self.roster("review", str(self.card))
            self.assertEqual(code, 0, err)
        self.assertEqual(card.read(self.review_card)[0]["attempts"], "4")

    def test_a_plan_whose_critique_still_asks_for_changes_after_its_rounds_waits_for_the_user(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        self.review_card.write_text("---\nid: T-1.review\nrole: advisor\nstatus: done\nattempts: 3\n"
                                    "updated: 2026-11-06T00:00:00Z\nowns: []\n"
                                    "---\n## Result\nVerdict: revise\nP1 D-1 — x\n")
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 3, err)
        self.assertIn("T-1 plan review → refused: T-1.review asked for changes", out)
        self.assertEqual(card.read(self.review_card)[0]["attempts"], "3")  # nothing ran
        code, out, err = self.roster("review", str(self.card), "--another-round")
        self.assertEqual(code, 0, err)
        self.assertEqual(card.read(self.review_card)[0]["attempts"], "4")
        self.assertIn("one more plan review after 3 rounds asking for changes (--another-round", self.card.read_text())

    def test_a_lite_run_waits_for_the_user_after_two_critique_rounds(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        self.review_card.write_text("---\nid: T-1.review\nrole: advisor\nstatus: done\nattempts: 2\n"
                                    "updated: 2026-11-06T00:00:00Z\nowns: []\n"
                                    "---\n## Result\nVerdict: revise\nP1 D-1 — x\n")
        code, _, err = self.roster("review", str(self.card), "--dry-run")
        self.assertEqual(code, 0, err)
        (self.card.parent.parent / "run.json").write_text('{"lite": true}')
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 3, err)
        self.assertIn("asked for changes in each of its 2 rounds or more (lite run)", out)

    def test_a_critique_round_its_engine_cut_off_is_not_a_round(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        # round 2 stopped on a quota: the card stays doing with the attempt it counted
        self.review_card.write_text("---\nid: T-1.review\nrole: advisor\nstatus: doing\nattempts: 2\n"
                                    "updated: 2026-11-06T00:00:00Z\nowns: []\n"
                                    "---\n## Previous review\nVerdict: revise\nP1 D-1 — x\n## Result\n\n")
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertEqual(card.read(self.review_card)[0]["attempts"], "2")

    def test_a_new_round_moves_the_last_rounds_blockers_with_its_verdict(self):
        self.review_card.write_text("---\nid: T-1.review\nrole: advisor\nstatus: done\nattempts: 1\n"
                                    "updated: 2026-11-06T00:00:00Z\nowns: []\n"
                                    "---\n## Result\nVerdict: revise\nP1 D-1 — x\n"
                                    "## Blockers / Questions\n- Assumed: the plan as it was then\n")
        review._new_round(self.review_card)
        body = card.read(self.review_card)[1]
        self.assertEqual(card.section(body, "## Previous review").strip(),
                         "Verdict: revise\nP1 D-1 — x\n- Assumed: the plan as it was then")
        self.assertEqual(card.section(body, "## Result").strip(), review.PLACEHOLDER)
        self.assertEqual(card.section(body, card.BLOCKERS).strip(), review.BLOCKERS_PLACEHOLDER)

    def test_a_review_runs_out_of_the_sandbox_when_its_dev_card_does(self):
        # the dev card needed it for its checks (a test runner's IPC socket, a headless browser):
        # a sandboxed reviewer could not run them again (2026-12-01)
        meta = {"id": "T-1", "owns": ["src/"], "sandbox": "false"}
        path = review.review_card(self.card, meta)
        self.assertEqual(card.read(path)[0].get("sandbox"), "false")
        path.unlink()
        self.assertNotIn("sandbox", card.read(review.review_card(self.card, {"id": "T-1", "owns": []}))[0])
        # a card that turned it off after its first review: the next round follows
        card.set_fields(path, {"status": "done"})
        review.review_card(self.card, meta)
        self.assertEqual(card.read(path)[0].get("sandbox"), "false")

    def test_a_run_that_reads_the_spec_first_puts_the_dev_result_after_the_reviewers_own_pass(self):
        meta = {"id": "T-1", "owns": ["src/"]}
        plain = review.review_card(self.card, meta).read_text()
        self.assertNotIn("review_order", plain)
        self.assertIn("(the dev card: what was asked, and its Result)", plain)
        for absent in ("## Spec", "## Own pass", "spec-first"):
            self.assertNotIn(absent, plain)
        self.assertFalse(review.spec_first({}, self.card))
        (self.card.parent.parent / "run.json").write_text('{"review_spec_first": true}')
        self.assertTrue(review.spec_first({}, self.card))
        (self.card.parent.parent / "run.json").write_text('{"review_spec_first": false}')
        self.assertFalse(review.spec_first({"review_spec_first": True}, self.card))  # the run says no

    SPEC_MARKS = ("GOAL-MARK-1a", "READ-MARK-2b", "EDGE-MARK-3c", "DOD-MARK-4d", "UPSTREAM-MARK-5e")
    CLAIM_MARKS = ("RESULT-MARK-7f", "SOLUTION-MARK-8a", "ASSUMED-MARK-9b", "EVIDENCE-MARK-0c")

    def marked_dev_card(self):
        """A dev card whose spec and whose claims each carry a mark, with its evidence folder."""
        dev = self.card.with_name("T-2.md")
        dev.write_text("---\nid: T-2\nrole: dev\nstatus: done\nupdated: 2026-01-01T00:00:00Z\nattempts: 1\n"
                       "base_tree: aaaa1111\nhead_tree: bbbb2222\nowns:\n  - src/\n---\n# T-2\n\n"
                       "## Goal\nGOAL-MARK-1a: handle an empty list.\n\n## Read first\n- READ-MARK-2b `docs/x.md`\n\n"
                       "## Edge cases\n- EDGE-MARK-3c: an empty list\n\n## Definition of Done\n- [x] DOD-MARK-4d tests pass\n\n"
                       "## Upstream changes\n- UPSTREAM-MARK-5e src/a.py\n\n"
                       "## Result\nRESULT-MARK-7f done; SOLUTION-MARK-8a: guard with `if not xs`.\n\n"
                       "## Blockers / Questions\nAssumed: ASSUMED-MARK-9b\n")
        evidence = runner.evidence_dir(dev)
        evidence.mkdir(parents=True)
        (evidence / "run.txt").write_text("EVIDENCE-MARK-0c all green\n")
        return dev

    def test_a_spec_first_review_card_holds_the_spec_and_none_of_the_devs_claims(self):
        dev = self.marked_dev_card()
        path = review.review_card(dev, card.read(dev)[0], spec_first=True)
        meta, body = card.read(path)
        self.assertEqual(meta["review_order"], "spec-first")
        spec = card.section(body, "## Spec")
        for mark in self.SPEC_MARKS:  # all of what was asked, from the card alone
            self.assertIn(mark, spec)
        self.assertIn("- [ ] DOD-MARK-4d", spec)  # the box the dev ticked is its claim: unticked
        for mark in self.CLAIM_MARKS:  # nothing the dev wrote back or proved
            self.assertNotIn(mark, path.read_text())
            self.assertNotIn(mark, runner.compose_prompt("reviewer"))
        read = card.section(body, "## Read first")
        self.assertIn("`git diff aaaa1111 bbbb2222 -- <paths above>`", read)
        # 2026-12-13: the paths above hold the evidence folder when the dev card owns it, so the diff
        # showed the dev's evidence before the own pass
        self.assertIn("leaving out the dev's evidence folder (below)", read)
        # (an outside review) a dev card that owns its evidence folder: the folder is not a path to diff
        evidence = f"{runner.evidence_dir(dev).relative_to(self.w.project)}/"
        dev.write_text(dev.read_text().replace("owns:\n  - src/", f"owns:\n  - src/\n  - {evidence}"))
        path.unlink()
        fresh = review.review_card(dev, card.read(dev)[0], spec_first=True).read_text()
        scope = fresh.split("Paths under review:", 1)[1].split("##", 1)[0]
        self.assertIn("`src/`", scope)
        self.assertNotIn(evidence, scope)
        # a card written before that left it in: the next round's refresh takes it out
        old = path.read_text().replace("Paths under review:\n- `src/`\n", f"Paths under review:\n- `src/`\n- `{evidence}`\n")
        path.write_text(old)
        refreshed = review.review_card(dev, card.read(dev)[0], spec_first=True).read_text()
        scope = refreshed.split("Paths under review:", 1)[1].split("##", 1)[0]
        self.assertIn("`src/`", scope)
        self.assertNotIn(evidence, scope)
        path.unlink()
        meta, body = card.read(review.review_card(dev, card.read(dev)[0], spec_first=True))
        later = read.index('only once "## Own pass" is written')
        self.assertGreater(read.index(str(dev)), later)  # the dev card and its evidence only after the pass
        self.assertGreater(read.index(f"{runner.evidence_dir(dev)}/"), later)
        self.assertIn("Own pass written from the spec and the diff", card.section(body, "## Definition of Done"))
        self.assertIn("<!-- worker: before you open the dev card", card.section(body, "## Own pass"))
        # one rule in the prompt: the role defers to the card's order, rather than the card overriding the role
        role = (runner.ROLES_DIR / "reviewer.md").read_text()
        self.assertIn("`review_order: spec-first`", role)
        self.assertNotIn("comes before your role", path.read_text())
        # the next round: this round's spec and trees, an empty own pass, the last verdict kept
        card.set_section(path, "## Own pass", "cases: empty list; finding: none")
        card.set_section(path, "## Result", "Verdict: changes-requested\n- P1 correctness: x — src/a.py:1")
        dev.write_text(dev.read_text().replace("GOAL-MARK-1a", "GOAL-MARK-1z").replace("bbbb2222", "cccc3333"))
        review.review_card(dev, card.read(dev)[0], spec_first=False)  # a run turned off later keeps the card's order
        body = card.read(path)[1]
        self.assertIn("GOAL-MARK-1z", card.section(body, "## Spec"))
        self.assertIn("`git diff aaaa1111 cccc3333 -- <paths above>`", card.section(body, "## Read first"))
        self.assertNotIn("cases: empty list", card.section(body, "## Own pass"))
        self.assertIn("P1 correctness", card.section(body, "## Previous review"))
        self.assertNotIn("RESULT-MARK-7f", path.read_text())

    def test_the_ledger_says_whether_a_review_saw_the_dev_result_before_its_own_pass(self):
        dev = self.marked_dev_card()
        root = self.w.project
        path = review.review_card(dev, card.read(dev)[0], spec_first=True)
        evidence = runner.rel(runner.evidence_dir(dev), root)
        reading = lambda *calls: runner.review_reading(root, path, card.read(path)[0], list(calls))
        own = ("Edit", str(path), None)
        self.assertEqual(reading(("Bash", f"cat {path}", None), ("Bash", "git diff aaaa1111 bbbb2222 -- src/", None),
                                 own, ("Read", str(dev), None)),
                         {"review_order": "spec-first", "result_first": False, "own_pass": False})
        self.assertEqual(reading(("Read", str(dev), None), own)["result_first"], True)
        self.assertEqual(reading(("Bash", f"ls {evidence}", None), own)["result_first"], True)  # evidence too
        self.assertNotIn("result_first", reading(("Bash", "git diff", None), own))  # never opened
        # 2026-12-13: the own pass written by a script whose text names the dev card is no read of it
        writes = ("Bash", f"python3 - <<'EOF'\np='{path}'\nopen(p,'w').write('own pass; then {dev}')\nEOF", None)
        self.assertEqual(reading(writes, ("Read", str(dev), None))["result_first"], False)
        for left_out in (f"':(exclude){evidence}'", f"':!{evidence}'", f":^{evidence}"):  # a diff that leaves it out
            self.assertNotIn("result_first", reading(("Bash", f"git diff a b -- src/ {left_out}", None), own))
        card.set_section(path, "## Own pass", "cases: empty list")
        self.assertTrue(reading(own)["own_pass"])
        plain = review.review_card(dev.with_name("T-1.md"), {"id": "T-1", "owns": ["src/"]})
        self.assertEqual(runner.review_reading(root, plain, card.read(plain)[0], [("Read", str(self.card), None)]),
                         {"review_order": "default", "result_first": True})

    def test_a_later_round_tells_a_finding_the_fix_brought_from_one_missed_before(self):
        src = self.w.project / "src" / "f.py"
        src.write_text("".join(f"line{i} = {i}\n" for i in range(1, 31)))
        first = runner.trees_of(self.w.project, [self.w.project])
        meta = {"id": "T-1", "owns": ["src/"], "head_tree": first}
        path = review.review_card(self.card, meta)
        self.assertEqual(card.read(path)[0]["reviewed_tree"], first)
        card.set_fields(path, {"status": "done"})
        src.write_text(src.read_text().replace("line20 = 20", "line20 = fixed"))  # the fix round
        second = runner.trees_of(self.w.project, [self.w.project])
        review.review_card(self.card, {**meta, "head_tree": second})
        rmeta = card.read(path)[0]
        self.assertEqual((rmeta["previous_tree"], rmeta["reviewed_tree"]), (first, second))
        found = events.findings("Verdict: changes-requested\nP1 [logic] src/f.py:20 — x\n"
                                       "P1 [errors] src/f.py:5 — y\nP2 [test] src/f.py — z\n")
        out = runner.finding_origins(self.w.project, path, found)
        self.assertEqual([f.get("origin") for f in out["findings"]], ["fix", "missed", None])
        self.assertEqual((out["from_fix"], out["missed_earlier"]), (1, 1))
        card.set_fields(path, {"previous_tree": ""})  # a first round: nothing to tell apart
        self.assertNotIn("missed_earlier", runner.finding_origins(self.w.project, path, found))

    def cross_setup(self, writer="claude", run=None):
        """The dev card's log says who wrote it; cross review maps the other family to profile `cx`,
        whose reviewers run on a fake codex."""
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["review"] = {**SEATS, "cross": {"levels": ["judgment"], "profiles": {"claude": "cx", "codex": "default"}}}
        sol = {"engine": "codex", "provider": "company-codex", "model": "sol", "effort": "high"}
        data["profiles"] = {"cx": {"extends": "default", "review": {"judgment": sol, "pattern": sol,
                                                                     "plan": sol, "final": sol}}}
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        logs = self.card.parent.parent / "logs"
        logs.mkdir(exist_ok=True)
        (logs / "T-1.log").write_text(f"# roster run dev .roster/runs/r1/cards/T-1.md · {writer}/x/m:high "
                                      "(profile x) · 2026-10-17T00:00:00Z\n")
        if run is not None:
            (self.card.parent.parent / "run.json").write_text(json.dumps(run))
        fake = Path(os.environ["PATH"].split(os.pathsep)[0]) / "codex"
        fake.write_text(FAKE_CODEX)
        fake.chmod(0o755)

    def test_cross_review_runs_only_when_the_run_turned_it_on(self):
        self.cross_setup()
        code, out, err = self.roster("review", str(self.card), "--level", "judgment")
        self.assertEqual(code, 0, err)
        self.assertFalse(self.card.with_name("T-1.review-cx.md").exists())  # not asked for
        (self.card.parent.parent / "run.json").write_text(json.dumps({"cross": True}))
        code, out, err = self.roster("review", str(self.card), "--level", "judgment")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.review-cx reviewer codex/company-codex/sol:high → done", out)
        self.assertIn("(cross review: cx)", out)
        self.assertLess(out.index("T-1.review reviewer"), out.index("T-1.review-cx reviewer"))  # in turn
        self.assertEqual(card.read(self.card.with_name("T-1.review-cx.md"))[0]["status"], "done")
        _, out, _ = self.roster("review", str(self.card), "--level", "judgment", "--no-cross")
        self.assertNotIn("cross review", out)

    def test_cross_review_follows_the_runs_levels(self):
        self.cross_setup(run={"cross": True})
        _, out, _ = self.roster("review", str(self.card))  # pattern is not a level it covers
        self.assertNotIn("cross review", out)
        (self.card.parent.parent / "run.json").write_text(json.dumps({"cross": ["pattern"]}))
        _, out, _ = self.roster("review", str(self.card))
        self.assertIn("(cross review: cx)", out)

    def lead_for_cross(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: done\nowns: []\n---\n")
        (self.card.parent / "D-1.review.md").write_text("---\nid: D-1.review\nrole: reviewer\nstatus: done\nowns: []\n---\n")
        (self.card.parent.parent / "logs" / "T-1.log").write_text(
            "# roster run lead .roster/runs/r1/cards/T-1.md · claude/max/opus:high (profile x) · 2026-10-17T00:00:00Z\n")

    def beside_setup(self, run=None, **project):
        """`review.beside` seats profile `cx` (a fake codex) beside the plan and final reviews."""
        self.cross_setup(run=run)
        self.lead_for_cross()
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["review"]["beside"] = {"plan": ["cx"], "final": ["cx"]}
        (self.w.project / ".roster.json").write_text(json.dumps({**data, **project}))

    def test_a_second_family_sits_beside_the_plan_and_the_final_review_unasked(self):
        # 2026-12-14: Claude approved plans and finals in which Codex then found real P0/P1s; the user
        # wants both on every plan and final review when Codex can be seated
        self.beside_setup()
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.review advisor claude/", out)
        self.assertIn("T-1.review-cx advisor codex/company-codex/sol:high → done · plan review (cx)", out)
        code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.final-review-cx reviewer codex/company-codex/sol:high → done · final review (cx)", out)
        self.assertNotIn("cross review", out)  # the second family is there already
        self.assertEqual(card.read(self.card.with_name("T-1.final-review-cx.md"))[0]["status"], "done")

    def test_no_seat_beside_when_the_user_or_the_run_turned_the_second_family_off(self):
        self.beside_setup()
        _, out, _ = self.roster("review", str(self.card), "--no-cross")
        self.assertNotIn("review-cx", out)
        self.assertNotIn("final-review-cx", self.roster("review", str(self.card), "--final", "--no-cross")[1])
        (self.card.parent.parent / "run.json").write_text(json.dumps({"cross": False}))
        self.assertNotIn("review-cx", self.roster("review", str(self.card), "--another-round")[1])
        (self.card.parent.parent / "run.json").write_text(json.dumps({"lite": True}))  # lite saves quota
        self.assertNotIn("final-review-cx", self.roster("review", str(self.card), "--final")[1])

    def test_a_seat_beside_out_of_quota_leaves_the_main_one_deciding(self):
        self.beside_setup()
        with mock.patch.dict(os.environ, {"FAKE_CODEX": "quota"}):
            code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("# cx beside the plan review did not run through (rate limit or quota); the main one decides",
                      out)
        self.assertEqual(card.read(self.card.with_name("T-1.review-cx.md"))[0]["status"], "failed")
        self.assertEqual(card.read(self.review_card)[0]["status"], "done")

    def test_a_seat_beside_this_project_or_machine_cannot_take_is_left_out_with_a_note(self):
        self.beside_setup(allow_providers=["max"])
        code, out, _ = self.roster("review", str(self.card))
        self.assertEqual(code, 0)
        self.assertIn("# no cx beside the plan review: provider 'company-codex' is not in allow_providers", out)
        self.assertFalse(self.card.with_name("T-1.review-cx.md").exists())
        self.beside_setup(allow_providers=None)
        with mock.patch.object(runner, "login_problem", lambda r: "codex is not logged in" if r.engine == "codex"
                               else None):
            _, out, _ = self.roster("review", str(self.card), "--final")
        self.assertIn("# no cx beside the final review: codex is not logged in", out)

    def test_a_seat_beside_without_quota_to_spare_is_left_out_unless_named(self):
        self.beside_setup()
        low = mock.patch.object(quota, "windows_left", lambda engine: {"week": (7, None)} if engine == "codex" else {})
        with low:
            code, out, err = self.roster("review", str(self.card))
            self.assertEqual(code, 0, err)
            self.assertIn("# no cx beside the plan review: no codex quota to spare (week 7% left)", out)
            self.assertFalse(self.card.with_name("T-1.review-cx.md").exists())
            _, out, _ = self.roster("review", str(self.card), "--also", "cx", "--another-round")
            self.assertIn("T-1.review-cx advisor codex/", out)

    def breaker_setup(self, run=None):
        self.beside_setup(run=run)
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["review"] = {**data["review"], "breaker": True, "beside": {}}
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        self.breaker = self.card.with_name("T-1.final-review-breaker.md")

    def test_a_breaker_sits_beside_the_final_review_on_the_same_seat_with_its_own_goal(self):
        self.breaker_setup()
        code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        main = re.search(r"T-1\.final-review reviewer (\S+)", out).group(1)
        self.assertIn(f"T-1.final-review-breaker reviewer {main} → done", out)
        self.assertIn("T-1.final-review-breaker approve", out)  # its verdict counts in the run's
        body = card.read(self.breaker)[1]
        self.assertIn("assume something in the change is broken", body)
        self.assertIn("(`*.review.md`)", body)
        self.assertIn("Run single tests, one at a time, on your copy", body)
        self.assertNotIn("Read the code rather than rerun everything", body)
        self.assertIn("D-1.md` (done)", body)
        other = card.read(self.card.with_name("T-1.final-review.md"))[1]
        self.assertIn("look for what falls between the cards", other)
        self.assertIn("Read the code rather than rerun everything", other)
        self.assertNotIn("assume something in the change is broken", other)

    def test_no_breaker_when_off_alone_lite_or_without_quota_to_spare(self):
        self.breaker_setup()
        with mock.patch.object(quota, "windows_left", lambda engine: {"week": (7, None)}):
            code, out, _ = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0)
        self.assertIn("# no breaker beside the final review: no claude quota to spare (week 7% left)", out)
        self.roster("review", str(self.card), "--final", "--no-cross")
        self.roster("review", str(self.card))  # a plan critique has none
        for run in ({"cross": False}, {"lite": True}):
            (self.card.parent.parent / "run.json").write_text(json.dumps(run))
            self.roster("review", str(self.card), "--final")
        (self.card.parent.parent / "run.json").unlink()
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["review"]["breaker"] = False
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        self.roster("review", str(self.card), "--final")
        self.assertEqual(list(self.card.parent.glob("*breaker*")), [])

    def test_a_lead_asked_cross_final_waits_for_spare_quota_and_a_run_asked_one_does_not(self):
        self.cross_setup()
        self.lead_for_cross()
        self.card.write_text(self.card.read_text().replace("role: lead", "role: lead\ncross: [final]"))
        with mock.patch.object(quota, "windows_left", lambda engine: {"week": (7, None)} if engine == "codex" else {}):
            _, out, _ = self.roster("review", str(self.card), "--final")
            self.assertIn("# no cross review on cx: no codex quota to spare (week 7% left)", out)
            (self.card.parent.parent / "run.json").write_text(json.dumps({"cross": ["final"]}))
            _, out, _ = self.roster("review", str(self.card), "--final")
            self.assertIn("(cross review: cx)", out)

    def test_a_plan_gets_an_advisor_from_the_other_family_when_the_run_asks(self):
        self.cross_setup(run={"cross": True})
        self.lead_for_cross()
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.review advisor claude/max/fable:high → done", out)
        self.assertIn("T-1.review-cx advisor codex/company-codex/sol:high → done", out)
        self.assertIn("(cross review: cx)", out)

    def test_the_final_review_adds_the_other_family_than_its_main_reviewer(self):
        self.cross_setup(run={"cross": True})
        self.lead_for_cross()
        code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.final-review reviewer claude/max/opus:max → done", out)
        self.assertIn("T-1.final-review-cx reviewer codex/company-codex/sol:high → done", out)
        self.assertIn("final verdict of T-1: approve (T-1.final-review approve, T-1.final-review-cx approve)", out)
        (self.card.parent.parent / "run.json").unlink()  # not asked for: the main reviewer alone
        _, out, _ = self.roster("review", str(self.card), "--final")
        self.assertNotIn("cross review", out)

    def test_a_run_that_lists_final_gets_one_other_family_reviewer_on_the_whole_run_only(self):
        # 2026-12-13: a reviewer of another family read a whole run Opus had approved twice and found
        # seven P1; one extra final review per run is the cheapest place for a second family
        self.cross_setup(run={"cross": ["final"]})
        self.lead_for_cross()
        _, out, _ = self.roster("review", str(self.card))  # the plan: not listed
        self.assertNotIn("cross review", out)
        code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.final-review-cx reviewer codex/company-codex/sol:high → done", out)
        (self.card.parent.parent / "run.json").write_text(json.dumps({"cross": ["judgment"]}))
        _, out, _ = self.roster("review", str(self.card), "--final")  # dev-card levels only
        self.assertNotIn("cross review", out)

    def test_a_lead_whose_threat_model_asks_for_it_gets_a_cross_final_review_the_run_can_turn_off(self):
        self.cross_setup()
        self.lead_for_cross()
        self.card.write_text(self.card.read_text().replace("role: lead", "role: lead\ncross: [final]"))
        code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.final-review-cx reviewer codex/company-codex/sol:high → done", out)
        _, out, _ = self.roster("review", str(self.card))  # the lead asks for the final review alone
        self.assertNotIn("cross review", out)
        (self.card.parent.parent / "run.json").write_text(json.dumps({"cross": False}))  # the user said no
        _, out, _ = self.roster("review", str(self.card), "--final")
        self.assertNotIn("cross review", out)
        (self.card.parent.parent / "run.json").write_text(json.dumps({"review": "default"}))  # the user picked
        _, out, _ = self.roster("review", str(self.card), "--final")
        self.assertNotIn("cross review", out)
        (self.card.parent.parent / "run.json").unlink()
        _, out, _ = self.roster("review", str(self.card), "--final", "--profile", "default")
        self.assertNotIn("cross review", out)
        self.assertRegex(runner.compose_prompt("lead"), r"except\s+the `cross` a lead card sets or removes")  # rules agree

    def test_a_reviewer_rates_an_input_no_ordinary_user_gives_as_p2_unless_the_plan_names_it(self):
        # 2026-12-13: a final review ran ten rounds on hand-built path aliases the threat model never named
        prompt = " ".join(runner.compose_prompt("reviewer").split())
        self.assertIn("or whose input the threat model's user would not give in ordinary use", prompt)
        self.assertIn("A case the threat model or a decision of the plan names keeps its severity.", prompt)

    def test_an_advisor_rates_a_gap_a_worker_closes_the_obvious_way_as_p2(self):
        # 2026-12-13: one advisor rated a dozen wording gaps P1 a round while the other approved the same plan
        prompt = " ".join(runner.compose_prompt("advisor").split())
        self.assertIn("A gap a dev or tester would close the obvious way", prompt)
        self.assertIn("it is P1 when following the card as written builds, tests or proves the wrong thing", prompt)
        self.assertIn("against the lead's `threat model` as a reviewer does", prompt)

    def test_a_cross_reviewer_without_a_sandbox_is_skipped_while_a_tunnel_is_open(self):
        # an agy reviewer has no sandbox: roster will not start it beside a tunnel, and the main review decides
        self.cross_setup(run={"cross": True})
        refuse = lambda r: "not started: a tunnel is open" if r.engine == "codex" else None
        with mock.patch.object(runner, "tunnel_problem", refuse):
            code, out, err = self.roster("review", str(self.card), "--level", "judgment")
        self.assertEqual(code, 0, err)
        self.assertIn("# no cross review on cx: not started: a tunnel is open", out)

    def test_a_card_another_family_wrote_needs_no_extra_reviewer(self):
        self.cross_setup(writer="codex", run={"cross": True})  # the main reviewer, claude, is the other family
        _, out, _ = self.roster("review", str(self.card), "--level", "judgment")
        self.assertNotIn("cross review", out)

    def test_a_reviewer_also_asked_for_whose_engine_stopped_is_closed(self):
        # 2026-12-17: an `--also codex-sub` review cut off by a revoked login stayed `doing`; the next
        # rounds ran without it, and the run showed one card doing for good with no command to close it
        self.cross_setup()
        with mock.patch.dict(os.environ, {"FAKE_CODEX": "quota"}):
            code, out, err = self.roster("review", str(self.card), "--level", "judgment", "--also", "cx")
        self.assertEqual(code, 0, err)
        self.assertIn("# cx beside the review judgment (asked) did not run through (rate limit or quota); "
                      "the main one decides", out)
        self.assertEqual(card.read(self.card.with_name("T-1.review-cx.md"))[0]["status"], "failed")
        self.assertEqual(card.read(self.review_card)[0]["status"], "done")

    def test_a_cross_reviewer_out_of_quota_leaves_the_main_review_deciding(self):
        self.cross_setup(run={"cross": True})
        with mock.patch.dict(os.environ, {"FAKE_CODEX": "quota"}):
            code, out, err = self.roster("review", str(self.card), "--level", "judgment")
        self.assertEqual(code, 0, err)
        self.assertIn("cross review on cx did not run through (rate limit or quota); the main review decides", out)
        # closed, so the run does not wait on it as a card cut off
        cross = next(self.card.parent.glob("T-1.review-cx.md"))
        self.assertEqual(card.read(cross)[0]["status"], "failed")

    def test_a_cross_reviewer_a_guard_failed_is_an_error_not_a_quota_skip(self):
        # 2026-12-13: the skip read "rate limit or quota" anywhere in Blockers; a card a guard failed
        # after the stop is the reviewer's doing and must not pass as the main review deciding
        self.cross_setup(run={"cross": True})
        with mock.patch.dict(os.environ, {"FAKE_CODEX": "quota", "FAKE_CODEX_CUT": "1"}):
            code, out, _ = self.roster("review", str(self.card), "--level", "judgment")
        self.assertNotEqual(code, 0)
        self.assertNotIn("the main review decides", out)
        self.assertEqual(card.read(self.card.with_name("T-1.review-cx.md"))[0]["status"], "failed")

    def test_a_blocked_cross_reviewer_stays_blocked_and_fails_the_command(self):
        # (an outside review) a reviewer blocked on "can't run the integration tests offline" was
        # turned failed and skipped as if its engine had stopped
        self.cross_setup(run={"cross": True})
        with mock.patch.dict(os.environ, {"FAKE_CODEX": "blocked"}):
            code, out, _ = self.roster("review", str(self.card), "--level", "judgment")
        self.assertNotEqual(code, 0)
        self.assertNotIn("the main review decides", out)
        self.assertEqual(card.read(self.card.with_name("T-1.review-cx.md"))[0]["status"], "blocked")

    def test_a_reviewer_a_fallback_moved_to_the_other_family_counts_as_that_family(self):
        # the main reviewer fell back from claude to codex: codex reads the card already, none is added
        self.cross_setup(run={"cross": True})
        real = review.worked_by
        moved = lambda root, path, cid, roles=("dev", "tester"): (
            ("codex", {"claude"}) if path.name == "T-1.review.md" else real(root, path, cid, roles))
        with mock.patch.object(review, "worked_by", moved):
            code, out, err = self.roster("review", str(self.card), "--level", "judgment")
        self.assertEqual(code, 0, err)
        self.assertNotIn("cross review", out)
        _, out, _ = self.roster("review", str(self.card), "--level", "judgment")  # no fallback: added
        self.assertIn("(cross review: cx)", out)

    def test_no_cross_final_review_runs_when_the_main_one_did_not_finish(self):
        self.cross_setup(run={"cross": True})
        self.lead_for_cross()
        code, out, _ = self.roster("review", str(self.card), "--final", scenario="silent")
        self.assertNotEqual(code, 0)
        self.assertIn("# no cross review: the main final review did not finish", out)
        self.assertFalse(self.card.with_name("T-1.final-review-cx.md").exists())

    def test_the_cross_final_reviewer_follows_the_family_the_main_one_ended_on(self):
        # a quota stop moved the main final review from claude to codex: the other family is claude
        # again, which just ran out, so none is added; without the stop, claude is the cross reviewer
        self.cross_setup(run={"cross": True})
        self.lead_for_cross()
        with mock.patch.object(review, "worked_by", return_value=("codex", {"claude"})):
            code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        self.assertIn("# no cross review on default: claude was just cut off (quota, login or outage)", out)
        with mock.patch.object(review, "worked_by", return_value=("codex", set())):
            _, out, _ = self.roster("review", str(self.card), "--final")
        self.assertIn("T-1.final-review-default reviewer claude/", out)

    def test_who_worked_a_card_is_the_engine_its_last_run_ended_on(self):
        logs = self.card.parent.parent / "logs"
        logs.mkdir(exist_ok=True)
        log = "# roster run dev .roster/runs/r1/cards/T-1.md · claude/max/opus:high (profile x) · 2026-10-17T00:00:00Z\n"
        (logs / "T-1.log").write_text(log)
        self.assertEqual(review.worked_by(self.w.project, self.card, "T-1"), ("claude", set()))
        (logs / "T-1.log").write_text(log + "# fallback: claude/max/opus:high → agy/agy/neon:xhigh · reason: rate limit or quota\n")
        self.assertEqual(review.worked_by(self.w.project, self.card, "T-1"), ("agy", {"claude"}))
        self.assertEqual(review.worked_by(self.w.project, self.card, "T-1", ("lead",)), (None, set()))

    def test_a_cross_profile_this_project_does_not_allow_is_skipped_with_a_note(self):
        self.cross_setup(run={"cross": True})
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["allow_providers"] = ["max"]
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        code, out, _ = self.roster("review", str(self.card), "--level", "judgment")
        self.assertEqual(code, 0)
        self.assertIn("# no cross review on cx: provider 'company-codex' is not in allow_providers", out)

    def with_a_second_profile(self, **extra):
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["profiles"] = {"second": {"extends": "default", "review": {
                                "plan": {"model": "opus", "effort": "xhigh"}, "pattern": {"model": "opus"},
                                "security": {"model": "sonnet", "effort": "max"}}},
                            "gw": {"extends": "default", "review": {"plan": {"provider": "company", "model": "opus"}}}}
        (self.w.project / ".roster.json").write_text(json.dumps({**data, **extra}))

    def lead_with_a_second_profile(self, **extra):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        self.with_a_second_profile(**extra)

    def worked(self):
        """When each review card's slow worker began and ended (a wall-clock bound on the whole review
        failed on a loaded machine)."""
        spans = [tuple(map(float, re.search(r"^worked: (\S+) (\S+)$", self.card.with_name(f"T-1.{n}.md").read_text(),
                                            re.M).groups())) for n in ("review", "review-second")]
        return [b for b, _ in spans], [e for _, e in spans]

    def test_more_advisors_critique_a_plan_side_by_side_each_in_its_own_card(self):
        self.lead_with_a_second_profile()
        code, out, err = self.roster("review", str(self.card), "--also", "second", scenario="review-slow")
        self.assertEqual(code, 0, err)
        began, ended = self.worked()
        self.assertLess(max(began), min(ended))  # they ran together: one began before the other ended
        self.assertIn("T-1.review advisor claude/max/fable:high → done · plan review (main)", out)
        self.assertIn("T-1.review-second advisor claude/max/opus:xhigh → done · plan review (second)", out)
        meta, body = card.read(self.card.with_name("T-1.review-second.md"))
        self.assertEqual((meta["id"], meta["role"], meta["status"]), ("T-1.review-second", "advisor", "done"))
        self.assertIn("D-1.md`", body)
        self.assertNotIn("T-1.review.md`", body)  # neither reads the other's verdict
        self.assertIn("do not read the other\n  `T-1.review*.md` cards", body)
        self.assertEqual(card.read(self.review_card)[0]["status"], "done")

    def test_a_dry_run_shows_every_advisor_and_writes_nothing(self):
        self.lead_with_a_second_profile()
        code, out, _ = self.roster("review", str(self.card), "--also", "second", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("advisor → claude/max/fable:high (profile default)", out)
        self.assertIn("advisor → claude/max/opus:xhigh (profile second)", out)
        self.assertEqual(sorted(p.name for p in self.card.parent.glob("*-review*")), [])

    def test_more_reviewers_review_a_change_one_after_another_each_in_its_own_card(self):
        self.with_a_second_profile()
        self.card.write_text(self.card.read_text().replace("owns:", "tags: [security]\nowns:"))
        code, out, err = self.roster("review", str(self.card), "--also", "second", scenario="review-slow")
        self.assertEqual(code, 0, err)
        # in turn, so that their test runs do not share a test database at once: one ended before the other began
        began, ended = self.worked()
        self.assertLessEqual(min(ended), max(began))
        # each on its own profile's seat for the same level: here the security seat
        self.assertIn("T-1.review reviewer claude/max/opus:xhigh → done · review judgment (tag security) (main)", out)
        self.assertIn("T-1.review-second reviewer claude/max/sonnet:max → done · review judgment (tag security) "
                      "(second)", out)
        meta, body = card.read(self.card.with_name("T-1.review-second.md"))
        self.assertEqual((meta["id"], meta["role"], meta["tags"]), ("T-1.review-second", "reviewer", ["security"]))
        self.assertIn("- `src/`", body)
        self.assertIn("do not read the other\n  `T-1.review*.md` cards", body)
        self.assertEqual(card.read(self.review_card)[0]["status"], "done")

    def test_a_dry_run_shows_every_reviewer_and_writes_nothing(self):
        self.with_a_second_profile()
        code, out, _ = self.roster("review", str(self.card), "--also", "second", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("reviewer → claude/max/sonnet:medium (profile default)", out)  # the gate said pattern
        self.assertIn("reviewer → claude/max/opus:medium (profile second)", out)
        self.assertEqual(list(self.card.parent.glob("*-review*")), [])

    def test_an_extra_advisor_that_cannot_sit_here_is_refused_before_any_starts(self):
        self.lead_with_a_second_profile(allow_providers=["max"])
        for profile, why in (("gw", "provider 'company' is not in allow_providers"),
                             ("default", "the main advisor already sits on profile default"),
                             ("nope", "profile 'nope' not found")):
            with self.subTest(profile=profile):
                code, _, err = self.roster("review", str(self.card), "--also", profile)
                self.assertEqual(code, 2)
                self.assertIn(why, err)
                self.assertEqual(list(self.card.parent.glob("*-review*")), [])

    def run_with_two_cards(self):
        """T-1 becomes the lead; D-1 and D-2 are its cards, each reviewed already."""
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        for cid, owns in (("D-1", "src/"), ("D-2", "docs/")):
            (self.card.parent / f"{cid}.md").write_text(
                f"---\nid: {cid}\nrole: dev\nstatus: done\nowns:\n  - {owns}\n---\n")
            (self.card.parent / f"{cid}.review.md").write_text(
                f"---\nid: {cid}.review\nrole: reviewer\nstatus: done\nowns: []\n---\n")

    def test_the_final_review_reads_the_whole_run(self):
        self.run_with_two_cards()
        code, out, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1.final-review reviewer claude/max/opus:max → done · final review · reply ok", out)
        meta, body = card.read(self.card.with_name("T-1.final-review.md"))
        self.assertEqual((meta["id"], meta["role"], meta["owns"]), ("T-1.final-review", "reviewer", []))
        self.assertIn("- `src/`\n- `docs/`", body)  # every card's owns
        self.assertIn("D-1.md` (done)", body)
        self.assertNotIn("D-1.review.md", body)  # the reviews are not part of what it reads first
        self.assertIn("what falls between the cards", body)
        self.assertIn("form your own view first, without reading the cards' reviews", body)
        self.assertIn("Was each fixed problem fixed\n   everywhere it occurs", body)
        self.assertIn("Does each finding left unfixed (most often a P2)\n   carry the severity", body)
        # a second final review is a new round of the same card
        self.roster("review", str(self.card), "--final")
        self.assertEqual(card.read(self.card.with_name("T-1.final-review.md"))[0]["attempts"], "2")

    def test_the_final_review_waits_on_every_card_review(self):
        self.run_with_two_cards()
        (self.card.parent / "D-2.review.md").unlink()
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 2)
        self.assertIn("final review waits on the review of D-2 (judgment)", err)
        self.assertFalse(self.card.with_name("T-1.final-review.md").exists())
        d2 = self.card.parent / "D-2.md"
        d2.write_text(d2.read_text() + "## Goal\nA typo. Review: none\n")  # the lead's decision
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)

    def test_the_final_check_still_waiting_is_not_a_finding(self):
        self.run_with_two_cards()
        (self.card.parent / "C-1.md").write_text("---\nid: C-1\nrole: tester\nstatus: todo\nowns: []\n---\n")
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        body = card.read(self.card.with_name("T-1.final-review.md"))[1]
        self.assertIn("C-1.md` (todo, the final check: it runs after this review, not a finding)", body)
        self.assertIn("D-1.md` (done)", body)

    def test_a_run_can_leave_its_cards_reviews_to_the_final_review(self):
        self.run_with_two_cards()
        for cid in ("D-1", "D-2"):
            (self.card.parent / f"{cid}.review.md").unlink()
        d2 = self.card.parent / "D-2.md"
        d2.write_text(d2.read_text().replace("status: done", "tags: [security]\nstatus: done"))
        run_json = self.card.parent.parent / "run.json"
        run_json.write_text(json.dumps({"card_reviews": "security"}))
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 2)
        self.assertIn("final review waits on the review of D-2 (judgment)", err)  # D-1 is left to it
        run_json.write_text(json.dumps({"card_reviews": "none"}))
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        body = card.read(self.card.with_name("T-1.final-review.md"))[1]
        self.assertIn("D-1.md` (done, no review of its own)", body)
        self.assertIn("review each of them in full, as its own reviewer would", body)
        self.assertNotIn("Each card of this run was reviewed on its own", body)

    def test_a_run_that_merges_in_parts_gets_a_final_review_at_each_merge(self):
        self.run_with_two_cards()
        d2 = self.card.parent / "D-2.md"
        d2.write_text(d2.read_text().replace("status: done", "status: todo"))
        self.roster("review", str(self.card), "--final")
        final = self.card.with_name("T-1.final-review.md")
        self.assertNotIn("since the previous final review", final.read_text())
        d2.write_text(d2.read_text().replace("status: todo", "status: done"))
        (self.card.parent / "D-3.md").write_text("---\nid: D-3\nrole: dev\nstatus: done\nowns:\n  - web/\n---\n")
        (self.card.parent / "D-3.review.md").write_text("---\nid: D-3.review\nrole: reviewer\nstatus: done\nowns: []\n---\n")
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 0, err)
        meta, body = card.read(final)
        self.assertEqual(meta["attempts"], "2")
        self.assertIn("D-1.md` (done)\n", body)
        self.assertIn("D-2.md` (done, since the previous final review)", body)
        self.assertIn("D-3.md` (done, since the previous final review)", body)
        self.assertIn("- `web/`", body)  # a card added since is in scope
        self.assertIn("review those cards in full", body)
        self.assertEqual(card.section(body, "## Previous review"), "Verdict: approve")
        self.assertEqual(card.section(body, "## Result"), "Verdict: approve\n" + review.PLACEHOLDER)

    def test_the_final_review_is_told_what_runs_still_open_beside_it_own(self):
        self.run_with_two_cards()
        other = self.card.parent.parent.parent / "r2" / "cards"
        other.mkdir(parents=True)
        (other / "A-1.md").write_text("---\nid: A-1\nrole: dev\nstatus: done\nowns:\n  - docs/adr/0025.md\n---\n")
        (other / "A-2.md").write_text("---\nid: A-2\nrole: dev\nstatus: todo\nowns:\n  - lib/x/\n---\n")
        finished = self.card.parent.parent.parent / "r0" / "cards"
        finished.mkdir(parents=True)
        (finished / "F-1.md").write_text("---\nid: F-1\nrole: dev\nstatus: done\nowns:\n  - old/\n---\n")
        self.roster("review", str(self.card), "--final")
        _, body = card.read(self.card.with_name("T-1.final-review.md"))
        self.assertIn("- `docs/adr/0025.md` (run r2)\n- `lib/x/` (run r2)", body)
        self.assertNotIn("old/", body)

    def test_the_final_review_takes_a_lead_card_and_more_reviewers(self):
        code, _, err = self.roster("review", str(self.card), "--final")
        self.assertEqual(code, 2)
        self.assertIn("--final reviews the whole run; it takes the run's lead card", err)
        self.run_with_two_cards()
        self.with_a_second_profile()
        code, out, _ = self.roster("review", str(self.card), "--final", "--also", "second", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("# would write T-1.final-review-second.md (role reviewer, every card of the run)", out)
        self.assertEqual(list(self.card.parent.glob("*final-review*")), [])

    def test_review_cards_sort_after_their_card_and_old_runs_keep_their_names(self):
        self.roster("review", str(self.card))
        names = sorted(p.name for p in self.card.parent.glob("*.md"))
        self.assertEqual(names, ["T-1.md", "T-1.review.md"])  # "." sorts after the card, "-" before it
        old = self.card.parent.parent.parent / "r0" / "cards"  # a run named the old way
        old.mkdir(parents=True)
        (old / "A-1-review.md").write_text("---\nid: A-1-review\nrole: reviewer\nstatus: done\nowns: []\n---\n")
        dev = old / "B-1.md"
        dev.write_text(self.card.read_text().replace("id: T-1", "id: B-1"))
        self.roster("review", str(dev))
        self.assertTrue((old / "B-1-review.md").is_file())  # the run keeps one way of naming
        self.assertFalse((old / "B-1.review.md").exists())

    def test_a_security_plan_is_not_critiqued_by_fable(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead")
                             .replace("owns:", "tags: [security]\nowns:"))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("advisor → claude/max/opus:high", out.splitlines()[1])
        self.assertFalse(self.review_card.exists())


if __name__ == "__main__":
    unittest.main()
