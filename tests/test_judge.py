import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from roster import config, evals, judge


class FakeJudge(BaseHTTPRequestHandler):
    """Says yes (0.9) to a question when the state contains the question's name."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        answers = {q: {"type": "noul", "noul": 0.9 if q in body["state"] else 0.1} for q in body["questions"]}
        data = json.dumps({"answers": answers, "model": body["model"],
                           "usage": {"input_tokens": 100, "output_tokens": 10}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


SPEC = {"model": "jev", "questions": {"alpha": {"type": "noul", "instructions": "alpha?"},
                                      "beta": {"type": "noul", "instructions": "beta?"}}}

GRADER = '''DEFECTS = [("alpha", r"alpha", r"bad"), ("beta", r"beta", r"bad")]
'''


class JudgeTest(unittest.TestCase):
    def setUp(self):
        server = HTTPServer(("127.0.0.1", 0), FakeJudge)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.case = self.base / "evals" / "reviewer" / "toy"
        self.case.mkdir(parents=True)
        (self.case / "judge.json").write_text(json.dumps(SPEC))
        (self.case / "grade.py").write_text(GRADER)
        (self.base / "roster.json").write_text(json.dumps({"providers": {"decide": {
            "api": "decisions", "base_url": f"http://127.0.0.1:{server.server_address[1]}",
            "key_env": "OR_KEY", "models": {"jev": "typesafe/jev-x"}}}}))
        for patch in (mock.patch.object(config, "GLOBAL_CONFIG", self.base / "roster.json"),
                      mock.patch.object(evals, "EVALS_DIR", self.base / "evals"),
                      mock.patch.object(evals, "RESULTS_ROOT", self.base / "results"),
                      mock.patch.dict(os.environ, {"OR_KEY": "k"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.data = config.load(self.base).data

    def test_state_is_what_the_worker_wrote(self):
        text = "---\nid: x\n---\n## Goal\nalpha beta\n\n## Result\nfound alpha\n\n## Blockers / Questions\nnone\n"
        self.assertEqual(judge.state_of(text), "found alpha\n\nnone")

    def test_grade_scores_each_question(self):
        card_path = self.base / "card.md"
        card_path.write_text("---\nid: x\n---\n## Goal\nbeta is mentioned only here\n\n## Result\nalpha is wrong\n")
        result = judge.grade(self.data, self.case, card_path)
        self.assertEqual((result["score"], result["max"]), (1, 2))
        self.assertEqual(result["answers"], {"alpha": 0.9, "beta": 0.1})

    def test_grade_reports_when_the_judge_cannot_run(self):
        data = config.deep_merge(self.data, {"allow_providers": ["max"]})
        result = judge.grade(data, self.case, self.base / "missing.md")
        self.assertIn("not in allow_providers", result["error"])
        self.assertIsNone(judge.grade(self.data, self.base, self.base / "missing.md"))

    def test_eval_judge_compares_with_the_keyword_grader(self):
        (self.case / "judge-samples.json").write_text(json.dumps({
            "says-alpha-is-bad": {"expect": {"alpha": True, "beta": False}, "text": "alpha is bad"},
            "keyword-only": {"expect": {"alpha": False, "beta": False}, "text": "nothing bad here"}}))
        lines = []
        self.assertEqual(evals.eval_judge(out=lines.append), 0)
        text = "\n".join(lines)
        self.assertIn("judge eval · reviewer/toy · jev · 2 samples × 2 questions", text)
        self.assertIn("jev 4/4 right · regex 4/4 right", text)
        saved = json.loads(next((self.base / "results" / "judge" / "results").glob("*.json")).read_text())
        self.assertEqual(saved[0]["cases"]["reviewer/toy"]["total"], 4)


if __name__ == "__main__":
    unittest.main()
