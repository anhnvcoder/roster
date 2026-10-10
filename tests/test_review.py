import contextlib
import io
import json
import os
import unittest
from unittest import mock

from roster import card, cli, config, review
from tests.test_runner import CARD, RunnerBase

SEATS = {"judgment": {"engine": "claude", "provider": "max", "model": "opus", "effort": "high"},
         "pattern": {"engine": "claude", "provider": "max", "model": "sonnet", "effort": "medium"},
         "plan": {"engine": "claude", "provider": "max", "model": "fable", "effort": "high"},
         "security": {"engine": "claude", "provider": "max", "model": "opus", "effort": "xhigh"},
         "borderline": [0.35, 0.65]}


class LevelTest(unittest.TestCase):
    data = {"review": SEATS}

    def level(self, body="", **meta):
        return review.level_of(self.data, meta, body)

    def test_order_of_evidence(self):
        self.assertEqual(self.level(tags=["security"], review="pattern", review_p="0.02"),
                         ("judgment", "review judgment (tag security)"))
        self.assertEqual(self.level(review="pattern", review_p="0.02"), ("pattern", "review pattern (gate 0.02)"))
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
        self.review_card = self.card.with_name("T-1-review.md")

    def roster(self, *argv, scenario="review-ok"):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_writes_a_reviewer_card_and_runs_it_on_the_gate_seat(self):
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("T-1-review reviewer claude/max/sonnet:medium → done · review pattern (gate 0.02) · reply ok", out)
        meta, body = card.read(self.review_card)
        self.assertEqual((meta["role"], meta["owns"], meta["status"]), ("reviewer", [], "done"))
        self.assertIn("- `src/`", body)
        self.assertIn("T-1.md` (the dev card", body)

    def test_borderline_gate_gets_the_judgment_seat(self):
        self.card.write_text(self.card.read_text().replace("review_p: 0.02", "review_p: 0.49"))
        _, out, _ = self.roster("review", str(self.card))
        self.assertIn("claude/max/opus:high → done · review judgment (gate 0.49 is borderline)", out)

    def test_a_second_review_reuses_the_card(self):
        self.roster("review", str(self.card))
        self.roster("review", str(self.card))
        meta, body = card.read(self.review_card)
        self.assertEqual(meta["attempts"], "2")
        # the first verdict moved aside; this round wrote its own (opus55: it ended up in the DoD)
        self.assertEqual(card.section(body, "## Previous review"), "Verdict: approve")
        self.assertEqual(card.section(body, "## Result"), "Verdict: approve\n<!-- worker: at most 15 lines -->")
        self.assertNotIn("## Result", card.section(body, "## Definition of Done"))

    def test_review_follows_the_runs_profile(self):
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["profiles"] = {"cheap": {"extends": "default", "review": {"pattern": {"model": "opus"}}}}
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        (self.card.parent.parent / "run.json").write_text(json.dumps({"profile": "cheap"}))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("→ claude/max/opus:medium (profile cheap)", out)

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

    def test_dry_run_leaves_nothing_behind(self):
        code, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("# would write T-1-review.md", out)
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

    def test_the_advisor_critiques_a_lead_plan_on_the_plan_seat(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        (self.card.parent / "D-1.md").write_text("---\nid: D-1\nrole: dev\nstatus: todo\nowns: []\n---\n")
        code, out, err = self.roster("review", str(self.card))
        self.assertEqual(code, 0, err)
        self.assertIn("T-1-review advisor claude/max/fable:high → done · plan review · reply ok", out)
        meta, body = card.read(self.review_card)
        self.assertEqual(meta["role"], "advisor")
        self.assertIn("D-1.md`", body)

    def test_a_security_plan_is_not_critiqued_by_fable(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead")
                             .replace("owns:", "tags: [security]\nowns:"))
        _, out, _ = self.roster("review", str(self.card), "--dry-run")
        self.assertIn("advisor → claude/max/opus:high", out.splitlines()[1])
        self.assertFalse(self.review_card.exists())


if __name__ == "__main__":
    unittest.main()
