import contextlib
import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from roster import card, cli, config, gate
from tests.test_runner import RunnerBase


class FakeDecisions(BaseHTTPRequestHandler):
    """POST /decisions: answers the gate's yes/no question with `p`, remembering each state."""
    p = 0.02
    states: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeDecisions.states.append(body["state"])
        data = json.dumps({"answers": {"answer": {"type": "noul", "noul": FakeDecisions.p}},
                           "model": body["model"], "usage": {"input_tokens": 300, "output_tokens": 20}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class GateTest(RunnerBase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeDecisions)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        super().setUp()
        FakeDecisions.states.clear()
        FakeDecisions.p = 0.02
        self.settings = {
            "providers": {"decide": {"api": "decisions", "base_url": f"http://127.0.0.1:{self.server.server_address[1]}",
                                     "key_env": "OR_KEY", "models": {"jev": "typesafe/jev-x"}}},
            "gate": {"model": "jev", "question": "Does it touch auth?", "threshold": 0.5}}
        self.write_settings()
        env = mock.patch.dict(os.environ, {"OR_KEY": "or-secret"})
        env.start()
        self.addCleanup(env.stop)

    def write_settings(self, **extra):
        (self.w.project / ".roster.json").write_text(json.dumps({**self.settings, **extra}))

    def test_a_low_risk_change_gets_a_pattern_review(self):
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertTrue(out.rstrip().endswith("· review pattern (jev 0.02)"), out)
        self.assertEqual((self.meta()["review"], self.meta()["review_p"]), ("pattern", "0.02"))
        self.assertIn("-original\n+changed", FakeDecisions.states[0])

    def test_a_risky_change_gets_a_judgment_review(self):
        FakeDecisions.p = 0.97
        _, out, _ = self.run_card("done")
        self.assertIn("review judgment (jev 0.97)", out)
        self.assertEqual(self.meta()["review"], "judgment")

    def test_new_untracked_files_are_part_of_the_diff(self):
        (self.w.project / "src" / "new.py").write_text("def login(): ...\n")
        self.run_card("done")
        self.assertIn("new file: src/new.py\ndef login(): ...", FakeDecisions.states[0])

    def test_client_project_that_does_not_allow_the_provider_keeps_the_leads_decision(self):
        self.write_settings(allow_providers=["max"])
        _, out, _ = self.run_card("done")
        self.assertIn("gate skipped: provider 'decide' is not in allow_providers", out)
        self.assertNotIn("review", self.meta())
        self.assertEqual(FakeDecisions.states, [])

    def test_missing_key_skips_the_gate(self):
        with mock.patch.dict(os.environ):
            del os.environ["OR_KEY"]
            _, out, _ = self.run_card("done")
        self.assertIn("gate skipped: $OR_KEY is not set", out)

    def test_only_a_finished_dev_card_is_gated(self):
        _, out, _ = self.run_card("silent")
        self.assertNotIn("gate", out)
        self.assertEqual(FakeDecisions.states, [])

    def test_gate_command_and_no_change(self):
        cfg = config.load(self.w.project)
        self.assertEqual(gate.gate(cfg, self.card), "gate: no change under owns")
        (self.w.project / "src" / "a.py").write_text("edited by hand\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["gate", str(self.card)]), 0)
        self.assertEqual(out.getvalue(), "review pattern (jev 0.02)\n")
        self.assertEqual(card.read(self.card)[0]["review"], "pattern")

    def test_no_gate_in_config_means_no_gate(self):
        (self.w.project / ".roster.json").write_text("{}")
        _, out, _ = self.run_card("done")
        self.assertNotIn("gate", out)


if __name__ == "__main__":
    unittest.main()
