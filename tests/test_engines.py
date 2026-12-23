import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roster import cli, config, engines
from roster.config import ConfigError
from tests.test_config import World

CARD = Path(".roster/runs/r1/cards/T-1.md")
PROMPT_FILE = Path(".roster/runs/r1/prompts/T-1.md")
LAST = Path(".roster/runs/r1/logs/T-1.last.txt")


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.data = self.w.load().data

    def build(self, engine, provider, model, effort="high"):
        r = config.resolve(self.data, "dev", {"engine": engine, "provider": provider,
                                               "model": model, "effort": effort})
        return engines.build(r, project=Path("/proj"), card=CARD, prompt="ROLE PROMPT",
                             prompt_file=PROMPT_FILE, last_message=LAST)

    def test_claude_on_subscription_removes_every_api_credential(self):
        cmd = self.build("claude", "max", "sonnet", "medium")
        settings = cmd.argv[cmd.argv.index("--settings") + 1]
        self.assertEqual(cmd.argv, [
            "claude", "-p", "--model", "sonnet", "--max-turns", "500", "--effort", "medium",
            "--permission-mode", "bypassPermissions", "--settings", settings,
            "--output-format", "stream-json", "--verbose",
            "--append-system-prompt-file", str(PROMPT_FILE), f"Card: {CARD}"])
        self.assertEqual(cmd.env_unset, ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"])
        self.assertEqual({k: v for k, v in cmd.env_set.items() if k != "UV_CACHE_DIR"}, {})

    def test_claude_on_gateway_points_the_worker_at_it(self):
        cmd = self.build("claude", "company", "opus")
        self.assertIn("claude-opus-x", cmd.argv)
        self.assertEqual(cmd.env_unset, ["ANTHROPIC_API_KEY"])
        self.assertEqual({k: v for k, v in cmd.env_set.items() if k != "UV_CACHE_DIR"}, {"ANTHROPIC_BASE_URL": "https://gw/claude",
                                       "ANTHROPIC_AUTH_TOKEN": "$GW_KEY"})

    def settings_of(self, cmd):
        return json.loads(cmd.argv[cmd.argv.index("--settings") + 1])

    def test_claude_worker_is_sandboxed_and_cannot_touch_git_history(self):
        settings = self.settings_of(self.build("claude", "max", "sonnet"))
        self.assertEqual(settings["permissions"]["deny"], [
            "Bash(git commit *)", "Bash(git push *)", "Bash(git reset *)", "Bash(git rebase *)",
            "Bash(git add *)", "Bash(git stash *)", "Bash(git checkout *)", "Bash(git switch *)",
            "Bash(git restore *)", "Bash(git rm *)", "Bash(git clean *)",
            "Bash(pkill *)", "Bash(killall *)"])
        self.assertEqual(settings["claudeMdExcludes"], [str(config.ROOT / "session.md")])
        self.assertEqual(settings["sandbox"], {"enabled": True, "allowUnsandboxedCommands": False,
                                               "failIfUnavailable": True,
                                               "network": {"allowLocalBinding": True},
                                               "filesystem": {"allowWrite": [engines.uv_cache()]}})
        # uv's cache is the one path the settings open beside the project, by its real name
        cache = self.build("claude", "max", "sonnet").env_set["UV_CACHE_DIR"]
        self.assertEqual((cache, Path(cache).name), (os.path.realpath(cache), "roster-uv-cache"))
        self.assertIn(cache, settings["sandbox"]["filesystem"]["allowWrite"])

    def test_sandbox_can_be_turned_off_for_a_role_but_git_stays_denied(self):
        data = config.deep_merge(self.data, {"profiles": {"default": {"overrides": {"dev": {"sandbox": False}}}}})
        r = config.resolve(data, "dev")
        cmd = engines.build(r, project=Path("/proj"), card=CARD, prompt="", prompt_file=PROMPT_FILE,
                            last_message=LAST)
        self.assertNotIn("sandbox", self.settings_of(cmd))
        self.assertNotIn("UV_CACHE_DIR", cmd.env_set)
        self.assertIn("permissions", self.settings_of(cmd))
        self.assertTrue(config.resolve(data, "lead").sandbox)
        codex = config.resolve(data, "dev", {"engine": "codex", "provider": "company-codex", "model": "sol"})
        argv = engines.build(codex, project=Path("/proj"), card=CARD, prompt="", prompt_file=PROMPT_FILE,
                             last_message=LAST).argv
        self.assertNotIn("workspace-write", argv)

    def test_budget_belongs_to_the_provider(self):
        data = config.deep_merge(self.data, {"providers": {"company": {"max_budget_usd": 5}}})
        on_max = config.resolve(data, "lead")
        self.assertIsNone(on_max.max_budget_usd)
        on_gateway = config.resolve(data, "lead", {"provider": "company"})
        argv = engines.build(on_gateway, project=Path("/proj"), card=CARD, prompt="", prompt_file=PROMPT_FILE,
                             last_message=LAST).argv
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "5")
        hop = config.resolve(config.deep_merge(data, {"profiles": {"default": {"fallback": {
            "opus": ["claude/company/opus"]}}}}), "lead").fallbacks[0]
        self.assertEqual((hop.provider, hop.max_budget_usd), ("company", 5))

    def test_the_anthropic_api_takes_an_x_api_key(self):
        data = config.deep_merge(self.data, {"providers": {"direct": {
            "api": "anthropic", "base_url": "https://api.anthropic.com", "key_env": "DK", "auth": "x-api-key",
            "models": {"opus": "claude-opus-x"}}}})
        r = config.resolve(data, "lead", {"provider": "direct"})
        cmd = engines.build(r, project=Path("/proj"), card=CARD, prompt="", prompt_file=PROMPT_FILE, last_message=LAST)
        self.assertEqual({k: v for k, v in cmd.env_set.items() if k != "UV_CACHE_DIR"}, {"ANTHROPIC_BASE_URL": "https://api.anthropic.com", "ANTHROPIC_API_KEY": "$DK"})
        self.assertEqual(cmd.env_unset, ["ANTHROPIC_AUTH_TOKEN"])
        self.assertIn('ANTHROPIC_API_KEY="$DK"', engines.render(cmd))
        req = engines.build(config.resolve(data, "lead", {"engine": "http", "provider": "direct"}), project=Path("/proj"),
                            card=CARD, prompt="", prompt_file=PROMPT_FILE, last_message=LAST).request
        self.assertEqual(req["headers"]["x-api-key"], "$DK")
        self.assertNotIn("Authorization", req["headers"])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DK", None)
            self.assertEqual(engines.missing_keys(cmd), ["DK"])

    def test_claude_without_effort_passes_no_effort_flag(self):
        r = config.resolve(config.deep_merge(self.data, {"profile": "company"}), "dev")
        self.assertIsNone(r.effort)
        cmd = engines.build(r, project=Path("/proj"), card=CARD, prompt="", prompt_file=PROMPT_FILE,
                            last_message=LAST)
        self.assertNotIn("--effort", cmd.argv)

    def test_codex_selects_the_provider_and_reads_the_prompt_from_stdin(self):
        cmd = self.build("codex", "company-codex", "sol")
        self.assertEqual(cmd.argv, [
            "codex", "exec", "-C", "/proj", "--skip-git-repo-check", "-m", "gpt-sol",
            "-c", 'model_reasoning_effort="high"',
            "-s", "workspace-write", "-c", "sandbox_workspace_write.network_access=true",
            "-c", 'model_provider="gw"', "--json", "-o", str(LAST), "-"])
        self.assertEqual(cmd.stdin, f"ROLE PROMPT\n\nCard: {CARD}\n")
        self.assertEqual((cmd.env_set, cmd.env_unset), ({}, []))

    def test_codex_is_pointed_at_claude_md_when_the_project_has_no_agents_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            r = config.resolve(config.deep_merge(self.data, {"profile": "company"}), "reviewer")
            build = lambda: engines.build(r, project=project, card=CARD, prompt="ROLE PROMPT",
                                          prompt_file=PROMPT_FILE, last_message=LAST).stdin
            self.assertEqual(build(), f"ROLE PROMPT\n\nCard: {CARD}\n")  # neither file
            (project / "CLAUDE.md").write_text("rules\n")
            self.assertIn("keeps its rules in `CLAUDE.md`", build())
            self.assertTrue(build().endswith(f"AGENTS.md would.\n\nCard: {CARD}\n"))
            (project / "AGENTS.md").write_text("rules\n")  # codex reads this one itself
            self.assertEqual(build(), f"ROLE PROMPT\n\nCard: {CARD}\n")

    def test_pi(self):
        cmd = self.build("pi", "openrouter", "deepseek", "medium")
        self.assertEqual(cmd.argv, [
            "pi", "-p", "--no-session", "--no-approve", "--mode", "json",
            "--provider", "openrouter", "--model", "deepseek/v4", "--thinking", "medium",
            "--append-system-prompt", str(PROMPT_FILE), f"Card: {CARD}"])
        # a headless pi with the permission-modes extension would start read-only
        self.assertEqual(cmd.env_set.get("PI_PERMISSION_MODE"), "build")

    def test_http_openai(self):
        req = self.build("http", "openrouter", "deepseek").request
        self.assertEqual(req["url"], "https://or/api/chat/completions")
        self.assertEqual(req["headers"]["Authorization"], "Bearer $OR_KEY")
        self.assertEqual(req["body"]["model"], "deepseek/v4")
        self.assertEqual(req["body"]["messages"][0], {"role": "system", "content": "ROLE PROMPT"})
        self.assertEqual(req["body"]["reasoning_effort"], "high")

    def test_http_anthropic(self):
        req = self.build("http", "company", "opus").request
        self.assertEqual(req["url"], "https://gw/claude/v1/messages")
        self.assertEqual(req["headers"]["anthropic-version"], "2023-06-01")
        self.assertEqual(req["body"]["system"], "ROLE PROMPT")
        self.assertEqual(req["body"]["messages"], [{"role": "user", "content": f"Card: {CARD}"}])

    def test_child_env_fills_references_and_drops_unset_vars(self):
        env = {"ANTHROPIC_API_KEY": "api-key", "ANTHROPIC_BASE_URL": "https://other", "GW_KEY": "gw-secret"}
        with mock.patch.dict(os.environ, env):
            sub = engines.child_env(self.build("claude", "max", "opus"))
            self.assertFalse({"ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"} & set(sub))
            gw = engines.child_env(self.build("claude", "company", "opus"))
            self.assertNotIn("ANTHROPIC_API_KEY", gw)
            self.assertEqual(gw["ANTHROPIC_AUTH_TOKEN"], "gw-secret")
            self.assertEqual(gw["ANTHROPIC_BASE_URL"], "https://gw/claude")

    def test_missing_key_is_an_error_before_anything_starts(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GW_KEY", None)
            cmd = self.build("claude", "company", "opus")
            self.assertEqual(engines.missing_keys(cmd), ["GW_KEY"])
            with self.assertRaisesRegex(ConfigError, "GW_KEY is not set"):
                engines.child_env(cmd)

    def test_render_never_contains_a_secret(self):
        with mock.patch.dict(os.environ, {"GW_KEY": "topsecret-value", "OR_KEY": "topsecret-value"}):
            for args in (("claude", "company", "opus"), ("http", "openrouter", "deepseek"),
                         ("http", "company", "opus")):
                text = engines.render(self.build(*args))
                self.assertNotIn("topsecret-value", text)
        self.assertIn('ANTHROPIC_AUTH_TOKEN="$GW_KEY"', engines.render(self.build("claude", "company", "opus")))


class DryRunCliTest(unittest.TestCase):
    """`roster run --dry-run` end to end, against the test world's config."""

    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        cards = self.w.project / ".roster" / "runs" / "r1" / "cards"
        cards.mkdir(parents=True)
        for role in ("dev", "reviewer"):
            (cards / f"{role}.md").write_text(
                f"---\nid: T-{role}\nrole: {role}\nstatus: todo\nattempts: 0\nowns:\n  - src/\n---\n")
        patch = mock.patch.object(config, "GLOBAL_CONFIG", self.w.global_path)
        patch.start()
        self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(self.w.project)
        self.addCleanup(os.chdir, cwd)

    def roster(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_prints_the_command_and_changes_nothing(self):
        card = Path(".roster/runs/r1/cards/dev.md")
        before = card.read_text()
        code, out, _ = self.roster("run", "dev", str(card), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("# T-dev dev → claude/max/sonnet:medium (profile default) · log .roster/runs/r1/logs/T-dev.log", out)
        self.assertIn("claude -p --model sonnet", out)
        self.assertEqual(card.read_text(), before)
        self.assertFalse(Path(".roster/runs/r1/prompts").exists())

    def test_every_profile_and_role(self):
        expected = {("default", "dev"): "claude -p --model sonnet",
                    ("default", "reviewer"): "claude -p --model opus",
                    ("company", "dev"): "claude -p --model claude-sonnet-x",
                    ("company", "reviewer"): "codex exec -C",
                    ("ext", "dev"): "pi -p --no-session",
                    ("ext", "reviewer"): "claude -p --model opus"}
        for (profile, role), fragment in expected.items():
            with self.subTest(profile=profile, role=role):
                code, out, err = self.roster("run", role, f".roster/runs/r1/cards/{role}.md",
                                             "--profile", profile, "--dry-run")
                self.assertEqual(code, 0, err)
                self.assertIn(fragment, out)

    def test_http_is_shown_as_a_request(self):
        code, out, _ = self.roster("run", "dev", ".roster/runs/r1/cards/dev.md", "--engine", "http",
                                   "--provider", "openrouter", "--model", "deepseek", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("POST https://or/api/chat/completions", out)
        self.assertIn("use `roster ask`", out)

    def test_invalid_combination_exits_2_with_the_reason(self):
        code, out, err = self.roster("run", "dev", ".roster/runs/r1/cards/dev.md", "--engine", "claude",
                                     "--provider", "company-codex", "--model", "sol", "--dry-run")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("engine claude needs a provider with api=anthropic; 'company-codex' has api=openai", err)

    def test_allow_providers_refuses_run(self):
        Path(".roster.json").write_text('{"allow_providers": ["max"]}')
        code, _, err = self.roster("run", "dev", ".roster/runs/r1/cards/dev.md", "--profile", "ext", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("'openrouter' is not in allow_providers", err)

    def test_role_must_match_the_card(self):
        code, _, err = self.roster("run", "reviewer", ".roster/runs/r1/cards/dev.md", "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("is a 'dev' card, not 'reviewer'", err)


if __name__ == "__main__":
    unittest.main()
