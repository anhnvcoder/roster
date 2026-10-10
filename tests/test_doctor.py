import json
import os
import unittest
from unittest import mock

from roster import config, doctor, http_call
from tests.test_config import World


def fake_run(argv, env=None):
    if argv[:3] == ["claude", "auth", "status"]:
        method = "api_key" if env is None or "ANTHROPIC_API_KEY" in env else "claude.ai"
        return 0, json.dumps({"authMethod": method, "subscriptionType": "max"})
    if argv[:3] == ["pi", "auth", "check"]:
        return 0, "ready"
    return 0, f"{argv[0]} 1.0"


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        for patch in (mock.patch.object(doctor, "_run", fake_run),
                      mock.patch.object(doctor.shutil, "which", lambda name: f"/bin/{name}"),
                      mock.patch.object(http_call, "list_models",
                                        lambda cfg, env: ["claude-opus-x", "gpt-sol"]),
                      mock.patch.object(http_call, "model_served",
                                        lambda cfg, env, model_id: model_id == "deepseek/v4"),
                      mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "GW_KEY": "k", "OR_KEY": "k"})):
            patch.start()
            self.addCleanup(patch.stop)

    def doctor(self, profile=None):
        lines = []
        code = doctor.doctor(self.w.load(profile=profile), lines.append)
        return code, "\n".join(lines)

    def test_reports_login_keys_models_and_profile(self):
        code, text = self.doctor()
        self.assertEqual(code, 0, text)
        self.assertIn("✓ claude.ai · subscription max", text)
        self.assertIn("! ANTHROPIC_API_KEY is set in this shell", text)
        self.assertIn("✓ model opus = claude-opus-x", text)
        self.assertIn("✗ not listed by the provider: model sonnet = claude-sonnet-x", text)
        self.assertIn("✗ model jev: no id yet", text)
        self.assertIn("✓ model deepseek = deepseek/v4 (served, not listed)", text)
        self.assertIn("✓ codex provider 'gw' declared", text)
        self.assertIn("✓ dev: claude/max/sonnet:medium", text)
        self.assertNotIn("=k", text)

    def test_warns_that_pi_has_no_sandbox(self):
        _, text = self.doctor("ext")
        self.assertIn("✓ dev: pi/openrouter/deepseek", text)
        self.assertIn("! pi has no sandbox or permission system", text)

    def test_a_role_that_cannot_run_fails_the_check(self):
        with mock.patch.dict(os.environ):
            del os.environ["GW_KEY"]
            code, text = self.doctor("company")
        self.assertEqual(code, 1)
        self.assertIn("✗ dev: claude/company/sonnet — $GW_KEY not set", text)
        self.assertIn("✗ $GW_KEY is not set", text)


if __name__ == "__main__":
    unittest.main()
