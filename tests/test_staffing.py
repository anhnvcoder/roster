import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from roster import card, config, staffing
from roster.card import CardError
from tests.test_runner import RunnerBase


class FakeStaffing(BaseHTTPRequestHandler):
    """Picks a tier from words in the card: EXPERT → expert, MIGRATION → senior, else junior; with
    SPLIT in the card, junior when the tiers come in order and mid when they come reversed."""
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeStaffing.seen.append(body)
        state = body["state"]
        choice = "expert" if "EXPERT" in state else "senior" if "MIGRATION" in state else "junior"
        answers = {}
        for name in body["questions"]:
            pick = ("mid" if name == "tier_reversed" else "junior") if "SPLIT" in state else choice
            answers[name] = {"type": "choice", "choice": pick, "confidence": 0.6, "probabilities": {pick: 0.8}}
        data = json.dumps({"answers": answers,
                           "model": body["model"], "usage": {"input_tokens": 300, "output_tokens": 20}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class StaffingTest(RunnerBase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeStaffing)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        super().setUp()
        FakeStaffing.seen.clear()
        self.settings = {
            "providers": {"decide": {"api": "decisions", "base_url": f"http://127.0.0.1:{self.server.server_address[1]}",
                                     "key_env": "OR_KEY", "models": {"jev": "typesafe/jev-x"}}},
            "tiers": {"junior": {"engine": "claude", "provider": "max", "model": "sonnet", "effort": "low"},
                      "mid": {"engine": "claude", "provider": "max", "model": "sonnet", "effort": "medium"},
                      "senior": {"engine": "claude", "provider": "max", "model": "opus", "effort": "high"},
                      "expert": {"engine": "claude", "provider": "max", "model": "fable", "effort": "high"}},
            "staffing": {"model": "jev", "roles": ["dev"], "question": "Which level?",
                         "choices": {"junior": "small", "mid": "ordinary", "senior": "risky", "expert": "hard"},
                         "floor": {"security": "senior"}, "review_floor": {"judgment": "senior"}}}
        self.write_settings()
        env = mock.patch.dict(os.environ, {"OR_KEY": "k"})
        env.start()
        self.addCleanup(env.stop)

    def write_settings(self, **extra):
        (self.w.project / ".roster.json").write_text(json.dumps({**self.settings, **extra}))

    def card_with(self, text="", **fields):
        body = self.card.read_text()
        for key, value in fields.items():
            body = body.replace("owns:", f"{key}: {value}\nowns:")
        self.card.write_text(body + text)

    def pick(self, override=None):
        data = config.load(self.w.project).data
        meta, _ = card.read(self.card)
        return staffing.pick(data, "dev", meta, self.card.read_text(), override)

    def test_jev_picks_the_tier_and_the_card_runs_on_it(self):
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertIn("T-1 dev claude/max/sonnet:low → done · staffed junior (jev 0.80) · reply ok", out)
        self.assertEqual(card.read(self.card)[0]["staffing"], "staffed junior (jev 0.80)")
        question = FakeStaffing.seen[0]["questions"]["tier"]
        self.assertEqual((question["type"], list(question["criteria"])), ("choice", ["junior", "mid", "senior", "expert"]))
        self.assertIn("# T-1", FakeStaffing.seen[0]["state"])

    def test_the_tiers_are_asked_in_both_orders_and_the_higher_pick_wins(self):
        self.card_with("SPLIT")
        _, out, _ = self.run_card("done")
        self.assertIn("staffed mid (jev 0.80; junior in tier order, mid reversed)", out)
        questions = FakeStaffing.seen[0]["questions"]
        self.assertEqual(list(questions["tier"]["criteria"]), ["junior", "mid", "senior", "expert"])
        self.assertEqual(list(questions["tier_reversed"]["criteria"]), ["expert", "senior", "mid", "junior"])
        self.assertEqual(len(FakeStaffing.seen), 1)  # both orders in one call

    def test_a_tier_named_on_the_card_wins(self):
        self.card_with(tier="mid")
        self.assertEqual(self.pick(), ("mid", "tier mid (card)"))
        self.assertEqual(FakeStaffing.seen, [])
        self.card_with(tier="principal")
        with self.assertRaisesRegex(CardError, "tier 'principal' is not in tiers"):
            self.pick()

    def test_security_tag_raises_the_floor(self):
        self.card_with(tags="[security]")
        self.assertEqual(self.pick(), ("senior", "staffed junior (jev 0.80) → senior (tag security)"))

    def test_a_card_the_lead_marked_for_judgment_review_sits_at_least_senior(self):
        # the lead writes the line in the body; the frontmatter's `review:` is the gate's guess
        self.card_with("\nreview: judgment — the proof checker every later card relies on\n", review="pattern")
        self.assertEqual(self.pick(), ("senior", "staffed junior (jev 0.80) → senior (review judgment)"))
        self.card.write_text(self.card.read_text().replace("review: judgment", "review: pattern"))
        self.assertEqual(self.pick()[0], "junior")
        self.card.write_text(self.card.read_text().replace("review: pattern —", "review: judgment —")
                             .replace("review: pattern\n", "review: none\n", 1))
        self.assertEqual(self.pick()[0], "senior")

    def test_a_guarded_model_in_a_tier_is_still_guarded(self):
        self.card_with("EXPERT", tags="[security]")
        _, out, _ = self.run_card("done", "--dry-run")
        self.assertIn("# staffed expert (jev 0.80)", out)
        self.assertIn("claude/max/opus:high", out.splitlines()[0])  # fable is guarded for security cards

    def test_a_tier_the_project_cannot_use_falls_back_to_the_role_default(self):
        self.settings["tiers"]["junior"] = {"engine": "claude", "provider": "company", "model": "sonnet"}
        self.write_settings(allow_providers=["max", "decide"])
        _, out, _ = self.run_card("done", "--dry-run")
        self.assertIn("tier junior unavailable here", out)
        self.assertIn("→ claude/max/sonnet:medium", out.splitlines()[0])

    def test_explicit_flags_and_other_roles_skip_staffing(self):
        self.assertEqual(self.pick({"model": "opus"}), (None, ""))
        data = config.load(self.w.project).data
        self.assertEqual(staffing.pick(data, "reviewer", {}, "", None), (None, ""))
        self.assertEqual(FakeStaffing.seen, [])

    def test_without_jev_a_card_gets_the_middle_tier_its_floor_and_its_fix_rounds(self):
        # a user with only Claude Code: no Jev, yet a security card still sits at least senior and a
        # failed card still moves up a seat
        self.write_settings(allow_providers=["max"])
        self.assertEqual(self.pick()[0], "mid")
        self.assertIn("tier mid (no Jev: provider 'decide' is not in allow_providers", self.pick()[1])
        self.write_settings()
        with mock.patch.dict(os.environ):
            del os.environ["OR_KEY"]
            self.assertEqual(self.pick(), ("mid", "tier mid (no Jev: $OR_KEY is not set)"))
            self.card.write_text(self.card.read_text().replace("owns:", "tags: [security]\nowns:"))
            self.assertEqual(self.pick()[0], "senior")

    def test_fix_rounds_move_the_card_one_seat_up_each_time(self):
        code, out, _ = self.run_card("silent")
        self.assertIn("claude/max/sonnet:low → failed · staffed junior (jev 0.80)", out)
        self.assertEqual(card.read(self.card)[0]["tier_used"], "junior")
        code, out, _ = self.run_card("silent")
        self.assertIn("claude/max/sonnet:medium → failed · escalated junior → mid (fix round 1)", out)
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertIn("claude/max/opus:high → done · escalated mid → senior (fix round 2)", out)
        self.assertEqual(card.read(self.card)[0]["tier_used"], "senior")
        self.assertEqual(len(FakeStaffing.seen), 1)  # Jev picked once; the fix rounds did not ask again

    def test_a_tier_without_a_description_is_reached_only_by_escalation(self):
        tiers = self.settings["tiers"]
        self.settings["tiers"] = {"junior": tiers["junior"], "mid": tiers["mid"], "senior": tiers["senior"],
                                  "staff": {"engine": "claude", "provider": "max", "model": "opus", "effort": "xhigh"},
                                  "expert": tiers["expert"]}
        self.settings["staffing"]["choices"].pop("expert")
        self.settings["staffing"]["choices"]["staff"] = "long"
        self.write_settings()
        self.pick()
        self.assertEqual(list(FakeStaffing.seen[0]["questions"]["tier"]["criteria"]), ["junior", "mid", "senior", "staff"])
        self.card.write_text(self.card.read_text().replace("attempts: 0", "attempts: 1")
                             .replace("owns:", "tier_used: staff\nowns:"))
        self.assertEqual(self.pick(), ("expert", "escalated staff → expert (fix round 1)"))

    def test_an_escalation_to_a_seat_alike_says_so(self):
        # the agy profile seats staff and expert both on neon xhigh: round 2 got no stronger worker
        self.settings["tiers"]["expert"] = dict(self.settings["tiers"]["senior"])
        self.write_settings()
        self.card.write_text(self.card.read_text().replace("attempts: 0", "attempts: 2")
                             .replace("owns:", "tier_used: senior\nowns:"))
        self.assertEqual(self.pick(), ("expert", "escalated senior → expert (fix round 2; the same seat as before)"))

    def test_the_top_seat_stays_the_top(self):
        self.card.write_text(self.card.read_text().replace("attempts: 0", "attempts: 1")
                             .replace("owns:", "tier_used: expert\nowns:"))
        self.assertEqual(self.pick(), ("expert", "tier expert, already the top (fix round 1)"))

    def test_a_tier_named_on_the_card_is_not_escalated(self):
        self.card.write_text(self.card.read_text().replace("attempts: 0", "attempts: 1")
                             .replace("owns:", "tier: mid\ntier_used: mid\nowns:"))
        self.assertEqual(self.pick(), ("mid", "tier mid (card)"))

    def test_an_unusable_seat_is_not_remembered(self):
        self.settings["tiers"]["junior"] = {"engine": "claude", "provider": "company", "model": "sonnet"}
        self.write_settings(allow_providers=["max", "decide"])
        self.run_card("silent")
        self.assertNotIn("tier_used", card.read(self.card)[0])
        self.run_card("silent")
        self.assertEqual(len(FakeStaffing.seen), 2)  # nothing to escalate from, so Jev picks again

    def test_a_profile_can_describe_the_seats_its_own_way(self):
        # a run can try other seat descriptions: run.json names a profile that holds its own
        self.settings["profiles"] = {"lean": {"extends": "default", "staffing": {"choices": {"senior": "narrow"}}}}
        self.write_settings()
        (self.card.parent.parent / "run.json").write_text(json.dumps({"profile": "lean"}))
        self.run_card("done")
        criteria = FakeStaffing.seen[0]["questions"]["tier"]["criteria"]
        self.assertEqual(criteria, {"junior": "small", "mid": "ordinary", "senior": "narrow", "expert": "hard"})

    def test_a_profile_without_tiers_is_not_staffed(self):
        del self.settings["tiers"]
        self.write_settings()
        code, out, _ = self.run_card("done")
        self.assertIn("T-1 dev claude/max/sonnet:medium → done · reply ok", out)
        self.assertEqual(FakeStaffing.seen, [])

    def test_a_card_back_from_blocked_keeps_its_seat(self):
        self.run_card("blocked")
        FakeStaffing.seen.clear()
        _, out, _ = self.run_card("done")
        self.assertIn("claude/max/sonnet:low → done · tier junior again (the last run stopped blocked)", out)
        self.assertEqual(FakeStaffing.seen, [])
        self.assertEqual(card.read(self.card)[0]["attempts"], "1")

    def test_a_finished_card_checked_again_keeps_its_seat_unless_a_review_asked_for_changes(self):
        self.run_card("done")
        _, out, _ = self.run_card("done")  # code elsewhere changed: the card is only checked again
        self.assertIn("claude/max/sonnet:low → done · tier junior again (a finished card checked again)", out)
        self.assertEqual(card.read(self.card)[0]["tier_used"], "junior")
        # nobody found it wrong: like a run that stopped blocked, it is not a fix round
        self.assertEqual(card.read(self.card)[0]["attempts"], "1")
        self.card.with_name("T-1-review.md").write_text(
            "---\nid: T-1-review\nrole: reviewer\nstatus: done\nupdated: 2099-01-02T00:00:00Z\nattempts: 1\n"
            "owns: []\n---\n## Result\nVerdict: changes-requested\nP1 x\n")
        _, out, _ = self.run_card("done")
        self.assertIn("escalated junior → mid (fix round 1)", out)
        self.assertEqual(card.read(self.card)[0]["attempts"], "2")

    def test_a_run_cut_off_from_outside_is_not_a_fix_round(self):
        self.card.write_text(self.card.read_text().replace("status: todo", "status: doing")
                             .replace("attempts: 0", "attempts: 2").replace("owns:", "tier_used: mid\nowns:"))
        _, out, _ = self.run_card("done")
        self.assertIn("tier mid again (the last run was cut off)", out)
        self.assertEqual(card.read(self.card)[0]["attempts"], "2")

    def test_a_fix_round_that_stopped_blocked_keeps_its_escalated_seat(self):
        self.run_card("done")
        self.card.with_name("T-1-review.md").write_text(
            "---\nid: T-1-review\nrole: reviewer\nstatus: done\nupdated: 2099-01-02T00:00:00Z\nattempts: 1\n"
            "owns: []\n---\n## Result\nVerdict: changes-requested\nP1 x\n")
        _, out, _ = self.run_card("blocked")
        self.assertIn("escalated junior → mid (fix round 1)", out)
        review = self.card.with_name("T-1-review.md")  # dated in the future above: now older than the run
        review.write_text(review.read_text().replace("2099-01-02", "2000-01-02"))
        _, out, _ = self.run_card("done")  # the question answered: the same fix round, the same seat
        self.assertIn("tier mid again (the last run stopped blocked)", out)
        self.assertEqual(card.read(self.card)[0]["attempts"], "2")

    def test_a_review_after_a_run_that_waits_on_ci_moves_the_card_up(self):
        self.run_card("waiting")
        self.card.with_name("T-1-review.md").write_text(
            "---\nid: T-1-review\nrole: reviewer\nstatus: done\nupdated: 2099-01-02T00:00:00Z\nattempts: 1\n"
            "owns: []\n---\n## Result\nVerdict: changes-requested\nP1 x\n")
        _, out, _ = self.run_card("waiting")
        self.assertIn("escalated junior → mid (fix round 1) · review findings added (fix round 1)", out)
        self.assertEqual(card.read(self.card)[0]["attempts"], "2")

    def test_no_staffing_in_config_changes_nothing(self):
        (self.w.project / ".roster.json").write_text("{}")
        code, out, _ = self.run_card("done")
        self.assertIn("T-1 dev claude/max/sonnet:medium → done · reply ok", out)
        self.assertNotIn("staffing", card.read(self.card)[0])


if __name__ == "__main__":
    unittest.main()


class StaffingEvalTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from roster import evals
        server = HTTPServer(("127.0.0.1", 0), FakeStaffing)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "staffing" / "cards").mkdir(parents=True)
        cards = {"typo": ("fix a typo", "junior"), "migrate": ("MIGRATION of users", "senior"),
                 "hidden": ("quietly risky change", "senior"), "big": ("EXPERT work", "mid")}
        for name, (text, _) in cards.items():
            (base / "staffing" / "cards" / f"{name}.md").write_text(text)
        (base / "staffing" / "labels.json").write_text(json.dumps({n: t for n, (_, t) in cards.items()}))
        (base / "roster.json").write_text(json.dumps({
            "providers": {"decide": {"api": "decisions", "base_url": f"http://127.0.0.1:{server.server_address[1]}",
                                     "key_env": "OR_KEY", "models": {"jev": "typesafe/jev-x"}}},
            "tiers": {t: {} for t in ("junior", "mid", "senior", "expert")},
            "staffing": {"model": "jev", "roles": ["dev"], "question": "q",
                         "choices": {t: t for t in ("junior", "mid", "senior", "expert")}}}))
        for patch in (mock.patch.object(evals, "STAFFING_DIR", base / "staffing"),
                      mock.patch.object(evals, "RESULTS_ROOT", base / "results"),
                      mock.patch.object(config, "GLOBAL_CONFIG", base / "roster.json"),
                      mock.patch.dict(os.environ, {"OR_KEY": "k"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.evals, self.base = evals, base

    def test_scores_picks_against_labels(self):
        lines = []
        self.assertEqual(self.evals.eval_staffing(out=lines.append), 0)
        text = "\n".join(lines)
        self.assertIn("✓        junior  → junior  0.80 typo", text)
        self.assertIn("✗ under  senior  → junior  0.80 hidden", text)
        self.assertIn("~ over   mid     → expert  0.80 big", text)
        self.assertIn("exact 2/4 · within one tier 2/4 · under-staffed 1 (hidden) · over-staffed 1", text)
        saved = json.loads(next((self.base / "results" / "staffing" / "results").glob("*-jev.json")).read_text())
        self.assertEqual(saved[0]["under"], ["hidden"])
