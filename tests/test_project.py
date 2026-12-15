import contextlib
import io
import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from roster import card, cli, config, project
from tests.test_config import World


def tree(root: Path) -> dict[str, str]:
    """Every file and directory under root, with file contents, for before/after comparison."""
    out = {}
    for path in sorted(root.rglob("*")):
        rel = str(path.relative_to(root))
        out[rel] = path.read_text() if path.is_file() else "<dir>"
    return out


class ProjectTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.root = self.w.project
        patch = mock.patch.object(config, "GLOBAL_CONFIG", self.w.global_path)
        patch.start()
        self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)

    def roster(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_init_then_remove_leaves_the_project_as_it_was(self):
        (self.root / "CLAUDE.md").write_text("mine\n")
        (self.root / ".gitignore").write_text("node_modules/\n")
        before = tree(self.root)
        code, out, err = self.roster("init")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads((self.root / ".roster.json").read_text()),
                         {"allow_providers": ["max"]})  # the profile follows roster.json
        agents = sorted(p.name for p in (self.root / ".claude" / "agents").iterdir())
        self.assertEqual(agents, ["roster-dev.md", "roster-lead.md", "roster-reviewer.md"])
        self.assertEqual((self.root / "CLAUDE.md").read_text(), "mine\n")
        self.assertEqual((self.root / ".gitignore").read_text(), "node_modules/\n")
        self.assertIn("who works where (profile default;", out)
        self.assertIn("  lead      opus high\n  dev       sonnet medium\n  reviewer  opus high", out)
        self.assertNotIn("keep roster's files out of git", out)  # not a git repository
        self.assertIn("echo '@", out)
        self.assertIn("/session.md' >> CLAUDE.local.md", out)
        code, out, err = self.roster("remove")
        self.assertEqual(code, 0, err)
        self.assertEqual(tree(self.root), before)

    def test_next_steps_only_list_what_is_left(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / "CLAUDE.local.md").write_text("@~/tools/roster/session.md\n")
        _, out, _ = self.roster("init")
        self.assertIn("1. keep roster's files out of git: add `.roster/`, `.roster.json`, `CLAUDE.local.md`, "
                      "`.claude/agents/roster-*.md` to", out)
        self.assertNotIn("CLAUDE.local.md (allow", out)
        self.assertIn("2. check: roster doctor", out)
        (self.root / ".git" / "info" / "exclude").write_text(".roster/\n.roster.json\nCLAUDE.local.md\n.claude/\n")
        out = io.StringIO()
        project.next_steps(self.root, out=lambda line: out.write(line + "\n"))
        self.assertNotIn("keep roster's files out of git", out.getvalue())

    def test_a_project_without_claude_is_driven_from_codex(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / "AGENTS.md").write_text("mine\n")
        before = tree(self.root)
        (self.root / ".roster.json").write_text('{"allow_providers": ["company-codex"]}')
        code, out, err = self.roster("init")
        self.assertEqual(code, 0, err)
        override = (self.root / "AGENTS.override.md").read_text()
        self.assertIn("Read `AGENTS.md` in this folder", override)
        self.assertIn(str(config.ROOT / "session.md"), override)
        self.assertIn("add `.roster/`, `.roster.json`, `AGENTS.override.md` to", out)
        self.assertNotIn("CLAUDE.local.md", out)
        self.assertIn("open a new Codex session here with full access", out)
        (self.root / ".roster.json").unlink()  # yours: remove keeps it, so it goes by hand here
        code, out, err = self.roster("remove")
        self.assertEqual(code, 0, err)
        outside_git = lambda t: {k: v for k, v in t.items() if not k.startswith(".git")}
        self.assertEqual(outside_git(tree(self.root)), outside_git(before))

    def test_a_project_that_allows_agy_gets_a_rule_an_agy_session_loads(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        (self.root / ".roster.json").write_text(json.dumps(
            {"allow_providers": ["max", "gem"], "providers": {"gem": {"api": "agy", "models": {"neon": "g"}}}}))
        before = tree(self.root)
        code, out, err = self.roster("init")
        self.assertEqual(code, 0, err)
        rule = (self.root / ".agents" / "rules" / "roster.md").read_text()
        self.assertTrue(rule.startswith("---\ntrigger: always_on\n---\n"))  # agy drops a rule without one
        self.assertIn(str(config.ROOT / "session.md"), rule)
        self.assertIn("`.agents/rules/roster.md`", out)  # keep it out of git too
        self.roster("remove")
        self.assertEqual(tree(self.root), before)

    def test_init_writes_no_agy_rule_where_agy_is_not_allowed_nor_over_one_of_yours(self):
        self.roster("init")
        self.assertFalse((self.root / ".agents").exists())
        self.roster("remove")
        (self.root / ".roster.json").write_text(json.dumps(
            {"allow_providers": ["gem"], "providers": {"gem": {"api": "agy", "models": {"neon": "g"}}}}))
        (self.root / ".agents" / "rules").mkdir(parents=True)
        (self.root / ".agents" / "rules" / "roster.md").write_text("mine\n")
        self.roster("init")
        self.roster("remove")
        self.assertEqual((self.root / ".agents" / "rules" / "roster.md").read_text(), "mine\n")

    def test_init_keeps_an_override_of_yours_and_says_what_to_add(self):
        (self.root / ".roster.json").write_text('{"allow_providers": ["company-codex"]}')
        (self.root / "AGENTS.override.md").write_text("mine\n")
        _, out, _ = self.roster("init")
        self.assertEqual((self.root / "AGENTS.override.md").read_text(), "mine\n")
        self.assertIn("add to your AGENTS.override.md a line telling Codex to read", out)
        self.roster("remove")
        self.assertEqual((self.root / "AGENTS.override.md").read_text(), "mine\n")

    def test_init_says_when_jev_is_not_allowed(self):
        data = json.loads(self.w.global_path.read_text())
        data.update(gate={"model": "deepseek", "question": "q"})
        self.w.global_path.write_text(json.dumps(data))
        _, out, _ = self.roster("init")
        self.assertIn("note: staffing and the review gate (Jev) use openrouter", out)

    def test_remove_keeps_directories_that_existed_and_run_logs(self):
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text("{}")
        self.roster("init")
        logs = self.root / ".roster" / "runs" / "r1" / "logs"
        logs.mkdir(parents=True)
        (logs / "T-1.log").write_text("log")
        code, out, _ = self.roster("remove")
        self.assertEqual(code, 0)
        self.assertEqual((self.root / ".claude" / "settings.json").read_text(), "{}")
        self.assertFalse((self.root / ".claude" / "agents").exists())
        self.assertTrue((logs / "T-1.log").is_file())
        self.assertIn("kept .roster/ (not empty)", out)
        self.assertFalse((self.root / ".roster" / "manifest.json").exists())

    def test_generated_agent(self):
        self.roster("init")
        text = (self.root / ".claude" / "agents" / "roster-dev.md").read_text()
        meta, body = card.parse(text)
        self.assertEqual((meta["name"], meta["model"], meta["effort"]), ("roster-dev", "sonnet", "medium"))
        self.assertEqual(body.split("\n")[0], project.MARKER)
        self.assertIn("# Role: dev", body)
        self.assertIn("# Rules for every roster worker", body)

    def test_init_names_providers_only_fallback_would_use(self):
        data = json.loads(self.w.global_path.read_text())
        data["profiles"]["default"]["fallback"] = {"opus": ["claude/company/opus"]}
        self.w.global_path.write_text(json.dumps(data))
        code, out, _ = self.roster("init")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads((self.root / ".roster.json").read_text())["allow_providers"], ["max"])
        self.assertIn("note: fallback could also use company; add them to allow_providers", out)

    def test_init_with_profile_allows_exactly_the_providers_it_uses(self):
        code, out, _ = self.roster("init", "--profile", "company")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads((self.root / ".roster.json").read_text())["allow_providers"],
                         ["company", "company-codex"])
        # company runs claude through the gateway: no in-session agent can honour that provider
        self.assertFalse((self.root / ".claude" / "agents").exists())
        self.assertIn("dev: claude/company/sonnet — no in-session agent", out)

    def test_build_follows_the_profile_and_drops_stale_agents(self):
        self.roster("init")
        settings = json.loads((self.root / ".roster.json").read_text())
        settings.update(profile="ext", allow_providers=["max", "openrouter"])
        (self.root / ".roster.json").write_text(json.dumps(settings))
        code, out, _ = self.roster("build")
        self.assertEqual(code, 0)
        self.assertIn("removed .claude/agents/roster-dev.md", out)
        self.assertIn("dev: pi/openrouter/deepseek:medium — no in-session agent", out)
        self.assertTrue((self.root / ".claude" / "agents" / "roster-lead.md").is_file())
        self.roster("remove")
        self.assertFalse((self.root / ".claude").exists())

    def test_build_skips_roles_the_project_does_not_allow(self):
        self.roster("init")
        (self.root / ".roster.json").write_text('{"profile": "ext", "allow_providers": ["max"]}')
        _, out, _ = self.roster("build")
        self.assertIn("dev: skipped (provider 'openrouter' is not in allow_providers", out)

    def test_user_edited_file_without_marker_is_kept(self):
        self.roster("init")
        agent = self.root / ".claude" / "agents" / "roster-dev.md"
        agent.write_text("my own agent now\n")
        _, out, _ = self.roster("remove")
        self.assertIn("kept .claude/agents/roster-dev.md", out)
        self.assertEqual(agent.read_text(), "my own agent now\n")

    def test_build_and_remove_need_init(self):
        code, _, err = self.roster("build")
        self.assertEqual(code, 2)
        self.assertIn("run `roster init` first", err)
        code, _, err = self.roster("remove")
        self.assertEqual(code, 2)
        self.assertIn("nothing to remove", err)

    def test_existing_project_config_is_kept_and_not_removed(self):
        (self.root / ".roster.json").write_text('{"profile": "default"}')
        self.roster("init")
        self.roster("remove")
        self.assertEqual((self.root / ".roster.json").read_text(), '{"profile": "default"}')


if __name__ == "__main__":
    unittest.main()
