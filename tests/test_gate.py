import contextlib
import io
import json
import os
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from roster import card, cli, config, events, gate, review
from tests.test_runner import RunnerBase, git


class FakeDecisions(BaseHTTPRequestHandler):
    """POST /decisions: answers each of the gate's yes/no questions with `p` (one number for all,
    one per question name, or a function of the state giving either), remembering each state; a
    state holding `fail_on` gets a 500."""
    p = 0.02
    fail_on = None
    fail_status = 500
    fail_times = None  # None: every call whose state holds `fail_on`; n: only the first n
    states: list = []
    asked: list = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeDecisions.states.append(body["state"])
        FakeDecisions.asked.append(list(body["questions"]))
        if FakeDecisions.fail_on and FakeDecisions.fail_on in body["state"] and FakeDecisions.fail_times != 0:
            if FakeDecisions.fail_times:
                FakeDecisions.fail_times -= 1
            self.send_response(FakeDecisions.fail_status)
            self.end_headers()
            return
        p = FakeDecisions.p(body["state"]) if callable(FakeDecisions.p) else FakeDecisions.p
        answers = {q: {"type": "noul", "noul": p.get(q, 0.01) if isinstance(p, dict) else p} for q in body["questions"]}
        data = json.dumps({"answers": answers,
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
        FakeDecisions.fail_on = None
        FakeDecisions.fail_status = 500
        FakeDecisions.fail_times = None
        pause = mock.patch.object(gate, "RETRY_PAUSE", 0)
        pause.start()
        self.addCleanup(pause.stop)
        self.settings = {
            "providers": {"decide": {"api": "decisions", "base_url": f"http://127.0.0.1:{self.server.server_address[1]}",
                                     "key_env": "OR_KEY", "models": {"jev": "typesafe/jev-x"}}},
            "gate": {"model": "jev", "questions": {"auth": "Does it touch auth?", "money": "Does it touch money?"}, "threshold": 0.5}}
        self.write_settings()
        env = mock.patch.dict(os.environ, {"OR_KEY": "or-secret"})
        env.start()
        self.addCleanup(env.stop)

    def write_settings(self, **extra):
        (self.w.project / ".roster.json").write_text(json.dumps({**self.settings, **extra}))

    def test_a_low_risk_change_gets_a_pattern_review(self):
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertTrue(out.rstrip().endswith("· review pattern (jev 0.02 money)"), out)
        self.assertEqual((self.meta()["review"], self.meta()["review_p"]), ("pattern", "0.02"))
        self.assertIn("-original\n+changed", FakeDecisions.states[0])

    def test_a_lite_run_asks_more_of_the_gate_before_a_judgment_review(self):
        FakeDecisions.p = {"auth": 0.6, "money": 0.1}
        (self.card.parent.parent / "run.json").write_text('{"lite": true}')
        self.write_settings(review={"borderline": [0.35, 0.65]})
        _, out, _ = self.run_card("done")
        self.assertIn("review pattern (jev 0.60 auth)", out)  # not "borderline: reviewed as judgment"
        self.assertNotIn("borderline", out)
        meta, body = card.read(self.card)
        self.assertEqual(review.level_of({"lite": True, "review": {"borderline": [0.35, 0.65]}}, meta, body)[0], "pattern")
        self.assertEqual(review.level_of({"review": {"borderline": [0.35, 0.65]}}, meta, body)[0], "judgment")

    def test_a_risky_change_gets_a_judgment_review(self):
        FakeDecisions.p = {"auth": 0.97, "money": 0.1}
        _, out, _ = self.run_card("done")
        self.assertIn("review judgment (jev 0.97 auth)", out)
        self.assertEqual(card.read(self.card)[0]["review_on"], "auth")
        [g] = [e for e in events.read() if e["kind"] == "gate"]  # every risk, not only the top one
        self.assertEqual((g["p"], g["on"], g["signals"]), (0.97, "auth", {"auth": 0.97, "money": 0.1}))
        self.assertNotIn("cut", g)
        self.assertEqual(self.meta()["review"], "judgment")

    def test_a_short_diff_goes_whole_in_one_call(self):
        (self.w.project / "src" / "logo.svg").write_text("<svg>logo</svg>\n")
        gate.gate(config.load(self.w.project), self.card)
        self.assertEqual(FakeDecisions.states, [gate.owned_diff(config.load(self.w.project).project_root, ["src/"])])
        self.assertIn("<svg>logo</svg>", FakeDecisions.states[0])  # a short diff leaves nothing out
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertNotIn("parts", g)
        self.assertNotIn("unread", g)

    @staticmethod
    def risky_if(text):
        """Jev that says auth only when the part it reads holds `text`."""
        return lambda state: {"auth": 0.95 if text in state else 0.02}

    def test_a_risk_at_the_end_of_a_long_diff_is_read(self):
        (self.w.project / "src" / "big.py").write_text("x = 1\n" * 20_000)  # 120,000 characters
        (self.w.project / "src" / "zz_login.py").write_text("def login(user, password): ...\n")
        FakeDecisions.p = self.risky_if("def login")
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertIn("review judgment (jev 0.95 auth, 3 parts)", note)
        self.assertTrue(all(len(s) <= gate.MAX_STATE_CHARS for s in FakeDecisions.states))
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertEqual((g["parts"], g["signals"]["auth"]), (3, 0.95))
        self.assertNotIn("unread", g)

    def test_many_files_go_whole_into_parts(self):
        for i in range(40):  # 40 files of about 3,000 characters: no file is split
            (self.w.project / "src" / f"m{i:02}.py").write_text(f"# module {i}\n" + "y = 2\n" * 500)
        gate.gate(config.load(self.w.project), self.card)
        self.assertEqual(len(FakeDecisions.states), 3)
        sent = "".join(FakeDecisions.states)
        for i in range(40):
            self.assertEqual(sent.count(f"# module {i}\n"), 1)
        self.assertTrue(all(s.startswith("diff --git ") or s.startswith("new file: ") for s in FakeDecisions.states))

    def test_a_very_large_file_is_read_in_pieces_that_name_it(self):
        (self.w.project / "src" / "huge.py").write_text("".join(f"v{i} = {i}\n" for i in range(6_000)))
        git(self.w.project, "add", ".")
        git(self.w.project, "commit", "-qm", "huge")
        lines = [f"v{i} = {i + 1}\n" for i in range(6_000)]  # one hunk of 12,000 lines, about 170,000 characters
        lines[-1] = "token = request.cookies['session']\n"
        (self.w.project / "src" / "huge.py").write_text("".join(lines))
        FakeDecisions.p = self.risky_if("request.cookies")
        self.assertIn("review judgment (jev 0.95 auth, 3 parts)", gate.gate(config.load(self.w.project), self.card))
        for state in FakeDecisions.states:
            self.assertTrue(state.startswith("diff --git a/src/huge.py b/src/huge.py\n"), state[:80])
            self.assertLessEqual(len(state), gate.MAX_STATE_CHARS)
        body = "".join(s.split("+++ b/src/huge.py\n", 1)[1] for s in FakeDecisions.states)
        self.assertEqual(body.count("\n-v"), 6_000)  # every removed line, once
        (self.w.project / "src" / "new_huge.py").write_text("w = 0\n" * 15_000 + "def login(): ...\n")
        FakeDecisions.states.clear()
        gate.gate(config.load(self.w.project), self.card)
        news = [s for s in FakeDecisions.states if s.startswith("new file: src/new_huge.py\n")]
        self.assertGreater(len(news), 1)  # an untracked file's pieces name it too

    def test_a_diff_past_the_last_part_goes_to_judgment(self):
        for i in range(gate.MAX_PARTS + 1):  # one file a part, and one more than the gate reads
            (self.w.project / "src" / f"p{i}.py").write_text("z = 3\n" * 9_000)
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertEqual(len(FakeDecisions.states), gate.MAX_PARTS)
        self.assertRegex(note, rf"review judgment \(jev 0.02 unread, {gate.MAX_PARTS} parts, [\d,]+ characters unread\)")
        self.assertEqual((self.meta()["review"], self.meta()["review_on"]), ("judgment", "unread"))
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertGreater(g["unread"], 50_000)

    def test_a_risk_found_in_the_parts_read_still_names_itself_past_the_last_part(self):
        for i in range(gate.MAX_PARTS + 1):
            (self.w.project / "src" / f"p{i}.py").write_text(("def login(): ...\n" if i == 0 else "") + "z = 3\n" * 9_000)
        FakeDecisions.p = self.risky_if("def login")
        self.assertIn("review judgment (jev 0.95 auth", gate.gate(config.load(self.w.project), self.card))
        self.assertEqual(self.meta()["review_on"], "auth")

    def lead_says(self, line):
        self.card.write_text(self.card.read_text().replace("# T-1\n", f"# T-1\n\n## Goal\nA change.\n{line}\n", 1))

    def test_a_risk_found_before_a_part_fails_keeps_its_level_and_its_seat(self):
        self.lead_says("review: pattern — small change.")
        (self.w.project / "src" / "a_login.py").write_text("def login(user, password): ...\n" + "x = 1\n" * 10_000)
        (self.w.project / "src" / "zz_tail.py").write_text("FAIL HERE\n" + "y = 2\n" * 10_000)
        FakeDecisions.p = self.risky_if("def login")
        FakeDecisions.fail_on = "FAIL HERE"  # a 500 on the last part, twice: the retry fails too
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertIn("review judgment (jev 0.95 auth, 4 parts, 1 part without an answer, read as unread", note)
        meta, body = card.read(self.card)
        self.assertEqual((meta["review"], meta["review_on"]), ("judgment", "auth"))  # auth sends it to security
        self.assertEqual(review.level_of(self.settings, meta, body)[0], "judgment")
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertEqual((g["on"], g["failed_parts"]), ("auth", 1))
        self.assertGreater(g["unread"], 50_000)  # the part that never answered
        self.assertEqual(sum("FAIL HERE" in st for st in FakeDecisions.states), 2)  # asked, then once more

    def test_a_part_without_an_answer_and_nothing_found_elsewhere_is_unread(self):
        self.lead_says("review: pattern — small change.")
        (self.w.project / "src" / "big.py").write_text("x = 1\n" * 20_000)
        (self.w.project / "src" / "zz_tail.py").write_text("FAIL HERE\n")
        FakeDecisions.fail_on = "FAIL HERE"
        self.assertIn("review judgment (jev 0.02 unread", gate.gate(config.load(self.w.project), self.card))
        self.assertEqual(self.meta()["review_on"], "unread")

    def test_a_part_that_fails_once_is_asked_again(self):
        (self.w.project / "src" / "big.py").write_text("x = 1\n" * 20_000)
        (self.w.project / "src" / "zz_tail.py").write_text("FAIL HERE\n")
        FakeDecisions.fail_on, FakeDecisions.fail_times = "FAIL HERE", 1
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertEqual(note, "review pattern (jev 0.02 money, 3 parts)")
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertNotIn("failed_parts", g)

    def test_when_nobody_answers_the_change_gets_a_judgment_review(self):
        self.lead_says("review: pattern — small change.")
        (self.w.project / "src" / "a.py").write_text("FAIL HERE\n")
        FakeDecisions.fail_on = "FAIL HERE"
        self.assertTrue(gate.gate(config.load(self.w.project), self.card).startswith("gate failed"))
        self.assertEqual((self.meta()["review"], self.meta()["review_on"]), ("judgment", "unread"))
        self.assertEqual([e for e in events.read() if e["kind"] == "gate"], [])
        self.assertEqual(len(FakeDecisions.states), 2)  # one retry

    def with_fallback(self, reply: str) -> Path:
        """A second judge behind a `claude` that prints `reply` and keeps what it was given."""
        self.settings["providers"]["sub"] = {"api": "anthropic", "models": {"small": "claude-small"}}
        self.settings["gate"]["fallback"] = "small@sub"
        self.write_settings()
        bin_dir = Path(tempfile.mkdtemp(dir=self.w.project.parent))
        (bin_dir / "reply").write_text(reply)
        (bin_dir / "claude").write_text(f'#!/bin/sh\ncat > "{bin_dir}/stdin"\necho "$@" > "{bin_dir}/args"\n'
                                        f'cat "{bin_dir}/reply"\n')
        (bin_dir / "claude").chmod(0o755)
        path = mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)
        (self.w.project / "src" / "a.py").write_text(f"FAIL HERE\nkey = '{self.TOKEN}'\n")
        FakeDecisions.fail_on, FakeDecisions.fail_status = "FAIL HERE", 403  # refused by region
        return bin_dir

    def test_a_refused_gate_asks_the_second_judge(self):
        bin_dir = self.with_fallback(json.dumps({"structured_output": {"auth": 0.1, "money": 0.9}}))
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertTrue(note.startswith("review judgment (small 0.90 secrets, 1 secret-like value removed"), note)
        self.assertIn("jev did not answer", note)
        self.assertEqual((self.meta()["review"], self.meta()["review_on"]), ("judgment", "secrets"))
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertEqual(g["fallback"], "small")
        self.assertIn("403", g["down"])
        sent = (bin_dir / "stdin").read_text()
        self.assertIn("Does it touch money?", sent)
        self.assertNotIn(self.TOKEN, sent)
        self.assertIn("--model claude-small", (bin_dir / "args").read_text())

    def test_when_the_second_judge_fails_too_the_change_gets_a_judgment_review(self):
        self.with_fallback("Not logged in")
        self.lead_says("review: pattern — small change.")
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertIn("fallback: claude/sub/small: no answer: Not logged in", note)
        self.assertEqual((self.meta()["review"], self.meta()["review_on"]), ("judgment", "unread"))

    def test_the_second_judge_is_left_alone_while_the_gate_answers(self):
        bin_dir = self.with_fallback("{}")
        FakeDecisions.fail_on = None
        gate.gate(config.load(self.w.project), self.card)
        self.assertFalse((bin_dir / "stdin").exists())

    def test_a_project_that_does_not_allow_the_second_judge_never_sends_it_the_change(self):
        bin_dir = self.with_fallback("{}")
        self.write_settings(allow_providers=["max", "decide"])
        self.assertIn("not in allow_providers", gate.gate(config.load(self.w.project), self.card))
        self.assertFalse((bin_dir / "stdin").exists())

    def test_a_refusal_is_not_asked_again(self):
        (self.w.project / "src" / "a.py").write_text("FAIL HERE\n")
        FakeDecisions.fail_on, FakeDecisions.fail_status = "FAIL HERE", 402  # out of credit
        self.assertTrue(gate.gate(config.load(self.w.project), self.card).startswith("gate failed"))
        self.assertEqual(len(FakeDecisions.states), 1)

    TOKEN = "sk-" + "Q7x" * 10  # built here so no scanner reads a key in this file
    PASSWORD = "hunter" + "2" * 6

    def test_a_regex_constant_named_like_a_token_is_removed_but_raises_nothing(self):
        diff = ("diff --git a/src/sanitize.ts b/src/sanitize.ts\n@@ -0,0 +1 @@\n"
                "+const LENGTH_TOKEN = '(?:\\d+(?:\\.\\d+)?)(?:px|em)';\n")
        text, found, outside = gate.redact(diff)
        self.assertEqual((found, outside), ({"assignment": 1}, 0))
        self.assertIn("LENGTH_TOKEN = '[value removed]'", text)

    def test_a_secret_like_value_is_removed_before_sending_and_raises_a_security_review(self):
        (self.w.project / "src" / "settings.py").write_text(
            f'API_TOKEN = "{self.TOKEN}"\ndb = {{"password": "{self.PASSWORD}"}}\n')
        note = gate.gate(config.load(self.w.project), self.card)
        [state] = FakeDecisions.states
        self.assertNotIn(self.TOKEN, state)
        self.assertNotIn(self.PASSWORD, state)
        self.assertIn('API_TOKEN = "[token removed]"', state)  # the key stays, so `secrets` reads one is there
        self.assertIn('"password": "[value removed]"', state)
        self.assertIn("review judgment (jev 0.02 secrets, 2 secret-like values removed before sending)", note)
        self.assertEqual(self.meta()["review_on"], "secrets")
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertEqual((g["redacted"], g["secret_outside_tests"]), ({"api token": 1, "assignment": 1}, 2))
        ledger = json.dumps(g)
        for word in (self.TOKEN, self.PASSWORD, "API_TOKEN", "settings.py"):
            self.assertNotIn(word, ledger)

    def test_a_fixture_value_is_removed_but_raises_nothing(self):
        (self.w.project / "src" / "tests").mkdir()
        (self.w.project / "src" / "tests" / "test_auth.py").write_text(f'TOKEN = "{self.TOKEN}"\n')
        (self.w.project / "src" / "example.md").write_text('password = "changeme-please"\n')
        note = gate.gate(config.load(self.w.project), self.card)
        self.assertNotIn(self.TOKEN, FakeDecisions.states[0])
        self.assertIn("review pattern (jev 0.02 money, 2 secret-like values removed before sending)", note)

    def test_a_key_block_split_over_parts_and_a_dotenv_never_leave(self):
        block = "-----BEGIN RSA PRIVATE KEY-----\n" + "".join(f"Zq{i:05d}line\n" for i in range(6_000)) + \
                "-----END RSA PRIVATE KEY-----\n"  # longer than a part
        (self.w.project / "src" / "deploy_key.pem").write_text(block)
        (self.w.project / "src" / ".env.local").write_text(f"PASSWORD={self.PASSWORD}\n")
        note = gate.gate(config.load(self.w.project), self.card)
        sent = "".join(FakeDecisions.states)
        self.assertNotIn("Zq00042line", sent)
        self.assertNotIn(self.PASSWORD, sent)
        self.assertIn("[private key block removed]", sent)
        self.assertIn("new file: src/.env.local\n[", sent)
        self.assertIn("secrets", note)

    def test_a_long_diff_sends_a_rendered_diagram_by_name_only(self):
        (self.w.project / "src" / "arch.svg").write_text("<svg>" + "<path d='M0 0'/>\n" * 5_000 + "</svg>\n")
        (self.w.project / "src" / "app.py").write_text("x = 1\n" * 2_000)
        gate.gate(config.load(self.w.project), self.card)
        [state] = FakeDecisions.states
        self.assertIn("new file: src/arch.svg\n[", state)
        self.assertIn("characters of this file's change left out]", state)
        self.assertNotIn("<path", state)
        self.assertIn("x = 1", state)

    def test_new_untracked_files_are_part_of_the_diff(self):
        (self.w.project / "src" / "new.py").write_text("def login(): ...\n")
        cfg = config.load(self.w.project)
        self.assertIn("new file: src/new.py\ndef login(): ...", gate.owned_diff(cfg.project_root, ["src/"]))

    def test_a_non_utf8_file_in_the_diff_does_not_crash_the_gate(self):
        root = self.w.project
        (root / "src" / "a.py").write_bytes("社員,部署\n".encode("shift_jis"))  # a Shift-JIS CSV, say
        cfg = config.load(root)
        self.assertIn("+�", gate.owned_diff(cfg.project_root, ["src/"]))
        out = lambda *a: subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        base = out("rev-parse", "HEAD^{tree}")
        out("add", "-A")
        head = out("write-tree")
        self.assertIn("+�", gate.owned_diff(cfg.project_root, ["src/"], (base, head)))

    def test_the_gate_reads_only_the_cards_own_change(self):
        (self.w.project / "src" / "earlier.py").write_text("left by an earlier card\n")  # same owns, not this card's
        self.run_card("done")
        state = FakeDecisions.states[-1]
        self.assertIn("-original\n+changed", state)
        self.assertNotIn("earlier", state)
        meta = self.meta()
        self.assertRegex(meta["base_tree"], r"^[0-9a-f]{40}$")
        self.assertNotEqual(meta["base_tree"], meta["head_tree"])
        self.run_card("done")  # a later run keeps where the card started
        self.assertEqual(self.meta()["base_tree"], meta["base_tree"])

    def test_a_card_whose_first_run_left_no_trees_gets_none_later(self):
        self.card.write_text(self.card.read_text().replace("attempts: 0", "attempts: 1"))
        self.run_card("done")
        self.assertNotIn("base_tree", self.meta())  # a later base would hide the first run's change
        staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=self.w.project,
                                capture_output=True, text=True).stdout
        self.assertEqual(staged, "")  # the trees were built without touching the real index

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

    def test_a_project_adds_its_own_risks_and_drops_others(self):
        data = json.loads((self.w.project / ".roster.json").read_text())
        data["gate"]["questions"].update({"money": None, "privacy": "Does it expose personal data?"})
        (self.w.project / ".roster.json").write_text(json.dumps(data))
        FakeDecisions.p = {"privacy": 0.93}
        _, out, _ = self.run_card("done")
        self.assertEqual(FakeDecisions.asked[-1], ["auth", "privacy"])
        self.assertIn("review judgment (jev 0.93 privacy)", out)

    def test_gate_command_and_no_change(self):
        cfg = config.load(self.w.project)
        self.assertEqual(gate.gate(cfg, self.card), "gate: no change under owns")
        (self.w.project / "src" / "a.py").write_text("edited by hand\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["gate", str(self.card)]), 0)
        self.assertEqual(out.getvalue(), "review pattern (jev 0.02 money)\n")
        self.assertEqual(card.read(self.card)[0]["review"], "pattern")

    def test_no_gate_in_config_means_no_gate(self):
        (self.w.project / ".roster.json").write_text("{}")
        _, out, _ = self.run_card("done")
        self.assertNotIn("gate", out)

    def trial_run(self, p, project_questions=None):
        """A run that opted into the trial questions, with the trial set as roster.json ships it."""
        self.settings["gate"]["trial"] = {
            "contract": {"text": "Does it break a contract?", "threshold": 0.5, "borderline": False},
            "failure": {"text": "Does it change failure handling?", "threshold": 0.7, "borderline": False}}
        self.settings["gate"]["questions"].update(project_questions or {})
        self.settings["review"] = {"borderline": [0.35, 0.65]}
        self.write_settings()
        (self.card.parent.parent / "run.json").write_text('{"gate_trial": true}')
        FakeDecisions.p = p
        _, out, _ = self.run_card("done")
        meta, body = card.read(self.card)
        return out, meta, review.level_of(self.settings, meta, body)[0]

    def test_trial_questions_are_asked_only_in_a_run_that_opts_in(self):
        self.run_card("done")
        self.assertEqual(FakeDecisions.asked[-1], ["auth", "money"])
        self.trial_run({"auth": 0.1})
        self.assertEqual(sorted(FakeDecisions.asked[-1]), ["auth", "contract", "failure", "money"])

    def test_a_project_turns_the_trial_on_for_every_run_and_a_run_turns_it_off(self):
        self.settings["gate"]["trial"] = {"failure": {"text": "f?", "threshold": 0.7, "borderline": False}}
        self.write_settings(gate_trial=True)
        self.run_card("done")
        self.assertEqual(sorted(FakeDecisions.asked[-1]), ["auth", "failure", "money"])
        (self.card.parent.parent / "run.json").write_text('{"gate_trial": false}')
        self.run_card("done")
        self.assertEqual(FakeDecisions.asked[-1], ["auth", "money"])

    def test_a_trial_question_below_its_own_threshold_and_out_of_the_band_stays_pattern(self):
        out, meta, level = self.trial_run({"failure": 0.65, "auth": 0.2, "money": 0.1, "contract": 0.1})
        self.assertEqual((meta["review"], meta["review_p"], meta["review_on"], level), ("pattern", "0.20", "failure", "pattern"))
        self.assertIn("review pattern (jev 0.65 failure)", out)

    def test_a_trial_question_past_its_threshold_decides_even_when_not_the_top_one(self):
        # failure is the most likely but below 0.7; contract fired at 0.55: judgment on contract
        out, meta, level = self.trial_run({"failure": 0.68, "contract": 0.55, "auth": 0.1, "money": 0.1})
        self.assertEqual((meta["review"], meta["review_p"], meta["review_on"], level), ("judgment", "0.10", "contract", "judgment"))
        [g] = [e for e in events.read() if e["kind"] == "gate"]
        self.assertEqual((g["p"], g["on"], g["band_p"]), (0.55, "contract", 0.1))
        self.assertEqual(review.level_of(self.settings, meta, "")[1], "review judgment (gate 0.55 contract)")

    def test_the_nine_keep_their_band_beside_the_trial_questions(self):
        _, meta, level = self.trial_run({"failure": 0.6, "auth": 0.4, "money": 0.1, "contract": 0.1})
        self.assertEqual((meta["review"], meta["review_p"], level), ("pattern", "0.40", "judgment"))  # auth 0.4 is borderline
        self.assertEqual(review.level_of(self.settings, meta, "")[1], "review judgment (gate 0.40 is borderline)")
        _, meta, level = self.trial_run({"failure": 0.75, "auth": 0.2, "money": 0.1, "contract": 0.1})
        self.assertEqual((meta["review"], meta["review_p"], meta["review_on"], level), ("judgment", "0.20", "failure", "judgment"))

    def test_a_level_the_gate_raised_itself_is_not_called_borderline(self):
        _, meta, _ = self.trial_run({"failure": 0.86, "auth": 0.4, "money": 0.1, "contract": 0.1})
        self.assertEqual(review.level_of(self.settings, meta, ""), ("judgment", "review judgment (gate 0.86 failure)"))

    def test_a_projects_own_question_of_the_same_name_wins_over_the_trial_one(self):
        self.trial_run({"contract": 0.4, "auth": 0.1, "money": 0.1, "failure": 0.1},
                       project_questions={"contract": "The project's own contract question?"})
        self.assertEqual(sorted(FakeDecisions.asked[-1]), ["auth", "contract", "failure", "money"])
        meta, body = card.read(self.card)
        self.assertEqual((meta["review_p"], review.level_of(self.settings, meta, body)[0]), ("0.40", "judgment"))

    def test_decide_matches_the_old_rule_without_per_question_settings(self):
        qs = {"auth": "a?", "money": "m?"}
        self.assertEqual(gate.decide(qs, {"auth": 0.5, "money": 0.2}, 0.5), ("judgment", "auth", 0.5))
        self.assertEqual(gate.decide(qs, {"auth": 0.49, "money": 0.2}, 0.5), ("pattern", "auth", 0.49))
        self.assertEqual(gate.decide(qs, {"auth": 0.3, "money": 0.3}, 0.5), ("pattern", "money", 0.3))
        strict = {"failure": {"text": "f?", "threshold": 0.7, "borderline": False}, "auth": "a?"}
        self.assertEqual(gate.decide(strict, {"failure": 0.7, "auth": 0.0}, 0.5), ("judgment", "failure", 0.0))
        loose = {"contract": {"text": "c?", "threshold": 0.5}}  # a lite run's 0.7 still holds
        self.assertEqual(gate.decide(loose, {"contract": 0.6}, 0.7)[0], "pattern")


if __name__ == "__main__":
    unittest.main()


class KeywordDecisions(BaseHTTPRequestHandler):
    """Answers yes (0.9) when the diff mentions auth, payment or DROP, else no (0.1)."""

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        p = 0.9 if any(k in body["state"] for k in ("auth", "payment", "DROP")) else 0.1
        answers = {q: {"type": "noul", "noul": p} for q in body["questions"]}
        data = json.dumps({"answers": answers, "model": body["model"],
                           "usage": {"input_tokens": 100, "output_tokens": 20, "cost": 0.00001}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class GateEvalTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        from roster import evals
        server = HTTPServer(("127.0.0.1", 0), KeywordDecisions)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "gate" / "diffs").mkdir(parents=True)
        cases = {"login": ("+ auth.login()", True), "refund": ("+ payment.refund()", True),
                 "label": ("+ <button>Send</button>", False),
                 "quiet-risk": ("+ users.hardDelete(id)", True)}
        for name, (diff, _) in cases.items():
            (base / "gate" / "diffs" / f"{name}.diff").write_text(diff)
        (base / "gate" / "labels.json").write_text(json.dumps(
            {name: {"judgment": risky} for name, (_, risky) in cases.items()}))
        (base / "roster.json").write_text(json.dumps({
            "providers": {"decide": {"api": "decisions", "base_url": f"http://127.0.0.1:{server.server_address[1]}",
                                     "key_env": "OR_KEY", "models": {"jev": "typesafe/jev-x"}}},
            "gate": {"model": "jev", "questions": {"risky": "risky?"}, "threshold": 0.5}}))
        for patch in (mock.patch.object(evals, "GATE_DIR", base / "gate"),
                      mock.patch.object(evals, "RESULTS_ROOT", base / "results"),
                      mock.patch.object(config, "GLOBAL_CONFIG", base / "roster.json"),
                      mock.patch.dict(os.environ, {"OR_KEY": "k"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.evals, self.base = evals, base

    def test_scores_the_gate_and_names_what_it_missed(self):
        lines = []
        self.assertEqual(self.evals.eval_gate(out=lines.append), 0)
        text = "\n".join(lines)
        self.assertIn("4 labelled diffs", text)
        self.assertIn("✗ 0.10 risky quiet-risk", text)
        self.assertIn("✓ 0.10 plain label", text)
        self.assertIn("at threshold 0.5: 3/4 right · risky caught 2/3 · MISSED: quiet-risk", text)
        self.assertIn("0.1 → 3/4 (missed 0, extra 1)", text)
        saved = json.loads(next((self.base / "results" / "gate" / "results").glob("*-jev.json")).read_text())
        self.assertEqual(saved[0]["result"]["missed"], ["quiet-risk"])
        self.assertEqual(len(saved[0]["cases"]), 4)

    def test_a_projects_own_labelled_diffs_join_the_set(self):
        project = self.base / "project"
        (project / ".roster" / "evals" / "gate" / "diffs").mkdir(parents=True)
        (project / ".roster" / "evals" / "gate" / "diffs" / "D-9.diff").write_text("+ payment.capture()")
        (project / ".roster" / "evals" / "gate" / "labels.json").write_text(json.dumps({"D-9": {"judgment": True}}))
        cwd = os.getcwd()
        os.chdir(project)
        self.addCleanup(os.chdir, cwd)
        lines = []
        self.evals.eval_gate(out=lines.append)
        self.assertIn("5 labelled diffs", lines[0])
        self.assertIn("✓ 0.90 risky local:D-9", "\n".join(lines))

    def test_threshold_from_the_command_line(self):
        lines = []
        self.evals.eval_gate(threshold=0.05, out=lines.append)
        self.assertIn("at threshold 0.05: 3/4 right · risky caught 3/3 · extra judgment reviews: label", "\n".join(lines))
