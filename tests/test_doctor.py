import json
import os
import subprocess
import unittest
from unittest import mock

from roster import config, doctor, http_call, runner
from tests.test_config import World


def fake_run(argv, env=None):
    if argv[:3] == ["claude", "auth", "status"]:
        method = "api_key" if env is None or "ANTHROPIC_API_KEY" in env else "claude.ai"
        return 0, json.dumps({"authMethod": method, "subscriptionType": "max"})
    if argv[:3] == ["pi", "auth", "check"]:
        return 0, "ready"
    return 0, f"{argv[0]} 1.0"


CLAUDE_402 = json.dumps({"type": "result", "is_error": True, "api_error_status": 402, "result":
                         'API Error: 402 {"detail":"{\\n  \\"error\\": {\\n    \\"message\\": \\"Payment Required\\",'
                         '\\n    \\"code\\": \\"deactivated_workspace\\"\\n  }\\n}"}'})
CODEX_402 = "\n".join(json.dumps(e) for e in [
    {"type": "error", "message": 'Reconnecting... 1/5 (unexpected status 402 Payment Required: {"detail":"x"})'},
    {"type": "turn.failed", "error": {"message": 'unexpected status 402 Payment Required: {"detail":"{\\n  '
                                                '\\"error\\": {\\"code\\": \\"deactivated_workspace\\"}}"}'}}])


class ErrorTextTest(unittest.TestCase):
    def test_short_error_from_real_gateway_output(self):
        self.assertEqual(doctor._error_text(CLAUDE_402), "402 · deactivated_workspace")
        self.assertEqual(doctor._error_text(CODEX_402), "402 Payment Required · deactivated_workspace")
        self.assertEqual(doctor._error_text("Error: something odd"), "Error: something odd")


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        for patch in (mock.patch.object(doctor, "_run", fake_run),
                      mock.patch.object(doctor.update, "behind", lambda: 0),  # never the network
                      mock.patch.object(doctor.shutil, "which", lambda name: f"/bin/{name}"),
                      mock.patch.object(http_call, "list_models",
                                        lambda cfg, env: ["claude-opus-x", "gpt-sol"]),
                      mock.patch.object(http_call, "model_served",
                                        lambda cfg, env, model_id: model_id == "deepseek/v4"),
                      mock.patch.object(runner, "codex_login", lambda: "api key"),
                      mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "GW_KEY": "k", "OR_KEY": "k"})):
            patch.start()
            self.addCleanup(patch.stop)

    def doctor(self, profile=None):
        lines = []
        code = doctor.doctor(self.w.load(profile=profile), lines.append, verbose=True)
        return code, "\n".join(lines)

    def test_reports_login_keys_models_and_profile(self):
        code, text = self.doctor()
        self.assertEqual(code, 0, text)
        self.assertIn("✓ claude: claude.ai · subscription max", text)
        self.assertIn("! ANTHROPIC_API_KEY is set in this shell", text)
        self.assertIn("✓ model opus = claude-opus-x", text)
        self.assertIn("✗ not listed by the provider: model sonnet = claude-sonnet-x", text)
        self.assertIn("✗ model jev: no id yet", text)
        self.assertIn("✓ model deepseek = deepseek/v4 (served, not listed)", text)
        self.assertIn("✓ codex provider 'gw' declared", text)
        self.assertIn("✓ dev: claude/max/sonnet:medium", text)
        self.assertIn("Seats (profile default)\n  lead      claude/max/opus:high", text)
        self.assertNotIn("=k", text)

    def test_a_mix_names_its_parts_and_each_seat_its_own_engine(self):
        code, text = self.doctor({"plan": "fable", "work": "ext", "review": "default"})
        self.assertIn("Seats (profile fable+ext+default = plan fable · work ext · review default)", text)
        self.assertIn("  lead      claude/max/fable:high", text)
        self.assertIn("  dev       pi/", text)

    def test_reports_whether_the_review_gate_runs(self):
        _, text = self.doctor()
        self.assertIn("Review gate after dev cards: off", text)
        data = config.deep_merge(self.w.load().data, {"gate": {"model": "deepseek", "question": "q"}})
        lines = []
        doctor.doctor(config.Config(data, self.w.project, None), lines.append, verbose=True)
        self.assertIn("Review gate after dev cards: ✓ http/openrouter/deepseek (deepseek/v4)", lines)
        data["allow_providers"] = ["max"]
        lines = []
        doctor.doctor(config.Config(data, self.w.project, None), lines.append, verbose=True)
        self.assertTrue(any(l.startswith("Review gate after dev cards: skipped — provider 'openrouter'")
                            for l in lines))

    def test_a_decisions_model_that_lists_but_does_not_answer_is_marked(self):
        data = config.deep_merge(self.w.load().data, {
            "providers": {"dec": {"api": "decisions", "base_url": "https://dec.test/api", "key_env": "DEC_KEY",
                                  "models": {"jev": "t/jev"}}},
            "gate": {"model": "jev", "questions": {"auth": "q"}}, "staffing": {"model": "jev", "roles": ["dev"]}})
        calls = []

        def refuse(req, env, timeout=None):
            calls.append(req["url"])
            raise http_call.HttpError('https://dec.test/api/decisions answered 400: {"error":"cannot be relayed"}')
        lines = []
        with mock.patch.dict(os.environ, {"DEC_KEY": "k"}), mock.patch.object(http_call, "send", refuse), \
                mock.patch.object(http_call, "list_models", lambda p, env: ["t/jev"]):
            doctor.doctor(config.Config(data, self.w.project, None), lines.append)
        jev = next(l for l in lines if l.startswith("Jev"))
        self.assertIn('✗ gate: 400: {"error":"cannot be relayed"} (every card gets a judgment review)', jev)
        self.assertIn("✗ staffing: 400", jev)
        self.assertEqual(calls, ["https://dec.test/api/decisions"])  # one probe for the model both use

    def test_staffing_seats_the_project_does_not_allow_are_marked(self):
        data = config.deep_merge(self.w.load().data, {
            "allow_providers": ["openrouter"],
            "tiers": {"junior": {"engine": "claude", "provider": "max", "model": "sonnet"}},
            "staffing": {"model": "deepseek", "roles": ["dev"]}})
        lines = []
        doctor.doctor(config.Config(data, self.w.project, None), lines.append, verbose=True)
        line = next(l for l in lines if l.startswith("Staffing"))
        self.assertIn("Staffing for dev: ! deepseek picks a tier", line)
        self.assertIn("junior=claude/max/sonnet (not allowed: falls back to the role default)", line)

    def test_warns_that_pi_has_no_sandbox(self):
        _, text = self.doctor("ext")
        self.assertIn("✓ dev: pi/openrouter/deepseek", text)
        self.assertIn("! pi has no sandbox or permission system", text)

    def test_live_check_calls_every_step_and_says_why_one_fails(self):
        gateway_402 = CLAUDE_402
        seen = []

        def fake_live_run(argv, env, stdin, cwd):
            seen.append((argv[0], argv[argv.index("--model") + 1] if "--model" in argv else argv[argv.index("-m") + 1]))
            if env.get("ANTHROPIC_BASE_URL"):
                return 1, gateway_402
            return 0, json.dumps({"type": "result", "is_error": False, "result": "OK"})

        data = config.deep_merge(self.w.load().data, {"profiles": {"default": {"fallback": {
            "sonnet": ["claude/company/sonnet", "codex/company-codex/sol"]}}}})
        lines = []
        with mock.patch.object(doctor, "_live_run", fake_live_run):
            failures = doctor.live(config.Config(data, self.w.project, None), lines.append)
        text = "\n".join(lines)
        self.assertEqual(failures, 1)
        self.assertIn("✓ claude/max/opus answered", text)
        self.assertIn("✗ claude/company/sonnet: rate limit or quota — 402 · deactivated_workspace", text)
        self.assertIn("✓ codex/company-codex/sol answered", text)
        self.assertEqual(len(seen), 4)  # max opus, max sonnet, company sonnet, codex sol

    def test_live_check_covers_staffing_and_review_seats(self):
        seen = []

        def fake_live_run(argv, env, stdin, cwd):
            seen.append(argv[argv.index("--model") + 1])
            return 0, json.dumps({"type": "result", "is_error": False, "result": "OK"})

        data = config.deep_merge(self.w.load().data, {
            "tiers": {"junior": {"engine": "claude", "provider": "max", "model": "sonnet"},
                      "expert": {"engine": "claude", "provider": "max", "model": "fable"}},
            "staffing": {"roles": ["dev"]},
            "review": {"plan": {"engine": "claude", "provider": "max", "model": "fable"}}})
        with mock.patch.object(doctor, "_live_run", fake_live_run):
            doctor.live(config.Config(data, self.w.project, None), lambda line: None)
        self.assertIn("fable", seen)  # only a staffing seat and a review seat use fable here

    def test_shows_the_backups_and_marks_their_steps(self):
        data = config.deep_merge(self.w.load().data, {"profile": ["default", "company"]})
        lines = []
        doctor.doctor(config.Config(data, self.w.project, None), lines.append, verbose=True)
        text = "\n".join(lines)
        self.assertIn("Profile default, then company when it cannot work (global roster.json)", text)
        self.assertIn("fallback: claude/company/opus [company]", text)

    def test_an_agy_provider_needs_an_agy_login_like_claude_and_codex(self):
        data = config.deep_merge(self.w.load().data, {
            "providers": {"agy": {"api": "agy", "models": {"neon": "gemini-4-neon"}}},
            "profile": "g", "profiles": {"g": {"judgment": {"engine": "agy", "provider": "agy", "model": "neon"},
                                                "pattern": {"engine": "agy", "provider": "agy", "model": "neon"}}}})
        for left, login, provider in (({"5h": 87, "week": 96}, "✓ agy (Gemini 5h 87% · week 96% left)", "✓ agy login"),
                                      (None, "✗ agy: `agy usage` gives no quota", "✗ agy is not logged in")):
            with self.subTest(left=left), mock.patch.object(doctor.quota, "left", return_value=left):
                lines = []
                doctor.doctor(config.Config(data, self.w.project, None), lines.append)
                text = "\n".join(lines)
                self.assertIn(login, text)
                self.assertIn(provider, text)
                self.assertEqual("✓ ready" in text, left is not None)  # a missing login stops it, as for codex

    def test_a_codex_subscription_needs_a_chatgpt_login(self):
        data = config.deep_merge(self.w.load().data, {
            "providers": {"sub": {"api": "openai", "codex_provider": "openai", "models": {"sol": "gpt-sol"}}},
            "profile": "cx", "profiles": {"cx": {"judgment": {"engine": "codex", "provider": "sub", "model": "sol"},
                                                 "pattern": {"engine": "codex", "provider": "sub", "model": "sol"}}}})
        lines = []
        code = doctor.doctor(config.Config(data, self.w.project, None), lines.append, verbose=True)
        text = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("- codex: api key (not a ChatGPT subscription)", text)
        self.assertIn("sub · api openai\n    subscription login of engine codex", text)
        self.assertIn("✗ dev: codex/sub/sol — codex is logged in with an API key, not ChatGPT", text)

    def summary(self, profile=None):
        lines = []
        code = doctor.doctor(self.w.load(profile=profile), lines.append)
        return code, lines

    def test_the_summary_is_short_and_says_whether_it_is_ready(self):
        code, lines = self.summary()
        text = "\n".join(lines)
        self.assertEqual(code, 0, text)
        self.assertLessEqual(len(lines), 20)
        self.assertTrue(lines[0].startswith("roster doctor · profile default · "))
        self.assertIn("Tools     ✓ claude 1.0 · ✓ codex 1.0 · ✓ pi 1.0", text)
        self.assertIn("Logins    ✓ claude max · ANTHROPIC_* in shell, kept from workers", text)  # no codex login in use
        self.assertIn("  max            ✓ claude login", text)
        self.assertIn("  company        ✗ not served: sonnet", text)
        self.assertIn("Seats (profile default, on claude/max unless named)\n"
                      "  lead      opus high\n  dev       sonnet medium\n  reviewer  opus high", text)
        self.assertIn("✓ ready", text)
        self.assertNotIn("env -u", text)  # worker commands only with --verbose

    def test_the_summary_leaves_out_what_the_project_may_not_use(self):
        data = config.deep_merge(self.w.load().data, {
            "allow_providers": ["max", "sub"],
            "providers": {"sub": {"api": "openai", "codex_provider": "openai", "models": {"sol": "gpt-sol"}}}})
        lines = []
        doctor.doctor(config.Config(data, self.w.project, None), lines.append)
        text = "\n".join(lines)
        self.assertIn("Logins    ✓ claude max · ✗ codex api key, not ChatGPT", text)  # sub needs that login
        self.assertIn("  not allowed here: company, company-codex, openrouter", text)
        self.assertNotIn("  company ", text)

    def test_the_summary_lists_what_cannot_run(self):
        with mock.patch.dict(os.environ):
            del os.environ["GW_KEY"]
            code, lines = self.summary("company")
        text = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("  company        ✗ $GW_KEY not set", text)
        self.assertIn("✗ 1 problem:\n  $GW_KEY not set (lead, dev)", text)

    def test_roster_files_git_would_commit_are_a_problem(self):
        root = self.w.project
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        (root / ".roster.json").write_text("{}")
        code, lines = self.summary()
        self.assertEqual(code, 1)
        self.assertIn(f"  not ignored by git: .roster/, .roster.json, CLAUDE.local.md (add to {doctor.IGNORE_WHERE})", lines)
        (root / ".codex" / "agents").mkdir(parents=True)
        (root / ".codex" / "agents" / "roster-dev.toml").write_text("")  # Codex Desktop's copy of a role
        self.assertIn(".codex/agents/roster-*.toml", " ".join(self.summary()[1]))
        (root / ".git" / "info" / "exclude").write_text(".roster/\nCLAUDE.local.md\n.codex/agents/\n")
        subprocess.run(["git", "add", ".roster.json"], cwd=root, check=True)  # committed on purpose: fine
        code, lines = self.summary()
        self.assertEqual(code, 0, lines)
        self.assertIn("✓ ready", lines)

    def test_a_role_that_cannot_run_fails_the_check(self):
        with mock.patch.dict(os.environ):
            del os.environ["GW_KEY"]
            code, text = self.doctor("company")
        self.assertEqual(code, 1)
        self.assertIn("✗ dev: claude/company/sonnet — $GW_KEY not set", text)
        self.assertIn("✗ $GW_KEY is not set", text)


if __name__ == "__main__":
    unittest.main()
