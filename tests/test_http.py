import contextlib
import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from roster import cli, config
from tests.test_config import World


# the 200 example of POST /api/alpha/decisions in OpenRouter's OpenAPI spec
DECISION_RESPONSE = {
    "answers": {
        "is_bug": {"noul": 0.96, "type": "noul"},
        "team": {"choice": "payments", "confidence": 0.75, "type": "choice",
                 "probabilities": {"account": 0, "frontend": 0.16, "payments": 0.84}},
        "urgency": {"confidence": 0.99, "score": 1.99, "type": "score",
                    "legend": {"0": "Can wait for the next release", "1": "Should be fixed this week",
                               "2": "Blocking revenue right now"},
                    "probabilities": {"0": 0, "1": 0.01, "2": 0.99}}},
    "id": "gen-dec-1", "model": "typesafe/jev-1.13-20260917", "provider": "TypeSafe",
    "usage": {"cost": 0.000019992, "input_tokens": 476, "output_tokens": 70}}


class FakeProvider(BaseHTTPRequestHandler):
    """Answers like OpenAI chat completions and Anthropic messages; remembers each request."""
    seen: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeProvider.seen.append({"path": self.path, "headers": dict(self.headers), "body": body})
        if body["model"] == "broken":
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b'{"error": "rate limited"}')
            return
        if self.path.endswith("/decisions"):
            resp = DECISION_RESPONSE
        elif self.path.endswith("/v1/messages"):
            resp = {"content": [{"type": "text", "text": "claude says hi"}],
                    "usage": {"input_tokens": 7, "output_tokens": 3}}
        else:
            resp = {"choices": [{"message": {"content": "yes"}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 1, "cost": 0.0001}}
        data = json.dumps(resp).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class AskTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeProvider)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeProvider.seen.clear()
        self.w = World({"providers": {
            "openrouter": {"base_url": f"{self.base}/api/v1", "models": {"broken": "broken"}},
            "company": {"base_url": f"{self.base}/claude"},
            "decide": {"api": "decisions", "base_url": f"{self.base}/api/alpha", "key_env": "OR_KEY",
                       "models": {"jev": "typesafe/jev-x"}}}})
        self.addCleanup(self.w.close)
        for patch in (mock.patch.object(config, "GLOBAL_CONFIG", self.w.global_path),
                      mock.patch.dict(os.environ, {"OR_KEY": "or-secret", "GW_KEY": "gw-secret"})):
            patch.start()
            self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(self.w.project)
        self.addCleanup(os.chdir, cwd)

    def ask(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        fake_stdin = io.StringIO(stdin)
        fake_stdin.isatty = lambda: not stdin
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch("sys.stdin", fake_stdin):
            code = cli.main(["ask", *argv])
        return code, out.getvalue(), err.getvalue()

    def test_openai_api_with_stdin_appended(self):
        code, out, err = self.ask("deepseek", "Does this diff touch auth?", "--effort", "low",
                                  stdin="--- a/login.py\n+++ b/login.py\n")
        self.assertEqual((code, out), (0, "yes\n"), err)
        self.assertIn("# http/openrouter/deepseek:low", err)
        self.assertIn("12 in / 1 out tokens · $0.0001", err)
        req = FakeProvider.seen[0]
        self.assertEqual(req["path"], "/api/v1/chat/completions")
        self.assertEqual(req["headers"]["Authorization"], "Bearer or-secret")
        self.assertEqual(req["body"]["model"], "deepseek/v4")
        self.assertEqual(req["body"]["reasoning_effort"], "low")
        self.assertEqual(req["body"]["messages"], [{"role": "user", "content":
                         "Does this diff touch auth?\n\n--- a/login.py\n+++ b/login.py\n"}])

    def test_anthropic_api(self):
        code, out, _ = self.ask("opus", "hello")
        self.assertEqual((code, out), (0, "claude says hi\n"))
        req = FakeProvider.seen[0]
        self.assertEqual(req["path"], "/claude/v1/messages")
        self.assertEqual(req["headers"]["Authorization"], "Bearer gw-secret")
        self.assertEqual(req["headers"]["Anthropic-Version"], "2023-06-01")
        self.assertNotIn("system", req["body"])

    def test_json_prints_the_whole_response(self):
        code, out, _ = self.ask("deepseek", "x", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["choices"][0]["message"]["content"], "yes")

    def test_allow_providers_refuses_before_any_request(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"allow_providers": ["max", "company"]}))
        code, out, err = self.ask("deepseek", "x")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("'openrouter' is not in allow_providers", err)
        self.assertEqual(FakeProvider.seen, [])

    def test_missing_key_and_empty_prompt(self):
        with mock.patch.dict(os.environ):
            del os.environ["OR_KEY"]
            code, _, err = self.ask("deepseek", "x")
        self.assertEqual(code, 2)
        self.assertIn("OR_KEY is not set", err)
        code, _, err = self.ask("deepseek")
        self.assertEqual(code, 2)
        self.assertIn("nothing to ask", err)
        self.assertEqual(FakeProvider.seen, [])

    def test_decisions_yes_no_question_about_stdin(self):
        code, out, err = self.ask("jev", "Does this diff touch auth, infra or the database?",
                                  "--effort", "high", stdin="--- a/app/auth.py\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "is_bug: yes 0.96\n"
                              "team: payments (0.84)\n"
                              "urgency: 1.99 of 2 — Blocking revenue right now\n")
        self.assertIn("# note: effort is not sent for api=decisions", err)
        self.assertIn("476 in / 70 out tokens · $0.00002", err)
        req = FakeProvider.seen[0]
        self.assertEqual(req["path"], "/api/alpha/decisions")
        self.assertEqual(req["headers"]["Authorization"], "Bearer or-secret")
        self.assertEqual(req["body"], {"model": "typesafe/jev-x", "state": "--- a/app/auth.py\n",
                                       "questions": {"answer": {"type": "noul", "instructions":
                                                     "Does this diff touch auth, infra or the database?"}}})

    def test_decisions_with_typed_questions_from_a_file(self):
        questions = {"risk": {"type": "choice", "instructions": "Which area?",
                              "criteria": {"auth": "login", "none": "nothing sensitive"}}}
        path = self.w.project / "q.json"
        path.write_text(json.dumps(questions))
        code, _, err = self.ask("jev", "--questions", str(path), stdin="diff")
        self.assertEqual(code, 0, err)
        self.assertEqual(FakeProvider.seen[0]["body"]["questions"], questions)

    def test_decisions_need_state_and_a_question(self):
        code, _, err = self.ask("jev", "Is it risky?")
        self.assertEqual(code, 2)
        self.assertIn("pipe it in on stdin", err)
        code, _, err = self.ask("jev", stdin="diff")
        self.assertEqual(code, 2)
        self.assertIn("give a yes/no question", err)
        path = self.w.project / "q.json"
        path.write_text("{}")
        code, _, err = self.ask("deepseek", "x", "--questions", str(path))
        self.assertEqual(code, 2)
        self.assertIn("--questions is only for decisions models", err)
        self.assertEqual(FakeProvider.seen, [])

    def test_an_answer_that_times_out_is_an_http_error(self):
        from roster import http_call
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(http_call.HttpError):
                http_call.send({"url": "https://x", "headers": {}, "body": {}, "method": "POST"}, {}, timeout=1)

    def test_http_error_is_reported(self):
        code, _, err = self.ask("broken", "x")
        self.assertEqual(code, 1)
        self.assertIn("answered 429", err)
        self.assertIn("rate limited", err)


if __name__ == "__main__":
    unittest.main()
