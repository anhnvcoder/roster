import contextlib
import datetime as dt
import io
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from roster import active, card, cli, config, engines, events, gate, runner, status
from tests.test_config import World

# A stand-in for `claude -p`: it finds the card in its last argument and plays the scenario
# named by $FAKE_SCENARIO, printing stream-json like the real CLI.
FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
card = Path(sys.argv[-1].removeprefix("Card: "))
model = sys.argv[sys.argv.index("--model") + 1]
scenario = os.environ["FAKE_SCENARIO"]
if "=" in scenario:  # per model, e.g. "fable=gone,opus=done"
    scenario = dict(part.split("=") for part in scenario.split(","))[model]
print(json.dumps({"type": "system", "subtype": "init", "model": "claude-" + model,
                  "api_key_seen": "ANTHROPIC_API_KEY" in os.environ,
                  "worker_mark": os.environ.get("ROSTER_WORKER")}))
if scenario == "silent":  # answers, but never touches the card
    print(json.dumps({"type": "result", "subtype": "success", "result": "I looked around.", "total_cost_usd": 0}))
    sys.exit(0)
if scenario == "gone":
    print('[claude-code:unrecognized_model] {"model":"%s","query_source":"sdk"}' % model)
    print(json.dumps({"type": "assistant", "error": "model_not_found", "message": {"model": "<synthetic>",
          "content": [{"type": "text", "text": "There's an issue with the selected model (%s)." % model}]}}))
    print(json.dumps({"type": "result", "is_error": True, "api_error_status": 404, "total_cost_usd": 0,
                      "result": "There's an issue with the selected model (%s)." % model}))
    sys.exit(1)
if scenario == "offline":  # this machine lost its network: claude retries, then gives up
    print(json.dumps({"type": "system", "subtype": "api_retry", "attempt": 10, "error_status": None, "error": "unknown"}))
    print(json.dumps({"type": "result", "is_error": True, "result":
                      "API Error: Can't reach the API server — check your internet or DNS (ENOTFOUND)"}))
    sys.exit(1)
if scenario == "ratelimit":  # Claude Code says which window ran out and when it is full again
    print(json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "unifiedWindows": {
        "seven_day": {"utilization": 1.0, "resetsAt": 1796889600, "status": "rejected"}}}}))
    print(json.dumps({"type": "assistant", "error": "rate_limit", "message": {"content": []}}))
    print(json.dumps({"type": "result", "is_error": True, "api_error_status": 429, "result": "API Error: 429"}))
    sys.exit(1)
if scenario == "login":
    print(json.dumps({"type": "assistant", "error": "authentication_failed", "message": {"model": "<synthetic>",
          "content": [{"type": "text", "text": "Failed to authenticate: OAuth session expired and could not be refreshed"}]}}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "terminal_reason": "api_error",
                      "result": "Failed to authenticate: OAuth session expired and could not be refreshed"}))
    sys.exit(1)
if scenario == "budget":
    print(json.dumps({"type": "result", "subtype": "error_max_budget_usd", "is_error": True,
                      "result": "", "total_cost_usd": 5.2}))
    sys.exit(1)
if scenario == "turns":
    print(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 501,
                      "result": "", "total_cost_usd": 3.1}))
    sys.exit(1)
if scenario == "refuse":
    print(json.dumps({"type": "result", "result": "I can't help with that request.", "total_cost_usd": 0.01}))
    sys.exit(0)
text = card.read_text()
if scenario == "slow-own":  # works a moment, writes only under its own first `owns` path
    import time
    own = re.search(r"^owns:\n\s+- (\S+)", text, re.M).group(1)
    began = time.time()
    time.sleep(1.5)
    target = Path(own) / (card.stem + ".txt") if own.endswith("/") else Path(own)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"{began} {time.time()}\n")  # when it worked, for a test of two at once
    card.write_text(re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M))
    print(json.dumps({"type": "result", "result": "STATUS: done — x\nFILES: " + str(target) + "\nOPEN: none"}))
    sys.exit(0)
if scenario in ("long-comment", "stays-long"):  # writes a comment over the limits; told so, fixes it (or not)
    told = "## Over the project's limits" in text
    Path("src/a.py").write_text("# one\n# two\n" + ("x = 1\n" if told and scenario == "long-comment"
                                                     else "# three\n# " + "y" * 130 + "\n") + "x = 1\n")
    text = re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M)
    card.write_text(text if told else text.replace("## Result\n", "## Result\nDid it.\n"))
    print(json.dumps({"type": "result", "result": "STATUS: done — x\nFILES: src/a.py\nOPEN: none"}))
    sys.exit(0)
if scenario in ("todo-check", "todo-stays"):  # leaves a TODO a project check refuses; told so, removes it (or not)
    told = "## Over the project's limits" in text
    Path("src/a.py").write_text("x = 1\n" if told and scenario == "todo-check" else "x = 1  # TODO later\n")
    card.write_text(re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M))
    print(json.dumps({"type": "result", "result": "STATUS: done — x\nFILES: src/a.py\nOPEN: none"}))
    sys.exit(0)
if scenario == "loose-evidence":  # an evidence script that cannot fail; told so, makes it strict
    told = "## Over the project's limits" in text
    Path("src/a.py").write_text("x = 2\n")
    ev = Path(".roster/runs/r1/evidence/T-1")
    ev.mkdir(parents=True, exist_ok=True)
    (ev / "run.sh").write_text("#!/bin/sh\n" + ("set -euo pipefail\n" if told else "") + "make test | grep -v noise\n")
    card.write_text(re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M))
    print(json.dumps({"type": "result", "result": "STATUS: done — x\nFILES: src/a.py\nOPEN: none"}))
    sys.exit(0)
worked = ""
if scenario == "review-slow":  # a reviewer that takes a while, and notes when it worked
    import time
    began = time.time()
    time.sleep(2)
    worked = f"worked: {began} {time.time()}\n"
    scenario = "review-ok"
if scenario == "review-ok":  # a reviewer: writes its verdict in the card, touches nothing else
    card.write_text(re.sub(r"^status: .*$", "status: done", text, count=1, flags=re.M)
                    .replace("## Result\n", "## Result\nVerdict: approve\n" + worked))
    print(json.dumps({"type": "result", "result": "STATUS: done — approve\nFILES: none\nOPEN: none"}))
    sys.exit(0)
final = "blocked" if scenario in ("blocked", "outside-blocked", "waiting", "outside-waiting") else "done"
text = re.sub(r"^status: .*$", "status: " + final, text, count=1, flags=re.M)
text = re.sub(r"^updated: .*$", "updated: 2099-01-01T00:00:00Z", text, count=1, flags=re.M)
# "clobber": writes its Result over the card from the first `## Result` it finds, quoted or not
if scenario == "cut-at-quote":  # a script that cuts the card at the first `## Result` it finds
    i = text.index("## Result")  # the one the Goal quotes
    text = text[:i] + "## Result\nDid it.\n\n## Blockers / Questions\nAssumed: x\n"
card.write_text(text if scenario == "cut-at-quote" else
                text.replace("## Result\n", "Did it.\n" if scenario == "clobber" else "## Result\nDid it.\n"))
if scenario in ("outside-blocked", "outside-waiting"):  # stops while someone else edits README.md
    Path("README.md").write_text("someone else\n")
if scenario in ("waiting", "outside-waiting"):  # did the work, then stops to wait on CI
    Path("src/a.py").write_text("changed\n")
    print(json.dumps({"type": "result", "result": "STATUS: blocked — waiting on CI run 42\nFILES: src/a.py\nOPEN: y"}))
    sys.exit(0)
if final == "blocked":
    print("tool output: the API answered 429 while I was testing the retry code")
    print(json.dumps({"type": "result", "result": "STATUS: blocked — x\nFILES: none\nOPEN: y"}))
    sys.exit(0)
Path("src/a.py").write_text("changed\n")
if scenario == "outside":
    Path("README.md").write_text("touched\n")
if scenario == "outside-named":  # the same change, through a tool call that names the file
    print(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Edit", "input": {"file_path": "README.md", "old_string": "x", "new_string": "y"}}]}}))
    Path("README.md").write_text("touched\n")
if scenario == "roster-writes":  # writes each path in $FAKE_WRITES (comma-separated) through a named call
    for target in filter(None, os.environ.get("FAKE_SILENT", "").split(",")):  # as another worker would
        with open(target, "a") as f:
            f.write("changed by its own worker\n")
    for target in filter(None, os.environ["FAKE_WRITES"].split(",")):
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Write", "input": {"file_path": target, "content": "x"}}]}}))
        Path(target).parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a") as f:  # a card it changes keeps its frontmatter
            f.write("written\n")
    import shutil, subprocess
    for target in filter(None, os.environ.get("FAKE_SILENT_GONE", "").split(",")):  # as another worker would
        shutil.rmtree(target) if Path(target).is_dir() else Path(target).unlink()
    for command in filter(None, os.environ.get("FAKE_RUNS", "").split(";;")):  # each through a Bash call
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": command}}]}}))
        subprocess.run(command, shell=True, check=True)
if scenario == "agents":  # Codex Desktop opens the project and turns roster's agents into its own
    Path(".codex/agents").mkdir(parents=True, exist_ok=True)
    Path(".codex/agents/roster-dev.toml").write_text('name = "roster-dev"\n')
if scenario == "gate-fail":  # a tester that found failing cases and marks its card failed
    text = re.sub(r"^status: .*$", "status: failed", text, count=1, flags=re.M)
    card.write_text(text.replace("## Result\n", "## Result\nGate: FAIL\n- a case — x — y — src/a.py:1\n"))
    print(json.dumps({"type": "result", "result": "STATUS: failed — gate FAIL\nFILES: none\nOPEN: none"}))
    sys.exit(0)
if scenario == "upstream":  # someone else commits a change to the card's own file while it runs
    import subprocess
    Path("src/a.py").write_text("upstream\n")
    subprocess.run(["git", "-c", "user.email=o@o", "-c", "user.name=o", "commit", "-qam", "o"], check=True)
if scenario == "dotenv":
    Path(".env").write_text("SECRET=changed\n")
if scenario == "build-output":  # its typecheck rewrites an ignored build file
    Path("app.tsbuildinfo").write_text("{}\n")
if scenario == "exclude":  # someone adds ignore rules while the card runs
    with open(".git/info/exclude", "a") as fh:
        fh.write("notes.txt\nnotes/\n")
if scenario == "ignored-dir":
    Path("node_modules/pkg/new.js").write_text("generated\n")
if scenario == "ignored-dir-mid-run":  # a card alongside reinstalls packages, then ignores them
    Path("web/pkgs/.bin/eslint").write_text("#!/bin/sh\nexec eslint2\n")
    with open(".git/info/exclude", "a") as fh:
        fh.write("web/pkgs/\n")
if scenario in ("commit", "commit-meanwhile"):  # by the worker, or by another session meanwhile
    import subprocess
    if scenario == "commit":
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "git commit -qam worker"}}]}}))
    subprocess.run(["git", "-c", "user.email=w@w", "-c", "user.name=w", "commit", "-qam", "worker"], check=True)
if scenario.startswith("ws"):
    Path("repo-a/src/a.py").write_text("changed\n")
if scenario == "ws-outside":  # the worker's own edit, named in its tool call
    print(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Write", "input": {"file_path": str(Path("repo-b/b.txt").resolve())}}]}}))
    Path("repo-b/b.txt").write_text("touched\n")
if scenario == "ws-read-meanwhile":  # it looks at a file another session is changing
    print(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "cd repo-b && git diff -- b.txt; stat b.txt"}},
        {"type": "tool_use", "name": "Read", "input": {"file_path": str(Path("repo-b/b.txt").resolve())}}]}}))
    Path("repo-b/b.txt").write_text("someone else\n")
if scenario == "ws-note-meanwhile":  # its own card names a file another session is changing
    print(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Edit", "input": {"file_path": str(card.resolve()),
         "old_string": "## Result", "new_string": "## Result\nrepo-b/b.txt changed, not by the card"}}]}}))
    Path("repo-b/b.txt").write_text("someone else\n")
if scenario in ("ws-late-note", "ws-early-script"):  # a script that names a file another session changed
    import datetime, time
    Path("repo-b/b.txt").write_text("someone else\n")
    changed = time.time() - 30
    os.utime("repo-b/b.txt", (changed, changed))
    when = changed + 20 if scenario == "ws-late-note" else changed - 20  # after the change, or before it
    print(json.dumps({"type": "assistant", "timestamp": datetime.datetime.fromtimestamp(
        when, datetime.timezone.utc).isoformat().replace("+00:00", "Z"), "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "python3 - <<'EOF'\np = 'repo-b/b.txt'\nopen(p, 'w').write('x')\nEOF"}}]}}))
if scenario == "ws-meanwhile":  # another session edits its own repository while the card runs
    print(json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "content": " M repo-b/b.txt"}]}}))  # seen in a tool's output only
    Path("repo-b/b.txt").write_text("someone else\n")
if scenario in ("ws-commit-b", "ws-commit-meanwhile"):  # a commit in a repository it owns nothing in
    import subprocess
    if scenario == "ws-commit-b":  # by the worker: its tool call says so
        print(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "git -C repo-b commit -qam w"}}]}}))
    Path("repo-b/b.txt").write_text("committed\n")
    subprocess.run(["git", "-c", "user.email=w@w", "-c", "user.name=w", "commit", "-qam", "w"],
                   cwd="repo-b", check=True)
if scenario == "ws-gone":  # another session removes a worktree while the card runs
    import shutil
    shutil.rmtree("repo-c")
if scenario == "ws-gone-own":  # the repository the card works in disappears
    import shutil
    shutil.rmtree("repo-a")
if scenario == "ws-notes":  # another session writes its notes in the card's own repository
    Path("repo-a/notes").mkdir(exist_ok=True)
    with open("repo-a/notes/other-ticket.md", "a") as fh:
        fh.write("their notes\n")
if scenario == "ws-commit":
    import subprocess
    print(json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": "cd repo-a && git commit -qam w"}}]}}))
    subprocess.run(["git", "-c", "user.email=w@w", "-c", "user.name=w", "commit", "-qam", "w"],
                   cwd="repo-a", check=True)
reply = "STATUS: done — did it\nFILES: src/a.py\nOPEN: none"
if scenario == "badreply":
    reply = "All done!"
print(json.dumps({"type": "result", "result": reply, "total_cost_usd": 0.1234,
                  "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 300}}))
if scenario == "linger":  # a command it started never ends (eza waiting on stdin), so neither does it
    import subprocess
    sys.stdout.flush()
    child = subprocess.Popen(["sleep", "600"])
    Path(".roster/child.pid").write_text(str(child.pid))
    child.wait()
'''

CARD = """---
id: T-1
role: dev
status: todo
updated: 2026-01-01T00:00:00Z
attempts: {attempts}
owns:
  - src/
---
# T-1

## Result

## Blockers / Questions
"""


def git(cwd, *args):
    # commits dated before the fixture cards were written (CARD's `updated`): a commit after it in a
    # card's paths is work done outside roster, which a card's first run is told about
    old = {"GIT_AUTHOR_DATE": "2025-12-31T00:00:00Z", "GIT_COMMITTER_DATE": "2025-12-31T00:00:00Z"}
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd,
                   check=True, capture_output=True, env={**os.environ, **old})


class RunnerBase(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        p = self.w.project
        (p / "src" / "a.py").write_text("original\n")
        (p / "README.md").write_text("readme\n")
        (p / ".gitignore").write_text(".roster/\n.env\nnode_modules/\n*.tsbuildinfo\n")
        (p / ".env").write_text("SECRET=original\n")
        (p / "node_modules" / "pkg").mkdir(parents=True)
        git(p, "init", "-q")
        git(p, "add", ".")
        git(p, "commit", "-qm", "init")
        self.card = p / ".roster" / "runs" / "r1" / "cards" / "T-1.md"
        self.card.parent.mkdir(parents=True)
        self.card.write_text(CARD.format(attempts=0))
        bin_dir = Path(self.w.tmp.name) / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                                           "ANTHROPIC_API_KEY": "must-not-reach-the-worker"})
        env.start()
        self.addCleanup(env.stop)
        patch = mock.patch.object(config, "GLOBAL_CONFIG", self.w.global_path)
        patch.start()
        self.addCleanup(patch.stop)
        power = mock.patch.object(runner, "power_problem", return_value=None)  # whatever this machine runs on
        power.start()
        self.addCleanup(power.stop)
        tunnels = mock.patch.object(runner, "listening_tunnels", return_value=[])  # whatever ssh is open here
        tunnels.start()
        self.addCleanup(tunnels.stop)
        cwd = os.getcwd()
        os.chdir(p)
        self.addCleanup(os.chdir, cwd)

    def run_card(self, scenario, *extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["run", "dev", str(self.card), *extra])
        return code, out.getvalue(), err.getvalue()

    def meta(self):
        return card.read(self.card)[0]


class RunnerTest(RunnerBase):
    def test_a_worker_that_removes_a_section_of_its_card_fails(self):
        code, out, _ = self.run_card("clobber")
        self.assertEqual((code, self.meta()["status"]), (1, "failed"))
        self.assertIn("roster: the worker removed `## Result` from this card", self.card.read_text())

    def test_sections_a_worker_cut_off_its_card_are_put_back(self):
        # twice on 2026-12-02: a docs worker's script rewrote its card from the first
        # `## Result` it found, which the Goal quoted, and the Goal's end, Edge cases and DoD were gone
        spec = ("## Goal\nWrite the ADR. Put the grep output under `## Result`\nso the reviewer sees it.\n\n"
                "## Edge cases\n- none\n\n## Definition of Done\n- [ ] `grep -c 0008 docs/adr/README.md` is 1\n\n")
        self.card.write_text(self.card.read_text().replace("## Result\n", spec + "## Result\n"))
        code, out, err = self.run_card("cut-at-quote")
        self.assertEqual((code, self.meta()["status"]), (0, "done"), out + err)
        body = card.read(self.card)[1]
        self.assertIn("Put the grep output under `## Result`\nso the reviewer sees it.", body)
        self.assertEqual(card.section(body, "## Edge cases"), "- none")
        self.assertIn("`grep -c 0008 docs/adr/README.md` is 1", card.section(body, "## Definition of Done"))
        self.assertEqual(card.section(body, "## Result"), "Did it.")
        self.assertIn("Assumed: x", card.section(body, card.BLOCKERS))
        self.assertIn("roster: put back what the worker's last write cut from this card: ## Goal (its end), "
                      "## Edge cases, ## Definition of Done", body)
        self.assertLess(body.index("\n## Definition of Done\n"), body.index("\n## Result\n"))

    def test_a_section_a_lead_dropped_from_its_own_plan_stays_out(self):
        # 2026-12-22: the lead replaced its draft of the cards with the card files; put back, the draft
        # contradicted them and both critics named it
        before = "---\nrole: lead\n---\n# L\n\n## Goal\nx\n\n## Draft of the cards\nold\n\n## Result\n"
        path = self.card.with_name("L-9.md")
        path.write_text(before.replace("## Draft of the cards\nold\n\n", "") + "done\n")
        self.assertEqual(card.restore(path, before, runner.WORKER_SECTIONS, runner.LEAD_BRIEF), [])
        self.assertNotIn("Draft", path.read_text())
        path.write_text("---\nrole: lead\n---\n# L\n\n## Result\ndone\n")  # a script cut the Goal too
        self.assertEqual(card.restore(path, before, runner.WORKER_SECTIONS, runner.LEAD_BRIEF),
                         ["## Goal", "## Draft of the cards"])
        path.write_text(before.replace("## Draft of the cards\nold\n\n", ""))  # any other role
        self.assertEqual(card.restore(path, before, runner.WORKER_SECTIONS), ["## Draft of the cards"])

    def test_done(self):
        code, out, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("\n"), 1)
        self.assertRegex(out, r"^T-1 dev claude/max/sonnet:medium → done · reply ok · owns ok · \d+s · "
                              r"\$0\.12 · 1\.5k tok · \.roster/runs/r1/logs/T-1\.log\n$")
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("done", "1"))
        self.assertEqual(self.meta()["worker"], "claude/max/sonnet:medium")  # who worked it, on the card
        self.assertRegex(self.meta()["updated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotEqual(self.meta()["updated"], "2099-01-01T00:00:00Z")
        log = (self.w.project / ".roster/runs/r1/logs/T-1.log").read_text()
        self.assertTrue(log.startswith("# roster run dev .roster/runs/r1/cards/T-1.md · claude/max/sonnet:medium"))
        self.assertIn('"api_key_seen": false', log)
        prompt = (self.w.project / ".roster/runs/r1/prompts/T-1.md").read_text()
        self.assertTrue(prompt.startswith("# Role: dev"))
        self.assertIn("# Rules for every roster worker", prompt)

    def test_a_worker_still_running_after_finishing_its_card_is_stopped(self):
        with mock.patch.object(runner, "LINGER_SECONDS", 1), mock.patch.object(runner, "POLL_SECONDS", 0.05):
            started = time.monotonic()
            code, out, err = self.run_card("linger")
        self.assertLess(time.monotonic() - started, 30)
        self.assertEqual(code, 0, err)
        self.assertIn("T-1 dev claude/max/sonnet:medium → done · stopped: still running 1s after "
                      "finishing the card · reply ok · owns ok", out)
        self.assertNotIn("exit -", out)
        child = int((self.w.project / ".roster" / "child.pid").read_text())
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):  # what it started is stopped too
            os.kill(child, 0)
        log = (self.w.project / ".roster/runs/r1/logs/T-1.log").read_text()
        self.assertIn("# roster: stopped the worker, still running 1s after it finished the card", log)

    def uses(self, resources: dict, uses: str):
        (self.w.project / ".roster.json").write_text(json.dumps({"resources": resources}))
        self.card.write_text(self.card.read_text().replace("owns:", f"uses: [{uses}]\nowns:"))

    def test_a_card_waits_for_what_a_card_of_another_project_uses(self):
        self.uses({"k3d-dev": "the dev cluster", "compose": "the compose stack"}, "k3d-dev")
        holder = subprocess.Popen(["sleep", "30"])
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        other = Path("/elsewhere/web/.roster/runs/w1/cards/20-web.md")
        (active.machine_directory() / "other.json").write_text(json.dumps(
            {"card": str(other), "uses": ["compose", "k3d-dev"], "pid": holder.pid, "start": time.time()}))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn(f"T-1 not started: k3d-dev is in use by {other}, which is running", err)
        self.assertEqual(self.meta()["status"], "todo")  # refused before the card is touched
        holder.kill()
        holder.wait()
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertEqual(list(active.machine_directory().glob("*.json")), [])  # released at the end

    def test_a_card_uses_only_resources_the_project_lists(self):
        self.uses({"k3d-dev": "the dev cluster"}, "cluster")
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("T-1.md uses cluster, which `resources` in .roster.json does not list (known: k3d-dev)", err)

    def test_several_paths_on_one_owns_line_stop_the_card_before_it_runs(self):
        self.card.write_text(self.card.read_text().replace("  - src/", "  - src/ README.md"))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("T-1.md: owns entry 'src/ README.md' holds several paths; write one path per `- ` line", err)
        self.assertEqual(self.meta()["status"], "todo")

    def test_a_fixed_port_is_a_resource_of_the_machine_without_listing_it(self):
        self.uses({}, "port:3002")
        holder = subprocess.Popen(["sleep", "30"])
        self.addCleanup(holder.wait)
        self.addCleanup(holder.kill)
        other = Path("/elsewhere/shop/.roster/runs/s1/cards/40a-csp.md")
        (active.machine_directory() / "other.json").write_text(json.dumps(
            {"card": str(other), "uses": ["port:3002"], "pid": holder.pid, "start": time.time()}))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn(f"T-1 not started: port:3002 is in use by {other}, which is running", err)
        holder.kill()
        holder.wait()
        self.assertEqual(self.run_card("done")[0], 0)
        self.uses({}, "port:abc")
        self.assertIn("uses port:abc, which", self.run_card("done")[2])

    def test_the_lead_is_told_the_resources_cards_can_use(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"resources": {"k3d-dev": "the dev cluster"}}))
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        job = runner.prepare(self.w.load(), "lead", self.card)
        self.assertIn("names a card's `uses:` takes:\n- `k3d-dev`: the dev cluster\n", job.prompt)

    def test_every_card_of_a_run_is_pointed_at_its_definitions(self):
        lead = self.card.parent / "00-plan.md"
        lead.write_text("---\nid: 00-plan\nrole: lead\nstatus: done\nattempts: 1\nowns: []\n---\n"
                        "## Definitions\n")
        self.assertNotIn("## Definitions", runner.prepare(self.w.load(), "dev", self.card).prompt)
        lead.write_text(lead.read_text() + "- restore: only the rows a check added\n\n## Result\n")
        job = runner.prepare(self.w.load(), "dev", self.card)
        self.assertIn("under `## Definitions` in `.roster/runs/r1/cards/00-plan.md`. Read them", job.prompt)

    def test_a_change_over_the_projects_limits_goes_back_to_its_worker_once_before_review(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"limits": {"comment_lines": 3, "comment_chars": 120}}))
        code, out, err = self.run_card("long-comment")
        self.assertEqual(code, 0, err)
        self.assertIn("# T-1: 2 over the project's limits; its worker fixes them before review", out)
        self.assertIn("· 2 over limits fixed", out.splitlines()[-1])
        self.assertEqual(self.meta()["attempts"], "1")  # roster's count is not a fix round
        body = self.card.read_text()
        self.assertIn("- src/a.py:1: comment block of 4 lines (lines 1–4), over 3", body)
        self.assertIn("- src/a.py:4: comment line of 132 characters, over 120", body)
        self.assertIn("never by joining lines", body)  # a line cap met by joining lines is no fix
        self.assertIn("every list item stays its own item", body)  # a rewrapped paragraph swallowed list items
        self.assertEqual((self.w.project / "src" / "a.py").read_text(), "# one\n# two\nx = 1\nx = 1\n")

    def test_a_change_still_over_the_limits_after_its_second_try_goes_to_review(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"limits": {"comment_lines": 3}}))
        code, out, err = self.run_card("stays-long")
        self.assertEqual(code, 0, err)
        self.assertIn("· 1 still over limits (left to the review)", out.splitlines()[-1])
        self.assertEqual(self.meta()["attempts"], "1")

    def test_a_project_check_the_change_fails_goes_back_to_its_worker_once_before_review(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"checks": [
            {"name": "no-todo", "run": "cd {repo} && ! grep -rn TODO -- {paths}"},
            {"name": "docs-only", "run": "exit 1", "paths": ["docs/**"]}]}))  # no docs/ changed: not run
        code, out, err = self.run_card("todo-check")
        self.assertEqual(code, 0, err)
        self.assertIn("# T-1: 1 failed checks; its worker fixes them before review", out)
        self.assertIn("· 1 failing checks fixed", out.splitlines()[-1])
        body = self.card.read_text()
        self.assertIn("- check no-todo on . failed (exit 1, `cd . && ! grep -rn TODO -- src`):", body)
        self.assertIn("src/a.py:1:x = 1  # TODO later", body)
        self.assertIn("never by weakening the check", body)
        self.assertEqual(self.meta()["attempts"], "1")

    def test_a_check_still_failing_after_the_second_try_goes_to_review(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"checks": [
            {"run": "cd {repo} && ! grep -rn TODO -- {paths}"}]}))
        code, out, err = self.run_card("todo-stays")
        self.assertEqual(code, 0, err)
        self.assertIn("· 1 still failing checks (left to the review)", out.splitlines()[-1])

    def test_an_evidence_script_that_cannot_fail_goes_back_to_its_worker(self):
        self.card.write_text(self.card.read_text().replace(
            "owns:\n  - src/\n", "owns:\n  - src/\n  - .roster/runs/r1/evidence/T-1/\n"))
        code, out, err = self.run_card("loose-evidence")
        self.assertEqual(code, 0, err)
        self.assertIn("# T-1: 1 failed checks", out)
        self.assertIn(".roster/runs/r1/evidence/T-1/run.sh:1: an evidence script must stop at its first failure",
                      self.card.read_text())
        self.assertIn("· 1 failing checks fixed", out.splitlines()[-1])

    def test_a_run_over_its_budget_starts_no_more_workers(self):
        self.assertEqual(self.run_card("done")[0], 0)  # the fake worker costs $0.1234
        (self.card.parent.parent / "run.json").write_text(json.dumps({"budget": {"usd": 0.1}}))
        self.card.write_text(self.card.read_text().replace("status: done", "status: todo"))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("the run has spent $0.12 of $0.1 (`budget` in its run.json): ask the user", err)
        (self.card.parent.parent / "run.json").write_text(json.dumps({"budget": {"usd": 5, "hours": 10}}))
        self.assertEqual(self.run_card("done")[0], 0)

    def test_a_dropped_run_runs_no_more_cards_and_holds_no_paths(self):
        run_dir = self.card.parent.parent
        (run_dir / "run.json").write_text(json.dumps({"dropped": "done in another ticket"}))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("the run was dropped (`dropped` in its run.json: done in another ticket)", err)
        other = run_dir.parent / "r2"
        (other / "cards").mkdir(parents=True)
        self.assertEqual(runner.open_runs_owns(other), [])  # its todo card's owns are not open work
        (run_dir / "run.json").unlink()
        self.assertEqual(runner.open_runs_owns(other), [("src/", run_dir.name)])

    def test_the_feature_map_is_pointed_to_for_the_roles_that_test_and_plan(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"feature_map": "docs/feature-map.md"}))
        dev = runner.prepare(self.w.load(), "dev", self.card).prompt
        self.card.write_text(self.card.read_text().replace("role: dev", "role: reviewer"))
        self.assertNotIn("feature map", runner.prepare(self.w.load(), "reviewer", self.card).prompt)  # no file yet
        (self.w.project / "docs").mkdir(exist_ok=True)
        (self.w.project / "docs" / "feature-map.md").write_text("# Features\n")
        self.assertIn("The project's feature map is `docs/feature-map.md`",
                      runner.prepare(self.w.load(), "reviewer", self.card).prompt)
        self.assertNotIn("feature map", dev)

    def test_an_evidence_folder_the_card_owns_may_not_stay_empty(self):
        from roster import checks
        self.card.write_text(self.card.read_text().replace(
            "owns:\n  - src/\n", "owns:\n  - src/\n  - .roster/runs/r1/evidence/T-1/\n"))
        found = checks.missing_evidence(self.card)
        self.assertEqual(len(found), 1)
        self.assertIn(".roster/runs/r1/evidence/T-1/: the card owns this evidence folder but left it empty", found[0])
        folder = self.card.parent.parent / "evidence" / "T-1"
        folder.mkdir(parents=True)
        self.assertEqual(len(checks.missing_evidence(self.card)), 1)  # a folder with no file is still empty
        (folder / "smoke.txt").write_text("ok\n")
        self.assertEqual(checks.missing_evidence(self.card), [])

    def test_the_limits_run_keeps_the_seat_of_the_run_it_follows(self):
        from roster import limits
        job = runner.prepare(self.w.load(), "dev", self.card)
        job.tier = "senior"
        seen = []
        done = mock.Mock(status="done")
        with mock.patch.object(limits, "check", side_effect=[["src/a.py:1: x"], []]), \
                mock.patch.object(runner, "execute", side_effect=lambda j: seen.append(j) or done):
            runner.limits_round(self.w.load(), job, done, lambda *_: None)
        self.assertEqual(seen[0].tier, "senior")  # the ledger counts the seat mix by it

    def test_a_card_counts_as_running_until_its_limits_and_gate_are_through(self):
        from roster import active, gate, limits
        rel, seen = ".roster/runs/r1/cards/T-1.md", []

        def look(what, result):
            def f(*_):
                seen.append((what, active.running(self.w.project, rel),
                             bool(active.conflict(self.w.project, "c/T-9.md", ["src/a.py"]))))
                return result.pop(0)
            return f
        with mock.patch.object(limits, "check", side_effect=look("limits", [["src/a.py:1: x"], []])), \
                mock.patch.object(gate, "gate", side_effect=look("gate", [""])):
            code, out, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertIn("1 over limits fixed", out)
        self.assertEqual(seen, [("limits", True, True), ("limits", True, True), ("gate", True, True)])
        self.assertFalse(active.running(self.w.project, rel))

    def test_a_project_without_limits_is_not_measured(self):
        code, out, err = self.run_card("long-comment")
        self.assertEqual(code, 0, err)
        self.assertNotIn("limits", out)

    def test_a_finished_card_run_again_before_a_review_asked_for_changes_is_not_a_fix_round(self):
        self.run_card("done")
        self.run_card("done")  # given the answer to its question
        self.assertEqual(self.meta()["attempts"], "1")
        self.card.with_name("T-1.review.md").write_text(
            "---\nid: T-1.review\nrole: reviewer\nstatus: done\nupdated: 2099-01-02T00:00:00Z\nattempts: 1\n"
            "owns: []\n---\n## Result\nVerdict: changes-requested\nP1 x\n")
        self.run_card("done")
        self.assertEqual(self.meta()["attempts"], "2")

    def test_a_run_on_battery_or_low_power_says_so_before_it_starts(self):
        with mock.patch.object(runner, "power_problem", return_value="this Mac is on battery"):
            code, out, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        first, summary = out.splitlines()
        self.assertEqual(first, "# warning: this Mac is on battery")
        self.assertIn("T-1 dev claude/max/sonnet:medium → done", summary)

    def test_the_mac_stays_awake_while_a_worker_runs(self):
        # macOS sleeps after a minute idle and the worker sleeps with it
        record = self.w.project / ".roster" / "caffeinate"
        fake = Path(self.w.tmp.name) / "bin" / "caffeinate"
        fake.write_text(f'#!/bin/sh\necho "$$ $*" > "{record}"\nwhile :; do sleep 0.1; done\n')
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        with mock.patch.object(runner.sys, "platform", "darwin"), runner.awake():
            deadline = time.monotonic() + 10
            while not record.is_file() and time.monotonic() < deadline:
                time.sleep(0.05)
            pid, args = record.read_text().split(" ", 1)
        self.assertEqual(args.strip(), f"-i -s -w {os.getpid()}")
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):  # released when the hold ends
            os.kill(int(pid), 0)
        held = []

        @contextlib.contextmanager
        def awake():
            held.append("start")
            yield
            held.append("end")

        with mock.patch.object(runner, "awake", awake):
            code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertEqual(held, ["start", "end"])

    def test_a_worker_is_marked_and_cannot_start_workers(self):
        self.run_card("done")
        log = (self.w.project / ".roster/runs/r1/logs/T-1.log").read_text()
        self.assertIn('"worker_mark": "1"', log)
        with mock.patch.dict(os.environ, {"ROSTER_WORKER": "1"}):
            code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("`roster run` is for the main session, not a worker", err)

    def test_a_blocked_run_is_not_a_fix_round(self):
        code, _, _ = self.run_card("blocked")
        self.assertEqual((code, self.meta()["status"], self.meta()["attempts"]), (1, "blocked", "0"))
        self.run_card("done")
        self.assertEqual(self.meta()["attempts"], "1")

    def test_a_run_that_did_its_work_and_waits_on_ci_counts_like_a_finished_one(self):
        code, _, _ = self.run_card("waiting")
        self.assertEqual((code, self.meta()["status"], self.meta()["attempts"]), (1, "blocked", "1"))
        self.run_card("done")  # CI passed: reading its result is no fix round
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("done", "1"))

    def review_says(self, result, updated="2026-02-01T00:00:00Z"):
        self.card.write_text(CARD.format(attempts=1).replace("status: todo", "status: done"))
        self.card.with_name("T-1-review.md").write_text(
            f"---\nid: T-1-review\nrole: reviewer\nstatus: done\nupdated: {updated}\nattempts: 1\n"
            f"owns: []\n---\n# T-1-review\n\n## Result\n{result}\n<!-- worker: at most 15 lines -->\n")

    def test_review_findings_go_into_the_card_for_its_fix_round(self):
        self.review_says("Verdict: changes-requested\nP1 src/a.py:1 — off by one — 2 → 3")
        code, out, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertIn("→ done · review findings added (fix round 1) · reply ok", out)
        _, body = card.read(self.card)
        heading = "## Fix round 1 — review findings (from `T-1-review.md`)"
        self.assertEqual(card.section(body, heading),
                         "Verdict: changes-requested\nP1 src/a.py:1 — off by one — 2 → 3")
        self.assertLess(body.index(heading), body.index("## Result"))

    def test_findings_on_a_card_whose_runs_all_stopped_blocked_still_reach_it(self):
        self.review_says("Verdict: changes-requested\nP1 src/a.py:1 — off by one")
        self.card.write_text(self.card.read_text().replace("status: done", "status: blocked")
                             .replace("attempts: 1", "attempts: 0"))
        _, out, _ = self.run_card("blocked")
        self.assertIn("review findings added", out)
        _, body = card.read(self.card)
        self.assertEqual(card.section(body, "## Review findings (from `T-1-review.md`)"),
                         "Verdict: changes-requested\nP1 src/a.py:1 — off by one")
        self.run_card("blocked")
        self.assertEqual(self.card.read_text().count("P1 src/a.py:1 — off by one"), 1)

    def test_a_new_review_after_a_fix_round_that_asked_a_question_reaches_the_card(self):
        self.review_says("Verdict: changes-requested\nP1 src/a.py:1 — off by one")
        self.run_card("blocked")
        self.assertIn("## Fix round 1", self.card.read_text())
        review = self.card.with_name("T-1-review.md")
        review.write_text(review.read_text().replace("2026-02-01T00:00:00Z", "2099-01-03T00:00:00Z")
                          .replace("P1 src/a.py:1 — off by one", "P1 src/a.py:2 — node Ready unchecked"))
        _, out, _ = self.run_card("done")
        self.assertIn("review findings added (fix round 1)", out)
        _, body = card.read(self.card)
        self.assertIn("P1 src/a.py:2 — node Ready unchecked", body)

    def test_every_advisors_findings_go_into_the_round(self):
        self.review_says("Verdict: revise\nP1 D-1 — add tags: [security]")
        self.card.with_name("T-1-review-codex-sub.md").write_text(
            "---\nid: T-1-review-codex-sub\nrole: advisor\nstatus: done\nupdated: 2026-02-01T00:00:00Z\n"
            "attempts: 1\nowns: []\n---\n## Result\nVerdict: revise\nP1 V-1 — wrong port\n")
        self.card.with_name("T-1-review-other.md").write_text(
            "---\nid: T-1-review-other\nrole: advisor\nstatus: done\nupdated: 2026-02-01T00:00:00Z\n"
            "attempts: 1\nowns: []\n---\n## Result\nVerdict: approve\n")
        _, out, _ = self.run_card("done")
        self.assertIn("review findings added (fix round 1)", out)
        _, body = card.read(self.card)
        self.assertEqual(card.section(body, "## Fix round 1 — review findings (from `T-1-review.md`, "
                                            "`T-1-review-codex-sub.md`)"),
                         "From `T-1-review.md`:\nVerdict: revise\nP1 D-1 — add tags: [security]\n\n"
                         "From `T-1-review-codex-sub.md`:\nVerdict: revise\nP1 V-1 — wrong port")

    def test_an_interrupted_command_stops_the_workers_other_threads_wait_on(self):
        proc = subprocess.Popen(["sleep", "600"], start_new_session=True)
        self.addCleanup(runner.STOPPING.clear)
        runner.STOPPING.set()
        with mock.patch.object(runner, "POLL_SECONDS", 0.05), self.assertRaises(KeyboardInterrupt):
            runner.wait_worker(proc, self.card)
        self.assertIsNotNone(proc.poll())

    def test_review_findings_are_copied_only_when_they_ask_for_a_new_round(self):
        for result, updated in (("Verdict: approve", "2026-02-01T00:00:00Z"),  # nothing to fix
                                ("Verdict: changes-requested\nP1 x", "2025-12-01T00:00:00Z")):  # older than the run
            with self.subTest(result=result):
                self.review_says(result, updated)
                _, out, _ = self.run_card("done")
                self.assertNotIn("review findings added", out)
                self.assertNotIn("## Fix round", self.card.read_text())
        # the main session already wrote this round's findings itself
        self.review_says("Verdict: changes-requested\nP1 x")
        self.card.write_text(self.card.read_text().replace("## Result", "## Fix round 1 — mine\nP1 x\n\n## Result"))
        _, out, _ = self.run_card("done")
        self.assertNotIn("review findings added", out)
        self.assertEqual(self.card.read_text().count("## Fix round 1"), 1)

    def test_a_card_can_turn_the_sandbox_off_for_itself(self):
        self.card.write_text(CARD.format(attempts=0).replace("owns:", "sandbox: false\nowns:"))
        _, out, _ = self.run_card("done", "--dry-run")
        self.assertIn("# sandbox off (card)", out)
        self.assertNotIn('"sandbox"', out)
        self.card.write_text(CARD.format(attempts=0))
        _, out, _ = self.run_card("done", "--dry-run")
        self.assertIn('"sandbox":{"enabled":true', out)

    def test_every_run_stays_in_the_log_and_status_adds_them_up(self):
        self.run_card("done")
        self.card.write_text(self.card.read_text().replace("status: done", "status: todo"))
        self.run_card("done")
        log = (self.w.project / ".roster/runs/r1/logs/T-1.log").read_text()
        self.assertEqual(log.count("# roster run dev"), 2)
        self.assertEqual(len(re.findall(r"(?m)^# roster: done after \d+s$", log)), 2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["status", "r1"])
        self.assertIn("T-1              dev      done    attempts 2 (2 runs) · claude/max/sonnet:medium", out.getvalue())
        self.assertIn("· $0.25", out.getvalue())  # 2 × $0.1234

    def test_worker_that_never_updates_the_card_fails_it(self):
        code, out, _ = self.run_card("silent")
        self.assertEqual(code, 1)
        self.assertIn("→ failed", out)
        self.assertIn("reply malformed", out)
        _, body = card.read(self.card)
        self.assertIn("without updating this card", card.section(body, "## Blockers / Questions"))
        self.assertEqual(self.meta()["status"], "failed")

    def test_engine_that_stops_working_leaves_the_card_doing_and_the_attempt_uncounted(self):
        code, out, _ = self.run_card("login")
        self.assertEqual(code, 1)
        self.assertIn("→ doing", out)
        _, body = card.read(self.card)
        self.assertIn("without updating this card: login failed; that is the engine's doing",
                      card.section(body, "## Blockers / Questions"))
        self.assertEqual(self.meta()["status"], "doing")
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("done", "1"))

    def test_change_outside_owns_fails_the_card(self):
        code, out, _ = self.run_card("outside")
        self.assertEqual(code, 1)
        self.assertIn("→ failed", out)
        self.assertIn("OUTSIDE owns: README.md", out)
        self.assertIn("reply says done, card says failed", out)
        _, body = card.read(self.card)
        self.assertIn("roster: changed outside owns: README.md", body)

    def accept(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["accept", str(self.card), *args])
        return code, out.getvalue(), err.getvalue()

    def test_a_card_failed_by_a_change_that_was_not_the_workers_gets_its_status_back(self):
        self.assertEqual(self.run_card("outside")[0], 1)
        code, out, err = self.accept("README.md was the user's own edit")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1 → done (its worker's status) · attempts 1", out)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("done", "1"))
        _, body = card.read(self.card)
        self.assertIn("roster: accepted by the main session as done: README.md was the user's own edit", body)

    def test_an_accepted_run_that_waits_on_ci_counts(self):
        self.assertEqual(self.run_card("outside-waiting")[0], 1)
        code, _, err = self.accept("README.md was another session's")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("blocked", "1"))

    def fixed(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["fixed", str(self.card), *args])
        return code, out.getvalue(), err.getvalue()

    def test_a_small_fix_by_the_main_session_is_recorded_and_reviewed_with_the_card(self):
        self.run_card("done")
        before = self.meta()
        self.card.with_name("T-1.review.md").write_text(
            "---\nid: T-1.review\nrole: reviewer\nstatus: done\nupdated: 2099-01-02T00:00:00Z\nattempts: 1\n"
            "owns: []\n---\n## Result\nVerdict: changes-requested\nP1 src/a.py:1 — off by one\n")
        self.assertTrue(runner.changes_asked(self.card, before))
        (self.w.project / "src/a.py").write_text("fixed by the main session\n")
        with mock.patch.object(card, "now_utc", return_value="2099-01-03T00:00:00Z"):
            code, out, err = self.fixed("P1 src/a.py:1 off by one: 2 → 3")
        self.assertEqual(code, 0, err)
        meta, body = card.read(self.card)
        self.assertEqual((meta["status"], meta["attempts"], meta["base_tree"]),
                         ("done", before["attempts"], before["base_tree"]))
        self.assertNotEqual(meta["head_tree"], before["head_tree"])
        fix = [e for e in events.read() if e["kind"] == "fixed"][-1]
        self.assertEqual(fix["trees"], {"base": meta["base_tree"], "head": meta["head_tree"]})
        self.assertEqual(meta["updated"], "2099-01-03T00:00:00Z")
        self.assertEqual(card.section(body, "## Main session fixes"),
                         "- 2099-01-03T00:00:00Z P1 src/a.py:1 off by one: 2 → 3")
        self.assertIn("T-1 → main-session fix recorded", out)
        self.assertEqual(runner.changes_asked(self.card, meta), [])
        entries = [e for _, e in runner.active._entries(self.w.project) if e.get("main")]
        self.assertEqual([(e["card"], e["owns"]) for e in entries], [(".roster/runs/r1/cards/T-1.md", ["src/a.py"])])
        self.assertLessEqual(entries[0]["start"], (self.w.project / "src/a.py").stat().st_mtime)
        self.assertIsNotNone(entries[0]["end"])

    def done(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["done", str(self.card), *args])
        return code, out.getvalue(), err.getvalue()

    def test_work_done_outside_roster_is_recorded_in_its_card(self):
        from roster import events, review
        with mock.patch.object(card, "now_utc", return_value="2099-01-03T00:00:00Z"):
            code, out, err = self.done("PR #5 merged; make test ok")
        self.assertEqual(code, 0, err)
        meta, body = card.read(self.card)
        self.assertEqual((meta["status"], meta["attempts"]), ("done", "0"))
        self.assertEqual(card.section(body, runner.OUTSIDE), "- 2099-01-03T00:00:00Z PR #5 merged; make test ok")
        self.assertIn("T-1 → done outside roster · not reviewed: `roster review .roster/runs/r1/cards/T-1.md`", out)
        self.assertIn("T-1", review.unreviewed({}, self.card.parent))
        self.assertIn("done outside roster", review.review_card(self.card, meta).read_text())
        self.card.with_name("T-1.review.md").unlink()
        line = status.card_line(self.card.parent.parent, self.card)[0]
        self.assertIn("· outside roster: PR #5 merged; make test ok", line)
        code, out, err = self.done("--review", "codex read-only, evidence/pr5.md")
        self.assertEqual(code, 0, err)
        self.assertIn("reviewed: codex read-only, evidence/pr5.md", out)
        self.assertEqual(review.unreviewed({}, self.card.parent), "")
        self.assertIn("reviewed outside: codex read-only", status.card_line(self.card.parent.parent, self.card)[0])
        self.assertEqual([e["kind"] for e in events.read()], ["outside", "outside"])

    def test_a_card_its_own_run_did_takes_no_outside_record(self):
        self.run_card("done")
        code, _, err = self.done("PR #5")
        self.assertEqual(code, 2)
        self.assertIn("was done by its own run", err)

    def test_a_card_marked_done_by_hand_can_still_be_recorded(self):
        self.card.write_text(self.card.read_text().replace("status: todo", "status: done"))
        code, out, err = self.done("PR #5", "--review", "codex read-only")
        self.assertEqual(code, 0, err)
        self.assertIn("reviewed: codex read-only", out)

    def test_a_cards_first_run_is_told_what_changed_in_its_paths_since_it_was_written(self):
        (self.w.project / "src/a.py").write_text("done in the main session\n")
        later = {"GIT_AUTHOR_DATE": "2026-02-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-02-01T00:00:00Z"}
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "feat: a by hand"],
                       cwd=self.w.project, check=True, env={**os.environ, **later})
        line = status.card_line(self.card.parent.parent, self.card)[0]
        self.assertRegex(line, r"todo +attempts 0 · owns changed since written: \w+ feat: a by hand$")
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertIn("1 change in its paths since written", out)
        section = card.section(card.read(self.card)[1], runner.CHANGED_SINCE)
        self.assertRegex(section, r"- \w+ feat: a by hand")
        self.assertIn("stop `blocked` saying so", section)

    def test_a_commit_merged_on_main_after_the_card_was_written_is_named_from_its_branch(self):
        git(self.w.project, "branch", "work")
        (self.w.project / "src/a.py").write_text("merged on main\n")
        later = {"GIT_AUTHOR_DATE": "2026-02-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-02-01T00:00:00Z"}
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "feat: a on main"],
                       cwd=self.w.project, check=True, env={**os.environ, **later})
        git(self.w.project, "checkout", "-q", "work")
        self.assertEqual(runner.changed_since_written(self.w.project, self.card, self.meta())[0].split(" ", 1)[1],
                         "feat: a on main (on the main branch, not in this checkout)")
        # a card of the same run that ran owns it too: the plan put its work first
        self.card.with_name("T-0.md").write_text("---\nid: T-0\nrole: dev\nstatus: done\nattempts: 1\n"
                                                 "owns:\n  - src/a.py\n---\n## Result\n")
        self.assertEqual(runner.changed_since_written(self.w.project, self.card, self.meta()), [])

    def test_a_running_card_takes_no_main_session_fix(self):
        self.card.write_text(self.card.read_text().replace("status: todo", "status: doing"))
        with mock.patch.object(runner.active, "running", return_value=True):
            code, _, err = self.fixed("x")
        self.assertEqual(code, 2)
        self.assertIn("runs now", err)

    def test_an_accepted_blocked_run_is_not_a_fix_round(self):
        self.assertEqual(self.run_card("outside-blocked")[0], 1)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("failed", "1"))
        code, out, err = self.accept("README.md was another session's")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("blocked", "0"))

    def test_only_a_card_a_roster_check_failed_can_be_accepted(self):
        self.run_card("done")
        code, _, err = self.accept("why")
        self.assertEqual(code, 2)
        self.assertIn("T-1 was not failed by a roster check", err)
        self.assertEqual(self.meta()["status"], "done")

    def test_an_ignored_file_like_env_counts_as_outside_owns(self):
        code, out, _ = self.run_card("dotenv")
        self.assertEqual(code, 1)
        self.assertIn("OUTSIDE owns: .env", out)

    def test_a_dotenv_changed_under_a_lead_is_noted_not_failed(self):
        # a lead writes cards only; its cards may quote `.env` in a command it writes them with
        self.card.write_text(self.card.read_text().replace("role: dev", "role: lead"))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "dotenv"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["run", "lead", str(self.card)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        self.assertIn("owns ok · a dotenv changed while a card-writing role ran (check who changed it): .env",
                      out.getvalue())

    def test_a_file_a_reviewer_never_named_is_someone_elses_change(self):
        # a reviewer only reads: the main session copied design files in while a final review ran
        # (2026-12-01), and the review failed for them
        self.card.write_text(self.card.read_text().replace("role: dev", "role: reviewer"))
        for scenario, code_wanted, said in (
                ("outside", 0, "owns ok · changed meanwhile, not by this read-only worker: README.md"),
                ("outside-named", 1, "OUTSIDE owns: README.md")):
            (self.w.project / "README.md").write_text("x\n")
            self.card.write_text(re.sub(r"^status: .*$", "status: todo", self.card.read_text(), flags=re.M))
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["run", "reviewer", str(self.card)])
            self.assertEqual(code, code_wanted, out.getvalue() + err.getvalue())
            self.assertIn(said, out.getvalue())

    def test_a_tester_that_found_failing_cases_is_done_with_its_gate(self):
        self.card.write_text(self.card.read_text().replace("role: dev", "role: tester"))
        data = json.loads(self.w.global_path.read_text())
        data["roles"]["tester"] = "pattern"
        self.w.global_path.write_text(json.dumps(data))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "gate-fail"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["run", "tester", str(self.card)])
        self.assertEqual(self.meta()["status"], "done", err.getvalue())
        self.assertIn("gate FAIL", out.getvalue())
        self.assertEqual(code, 1)  # a failing gate is not a pass
        self.assertIn("gate FAIL", status.card_line(self.card.parent.parent, self.card)[0])

    def test_a_tester_checked_again_is_told_which_cards_changed_since(self):
        data = json.loads(self.w.global_path.read_text())
        data["roles"]["tester"] = "pattern"
        self.w.global_path.write_text(json.dumps(data))
        self.card.write_text(CARD.format(attempts=1).replace("role: dev", "role: tester")
                             .replace("status: todo", "status: done"))
        card.set_fields(self.card, {"updated": "2026-11-04T10:00:00Z"})
        # its last check ran 09:30 to 10:00: a card finished meanwhile came after what it checked
        logs = self.card.parent.parent / "logs"
        logs.mkdir(exist_ok=True)
        (logs / "T-1.log").write_text("# roster run tester .roster/runs/r1/cards/T-1.md · claude/max/sonnet:medium "
                                      "(profile default) · 2026-11-04T09:30:00Z\n# roster: done after 1800s\n")
        for cid, updated in (("10-old", "2026-11-04T09:00:00Z"), ("70-during", "2026-11-04T09:45:00Z"),
                             ("75-late", "2026-11-04T11:00:00Z")):
            (self.card.parent / f"{cid}.md").write_text(
                f"---\nid: {cid}\nrole: dev\nstatus: done\nupdated: {updated}\nattempts: 1\nowns:\n"
                f"  - src/{cid}.py\n---\n## Result\n")
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "done"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["run", "tester", str(self.card)])
        recheck = card.section(card.read(self.card)[1], runner.RECHECK)
        self.assertIn("- `75-late`: `src/75-late.py`", recheck)
        self.assertIn("- `70-during`: `src/70-during.py`", recheck)
        self.assertNotIn("10-old", recheck)

    def test_a_commit_of_others_to_the_cards_own_paths_is_named_for_its_review(self):
        code, out, err = self.run_card("upstream")
        self.assertEqual(code, 0, err)
        self.assertIn("HEAD moved meanwhile, not by this worker", out)
        self.assertIn("commits of others changed owned paths: src/a.py", out)
        self.assertRegex(card.section(card.read(self.card)[1], "## Upstream changes"),
                         r"^- \S+Z \. [0-9a-f]{8}\.\.[0-9a-f]{8}: src/a\.py$")

    def test_a_half_done_merge_is_warned_about_before_the_card_runs(self):
        (self.w.project / ".git" / "MERGE_HEAD").write_text("0" * 40 + "\n")
        _, out, _ = self.run_card("done")
        self.assertIn("# warning: the repository is in the middle of a merge, rebase or cherry-pick", out)

    def test_an_ignored_file_a_tool_rewrote_is_noted_not_failed(self):
        code, out, err = self.run_card("build-output")
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok · ignored files changed (tool output, never committed): app.tsbuildinfo", out)

    def test_a_long_list_of_ignored_files_is_cut_short(self):
        self.assertEqual(runner.few(["a", "b", "c", "d", "e"]), "a, b, c and 2 more")
        self.assertEqual(runner.few(["a", "b"]), "a, b")

    def test_an_ignore_rule_added_mid_run_is_not_a_change(self):
        (self.w.project / "notes.txt").write_text("mine\n")
        (self.w.project / "notes").mkdir()
        (self.w.project / "notes" / "a.md").write_text("mine\n")
        code, out, err = self.run_card("exclude")
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok", out)

    def test_a_directory_ignored_by_the_end_of_the_run_is_not_watched(self):
        shim = self.w.project / "web" / "pkgs" / ".bin" / "eslint"
        shim.parent.mkdir(parents=True)
        shim.write_text("#!/bin/sh\nexec eslint\n")
        code, out, err = self.run_card("ignored-dir-mid-run")
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok", out)

    def test_ignored_directories_are_not_watched(self):
        code, out, _ = self.run_card("ignored-dir")
        self.assertEqual(code, 0)
        self.assertIn("owns ok", out)

    def test_a_worker_that_commits_fails_the_card(self):
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.w.project, capture_output=True,
                              text=True).stdout.strip()
        code, out, _ = self.run_card("commit")
        self.assertEqual(code, 1)
        self.assertIn("→ failed", out)
        self.assertIn("owns ok · HEAD MOVED", out)
        _, body = card.read(self.card)
        self.assertIn(f"roster: the worker changed git history (HEAD {head[:8]} → ", body)

    def test_a_commit_another_session_makes_meanwhile_is_not_blamed(self):
        # the main session commits a finished card while this one runs; this worker ran no git
        code, out, _ = self.run_card("commit-meanwhile")
        self.assertEqual(code, 0, out)
        self.assertIn("owns ok · HEAD moved meanwhile, not by this worker", out)
        self.assertNotIn("roster:", card.read(self.card)[1])

    def test_a_file_already_dirty_before_the_run_is_not_blamed(self):
        (self.w.project / "README.md").write_text("my own edit\n")
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 0)
        self.assertIn("owns ok", out)

    def test_a_symlink_to_an_owned_file_is_not_changed_by_editing_that_file(self):
        (self.w.project / "src").mkdir(exist_ok=True)
        (self.w.project / "src" / "T-1.txt").write_text("old\n")
        (self.w.project / "AGENTS.md").symlink_to("src/T-1.txt")  # like AGENTS.md → CLAUDE.md
        code, out, err = self.run_card("slow-own")
        self.assertEqual(code, 0, out + err)
        self.assertIn("owns ok", out)

    def test_repointing_a_symlink_outside_owns_is_a_change(self):
        (self.w.project / "AGENTS.md").symlink_to("README.md")
        (self.w.project / "src").mkdir(exist_ok=True)
        snap = runner.snapshot(self.w.project, [self.w.project])
        (self.w.project / "AGENTS.md").unlink()
        (self.w.project / "AGENTS.md").symlink_to("src/other.md")
        after = runner.snapshot(self.w.project, [self.w.project])
        self.assertIn("AGENTS.md", runner.changed_outside(snap, after, ["src/"], "card.md", self.w.project))

    def test_roster_agent_files_another_tool_writes_are_not_outside_owns(self):
        code, out, _ = self.run_card("agents")
        self.assertEqual(code, 0, out)
        self.assertIn("owns ok", out)

    def test_malformed_reply_is_reported_but_the_card_decides(self):
        code, out, _ = self.run_card("badreply")
        self.assertEqual(code, 0)
        self.assertIn("→ done · reply malformed", out)

    def test_two_fix_rounds_then_refuse(self):
        self.card.write_text(CARD.format(attempts=3).replace("status: todo", "status: failed"))
        before = self.card.read_text()
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 3)
        self.assertIn("fix rounds are used up", out)
        self.assertEqual(self.card.read_text(), before)
        self.card.write_text(CARD.format(attempts=2))
        self.assertEqual(self.run_card("done")[0], 0)
        self.assertEqual(self.meta()["attempts"], "3")

    def test_a_done_card_a_review_sends_back_after_two_fix_rounds_is_refused(self):
        self.card.write_text(CARD.format(attempts=3).replace("status: todo", "status: done"))
        review = self.card.with_name("T-1.review.md")
        review.write_text("---\nid: T-1.review\nrole: reviewer\nstatus: done\nattempts: 3\nupdated: 2026-06-01T00:00:00Z\n"
                          "owns: []\n---\n## Result\nVerdict: changes-requested\nP1 src/a.py:1 — still wrong\n")
        code, out, _ = self.run_card("done")
        self.assertEqual(code, 3)
        self.assertIn("fix rounds are used up", out)
        # without a review asking for changes it is a check again, not a fix round
        review.write_text(review.read_text().replace("changes-requested\nP1 src/a.py:1 — still wrong", "approve"))
        self.assertEqual(self.run_card("done")[0], 0)

    def test_a_plan_its_critique_sends_back_after_two_fix_rounds_waits_on_the_user(self):
        self.card.write_text(CARD.format(attempts=3).replace("role: dev", "role: lead")
                             .replace("status: todo", "status: done"))
        review = self.card.with_name("T-1.review.md")
        review.write_text("---\nid: T-1.review\nrole: advisor\nstatus: done\nattempts: 3\nupdated: 2026-06-01T00:00:00Z\n"
                          "owns: []\n---\n## Result\nVerdict: revise\nP1 T-2 — still unclear\n")

        def run_lead():
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "done"}), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                return cli.main(["run", "lead", str(self.card)]), out.getvalue()
        code, out = run_lead()
        self.assertEqual(code, 3)
        self.assertIn("the critique still asks for changes", out)
        # run again with no critique asking for changes (the user added to the Goal): not a fix round
        review.write_text(review.read_text().replace("revise\nP1 T-2 — still unclear", "approve"))
        self.assertEqual(run_lead()[0], 0)

    def test_refused_runs_leave_the_card_alone(self):
        before = self.card.read_text()
        with mock.patch.dict(os.environ):
            os.environ.pop("GW_KEY", None)
            code, _, err = self.run_card("done", "--provider", "company", "--model", "sonnet")
        self.assertEqual(code, 2)
        self.assertIn("GW_KEY is not set", err)
        code, _, err = self.run_card("done", "--engine", "http", "--provider", "openrouter", "--model", "deepseek")
        self.assertEqual(code, 2)
        self.assertIn("use `roster ask`", err)
        self.assertEqual(self.card.read_text(), before)

    def test_card_without_owns_is_refused(self):
        self.card.write_text(CARD.format(attempts=0).replace("owns:\n  - src/\n", ""))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("has no `owns` list", err)


class PlanReviewTest(RunnerBase):
    """A dev card of a run the lead planned waits until an advisor has critiqued the plan."""

    def plan(self, cards=3, judgment=False):
        cards_dir = self.card.parent
        (cards_dir / "L-1.md").write_text(
            "---\nid: L-1\nrole: lead\nstatus: done\nupdated: 2026-01-01T00:00:00Z\nattempts: 1\n"
            "owns:\n  - .roster/runs/r1/cards/\n---\n# L-1\n\n## Result\n\n## Blockers / Questions\n")
        for n in range(2, cards + 1):
            (cards_dir / f"T-{n}.md").write_text(CARD.format(attempts=0).replace("T-1", f"T-{n}"))
        if judgment:
            self.card.write_text(self.card.read_text().replace("# T-1\n", "# T-1\nreview: judgment — auth\n"))

    def advisor(self, status, name="L-1-review"):
        (self.card.parent / f"{name}.md").write_text(
            f"---\nid: {name}\nrole: advisor\nstatus: {status}\nupdated: 2026-01-02T00:00:00Z\nattempts: 1\n"
            f"owns: []\n---\n## Result\nVerdict: approve\n")

    def test_a_planned_card_waits_for_the_advisor(self):
        self.plan()
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("the plan of L-1 has not been critiqued: run `roster review .roster/runs/r1/cards/L-1.md` "
                      "first, or pass --skip-plan-review \"<what the user said>\" if the user said to skip it", err)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("todo", "0"))
        code, out, _ = self.run_card("done", "--dry-run")  # a dry run shows the command, and what stops it
        self.assertEqual(code, 0)
        self.assertIn("# warning: a real run is refused: the plan of L-1 has not been critiqued", out)
        self.assertNotIn("is refused", self.run_card("done", "--dry-run", "--skip-plan-review", "skip it")[1])
        lead = self.card.parent / "L-1.md"
        asked = lead.read_text()
        lead.write_text(asked + "- Q1: which store? — recommended: S3\n")
        out = self.run_card("done", "--dry-run", "--skip-plan-review", "skip it")[1]
        self.assertIn("# warning: a real run is refused: L-1 has questions for the user with no answer: Q1", out)
        lead.write_text(asked)
        self.advisor("doing")  # an unfinished critique does not count
        self.assertEqual(self.run_card("done")[0], 2)
        self.advisor("done", "L-1-review-codex-sub")  # any advisor's finished critique does
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)

    def test_a_card_started_before_the_cards_its_lead_line_runs_it_after_is_warned(self):
        self.plan()
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace(
            "## Result\n", "## Result\n- T-1 dev — the thing — after: T-2, T-3 — review: pattern\n"
                           "- T-2 dev — first — review: pattern\n"))
        self.advisor("done")
        code, out, err = self.run_card("done")  # the main session may start it early on purpose
        self.assertEqual(code, 0, err)
        self.assertIn("# warning: T-1 runs after T-2, T-3 (the lead's Result line), which are not done yet", out)
        for n in (2, 3):
            other = self.card.parent / f"T-{n}.md"
            other.write_text(other.read_text().replace("status: todo", "status: done"))
        self.assertNotIn("runs after", self.run_card("done")[1])

    def test_a_final_check_started_while_a_dev_card_of_its_run_runs_is_warned(self):
        # a fix card written after the plan has no Result line, so `after:` cannot hold the final
        # check back: it checked a tree another card was still changing
        cards = self.card.parent
        final = cards / "80-final-check.md"
        final.write_text("---\nid: 80-final-check\nrole: tester\nstatus: todo\nowns: []\n---\n")
        for cid, status in (("92-fix", "doing"), ("90-handoff", "todo"), ("91-stale", "doing")):
            (cards / f"{cid}.md").write_text(f"---\nid: {cid}\nrole: dev\nstatus: {status}\nowns: []\n---\n")
        root = cards.parents[3]
        active.register(root, "r1", (cards / "92-fix.md").relative_to(root).as_posix(), [])
        self.assertEqual(runner.not_yet(final),
                         "80-final-check checks the run while 92-fix still runs: its change is not in "
                         "what this check sees")
        self.assertIsNone(runner.not_yet(cards / "92-fix.md"))  # only a final check

    def test_a_number_that_says_the_wrong_thing_about_the_final_check_is_warned(self):
        cards = self.card.parent
        final = cards / "80-final-check.md"
        final.write_text("---\nid: 80-final-check\nrole: tester\nstatus: todo\nowns: []\n---\n")
        def write(cid, status="todo", attempts=0):
            path = cards / f"{cid}.md"
            path.write_text(f"---\nid: {cid}\nrole: dev\nstatus: {status}\nattempts: {attempts}\nowns: []\n---\n")
            return path
        self.assertIn("8x reads as after the final check", runner.misnumbered(write("85-stg3-verify")))
        self.assertIsNone(runner.misnumbered(write("75-stg3-verify")))  # work the check will see
        self.assertIsNone(runner.misnumbered(write("90-p2-followup")))  # a review's follow-up, any time
        self.assertIsNone(runner.misnumbered(final))
        final.write_text(final.read_text().replace("status: todo", "status: done"))
        self.assertIn("80-final-check already ran, so a card written now is a 9x",
                      runner.misnumbered(write("78-late-step")))
        self.assertIsNone(runner.misnumbered(write("60-done-step", "done", 1)))  # worked before the check
        self.assertIsNone(runner.misnumbered(write("92-english-paths")))

    def test_cards_that_own_one_path_with_no_after_between_them_are_a_plan_problem(self):
        self.plan()
        from roster import review
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace(
            "## Result\n", "## Result\n- T-1 dev — base — after: none — review: pattern\n"
                           "- T-2 dev — on top — after: T-1 — review: pattern\n"
                           "- T-3 dev — beside — after: none — review: pattern\n"))
        (self.card.parent / "T-9.md").write_text(CARD.format(attempts=0).replace("T-1", "T-9"))  # a later fix card
        found = [p for p in runner.plan_problems(self.card.parent) if "no `after:`" in p]
        self.assertEqual(len(found), 2, found)
        self.assertTrue(found[0].startswith("T-1 and T-3 both own src/ but no `after:` orders them"), found)
        self.assertTrue(found[1].startswith("T-2 and T-3 both own src"), found)
        self.assertIn("put the one that goes second `after:` the other in the lead's Result line", found[0])
        self.assertIn("list each as a finding (P1 unless", review.plan_card(lead, card.read(lead)[0]).read_text())
        self.advisor("done")
        code, out, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertIn("# warning: T-1 and T-3 both own src", out)
        self.assertNotIn("T-2 and T-3", out)  # only what concerns the card that starts
        lead.write_text(lead.read_text().replace("beside — after: none", "beside — after: T-2"))
        self.assertEqual([p for p in runner.plan_problems(self.card.parent) if "no `after:`" in p], [])

    def test_a_result_line_may_name_a_card_by_its_number_alone(self):
        cards = self.card.parent
        (cards / "L-1.md").write_text("---\nid: L-1\nrole: lead\nstatus: done\nowns: []\n---\n## Result\n"
                                      "- `10-base` dev — base — after: none\n"
                                      "- `20` dev — on top — after: 10\n"
                                      "- 30-side dev — beside — after: 10, 2x, 9\n")
        for cid, status in (("10-base", "todo"), ("20-top", "todo"), ("30-side", "todo")):
            (cards / f"{cid}.md").write_text(f"---\nid: {cid}\nrole: dev\nstatus: {status}\nowns: [src/]\n---\n")
        # a card's reviews share its number but are no other card of the plan (`10a` stayed the dev card's
        # number once 10a-route-wording.review.md existed, 12-19)
        for rid in ("10-base.review", "10-base.review-agy"):
            (cards / f"{rid}.md").write_text(f"---\nid: {rid}\nrole: reviewer\nstatus: done\nowns: []\n---\n")
        problems = runner.plan_problems(cards)
        self.assertFalse([p for p in problems if "no `after:` orders" in p and "10-base" in p], problems)
        self.assertIn("`after:` names 2x, 9, which is no card of the run (or the number of several): write the "
                      "card's id, or a number only one card has", problems)
        self.assertIn("20-top runs after 10-base", runner.not_yet(cards / "20-top.md"))

    def test_a_plan_with_dev_cards_names_its_threat_model(self):
        # a one-person benchmark tool took five review rounds of ever rarer races and symlink
        # attacks: nothing told the reviewer who could reach it
        self.plan(cards=1)
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace("## Result\n", "## Result\n- T-1 dev — a — after: none — review: pattern\n"))
        missing = [p for p in runner.plan_problems(self.card.parent) if "threat model" in p]
        self.assertEqual(len(missing), 1, missing)
        self.assertIn("who can reach its inputs, files and network", missing[0])
        lead.write_text(lead.read_text().replace(
            "## Result\n", "## Definitions\n- **Threat model**: one person on their own machine; a failure costs a rerun\n\n"
                           "## Result\n"))
        self.assertEqual([p for p in runner.plan_problems(self.card.parent) if "threat model" in p], [])

    def test_an_after_loop_is_a_plan_problem_not_a_crash(self):
        self.plan(cards=2)
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace(
            "## Result\n", "## Result\n- T-1 dev — a — after: T-2 — review: pattern\n"
                           "- T-2 dev — b — after: T-1 — review: pattern\n"))
        found = runner.plan_problems(self.card.parent)
        self.assertEqual([p for p in found if "loops" in p], [
            "`after:` loops through T-1, T-2: none of them can start; break the loop in the lead's Result line"])

    def test_a_final_check_runs_after_every_dev_card_before_it(self):
        self.plan(cards=2)
        lead = self.card.parent / "L-1.md"
        (self.card.parent / "80-final-check.md").write_text(
            CARD.format(attempts=0).replace("T-1", "80-final-check").replace("role: dev", "role: tester")
            .replace("  - src/", "  - evidence/"))
        lead.write_text(lead.read_text().replace(
            "## Result\n", "## Result\n- T-1 dev — a — after: none — review: pattern\n"
                           "- T-2 dev — b — after: T-1 — review: pattern\n"
                           "- 80-final-check tester — all — after: T-1 — review: none\n"))
        self.assertEqual([p for p in runner.plan_problems(self.card.parent) if "final-check checks" in p], [
            "80-final-check checks the whole run but is not `after:` T-2: add them (or a card that runs "
            "after them) to its `after:` in the lead's Result line"])
        t2 = self.card.parent / "T-2.md"
        t2.write_text(t2.read_text().replace("status: todo", "status: done"))
        self.assertEqual([p for p in runner.plan_problems(self.card.parent, pending=True) if "final-check checks" in p],
                         [])  # T-2 is done: nothing left to order

    def test_a_cards_own_text_is_checked_against_the_plan(self):
        self.plan(cards=2)
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace(
            "## Result\n", "## Definitions\n- restore: only the rows the check added, by id, never the whole table\n\n"
                           "## Result\n- T-1 dev — a — after: none — review: pattern\n"
                           "- T-2 dev — b — after: T-1 — review: pattern\n"))
        good = ("# T-{n}\n\n## Goal\nx\n\n## Definition of Done\n- [ ] `make test` passes\n\n## Result\n")
        self.card.write_text(self.card.read_text().split("# T-1")[0] + good.format(n=1).replace(
            "`make test` passes", "`git diff | grep -c TODO` is 0\n- [ ] `go test ./...` passes\n"
                                  "- restore: only the rows the check added, by id, never the whole table"))
        t2 = self.card.parent / "T-2.md"
        t2.write_text(t2.read_text().split("# T-2")[0] + "# T-2\n\n## Result\n")
        rules = [{"pattern": r"\bgo test\b", "why": "Go checks run through make"}]
        found = runner.plan_problems(self.card.parent, rules=rules)
        self.assertIn("T-1: its Definition of Done greps a `git diff` without keeping only added lines", "\n".join(found))
        self.assertIn("T-1: its Definition of Done has `- [ ] `go test ./...` passes`, which the project's "
                      "plan_rules refuse: Go checks run through make", found)
        self.assertIn("T-1 restates 1 line(s) of the lead's `## Definitions`", "\n".join(found))
        self.assertIn("T-2 has no ## Goal or ## Definition of Done section", "\n".join(found))
        self.assertNotIn("T-1 has no", "\n".join(found))

    def test_owned_files_in_a_worktree_not_made_yet_are_one_plan_problem(self):
        root = self.w.project
        for f in ("src/a.py", "src/b.py", "lib/deep.py"):
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text("x\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "files")
        tree = ".worktrees/fix"
        planned = {"T-1": ({"role": "dev"}, [f"{tree}/src/a.py", f"{tree}/src/b.py", f"{tree}/src/new.py"]),
                   "T-2": ({"role": "dev"}, [f"{tree}/src/deep.py"])}  # a wrong folder inside it
        found = runner.owned_file_problems(self.card.parent, ["T-1", "T-2"], planned)
        self.assertEqual(len(found), 2, found)
        self.assertIn(f"T-2 owns {tree}/src/deep.py, which does not exist; the repository has lib/deep.py", found[0])
        self.assertIn(f"2 owned file(s) lie in {tree}/, which does not exist; the same paths are in the repository",
                      found[1])

    def test_a_card_that_changes_a_file_but_not_its_own_test_or_owns_a_missing_path_is_a_plan_problem(self):
        # 6 of 15 blocked stops (2026-12-01..03) were a change breaking the changed file's own test the
        # card did not own; a 91-runbook-drift card owned scripts/preflight-test.sh, which lives in tests/
        self.plan(cards=2)
        root = self.w.project
        for f in ("src/SelectionButton.tsx", "tests/components/selection-button.test.tsx", "src/engine.py",
                  "tests/test_engine.py", "scripts/tests/preflight-test.sh", "src/README.md", "docs/README.md"):
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text("x\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "files")
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace("## Result\n", "## Result\n- T-1 dev — a — after: none — review: pattern\n"
                                                 "- T-2 dev — b — after: T-1 — review: pattern\n"))
        def owns(cid, paths):
            p = self.card.parent / f"{cid}.md"
            text = re.sub(r"owns:\n(  - .*\n)*", "owns:\n" + "".join(f"  - {x}\n" for x in paths), p.read_text())
            p.write_text(text)
        owns("T-1", ["src/SelectionButton.tsx", "src/engine.py", "scripts/preflight-test.sh", "docs/new.md"])
        owns("T-2", ["tests/test_engine.py", "src/README.md"])
        found = "\n".join(runner.plan_problems(self.card.parent))
        self.assertIn("T-1 changes src/SelectionButton.tsx but owns not its test "
                      "tests/components/selection-button.test.tsx", found)
        self.assertNotIn("its test tests/test_engine.py", found)  # T-2 owns it
        self.assertIn("T-1 owns scripts/preflight-test.sh, which does not exist; the repository has "
                      "scripts/tests/preflight-test.sh", found)
        self.assertNotIn("docs/new.md", found)  # a new file of its own: nothing like it exists
        self.assertNotIn("README.md, which", found)  # a name too common to point anywhere

    def test_an_index_file_or_a_file_in_another_repo_is_matched_only_with_its_own_test(self):
        # a frontend card changing pages/VerifyToken/index.tsx was told to own another repo's
        # components/CellWithTooltip/index.test.tsx (2026-12-21)
        self.plan(cards=1)
        root = self.w.project
        for f in ("src/components/pages/Verify/index.tsx", "src/components/Cell/index.test.tsx",
                  "src/components/Box/index.tsx", "src/components/Box/__tests__/index.test.tsx",
                  "src/components/Pay.tsx"):
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text("x\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "files")
        other = root / "cms"
        (other / "src/components").mkdir(parents=True)
        (other / "src/components/pay.test.tsx").write_text("x\n")
        git(other, "init", "-q")
        git(other, "add", "-A")
        git(other, "commit", "-qm", "files")
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace("## Result\n", "## Result\n- T-1 dev — a — after: none — review: pattern\n"))
        p = self.card.parent / "T-1.md"
        p.write_text(re.sub(r"owns:\n(  - .*\n)*", "owns:\n  - src/components/pages/Verify/index.tsx\n"
                            "  - src/components/Box/index.tsx\n  - src/components/Pay.tsx\n  - cms/x.md\n",
                            p.read_text()))
        found = "\n".join(runner.plan_problems(self.card.parent))
        self.assertNotIn("Cell/index.test.tsx", found)
        self.assertNotIn("pay.test.tsx", found)
        self.assertIn("T-1 changes src/components/Box/index.tsx but owns not its test "
                      "src/components/Box/__tests__/index.test.tsx", found)

    def plan_for_warnings(self):
        # T-1 changes a shared file and two manifests; T-2 runs after T-1, T-4 after T-2, T-3 beside them
        self.plan(cards=4)
        root = self.w.project
        for f in ("lib/shared/util.py", "apps/web/package.json", "pnpm-lock.yaml", "svc/go.mod", "svc/go.sum",
                  "tools/go.mod", "go.sum"):
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text("x\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "files")
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text().replace("## Result\n", "## Result\n- T-1 dev — a — after: none — review: pattern\n"
                                                 "- T-2 dev — b — after: T-1 — review: pattern\n"
                                                 "- T-3 dev — c — after: none — review: pattern\n"
                                                 "- T-4 dev — d — after: T-2 — review: pattern\n"))
        def write(cid, owns, goal, dod="- [ ] `make test` passes"):
            p = self.card.parent / f"{cid}.md"
            head = re.sub(r"owns:\n(  - .*\n)*", "owns:\n" + "".join(f"  - {x}\n" for x in owns), p.read_text())
            p.write_text(head.split(f"# {cid}")[0] + f"# {cid}\n\n## Goal\n{goal}\n\n## Definition of Done\n{dod}\n\n"
                                                     "## Result\n")
        write("T-1", ["lib/shared/util.py", "apps/web/package.json", "svc/go.mod", "tools/go.mod", "src/"], "x",
              "- [ ] `pnpm test || true` passes\n- [ ] `make check | tail -5` exits 0\n"
              "- [ ] `grep -q x f || echo missing` prints nothing\n"
              "- [ ] `set -o pipefail; make check | tail -5` exits 0\n- [ ] `make check` exits 0")
        write("T-2", ["docs/"], "call `lib/shared/util.py` as T-1 leaves it")
        write("T-3", ["docs/b/"], "call `lib/shared/util.py:42`, read `src/a.py`, see https://example.com/lib/shared/x")
        write("T-4", ["lib/"], "uses `lib/shared/util.py`")  # after T-1 through T-2; it owns the folder anyway
        return self.card.parent

    def test_plan_warnings_not_yet_measured_stay_off(self):
        cards = self.plan_for_warnings()
        found = "\n".join(runner.plan_problems(cards))
        for words in ("whose command passes even when", "which T-1 owns, but no", "which a change of its dependencies"):
            self.assertNotIn(words, found)

    def test_a_masked_definition_of_done_command_is_warned_when_turned_on(self):
        cards = self.plan_for_warnings()
        with mock.patch.object(runner, "PLAN_WARNINGS_ON", {"dod-masked"}):
            found = [p for p in runner.plan_problems(cards) if "whose command passes even when" in p]
        self.assertEqual(found, ["T-1: its Definition of Done has `- [ ] `pnpm test || true` passes`, whose command "
                                 "passes even when the check fails (`|| true`, `; exit 0`, a pipe into `tail`/`tee` "
                                 "without pipefail): let the command's own exit status decide"])
        for line, masked in (("`make check | tail -5` exits 0", True), ("`pnpm vitest --passWithNoTests` passes", True),
                             ("`make lint; exit 0`", True), ("`grep -q x f || echo missing` prints nothing", False),
                             ("`set -o pipefail; make check | tail -5` exits 0", False),
                             ("`make check` exits 0", False), ("`npm run build -- --mode=true` passes", False)):
            hit = bool(runner.DOD_MASKED.search(line) or (runner.DOD_PIPED.search(line) and runner.DOD_EXIT.search(line)
                                                          and "pipefail" not in line))
            self.assertEqual(hit, masked, line)

    def test_a_card_that_names_a_file_another_card_changes_without_after_is_warned_when_turned_on(self):
        cards = self.plan_for_warnings()
        with mock.patch.object(runner, "PLAN_WARNINGS_ON", {"unordered-path"}):
            found = [p for p in runner.plan_problems(cards) if "owns, but no `after:`" in p]
        # T-2 runs after T-1, T-4 after T-1 through T-2; src/ is too broad to say which file; no URL
        self.assertEqual(found, ["T-3 names lib/shared/util.py, which T-1 owns, but no `after:` orders them: put T-3 "
                                 "`after:` T-1 if it needs T-1's change, or say in T-3 that it reads the file as it "
                                 "is now"])

    def test_a_manifest_changed_without_its_lock_file_is_warned_when_turned_on(self):
        cards = self.plan_for_warnings()
        with mock.patch.object(runner, "PLAN_WARNINGS_ON", {"companion"}):
            found = [p for p in runner.plan_problems(cards) if "which a change of its dependencies" in p]
        # the workspace lock sits above the package; a go.sum counts only beside its go.mod
        self.assertEqual([p.split(" but owns not ")[1].split(",")[0] for p in found], ["pnpm-lock.yaml", "svc/go.sum"])
        self.assertEqual(runner.companions("tools/go.mod", ["go.sum", "tools/go.mod"]), [])
        t1 = cards / "T-1.md"
        t1.write_text(t1.read_text().replace("  - src/\n", "  - src/\n  - pnpm-lock.yaml\n  - svc/go.sum\n"))
        with mock.patch.object(runner, "PLAN_WARNINGS_ON", {"companion"}):
            self.assertEqual([p for p in runner.plan_problems(cards) if "which a change of its dependencies" in p], [])

    def test_a_diff_grep_that_keeps_only_added_or_removed_lines_is_no_plan_problem(self):
        # 2026-12-01: `grep -c '^-|'` counts removed table rows on purpose
        for line, bad in (("`git diff | grep -c TODO` is 0", True),
                          ("`git diff -U0 -- a.md | grep -c '^+|'` prints 1", False),
                          ("`git diff -U0 -- docs/adr/README.md | grep -c '^-|'` prints 0", False),
                          ("`git diff | grep -E '^[+-]x'` prints nothing", False)):
            self.assertEqual(bool(runner.GREP_DIFF.search(line)), bad, line)

    def test_a_planned_card_waits_until_every_question_of_the_lead_is_answered(self):
        self.plan(cards=1)  # a one-card plan needs no critique, but its questions still hold it
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text() + "- Q1: limit edits to 10 minutes? — recommended: yes (T-1)\n"
                                           "- Q2: resize GIFs? — recommended: no\n"
                                           "- Assumed: the folder is `post`\n")
        code, _, err = self.run_card("done", "--skip-plan-review", "skip it")  # skipping the critique skips no question
        self.assertEqual(code, 2)
        self.assertIn("L-1 has questions for the user with no answer: Q1, Q2", err)
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("todo", "0"))
        lead.write_text(lead.read_text() + "- A1: yes (user, 2026-12-04)\n")
        self.assertIn("no answer: Q2", self.run_card("done")[2])
        lead.write_text(lead.read_text().replace("status: done", "status: blocked") + "* A2: as recommended\n")
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)
        self.assertIn("status: done", lead.read_text())  # answered: the plan's first card settles its lead

    def test_free_form_questions_of_older_leads_hold_nothing(self):
        self.plan(cards=1)
        lead = self.card.parent / "L-1.md"
        lead.write_text(lead.read_text() + "- Q1 (card 70, the user decides): limit edits?\n")
        self.assertEqual(self.run_card("done")[0], 0)

    def test_the_user_can_skip_the_critique(self):
        self.plan()
        code, _, err = self.run_card("done", "--skip-plan-review", "  ")
        self.assertEqual(code, 2)
        self.assertIn("--skip-plan-review needs what the user said", err)
        code, out, err = self.run_card("done", "--skip-plan-review", "user: run it, critique later")
        self.assertEqual(code, 0, err)
        self.assertIn("plan review skipped: user: run it, critique later", out)
        from roster import events
        event = json.loads(events.path().read_text().splitlines()[-1])
        self.assertIn("plan review skipped: user: run it, critique later", event["staffing"])

    def test_a_one_card_plan_needs_a_critique_only_for_judgment_or_security(self):
        self.plan(cards=1)
        self.assertEqual(self.run_card("done")[0], 0)
        self.card.write_text(CARD.format(attempts=0))
        self.plan(cards=1, judgment=True)
        self.assertEqual(self.run_card("done")[0], 2)

    def test_a_small_plan_of_two_pattern_cards_needs_no_critique(self):
        self.plan(cards=2)
        self.assertEqual(self.run_card("done")[0], 0)
        self.card.write_text(CARD.format(attempts=0))
        self.plan(cards=2, judgment=True)
        self.assertEqual(self.run_card("done")[0], 2)

    def test_a_judgment_card_added_after_the_critique_waits_for_another_round(self):
        self.plan()
        from roster import review
        lead = self.card.parent / "L-1.md"
        self.card.unlink()  # the plan the advisor reads holds T-2 only
        advisor = review.plan_card(lead, card.read(lead)[0])
        card.set_fields(advisor, {"status": "done"})
        self.card.write_text(CARD.format(attempts=0).replace("# T-1\n", "# T-1\nreview: judgment — auth\n"))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("T-1 needs a judgment review and was added after the plan of L-1 was critiqued: run "
                      "`roster review .roster/runs/r1/cards/L-1.md` again", err)
        os.utime(self.card.parent / "T-2.md", (1, 1))  # written before that round ended
        os.utime(lead, (1, 1))
        review.plan_card(lead, card.read(lead)[0])  # the next round lists the card, marked as new
        self.assertIn("/T-1.md` (added since the last round)", advisor.read_text())
        self.assertIn("/T-2.md`\n", advisor.read_text())
        self.assertIn("critique in full the cards marked added or changed", advisor.read_text())
        self.assertEqual(self.run_card("done")[0], 2)  # listed, but that round has not finished
        card.set_fields(advisor, {"status": "done"})
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)

    def test_a_judgment_card_added_after_the_final_review_needs_no_more_critique(self):
        self.plan()
        from roster import review
        lead = self.card.parent / "L-1.md"
        self.card.unlink()
        card.set_fields(review.plan_card(lead, card.read(lead)[0]), {"status": "done"})
        (self.card.parent / "L-1.final-review.md").write_text(
            "---\nid: L-1.final-review\nrole: reviewer\nstatus: done\nattempts: 1\nowns: []\n---\n"
            "## Result\nVerdict: changes-requested\nP1 x\n")
        self.card.write_text(CARD.format(attempts=0).replace("# T-1\n", "# T-1\nreview: judgment — auth\n"))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)

    def test_a_later_critique_round_reads_what_changed_since_the_last(self):
        self.plan()
        from roster import review
        lead = self.card.parent / "L-1.md"
        advisor = review.plan_card(lead, card.read(lead)[0])
        card.set_fields(advisor, {"status": "done", "updated": "2026-10-30T12:00:00Z"})
        before = dt.datetime(2026, 10, 30, 11, tzinfo=dt.timezone.utc).timestamp()
        for p in self.card.parent.glob("[LT]-*.md"):
            os.utime(p, (before, before))
        body = card.read(review.plan_card(lead, card.read(lead)[0]))[1]
        self.assertNotIn("since the last round", body)  # nothing changed: the round reads it all
        self.assertNotIn("A later round", body)
        # nothing changed, but the last round named a P1: this one checks that P1 alone
        card.set_section(advisor, "## Result", "Verdict: revise\nP1 T-3 — waits on run r2's card 70")
        card.set_fields(advisor, {"status": "done"})
        body = card.read(review.plan_card(lead, card.read(lead)[0]))[1]
        self.assertIn("no card of this plan changed since the last: say for each P0/P1", body)
        card.set_section(advisor, "## Result", "Verdict: approve")
        card.set_fields(advisor, {"status": "done"})
        for p in self.card.parent.glob("[LT]-*.md"):
            os.utime(p, None)
        self.card.write_text(self.card.read_text().replace("# T-1\n", "# T-1\nrevised\n"))
        t2 = self.card.parent / "T-2.md"
        t2.write_text(t2.read_text().replace("status: todo", "status: done"))  # T-2 ran since
        body = card.read(review.plan_card(lead, card.read(lead)[0]))[1]
        self.assertIn("/T-1.md` (changed since the last round)", body)
        self.assertIn("/T-2.md`\n", body)
        self.assertIn("/T-3.md`\n", body)
        self.assertIn("L-1.md` (the lead card: the goal and its Result)\n", body)
        self.assertIn("other cards only where the marked ones meet them", body)
        card.set_fields(advisor, {"status": "done"})
        (self.card.parent / "T-4.md").write_text(CARD.format(attempts=1).replace("T-1", "T-4")
                                                 .replace("status: todo", "status: done"))
        body = card.read(review.plan_card(lead, card.read(lead)[0]))[1]
        self.assertIn("/T-4.md`\n", body)

    def test_a_judgment_field_written_in_the_frontmatter_counts_as_the_leads(self):
        from roster import runner
        self.assertTrue(runner.needs_judgment({"review": "judgment"}, ""))
        self.assertFalse(runner.needs_judgment({"review": "judgment", "review_p": "0.81"}, ""))  # the gate's guess
        self.assertFalse(runner.needs_judgment({"review": "pattern"}, ""))
        # card 65 ran before the gate read that field: its fix round is not held for a critique
        self.plan()
        from roster import review
        lead = self.card.parent / "L-1.md"
        self.card.unlink()
        advisor = review.plan_card(lead, card.read(lead)[0])
        card.set_fields(advisor, {"status": "done"})
        self.card.write_text(CARD.format(attempts=0).replace("owns:", "review: judgment\nowns:"))
        self.assertEqual(self.run_card("done")[0], 2)
        self.card.write_text(CARD.format(attempts=1).replace("owns:", "review: judgment\nowns:"))
        self.assertEqual(self.run_card("done")[0], 0)

    def test_a_card_the_critique_found_a_p1_in_waits_until_it_changes(self):
        self.plan()
        self.advisor("done")
        critique = self.card.parent / "L-1-review.md"
        critique.write_text(critique.read_text().replace(
            "Verdict: approve\n", "Verdict: revise\nP1 T-2 / T-1 — the Goal contradicts ADR-1\n"
            "P2 T-1 — a typo\n"))
        os.utime(self.card, (1, 1))  # written before the critique ended
        os.utime(self.card.parent / "T-2.md", (1, 1))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("the plan critique L-1-review has a P1 on T-1, and T-1 has not changed since: revise "
                      "the card, or T-2 when the whole fix belongs there (and run `roster review .roster/runs/r1/cards/L-1.md` again), or pass "
                      "--skip-plan-review \"<what the user said>\" if the user said to run it as it is", err)
        self.assertEqual(self.run_card("done", "--skip-plan-review", "run it as it is")[0], 0)
        self.card.write_text(CARD.format(attempts=0))  # revised since
        self.assertEqual(self.run_card("done")[0], 0)

    def test_a_p1_on_two_cards_is_met_by_a_change_of_either(self):
        # 2026-12-22: the fix lay whole in one of the two cards; the other had to be edited to start
        self.plan()
        self.advisor("done")
        critique = self.card.parent / "L-1-review.md"
        critique.write_text(critique.read_text().replace(
            "Verdict: approve\n", "Verdict: revise\nP1 [plan-card] T-2, T-1 — nobody shows the 429\n"))
        other = self.card.parent / "T-2.md"
        for path in (self.card, other):
            os.utime(path, (1, 1))
        self.assertEqual(self.run_card("done")[0], 2)
        other.write_text(other.read_text() + "revised\n")
        for extra in (("--dry-run",), ()):
            code, out, err = self.run_card("done", *extra)
            self.assertEqual(code, 0, err)
            self.assertIn("# warning: the plan critique L-1-review has a P1 on T-1 and T-2: T-2 changed since, T-1 "
                          "did not; go on only if the whole fix is in T-2", out)

    def test_a_change_of_the_lead_card_does_not_meet_a_p1_on_a_card(self):
        self.plan()  # the lead card changes with every note and answer written in it
        self.advisor("done")
        critique = self.card.parent / "L-1-review.md"
        critique.write_text(critique.read_text().replace(
            "Verdict: approve\n", "Verdict: revise\nP1 L-1, T-1 — a wrong definition\n"))
        os.utime(self.card, (1, 1))
        self.assertEqual(self.run_card("done")[0], 2)

    def test_a_card_rewritten_as_it_was_stays_held_by_its_p1(self):
        self.plan()
        from roster import review
        lead = self.card.parent / "L-1.md"
        critique = review.plan_card(lead, card.read(lead)[0])  # keeps what this round reads
        critique.write_text(critique.read_text().replace(
            "<!-- worker: at most 15 lines -->", "Verdict: revise\nP1 T-1 — the Goal contradicts ADR-1"))
        card.set_fields(critique, {"status": "done", "updated": "2026-01-02T00:00:00Z"})
        self.card.write_text(self.card.read_text())  # rewritten now, the same text
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("has a P1 on T-1, and T-1 has not changed since", err)
        self.card.write_text(self.card.read_text().replace("# T-1\n", "# T-1\nrevised\n"))
        self.assertEqual(self.run_card("done")[0], 0)

    def test_a_p2_or_another_cards_p1_does_not_hold_a_card(self):
        self.plan()
        self.advisor("done")
        critique = self.card.parent / "L-1-review.md"
        critique.write_text(critique.read_text().replace(
            "Verdict: approve\n", "Verdict: revise\nP1 T-10 — wrong\nP2 T-1 — a typo\n"))
        os.utime(self.card, (1, 1))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)

    def test_a_p1_the_critique_calls_resolved_does_not_hold_a_card(self):
        self.plan()
        self.advisor("done")
        critique = self.card.parent / "L-1-review.md"
        critique.write_text(critique.read_text().replace(
            "Verdict: approve\n", "Verdict: approve\nP1 resolved [plan-card] T-1 — scoped to the exception.\n"))
        os.utime(self.card, (1, 1))
        code, _, err = self.run_card("done")
        self.assertEqual(code, 0, err)

    def test_a_pattern_card_added_after_the_critique_runs(self):
        self.plan()
        self.advisor("done")  # its plan lists no cards at all
        self.assertEqual(self.run_card("done")[0], 0)

    def test_a_card_is_a_review_by_its_role_not_its_name(self):
        self.plan()
        (self.card.parent / "T-1-review-page.md").write_text(CARD.format(attempts=0).replace("T-1", "T-1-review-page"))
        self.assertEqual(runner.review_cards(self.card), [])
        self.assertEqual(self.run_card("done")[0], 2)  # three planned cards, still no critique

    def test_cards_without_a_lead_run_as_before(self):
        (self.card.parent / "T-2.md").write_text(CARD.format(attempts=0).replace("T-1", "T-2"))
        self.assertEqual(self.run_card("done")[0], 0)


class PowerTest(unittest.TestCase):
    def test_power_problem_reads_pmset(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pmset = Path(tmp.name) / "pmset"
        env = mock.patch.dict(os.environ, {"PATH": f"{tmp.name}{os.pathsep}{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)
        for batt, lpm, want in (("AC Power", 0, None), ("Battery Power", 0, "on battery"),
                                ("AC Power", 1, "in Low Power Mode"),
                                ("Battery Power", 1, "on battery and in Low Power Mode")):
            pmset.write_text(f'#!/bin/sh\nif [ "$2" = batt ]; then echo "Now drawing from \'{batt}\'"; '
                             f'else echo " lowpowermode         {lpm}"; fi\n')
            pmset.chmod(pmset.stat().st_mode | stat.S_IEXEC)
            with mock.patch.object(runner.sys, "platform", "darwin"):
                got = runner.power_problem()
            if want is None:
                self.assertIsNone(got)
            else:
                self.assertTrue(got.startswith(f"this Mac is {want}:"), got)
        with mock.patch.object(runner.sys, "platform", "linux"):
            self.assertIsNone(runner.power_problem())


class OwnsTest(unittest.TestCase):
    def test_owned(self):
        self.assertTrue(runner.owned("src/a.py", "src/"))
        self.assertTrue(runner.owned("src/a.py", "src"))
        self.assertTrue(runner.owned("src/a.py", "./src/a.py"))
        self.assertTrue(runner.owned("src/x/y.py", "src/*.py"))
        self.assertFalse(runner.owned("srcx/a.py", "src"))
        self.assertFalse(runner.owned("README.md", "src/"))

    def test_changed_outside(self):
        before = {"a": "1", "b": "1"}
        after = {"a": "2", "b": "1", "c": "1", ".roster/x": "1", "card.md": "9"}
        self.assertEqual(runner.changed_outside(before, after, ["c"], "card.md"), ["a"])
        self.assertIsNone(runner.changed_outside(None, after, [], "card.md"))

    def test_an_owned_path_written_absolute_covers_a_file_outside_the_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "labs" / "app"
            root.mkdir(parents=True)
            after = {"../../tools/kit/README.md": "1", "../../tools/kit/lib/a.py": "1", "../../tools/x.md": "1"}
            owns = [f"{tmp}/tools/kit/README.md", f"{tmp}/tools/kit/lib/"]
            self.assertEqual(runner.changed_outside({}, after, owns, "card.md", root), ["../../tools/x.md"])

    def test_a_file_that_only_changed_git_status_is_not_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "n.txt").write_text("x\n")
            stat = (root / "n.txt").lstat()
            untracked = {"n.txt": runner._fingerprint_like(root / "n.txt", "0" * 40)}
            ignored = {"n.txt": f"{stat.st_size}:{stat.st_mtime_ns}"}
            for before, after in ((untracked, {}), (untracked, ignored), (ignored, untracked)):
                self.assertEqual(runner.changed_outside(before, after, [], "card.md", root), [])
            (root / "n.txt").write_text("edited\n")
            self.assertEqual(runner.changed_outside(untracked, ignored, [], "card.md", root), ["n.txt"])
            (root / "n.txt").unlink()
            self.assertEqual(runner.changed_outside(untracked, {}, [], "card.md", root), ["n.txt"])

    def test_files_shown_by_an_ignore_rule_fixed_mid_run_are_not_changed(self):
        # a card fixed `.gitignore`, and tests other cards wrote earlier under the
        # directory it had hidden showed up as new files
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cov").mkdir()
            (root / "cov" / "old.php").write_text("x\n")
            start = time.time() + 1
            before = {"cov/": "dir"}
            after = {"cov/old.php": runner._fingerprint_like(root / "cov" / "old.php", "0" * 40)}
            self.assertEqual(runner.changed_outside(before, after, [], "card.md", root, since=start), [])
            # one written during the run is still this worker's
            self.assertEqual(runner.changed_outside(before, after, [], "card.md", root, since=start - 3600),
                             ["cov/old.php"])


class ParallelTest(RunnerBase):
    """Cards of one project running at the same time."""

    def wait_running(self, card_path):
        """Until the worker of `card_path` has started (its command is in the log): roster took its
        picture of the tree before that, so a change made now falls inside the run. A fixed sleep
        was too short when the suite runs in parallel on a busy machine."""
        log = card_path.parent.parent / "logs" / f"{card_path.stem}.log"
        deadline = time.monotonic() + 30
        while not (log.is_file() and re.search(r"(?m)^# (?!roster run)", log.read_text(encoding="utf-8"))):
            self.assertLess(time.monotonic(), deadline, "the worker never started")
            time.sleep(0.05)

    def running(self, name, owns, run="r9"):
        path = self.w.project / ".roster" / "active" / f"{run}--{name}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"card": f".roster/runs/{run}/cards/{name}.md", "owns": owns,
                                    "pid": os.getpid(), "start": time.time() - 5, "end": None}))

    def test_a_card_whose_owns_overlap_a_running_one_is_refused_untouched(self):
        self.running("X-1", ["src/a.py"])
        before = self.card.read_text()
        code, _, err = self.run_card("done")
        self.assertEqual(code, 2)
        self.assertIn("T-1 not started: its owns overlap .roster/runs/r9/cards/X-1.md, which is running", err)
        self.assertEqual(self.card.read_text(), before)

    def test_changes_owned_by_a_card_running_alongside_are_not_this_cards(self):
        self.running("X-1", ["README.md"])
        code, out, err = self.run_card("outside")  # writes src/a.py and README.md
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok (alongside r9/X-1)", out)

    def test_a_card_of_another_run_alongside_is_named_with_its_run(self):
        self.running("X-1", ["README.md"], run="r1")  # this card's own run
        self.running("X-1", ["docs/"])  # run r9 beside it holds a card of the same name
        code, out, err = self.run_card("outside")
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok (alongside X-1, r9/X-1)", out)

    def test_a_path_a_card_alongside_owns_that_this_worker_wrote_is_outside_its_owns(self):
        self.running("X-1", ["README.md"])
        code, out, _ = self.run_card("outside-named")  # its own Edit call names README.md
        self.assertEqual(code, 1)
        self.assertIn("OUTSIDE owns (alongside r9/X-1): README.md", out)
        self.assertIn("written by this worker in what a card alongside owns: README.md", out)
        self.assertIn("roster: changed outside owns (alongside r9/X-1): README.md", self.card.read_text())

    def run_writes(self, *targets):
        with mock.patch.dict(os.environ, {"FAKE_WRITES": ",".join(targets)}):
            return self.run_card("roster-writes")

    def test_a_worker_may_write_its_card_evidence_and_what_its_owns_lists_under_roster(self):
        self.card.write_text(self.card.read_text().replace("  - src/\n", "  - src/\n  - .roster/runs/r1/maps/T-1.md\n"))
        code, out, err = self.run_writes(".roster/runs/r1/evidence/T-1/run.txt", ".roster/runs/r1/maps/T-1.md")
        self.assertEqual(code, 0, out + err)  # the evidence folder is its own though the lead did not list it
        self.assertNotIn("WROTE UNDER", out)

    def test_a_worker_that_writes_another_card_or_its_evidence_fails(self):
        other = self.card.with_name("X-2.md")
        other.write_text(CARD.format(attempts=0).replace("id: T-1", "id: X-2"))
        code, out, _ = self.run_writes(".roster/runs/r1/cards/X-2.md", ".roster/runs/r1/evidence/X-9/a.txt")
        self.assertEqual(code, 1)
        self.assertIn("WROTE UNDER .roster/: .roster/runs/r1/cards/X-2.md, .roster/runs/r1/evidence/X-9/a.txt", out)
        self.assertIn("roster: wrote under .roster/ outside its card, its evidence folder and its owns: "
                      ".roster/runs/r1/cards/X-2.md", self.card.read_text())

    def test_what_each_role_may_write_under_roster(self):
        cards = self.card.parent
        for name in ("T-1.review.md", "00-plan.md", "X-2.md"):
            (cards / name).write_text("x\n")
        (cards.parent / "evidence" / "T-1").mkdir(parents=True)
        (cards.parent / "evidence" / "T-1" / "out.txt").write_text("x\n")
        wrote = [("Write", str(p), None) for p in sorted(cards.parent.rglob("*")) if p.is_file()]
        since = time.time() - 60
        found = lambda card_path, role: runner.roster_writes(self.w.project, card_path, role, ["src/"], wrote, since)
        run = ".roster/runs/r1"
        self.assertEqual(found(self.card, "dev"), [f"{run}/cards/00-plan.md", f"{run}/cards/T-1.review.md",
                                                    f"{run}/cards/X-2.md"])
        self.assertEqual(found(cards / "T-1.review.md", "reviewer"),  # a reviewer: its own card only
                         [f"{run}/cards/00-plan.md", f"{run}/cards/T-1.md", f"{run}/cards/X-2.md", f"{run}/evidence/T-1/out.txt"])
        self.assertEqual(found(cards / "00-plan.md", "lead"), [f"{run}/evidence/T-1/out.txt"])  # the cards are the lead's
        # what a lead card's own owns lists under its run is the lead's too (a findings file beside the
        # cards failed a lead that wrote only what its owns gave it, 12-19)
        (cards.parent / "00-plan-findings.md").write_text("x\n")
        wrote.append(("Write", str(cards.parent / "00-plan-findings.md"), None))
        self.assertEqual(runner.roster_writes(self.w.project, cards / "00-plan.md", "lead",
                                              [f"{run}/cards/", f"{run}/00-plan-findings.md"], wrote, since),
                         [f"{run}/evidence/T-1/out.txt"])
        self.assertIn(f"{run}/00-plan-findings.md", found(cards / "T-1.review.md", "reviewer"))
        # a deletion follows the same rules: the lead may remove a card of its run, a reviewer may not
        before = runner.roster_listing(self.w.project)
        (cards / "X-2.md").unlink()
        removed = [("Bash", f"rm {run}/cards/X-2.md", None)]
        gone = lambda card_path, role: runner.roster_writes(self.w.project, card_path, role, [], removed,
                                                            time.time() + 60, before)
        self.assertEqual(gone(cards / "00-plan.md", "lead"), [])
        self.assertEqual(gone(cards / "T-1.review.md", "reviewer"), [f"{run}/cards/X-2.md (deleted)"])
        self.assertEqual(gone(self.card, "dev"), [f"{run}/cards/X-2.md (deleted)"])
        read = [("Bash", f"cat {run}/cards/X-2.md", None)]  # a call that only read it removed nothing
        self.assertEqual(runner.roster_writes(self.w.project, self.card, "dev", [], read, time.time() + 60, before), [])

    def roster_files(self, *names):
        """Files under the run, written an hour ago (a move keeps that time)."""
        for name in names:
            path = self.w.project / ".roster/runs/r1" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(CARD.format(attempts=0).replace("id: T-1", f"id: {path.stem}") if name.startswith("cards/")
                            else "x\n")
            os.utime(path, (time.time() - 3600,) * 2)

    def run_calls(self, runs=(), gone=()):
        with mock.patch.dict(os.environ, {"FAKE_WRITES": "", "FAKE_RUNS": ";;".join(runs),
                                          "FAKE_SILENT_GONE": ",".join(gone)}):
            return self.run_card("roster-writes")

    def test_a_worker_that_deletes_or_moves_what_is_not_its_under_roster_fails(self):
        self.roster_files("cards/X-2.md", "evidence/X-9/a.txt", "evidence/X-9/b.txt")
        run = ".roster/runs/r1"
        code, out, _ = self.run_calls([f"rm {run}/evidence/X-9/a.txt", f"mv {run}/cards/X-2.md {run}/cards/X-3.md"])
        self.assertEqual(code, 1)
        found = f"{run}/cards/X-2.md (deleted), {run}/cards/X-3.md, {run}/evidence/X-9/a.txt (deleted)"
        self.assertIn(f"WROTE UNDER .roster/: {found}", out)
        self.assertIn(f"roster: wrote under .roster/ outside its card, its evidence folder and its owns: {found}",
                      self.card.read_text())
        self.assertNotIn("deleted under .roster/ during the run", out)

    def test_a_folder_it_removes_names_each_file_in_it_and_no_sibling(self):
        self.roster_files("evidence/X-9/a.txt", "evidence/X-9/b.txt", "evidence/X-90/c.txt")
        run = ".roster/runs/r1"
        # the card beside removes its own X-90 meanwhile; this worker's `rm -rf .../X-9` does not name it
        code, out, _ = self.run_calls([f"rm -rf {run}/evidence/X-9"], gone=[f"{run}/evidence/X-90"])
        self.assertEqual(code, 1)
        self.assertIn(f"WROTE UNDER .roster/: {run}/evidence/X-9/a.txt (deleted), {run}/evidence/X-9/b.txt (deleted)",
                      out)
        self.assertIn(f"deleted under .roster/ during the run, not named by this worker: {run}/evidence/X-90/c.txt",
                      out)

    def test_a_worker_may_delete_and_move_in_its_evidence_and_owns_under_roster(self):
        self.card.write_text(self.card.read_text().replace("  - src/\n", "  - src/\n  - .roster/runs/r1/maps/\n"))
        self.roster_files("evidence/T-1/old.png", "evidence/T-1/stale.log", "maps/a.md")
        run = ".roster/runs/r1"
        code, out, err = self.run_calls([f"mv {run}/evidence/T-1/old.png {run}/evidence/T-1/before.png",
                                         f"rm {run}/evidence/T-1/stale.log", f"mv {run}/maps/a.md {run}/maps/b.md"])
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("WROTE UNDER", out)
        self.assertNotIn("deleted under .roster/", out)

    def test_a_file_a_card_alongside_deleted_while_this_one_read_it_is_not_this_ones(self):
        self.roster_files("cards/X-2.md", "evidence/X-9/a.txt")
        run = ".roster/runs/r1"
        code, out, err = self.run_calls([f"find {run}/evidence/X-9 -type f; cat {run}/cards/X-2.md; true"],
                                        gone=[f"{run}/evidence/X-9"])
        self.assertEqual(code, 0, out + err)  # its calls only read the folder that went away
        self.assertNotIn("WROTE UNDER", out)
        self.assertIn(f"deleted under .roster/ during the run, not named by this worker: {run}/evidence/X-9/a.txt", out)

    def test_a_card_another_worker_changed_meanwhile_is_not_this_ones(self):
        other = self.card.with_name("X-2.md")
        other.write_text(CARD.format(attempts=0).replace("id: T-1", "id: X-2"))
        with mock.patch.dict(os.environ, {"FAKE_SILENT": str(other)}):
            code, out, err = self.run_writes("")  # X-2 changes during the run; no call of this worker names it
        self.assertIn("changed by its own worker", other.read_text())
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("WROTE UNDER", out)

    def test_a_change_nobody_owns_is_still_caught(self):
        self.running("X-1", ["docs/"])
        code, out, _ = self.run_card("outside")
        self.assertEqual(code, 1)
        self.assertIn("OUTSIDE owns (alongside r9/X-1): README.md", out)

    def test_a_change_a_codex_or_agy_card_alongside_made_is_not_this_cards_either(self):
        readme = str(self.w.project / "README.md")
        streams = {
            "codex/codex-sub/sol:high": {"type": "item.started", "item": {
                "type": "file_change", "changes": [{"path": readme, "kind": "update"}]}},
            "agy/agy/neon:high": {"event": "step_update", "step_update": {
                "step_index": 1, "step_type": "tool", "tool_name": "write_to_file",
                "tool_info": {"name": "write_to_file", "parameters": {"TargetFile": readme}}}}}
        for label, call in streams.items():
            with self.subTest(label):
                self.running("X-1", ["docs/"])
                log = self.w.project / ".roster/runs/r9/logs/X-1.log"
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text(f"# roster run dev .roster/runs/r9/cards/X-1.md · {label} (profile x) · "
                               "2026-10-21T00:00:00Z\n" + json.dumps(call) + "\n")
                self.card.write_text(self.card.read_text().replace("status: done", "status: todo"))
                (self.w.project / "README.md").write_text("before\n")
                code, out, err = self.run_card("outside")
                self.assertEqual(code, 0, out + err)
                self.assertIn("changed by a card alongside, not by this worker: README.md (X-1)", out)

    def test_an_ignored_file_changed_beside_a_card_in_the_same_repository_is_not_blamed_unnamed(self):
        self.running("X-1", ["docs/"])
        code, out, err = self.run_card("dotenv")  # .env changes; this worker's calls never name it
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok (alongside r9/X-1) · an ignored file changed while a card alongside worked in "
                      "its repository, never named by this worker: .env", out)

    def test_a_change_a_card_alongside_made_is_not_this_cards(self):
        self.running("X-1", ["docs/"])
        log = self.w.project / ".roster/runs/r9/logs/X-1.log"
        log.parent.mkdir(parents=True)
        edit = {"type": "assistant", "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
                "message": {"content": [{"type": "tool_use", "name": "Edit",
                                         "input": {"file_path": str(self.w.project / "README.md")}}]}}
        log.write_text("# roster run dev .roster/runs/r9/cards/X-1.md · claude/max/sonnet:medium (profile x) · "
                       "2026-10-21T00:00:00Z\n" + json.dumps(edit) + "\n")
        code, out, err = self.run_card("outside")  # README.md changes; this worker's calls never name it
        self.assertEqual(code, 0, err)
        self.assertIn("owns ok (alongside r9/X-1) · changed by a card alongside, not by this worker: README.md (X-1)", out)

    def test_a_main_session_fix_while_a_card_runs_is_not_that_cards(self):
        self.run_card("done")
        other = self.card.with_name("P-2.md")
        other.write_text(CARD.format(attempts=0).replace("id: T-1", "id: P-2").replace("  - src/", "  - lib/p2/"))
        cfg = config.load(self.w.project)
        lines, codes = [], []
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "slow-own"}):
            t = threading.Thread(target=lambda: codes.append(runner.run(cfg, "dev", other, out=lines.append)))
            t.start()
            self.wait_running(other)
            (self.w.project / "src/a.py").write_text("fixed by the main session\n")
            self.assertEqual(runner.fixed(cfg, self.card, "P1 src/a.py:1 off by one", out=lambda *_: None), 0)
            t.join()
        self.assertEqual(codes, [0], lines)
        self.assertIn("owns ok (alongside T-1)", "\n".join(lines))

    def test_a_main_session_fix_over_the_projects_limits_is_shown(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"limits": {"comment_chars": 20}}))
        self.run_card("done")
        (self.w.project / "src/a.py").write_text("# a comment far longer than twenty characters\n")
        out = []
        self.assertEqual(runner.fixed(config.load(self.w.project), self.card, "P2 wording", out=out.append), 0)
        self.assertIn("T-1: 1 over the project's limits; no worker fixes them now, so fix them yourself:", out)
        self.assertTrue(any("src/a.py:1: comment line of" in line for line in out), out)

    def test_a_script_added_without_its_executable_bit_is_shown_without_any_limits(self):
        self.run_card("done")
        (self.w.project / "src/run.sh").write_text("#!/bin/sh\necho run\n")
        (self.w.project / "src/lib.sh").write_text("echo sourced\n")
        (self.w.project / "src/user-data.sh.tftpl").write_text("#!/bin/sh\necho ${x}\n")
        ok = self.w.project / "src/ok.sh"
        ok.write_text("#!/bin/sh\necho ok\n")
        ok.chmod(0o755)
        out = []
        self.assertEqual(runner.fixed(config.load(self.w.project), self.card, "P1 scripts", out=out.append), 0)
        self.assertIn("T-1: 1 over the project's limits; no worker fixes them now, so fix them yourself:", out)
        self.assertTrue(any(line.startswith("  - src/run.sh:1: starts with `#!` but is not executable")
                            for line in out), out)

    def test_a_card_that_ended_between_the_main_sessions_fix_and_roster_fixed_gets_its_status_back(self):
        self.run_card("done")
        other = self.card.with_name("P-2.md")
        other.write_text(CARD.format(attempts=0).replace("id: T-1", "id: P-2").replace("  - src/", "  - lib/p2/"))
        cfg = config.load(self.w.project)
        lines = []
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "slow-own"}):
            t = threading.Thread(target=lambda: runner.run(cfg, "dev", other, out=lines.append))
            t.start()
            self.wait_running(other)
            (self.w.project / "src/a.py").write_text("fixed by the main session\n")
            t.join()
        self.assertEqual(card.read(other)[0]["status"], "failed", lines)
        out = []
        self.assertEqual(runner.fixed(cfg, self.card, "P1 src/a.py:1 off by one", out=out.append), 0)
        meta, body = card.read(other)
        self.assertEqual(meta["status"], "done")
        self.assertIn("roster: accepted by the main session as done: src/a.py was the main session's fix of T-1",
                      body)
        self.assertIn("P-2 → done", "\n".join(out))

    def test_two_cards_run_together(self):
        cards = []
        for name, own in (("P-1", "src/p1/"), ("P-2", "src/p2/")):
            path = self.card.with_name(f"{name}.md")
            path.write_text(CARD.format(attempts=0).replace("id: T-1", f"id: {name}").replace("  - src/", f"  - {own}"))
            cards.append(path)
        cfg = config.load(self.w.project)
        lines, codes = [], []

        def work(path):
            codes.append(runner.run(cfg, "dev", path, out=lines.append))

        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": "slow-own"}):
            threads = [threading.Thread(target=work, args=(p,)) for p in cards]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(codes, [0, 0], lines)
        # side by side, not one after the other: one worker began before the other ended (a wall-clock
        # bound failed on a loaded machine)
        spans = [tuple(map(float, (self.w.project / own / f"{name}.txt").read_text().split()))
                 for name, own in (("P-1", "src/p1/"), ("P-2", "src/p2/"))]
        self.assertLess(max(b for b, _ in spans), min(e for _, e in spans))
        text = "\n".join(lines)
        self.assertIn("P-1 dev claude/max/sonnet:medium → done", text)
        self.assertIn("owns ok (alongside P-2)", text)
        self.assertIn("owns ok (alongside P-1)", text)


class SessionCostTest(unittest.TestCase):
    def test_a_session_woken_again_is_not_counted_twice(self):
        # opus55 L-1: claude -p reported 1.34, then 1.37 for the same session after a background job
        log = "\n".join(json.dumps(e) for e in [
            {"type": "result", "session_id": "a", "total_cost_usd": 1.34, "usage": {"output_tokens": 100}},
            {"type": "result", "session_id": "a", "total_cost_usd": 1.37, "usage": {"output_tokens": 110}},
            {"type": "result", "session_id": "b", "total_cost_usd": 0.5, "usage": {"output_tokens": 10}}])
        out = runner.read_output("claude", log, Path("/nonexistent"))
        self.assertAlmostEqual(out.cost_usd, 1.87)
        self.assertEqual(out.tokens["output"], 120)

    def test_a_cost_claude_code_only_guessed_is_no_cost(self):
        # a DeepSeek model through OpenRouter: Claude Code priced it about 45 times its list price
        usage = {"input_tokens": 29015, "cache_read_input_tokens": 173568, "output_tokens": 1976}
        guessed = {"type": "result", "session_id": "a", "total_cost_usd": 0.19, "usage": usage,
                   "modelUsage": {"deepseek/deepseek-v4.1-flash-1017": {"costUSD": 0.19, "costBasis": "unknown"}}}
        out = runner.read_output("claude", json.dumps(guessed), Path("/nonexistent"))
        self.assertIsNone(out.cost_usd)
        self.assertEqual(out.tokens["cache_read"], 173568)
        listed = {**guessed, "modelUsage": {"claude-opus-5-5": {"costUSD": 0.19, "costBasis": "list"}}}
        self.assertAlmostEqual(runner.read_output("claude", json.dumps(listed), Path("/nonexistent")).cost_usd, 0.19)


class TunnelAllowTest(unittest.TestCase):
    def test_a_tunnel_the_user_allowed_lets_them_start_until_it_closes(self):
        ssh = {"program": "ssh", "port": "4" * 5, "pid": 4242, "started": "Sun Dec  6 09:00:00 2026"}
        with tempfile.TemporaryDirectory() as state, mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), \
                mock.patch.object(runner, "open_tunnels", return_value=[ssh]):
            self.assertEqual(runner.listening_tunnels(), ["ssh :44444"])
            out = io.StringIO()
            with mock.patch("sys.stdin.isatty", return_value=False), contextlib.redirect_stderr(out), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.tunnel("allow"), 2)  # an agent's shell has no terminal
            self.assertIn("Run it yourself", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()), mock.patch("sys.stdin.isatty", return_value=True), \
                    mock.patch("sys.stdout.isatty", return_value=True):
                self.assertEqual(cli.tunnel("allow", ask=lambda _: "y"), 0)
            self.assertEqual(runner.listening_tunnels(), [])
            again = {**ssh, "pid": 5151}  # the tunnel closed and another opened on the same port
            with mock.patch.object(runner, "open_tunnels", return_value=[again]):
                self.assertEqual(runner.listening_tunnels(), ["ssh :44444"])
                with contextlib.redirect_stdout(io.StringIO()):
                    cli.tunnel(None)  # listing forgets allowances of tunnels that closed
            self.assertEqual(runner.allowed_tunnels(), [])


class OutcomeCostTest(unittest.TestCase):
    def test_an_estimate_shows_with_a_tilde_and_never_hides_an_engines_own_cost(self):
        outcome = lambda output: runner.Outcome(None, None, "done", 0, "", "", 1.0, output)
        self.assertEqual(outcome(runner.Output(cost_usd=0.5, estimate=0.01)).cost, "$0.50")
        self.assertEqual(outcome(runner.Output(estimate=0.0136)).cost, "~$0.01")
        self.assertEqual(outcome(runner.Output()).cost, "?")


class ReplyTest(unittest.TestCase):
    def test_check_reply(self):
        ok = "STATUS: done — x\nFILES: a\nOPEN: none"
        self.assertEqual(runner.check_reply(ok, "done"), "reply ok")
        self.assertEqual(runner.check_reply(ok, "blocked"), "reply says done, card says blocked")
        self.assertEqual(runner.check_reply("STATUS: done\nFILES: a", "done"), "reply malformed")
        self.assertEqual(runner.check_reply("", "done"), "reply malformed")

    def test_read_output_pi_and_codex(self):
        pi_log = "# header\n" + "\n".join(json.dumps(e) for e in [
            {"type": "message_end", "message": {"role": "assistant", "model": "deepseek/v4",
                                                "content": [{"type": "text", "text": "hi"}],
                                                "usage": {"input": 10, "output": 2, "cost": {"total": 0.5}}}},
            {"type": "message_end", "message": {"role": "assistant", "content": [{"type": "text", "text": "STATUS: done"}],
                                                "usage": {"input": 5, "output": 1, "cost": {"total": 0.25}}}}])
        out = runner.read_output("pi", pi_log, Path("/nonexistent"))
        self.assertEqual((out.reply, out.cost_usd, out.tokens, out.model_seen),
                         ("STATUS: done", 0.75, {"input": 15, "output": 3}, "deepseek/v4"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        last = Path(tmp.name) / "T-1.last.txt"
        last.write_text("STATUS: done\n")
        codex_log = json.dumps({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}})
        out = runner.read_output("codex", codex_log, last)
        self.assertEqual((out.reply, out.cost_usd, out.tokens), ("STATUS: done\n", None, {"input": 10, "output": 5}))


CLAUDE_MODEL_GONE = """# env claude -p --model claude-nonexistent-9 --verbose
[claude-code:unrecognized_model] {"model":"claude-nonexistent-9","query_source":"sdk"}
{"type":"assistant","message":{"model":"<synthetic>","stop_reason":"stop_sequence","content":[{"type":"text","text":"There's an issue with the selected model (claude-nonexistent-9). It may not exist or you may not have access to it. Run --model to pick a different model."}]},"error":"model_not_found"}
{"type":"result","subtype":"success","is_error":true,"terminal_reason":"api_error","api_error_status":404,"result":"There's an issue with the selected model (claude-nonexistent-9)."}
"""


class RunProfileTest(RunnerBase):
    """A run told to use a profile (run.json) keeps it for every card, until a flag says otherwise."""

    def test_run_json_picks_the_profile_and_a_flag_wins(self):
        (self.card.parent.parent / "run.json").write_text(json.dumps({"profile": "ext"}))
        _, out, _ = self.run_card("done", "--dry-run")
        self.assertIn("→ pi/openrouter/deepseek:medium (profile ext)", out)
        _, out, _ = self.run_card("done", "--dry-run", "--profile", "default")
        self.assertIn("→ claude/max/sonnet:medium (profile default)", out)

    def test_status_shows_the_runs_profile(self):
        (self.card.parent.parent / "run.json").write_text(json.dumps({"profile": "ext"}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["status", "r1"])
        self.assertIn("run r1 · 1 cards · profile ext (run.json)", out.getvalue())

    def test_a_run_can_take_a_list_of_profiles(self):
        (self.card.parent.parent / "run.json").write_text(json.dumps({"profile": ["default", "company"]}))
        _, out, _ = self.run_card("done", "--dry-run")
        self.assertIn("fallback if it cannot work: claude/company/sonnet", out)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["status", "r1"])
        self.assertIn("profile default → company (run.json)", out.getvalue())

    def test_a_card_outside_a_run_has_no_run_profile(self):
        self.assertIsNone(runner.run_profile(self.w.project / "src" / "a.py"))


class WorkspaceTest(unittest.TestCase):
    """A project root that is not a repository but holds several (repositories and worktrees side by side)."""

    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        root = self.w.project
        for name, files in (("repo-a", {"src/a.py": "original\n"}), ("repo-b", {"b.txt": "b\n"})):
            for rel_path, text in files.items():
                (root / name / rel_path).parent.mkdir(parents=True, exist_ok=True)
                (root / name / rel_path).write_text(text)
            git(root / name, "init", "-q")
            git(root / name, "add", ".")
            git(root / name, "commit", "-qm", "init")
        self.card = root / ".roster" / "runs" / "r1" / "cards" / "T-1.md"
        self.card.parent.mkdir(parents=True)
        self.card.write_text(CARD.format(attempts=0).replace("  - src/", "  - repo-a/src/"))
        bin_dir = Path(self.w.tmp.name) / "bin"
        bin_dir.mkdir()
        (bin_dir / "claude").write_text(FAKE_CLAUDE)
        (bin_dir / "claude").chmod(0o755)
        for patch in (mock.patch.dict(os.environ, {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}),
                      mock.patch.object(config, "GLOBAL_CONFIG", self.w.global_path)):
            patch.start()
            self.addCleanup(patch.stop)
        cwd = os.getcwd()
        os.chdir(root)
        self.addCleanup(os.chdir, cwd)

    def run_card(self, scenario):
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["run", "dev", str(self.card)])
        return code, out.getvalue()

    def test_owned_change_in_a_sub_repository_is_ok(self):
        code, out = self.run_card("ws")
        self.assertEqual(code, 0, out)
        self.assertIn("→ done · reply ok · owns ok", out)

    def test_the_cards_own_change_is_kept_per_repository(self):
        root = self.w.project
        (root / "repo-a" / "src" / "earlier.py").write_text("left by an earlier card\n")
        self.run_card("ws")
        meta = card.read(self.card)[0]
        self.assertRegex(meta["base_tree"], r"^repo-a=[0-9a-f]{40}$")  # repo-b holds nothing it owns
        self.assertNotEqual(meta["base_tree"], meta["head_tree"])
        diff = gate.owned_diff(root, meta["owns"], (meta["base_tree"], meta["head_tree"]))
        self.assertIn("--- a/repo-a/src/a.py\n+++ b/repo-a/src/a.py", diff)
        self.assertIn("-original\n+changed", diff)
        self.assertNotIn("earlier", diff)

    def test_the_ledger_keeps_the_cards_trees_and_owns_for_a_later_replay(self):
        self.run_card("ws")
        meta = card.read(self.card)[0]
        run = [e for e in events.read() if e["kind"] == "run"][-1]
        self.assertEqual(run["trees"], {"base": meta["base_tree"], "head": meta["head_tree"]})
        self.assertEqual(run["paths"], meta["owns"])

    def test_a_change_a_card_of_the_same_run_made_in_another_worktree_is_not_named(self):
        root = self.w.project
        git(root / "repo-a", "worktree", "add", "-q", "-b", "next", str(root / "wt-a"))
        self.card.write_text(self.card.read_text().replace("  - repo-a/src/", "  - wt-a/src/"))
        (root / "wt-a" / "src" / "a.py").write_text("stacked on the earlier card's commit\n")
        later = {"GIT_AUTHOR_DATE": "2026-02-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-02-01T00:00:00Z"}
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "feat: earlier card"],
                       cwd=root / "wt-a", check=True, env={**os.environ, **later})
        meta = card.read(self.card)[0]
        self.assertEqual(len(runner.changed_since_written(root, self.card, meta)), 1)
        # the card that made it owns the same file in the repository's main checkout
        self.card.with_name("T-0.md").write_text("---\nid: T-0\nrole: dev\nstatus: done\nattempts: 1\n"
                                                 "owns:\n  - repo-a/src/a.py\n---\n## Result\n")
        self.assertEqual(runner.changed_since_written(root, self.card, meta), [])

    def test_change_in_another_repository_is_outside_owns(self):
        code, out = self.run_card("ws-outside")
        self.assertEqual(code, 1)
        self.assertIn("OUTSIDE owns: repo-b/b.txt", out)

    def test_a_change_the_worker_never_named_in_another_repository_is_not_its_own(self):
        code, out = self.run_card("ws-meanwhile")
        self.assertEqual(code, 0, out)
        self.assertIn("owns ok · changed meanwhile in other repositories, not by this worker: repo-b/b.txt", out)
        self.assertNotIn("roster:", card.read(self.card)[1])

    def test_commit_in_a_sub_repository_is_caught(self):
        code, out = self.run_card("ws-commit")
        self.assertEqual(code, 1)
        self.assertIn("HEAD MOVED", out)
        self.assertIn("(repo-a HEAD ", card.read(self.card)[1])

    def test_a_worktree_another_session_removes_meanwhile_does_not_break_the_run(self):
        repo_c = self.w.project / "repo-c"
        repo_c.mkdir()
        (repo_c / "c.txt").write_text("c\n")
        git(repo_c, "init", "-q")
        git(repo_c, "add", ".")
        git(repo_c, "commit", "-qm", "init")
        (repo_c / "c.txt").write_text("their uncommitted work\n")
        code, out = self.run_card("ws-gone")
        self.assertEqual(code, 0, out)
        self.assertIn("owns ok · removed meanwhile, not by this worker: repo-c", out)
        meta = card.read(self.card)[0]
        self.assertRegex(meta["head_tree"], r"^repo-a=")  # the run finished its own bookkeeping

    def test_the_cards_own_repository_gone_fails_the_card(self):
        code, out = self.run_card("ws-gone-own")
        self.assertEqual(code, 1)
        self.assertIn("REPOSITORY GONE", out)
        self.assertIn("roster: a repository is gone after the run: repo-a", card.read(self.card)[1])

    def test_shared_paths_count_only_what_the_worker_named(self):
        code, out = self.run_card("ws-notes")  # its own repository: strict
        self.assertEqual(code, 1)
        self.assertIn("OUTSIDE owns: repo-a/notes/other-ticket.md", out)
        (self.w.project / ".roster.json").write_text(json.dumps({"shared": ["repo-a/notes/"]}))
        self.card.write_text(CARD.format(attempts=0).replace("  - src/", "  - repo-a/src/"))
        code, out = self.run_card("ws-notes")
        self.assertEqual(code, 0, out)
        self.assertIn("not by this worker: repo-a/notes/other-ticket.md", out)

    def test_an_amend_in_a_shared_repository_the_card_owns_a_path_in_is_not_the_workers(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"shared": ["repo-b/"]}))
        self.card.write_text(self.card.read_text().replace("  - repo-a/src/", "  - repo-a/src/\n  - repo-b/notes.md"))
        code, out = self.run_card("ws-commit-meanwhile")
        self.assertEqual(code, 0, out)
        self.assertIn("· HEAD moved meanwhile, not by this worker: repo-b", out)

    def test_a_commit_in_another_repository_counts_when_the_worker_ran_it(self):
        code, out = self.run_card("ws-commit-b")
        self.assertEqual(code, 1)
        self.assertIn("HEAD MOVED", out)
        self.assertIn("(repo-b HEAD ", card.read(self.card)[1])

    def test_reading_a_file_someone_else_changes_does_not_make_it_the_workers(self):
        code, out = self.run_card("ws-read-meanwhile")
        self.assertEqual(code, 0, out)
        self.assertIn("not by this worker: repo-b/b.txt", out)

    def test_naming_a_file_in_the_text_it_writes_does_not_make_it_the_workers(self):
        code, out = self.run_card("ws-note-meanwhile")
        self.assertEqual(code, 0, out)
        self.assertIn("not by this worker: repo-b/b.txt", out)

    def test_a_call_made_after_the_files_last_change_did_not_make_it(self):
        code, out = self.run_card("ws-late-note")
        self.assertEqual(code, 0, out)
        self.assertIn("not by this worker: repo-b/b.txt", out)

    def test_a_script_that_names_the_file_before_it_changed_may_have_changed_it(self):
        code, out = self.run_card("ws-early-script")
        self.assertEqual(code, 1, out)
        self.assertIn("OUTSIDE owns: repo-b/b.txt", out)

    def test_a_shell_command_reads_only_without_a_redirect_or_in_place_flag(self):
        for segment, reads in (("cat plans/x.md", True), ("sed -n 1,5p x.md", True), ("sed -i s/a/b/ x.md", False),
                               ("echo hi > x.md", False), ("git -C plans log -- x.md", True),
                               ("git -C plans checkout -- x.md", False), ("LC_ALL=C grep a x.md", True),
                               ("find . -name x.md -delete", False), ("python3 fix.py x.md", False),
                               ('grep -n "a\\|b\\|c" x.md | head -40', True), ("cat x.md 2>&1 > /dev/null", True)):
            self.assertEqual(runner._segment_reads(segment), reads, segment)

    def test_a_commit_someone_else_made_in_another_repository_is_not_the_workers(self):
        code, out = self.run_card("ws-commit-meanwhile")
        self.assertEqual(code, 0, out)
        self.assertIn("· HEAD moved meanwhile, not by this worker: repo-b", out)
        self.assertNotIn("HEAD MOVED", out)

    def test_folder_without_any_repository_is_unchecked(self):
        for name in ("repo-a", "repo-b"):
            shutil.rmtree(self.w.project / name / ".git")
        code, out = self.run_card("ws")
        self.assertEqual(code, 0)
        self.assertIn("owns unchecked (no git repository)", out)


class GitHistoryTest(unittest.TestCase):
    def moved(self, command):
        return runner.moved_by_worker(Path("/p"), Path("/p"), [("Bash", command, None)], named=False)

    def test_commands_that_change_history(self):
        for command in ("git commit -qam w", "cd repo && git -C sub reset --hard HEAD~1",
                        "git checkout main && git log -1 -- a.txt", "git checkout -b fix; echo -- done",
                        "git -c user.name=w merge main", "git switch main", "git am < p.mbox",
                        "git checkout -", "git checkout -q main 2>/dev/null",
                        "python3 -c \"subprocess.run(['git', 'commit', '-m', 'x'])\""):
            self.assertTrue(self.moved(command), command)

    def test_commands_that_only_read(self):
        for command in ("git log --oneline main..HEAD | wc -l; git merge-base main HEAD",
                        "git log --merges -3", "git diff main -- a.txt && echo 'commit me later'",
                        "git show HEAD:docs/am.md", "grep -n checkout Makefile; git status",
                        "cd web && git checkout -- lib/format.ts 2>&1; git status --short",
                        "git reset -q -- a.txt", "git checkout HEAD -- a.txt b.txt",
                        "cd backend && git checkout -q 2>/dev/null; git grep -n x origin/main"):
            self.assertFalse(self.moved(command), command)

    def test_git_in_the_text_a_heredoc_writes_is_no_command(self):
        # a lead writes its cards with heredocs, and a card's Rollout says how to undo a step
        # (2026-12-02: "Undo: `git revert` step A's commits" failed the lead)
        card_text = ("cat > 50-deploy.md <<'EOF'\n---\nid: 50-deploy\n---\n"
                     "Undo: `git revert` step A's commits on the branch and push.\nEOF\n"
                     "python3 - <<EOF2\np = 'x.md'  # git reset --hard is not run here\nEOF2\nls")
        self.assertFalse(self.moved(card_text))
        self.assertFalse(self.moved("cat <<-END > a.md\n\tgit commit -m x\n\tEND\ngit status"))
        # a heredoc fed to a shell is commands, and one after the heredoc still counts
        self.assertTrue(self.moved("bash <<'EOF'\ngit reset --hard HEAD~1\nEOF"))
        self.assertTrue(self.moved("cat > a.md <<'EOF'\ntext\nEOF\ngit commit -qam w"))

    def test_git_in_a_folder_outside_the_repository_does_not_move_it(self):
        ran = ("cd /tmp/rc85 && git clone -q https://github.com/o/shop-backend.git be"
               " && git -C be checkout -q 9d4a73a && cd be && bash run.sh")
        for repo in ("backend", "gitops"):
            self.assertFalse(runner.moved_by_worker(Path("/p"), Path("/p") / repo, [("Bash", ran, None)]), repo)
        self.assertFalse(runner.moved_by_worker(Path("/p"), Path("/p"), [("Bash", "git -C /tmp/x reset --hard", None)],
                                                named=False))
        for command in ("cd /p/backend && git checkout main", "git -C /p/backend commit -qam w",
                        "cd /tmp && git -C /p/backend/sub reset --hard", "cd /tmp/x && cd /p && git -C backend merge m",
                        "cd sub && git checkout main"):
            self.assertTrue(runner.moved_by_worker(Path("/p"), Path("/p") / "backend", [("Bash", command, None)],
                                                   named=False), command)


class RepoProblemsTest(unittest.TestCase):
    def test_a_branch_behind_its_upstream_is_named(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        git(base, "init", "-q", "--bare", "remote.git")
        git(base, "clone", "-q", "remote.git", "a")
        (base / "a" / "f").write_text("1\n")
        git(base / "a", "add", "f")
        git(base / "a", "commit", "-qm", "1")
        git(base / "a", "push", "-q", "origin", "HEAD")
        git(base, "clone", "-q", "remote.git", "b")
        self.assertEqual(runner.repo_problems(base / "b", ["f"]), [])
        (base / "a" / "f").write_text("2\n")
        git(base / "a", "commit", "-qam", "2")
        git(base / "a", "push", "-q", "origin", "HEAD")
        git(base / "b", "fetch", "-q")
        self.assertEqual(runner.repo_problems(base / "b", ["f"]),
                         ["the repository is 1 commits behind its upstream (as of the last fetch): "
                          "pull between cards, not while one runs"])


class SharedReadTest(unittest.TestCase):
    def named(self, calls):
        root = Path("/p")
        with mock.patch.object(Path, "stat", side_effect=OSError):
            return runner.by_worker(root, "plans/qa.html", [], [], calls, ["plans/"])

    def test_a_path_that_starts_another_does_not_name_it(self):
        # 2026-12-17: a worker that edited `.env.example` was failed for `.env`, which the card
        # running beside it wrote
        with mock.patch.object(Path, "stat", side_effect=OSError):
            named = lambda text: runner.by_worker(Path("/p"), ".env", [], [], [("Edit", text, None)])
            self.assertFalse(named('{"file_path": ".env.example"}'))
            self.assertFalse(named('{"file_path": "/p/.envrc"}'))
            self.assertTrue(named('{"file_path": ".env"}'))
            self.assertTrue(named('{"file_path": "/p/.env"}'))

    def test_a_script_that_only_reads_a_shared_file_does_not_claim_its_change(self):
        read = ("/bin/zsh -lc \"python3 - <<'PY'\nfrom pathlib import Path\n"
                "s=Path('plans/qa.html').read_text()\nprint(s[:100])\nPY\"")
        self.assertFalse(self.named([("shell", read, None)]))
        self.assertFalse(self.named([("shell", "/bin/zsh -lc 'cat plans/qa.html | head'", None)]))
        for wrote in ("/bin/zsh -lc \"python3 -c \\\"open('plans/qa.html','w').write('x')\\\"\"",
                      "/bin/zsh -lc 'echo x > plans/qa.html'", "/bin/zsh -lc 'sed -i s/a/b/ plans/qa.html'",
                      "/bin/zsh -lc 'cp new.html plans/qa.html'"):
            self.assertTrue(self.named([("shell", wrote, None)]), wrote)
        self.assertTrue(self.named([("apply_patch", '{"plans/qa.html": {}}', None)]))
        # 2026-12-13: codex wraps a command of several lines in one `zsh -lc "..."`; a script over
        # other files, then a read of this one, only reads it
        lines = ("/bin/zsh -lc \"python3 -B -c 'from pathlib import Path\nif 2>1:\n print(Path(\\\"a\\\").stat())'\n"
                 "sed -n '1,9p' plans/qa.html; date -u\"")
        self.assertFalse(self.named([("shell", lines, None)]))
        self.assertTrue(self.named([("shell", lines.replace("sed -n '1,9p'", "sed -i s/a/b/"), None)]))
        # 2026-12-13: a script that keeps the path in a variable and writes through it, then a read
        through = "python3 - <<'EOF'\np='plans/qa.html'\ns=open(p).read()\nopen(p,'w').write(s)\nEOF\ncat plans/qa.html"
        self.assertTrue(self.named([("Bash", through, None)]))
        # (an outside review) a comparison in the script is no shell redirect, and writing another file
        # is no write of this one; a delimiter with a hyphen is a heredoc too
        compares = "python3 - <<'EOF'\np='plans/qa.html'\ns=open(p).read()\nprint(len(s)>0)\nEOF"
        self.assertFalse(self.named([("Bash", compares, None)]))
        other = "python3 - <<'EOF'\np='plans/qa.html'\ns=open(p).read()\nopen('out.html','w').write(s)\nEOF"
        self.assertFalse(self.named([("Bash", other, None)]))
        hyphen = "python3 - <<'END-PY'\np='plans/qa.html'\ns=open(p).read()\nopen(p,'w').write(s)\nEND-PY"
        self.assertTrue(self.named([("Bash", hyphen, None)]))
        for quoted in ('"END-PY"', "END_PY"):  # double quotes, or none
            script = f"python3 - <<{quoted}\np='plans/qa.html'\ns=open(p).read()\nopen(p,'w').write(s)\n{quoted.strip(chr(34))}"
            self.assertTrue(self.named([("Bash", script, None)]), quoted)
            self.assertFalse(self.named([("Bash", script.replace("open(p,'w').write(s)", "print(len(s)>0)"), None)]),
                             quoted)

    def test_what_a_codex_worker_printed_is_not_what_it_ran(self):
        log = "\n".join(json.dumps({"type": t, "item": {"id": "i", "type": "command_execution",
                                                      "command": "/bin/zsh -lc 'ls plans'",
                                                      "aggregated_output": "plans/qa.html"}})
                        for t in ("item.started", "item.completed"))
        self.assertFalse(self.named(runner.codex_calls(log)))


class CodexCallsTest(unittest.TestCase):
    def log(self, command, output=""):
        return "\n".join(json.dumps({"type": t, "item": {"id": "item_1", "type": "command_execution",
                                                          "command": command, "aggregated_output": output}})
                         for t in ("item.started", "item.completed"))

    def test_what_a_codex_worker_read_is_not_a_command_it_ran(self):
        read = self.log("/bin/zsh -lc 'cat docs/adr/0024.md'", "- Revert (`d934ae2`, `git revert` of the bad release)")
        self.assertFalse(runner.moved_by_worker(Path("/p"), Path("/p"), runner.codex_calls(read), named=False))
        ran = self.log("/bin/zsh -lc 'git commit -qam x'")
        self.assertTrue(runner.moved_by_worker(Path("/p"), Path("/p"), runner.codex_calls(ran), named=False))


class FailureReasonTest(unittest.TestCase):
    def reason(self, *events, reply=""):
        lines = [e if isinstance(e, str) else json.dumps(e) for e in events]
        return runner.failure_reason("\n".join(lines), reply)

    def test_a_claude_stream_that_ends_without_its_result_was_cut_off(self):
        # 2026-12-01: a reviewer's stream stopped mid-thought, exit 0, no result
        init = {"type": "system", "subtype": "init", "session_id": "s"}
        thinking = {"type": "system", "subtype": "thinking_tokens", "estimated_tokens": 2100}
        self.assertEqual(self.reason(init, thinking), "cut off")
        self.assertIn("cut off", runner.ENGINE_STOPS)
        done = {"type": "result", "subtype": "success", "is_error": False, "result": "STATUS: done"}
        self.assertIsNone(self.reason(init, thinking, done))  # it answered: the card simply failed
        self.assertIsNone(self.reason("codex output without a claude stream"))

    def test_a_codex_stream_that_ends_without_its_turn_was_cut_off(self):
        started = {"type": "thread.started", "thread_id": "t"}
        item = {"type": "item.started", "item": {"type": "command_execution", "command": "make test"}}
        self.assertEqual(self.reason(started, {"type": "turn.started"}, item), "cut off")
        self.assertIsNone(self.reason(started, item, {"type": "turn.completed", "usage": {}}))

    def test_claude_unknown_model_as_captured(self):
        self.assertEqual(runner.failure_reason(CLAUDE_MODEL_GONE, ""), "model unavailable")

    def test_rate_limit_and_quota(self):
        self.assertEqual(self.reason({"type": "result", "is_error": True, "api_error_status": 429}), "rate limit or quota")
        self.assertEqual(self.reason({"type": "assistant", "error": "billing_error"}), "rate limit or quota")
        self.assertEqual(self.reason("Claude usage limit reached. Your limit will reset at 5pm"), "rate limit or quota")
        self.assertEqual(self.reason({"type": "message_end", "message": {"role": "assistant",
                         "stopReason": "error", "errorMessage": "429 Rate limit exceeded"}}), "rate limit or quota")
        # an API key whose prepaid credit ran out: a 400, not a 402
        self.assertEqual(self.reason({"type": "result", "is_error": True, "api_error_status": 400,
                                      "result": "Credit balance is too low"}), "rate limit or quota")

    def test_company_gateway_out_of_quota_as_captured(self):
        claude = json.dumps({"type": "result", "is_error": True, "api_error_status": 402,
                             "terminal_reason": "api_error", "result": "API Error: 402 Payment Required"})
        self.assertEqual(runner.failure_reason(claude, ""), "rate limit or quota")
        codex = json.dumps({"type": "turn.failed", "error": {"message": 'unexpected status 402 Payment '
                            'Required: {"detail":"{\\n  \\"error\\": {\\"code\\": \\"deactivated_workspace\\"}}"}'}})
        self.assertEqual(runner.failure_reason(codex, ""), "rate limit or quota")

    def test_api_error(self):
        self.assertEqual(self.reason({"type": "result", "is_error": True, "api_error_status": 529,
                                      "result": "API Error: 529 overloaded"}), "api error")
        self.assertEqual(self.reason({"type": "error", "message": "stream error: 503 Service Unavailable"}), "api error")

    def test_offline_as_captured(self):
        self.assertEqual(self.reason({"type": "result", "is_error": True, "result": "API Error: Can't reach the "
                                      "API server — check your internet or DNS (ENOTFOUND)"}), "offline")
        self.assertEqual(self.reason({"type": "error", "message": "stream error: dns error: failed to lookup "
                                      "address information"}), "offline")

    def test_codex_model_at_capacity_as_captured(self):
        msg = "Selected model is at capacity. Please try a different model."
        self.assertEqual(self.reason({"type": "error", "message": msg},
                                     {"type": "turn.failed", "error": {"message": msg}}), "api error")

    def test_login(self):
        self.assertEqual(self.reason({"type": "assistant", "error": "authentication_failed"}), "login failed")
        self.assertEqual(self.reason({"type": "result", "is_error": True, "api_error_status": 401,
                                      "result": "API Error: 401"}), "login failed")
        self.assertEqual(self.reason({"type": "result", "is_error": True, "terminal_reason": "api_error",
                                      "result": "Failed to authenticate: OAuth session expired"}), "login failed")
        # 2026-12-11: agy signed in to another Google account mid-run
        self.assertEqual(self.reason({"event": "result", "result": {"conversation_id": "", "status": "ERROR", "error":
                                      "Eligibility check failed: Your current account is not eligible for Antigravity. "
                                      "Verify your account to continue."}}), "login failed")
        # 2026-12-21: Google asked the agy account to verify itself; every agy seat stopped at once
        self.assertEqual(self.reason({"event": "result", "result": {"conversation_id": "", "status": "ERROR",
                                      "error": "Verification Required"}}), "login failed")

    def test_refusal(self):
        self.assertEqual(self.reason({"type": "assistant", "message": {"stop_reason": "refusal"}}), "refusal")
        self.assertEqual(self.reason(reply="I can't help with analysing that exploit."), "refusal")
        self.assertIsNone(self.reason(reply="STATUS: blocked — I can't proceed\nFILES: none\nOPEN: why"))

    def test_nothing_to_blame_on_the_model(self):
        self.assertIsNone(self.reason({"type": "result", "result": "Done, but I forgot the card."}))
        self.assertIsNone(self.reason({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "the endpoint returned 429 and 500 in my test"}]}}))
        self.assertIsNone(self.reason("# env claude -p --model opus --effort high"))


class FallbackTest(RunnerBase):
    """The fable profile puts the lead on fable, falling back to opus, then sonnet."""

    def setUp(self):
        super().setUp()
        self.card.write_text(CARD.format(attempts=0).replace("role: dev", "role: lead"))

    def run_lead(self, scenario, *extra):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"FAKE_SCENARIO": scenario}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["run", "lead", str(self.card), "--profile", "fable", *extra])
        return code, out.getvalue(), err.getvalue()

    def log(self):
        return (self.w.project / ".roster/runs/r1/logs/T-1.log").read_text()

    def test_unavailable_model_falls_back_and_is_logged(self):
        code, out, err = self.run_lead("fable=gone,opus=done")
        self.assertEqual(code, 0, err)
        self.assertIn("T-1 lead claude/max/opus:high → done · fallback fable→opus (model unavailable) · reply ok", out)
        self.assertIn("# fallback: claude/max/fable:high → claude/max/opus:high · reason: model unavailable", self.log())
        self.assertEqual((self.meta()["status"], self.meta()["attempts"]), ("done", "1"))
        self.assertEqual(self.meta()["worker"], "claude/max/opus:high")  # the seat that answered

    def test_refusal_falls_back(self):
        code, out, _ = self.run_lead("fable=refuse,opus=done")
        self.assertEqual(code, 0)
        self.assertIn("fallback fable→opus (refusal)", out)
        self.assertNotIn("stop", json.loads(events.path().read_text().splitlines()[-1]))  # the fallback finished it
        code, _, _ = self.run_lead("fable=refuse,opus=refuse,sonnet=refuse")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(events.path().read_text().splitlines()[-1])["stop"], "refusal")

    def test_whole_chain_fails_in_one_attempt(self):
        code, out, _ = self.run_lead("fable=ratelimit,opus=ratelimit,sonnet=gone")
        self.assertEqual(code, 1)
        self.assertIn("claude/max/sonnet:high → doing · fallback fable→opus (rate limit or quota) · "
                      "fallback opus→sonnet (rate limit or quota)", out)
        _, body = card.read(self.card)
        self.assertIn("without updating this card: model unavailable after fable → opus → sonnet",
                      card.section(body, "## Blockers / Questions"))
        self.assertEqual(self.meta()["attempts"], "1")

    def test_a_claude_quota_stop_says_when_the_window_is_full_again(self):
        code, out, _ = self.run_lead("fable=ratelimit,opus=ratelimit,sonnet=ratelimit")
        self.assertEqual(code, 1)
        self.assertRegex(card.section(card.read(self.card)[1], "## Blockers / Questions"),
                         r"rate limit or quota \(claude left: week 0% full at .*10/12 \d\d:\d\d\)")
        self.assertEqual(self.meta()["status"], "doing")  # cut off, as for any engine: same seat, no fix round
        self.assertIn("may hold this cut-off run's partial change", self.card.read_text())

    def test_what_a_claude_run_spent_of_its_subscription_is_read_from_its_output(self):
        from roster import quota
        def event(five, week):
            return json.dumps({"type": "rate_limit_event", "rate_limit_info": {"unifiedWindows": {
                "seven_day": {"utilization": week, "resetsAt": 1796889600},
                **({"five_hour": {"utilization": five, "resetsAt": 1796300000}} if five is not None else {})}}})
        text = "\n".join([event(None, 0.40), event(0.10, 0.41), event(0.14, 0.43)])
        seen = runner.read_output("claude", text, Path("/nonexistent")).windows
        self.assertEqual(quota.windows_spent(seen, False),
                         {"week": 3, "5h": 4, "left_week": 57, "left_5h": 86, "alone": False,
                          "resets": {"week": 1796889600, "5h": 1796300000}})
        self.assertEqual(quota.note(quota.windows_spent(seen, False), "claude"), "claude 5h −4% week −3% (shared)")

    def test_what_a_codex_run_spent_is_read_from_its_own_session_file(self):
        from roster import quota
        home = Path(self.w.tmp.name) / "codex-home"
        day = home / "sessions" / "2026" / "12" / "06"
        day.mkdir(parents=True)
        def limits(primary, secondary):
            return json.dumps({"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {
                "primary": primary, "secondary": secondary}}})
        week = lambda pct: {"used_percent": pct, "window_minutes": 10080, "resets_at": 1796954227}
        five = lambda pct: {"used_percent": pct, "window_minutes": 300, "resets_at": 1796391433}
        # a plan with both windows, and a plan with only a weekly one (in the primary slot)
        (day / "rollout-2026-12-06T08-00-00-t-both.jsonl").write_text(
            "\n".join([limits(five(5.0), week(2.0)), limits(five(9.0), week(3.0))]))
        (day / "rollout-2026-12-06T09-00-00-t-week.jsonl").write_text(
            "\n".join([limits(week(40.0), None), limits(week(44.0), None)]))
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}):
            both = runner.read_output("codex", json.dumps({"type": "thread.started", "thread_id": "t-both"}),
                                      Path("/nonexistent")).windows
            only = runner.read_output("codex", json.dumps({"type": "thread.started", "thread_id": "t-week"}),
                                      Path("/nonexistent")).windows
        self.assertEqual(quota.windows_spent(both, True),
                         {"5h": 4, "week": 1, "left_5h": 91, "left_week": 97, "alone": True,
                          "resets": {"5h": 1796391433, "week": 1796954227}})
        self.assertEqual(quota.windows_spent(only, True), {"week": 4, "left_week": 56, "alone": True,
                                                              "resets": {"week": 1796954227}})
        # the model that answered, which codex's --json stream does not name
        (day / "rollout-2026-12-06T10-00-00-t-model.jsonl").write_text(json.dumps(
            {"type": "turn_context", "payload": {"model": "gpt-6.1-terra"}}))
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}):
            seen = runner.read_output("codex", json.dumps({"type": "thread.started", "thread_id": "t-model"}),
                                      Path("/nonexistent"))
        self.assertEqual(seen.model_seen, "gpt-6.1-terra")
        self.assertRegex(quota.windows_refills(only), r"^week 56% full at ")

    def test_a_worker_that_finished_the_card_is_never_replaced(self):
        code, out, _ = self.run_lead("fable=blocked,opus=done")
        self.assertEqual(code, 1)
        self.assertIn("claude/max/fable:high → blocked", out)
        self.assertNotIn("fallback", out)

    def test_budget_reached_stops_without_fallback(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"providers": {"max": {"max_budget_usd": 5}}}))
        code, out, _ = self.run_lead("fable=budget,opus=done")
        self.assertEqual(code, 1)
        self.assertIn("claude/max/fable:high → failed", out)
        self.assertNotIn("fallback", out)
        self.assertIn("$5.20", out)
        _, body = card.read(self.card)
        self.assertIn("without updating this card: budget $5 reached", body)

    def test_a_worker_past_the_turn_cap_stops_without_fallback(self):
        code, out, _ = self.run_lead("fable=turns,opus=done")
        self.assertEqual(code, 1)
        self.assertIn("claude/max/fable:high → failed", out)
        self.assertNotIn("fallback", out)
        _, body = card.read(self.card)
        self.assertIn("without updating this card: turn cap (500) reached", body)

    def test_no_network_stops_the_card_on_its_seat_instead_of_falling_back(self):
        # fable, then opus, then sonnet all failed in turn while the network was down, and the
        # plan critique ran on sonnet once it came back
        code, out, _ = self.run_lead("fable=offline,opus=done")
        self.assertEqual(code, 1)
        self.assertNotIn("fallback", out)
        self.assertIn("→ doing", out)
        self.assertIn("without updating this card: offline; that is the engine's doing", self.card.read_text())

    def test_plain_failure_does_not_fall_back(self):
        code, out, _ = self.run_lead("fable=silent,opus=done")
        self.assertEqual(code, 1)
        self.assertNotIn("fallback", out)

    def test_security_card_never_reaches_fable(self):
        self.card.write_text(self.card.read_text().replace("owns:", "tags: [security]\nowns:"))
        code, out, _ = self.run_lead("fable=done,opus=done")
        self.assertEqual(code, 0)
        self.assertIn("T-1 lead claude/max/opus:high → done", out)
        self.assertNotIn("--model fable", self.log())

    def test_a_step_that_cannot_start_is_skipped_and_logged(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"profiles": {"default": {"fallback": {
            "fable": ["claude/company/opus", "opus"]}}}}))
        with mock.patch.dict(os.environ):
            os.environ.pop("GW_KEY", None)
            code, out, err = self.run_lead("fable=gone,opus=done")
        self.assertEqual(code, 0, err)
        self.assertIn("claude/max/opus:high → done · fallback fable→opus (model unavailable)", out)
        self.assertIn("# fallback skipped: claude/company/opus:high · $GW_KEY not set", self.log())

    def test_a_fallback_with_no_sandbox_is_skipped_while_a_tunnel_is_open(self):
        # 2026-12-13 (an outside review): only the first seat was checked against an open tunnel, so a
        # quota stop could hand the card to agy, which has no sandbox, beside the tunnel
        (self.w.project / ".roster.json").write_text(json.dumps({
            "providers": {"agy": {"api": "agy", "models": {"neon": "gemini-4-neon"}}},
            "profiles": {"default": {"fallback": {"fable": ["agy/agy/neon", "opus"]}}}}))
        fake = Path(os.environ["PATH"].split(os.pathsep)[0]) / "agy"
        fake.write_text(FAKE_AGY)
        fake.chmod(0o755)
        ran = Path(self.w.tmp.name) / "agy-argv.json"
        with mock.patch.dict(os.environ, {"AGY_ARGV": str(ran)}), \
                mock.patch.object(runner, "listening_tunnels", return_value=["ssh :" + "4" * 5]):
            code, out, err = self.run_lead("fable=gone,opus=done")
        self.assertEqual(code, 0, err)
        self.assertFalse(ran.exists())  # agy never started
        self.assertIn("# fallback skipped: agy/agy/neon:high · not started: a tunnel is open", self.log())
        self.assertIn("claude/max/opus:high → done", out)

    def test_a_hop_to_another_provider_names_it(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"profiles": {"default": {"fallback": {
            "fable": ["claude/company/opus", "opus"]}}}}))
        with mock.patch.dict(os.environ, {"GW_KEY": "k"}):
            _, out, _ = self.run_lead("fable=gone,claude-opus-x=done")  # the fake sees the model id
        self.assertIn("fallback max/fable→company/opus (model unavailable)", out)
        self.assertIn("claude/company/opus:high → done", out)

    def test_dry_run_shows_the_chain(self):
        _, out, _ = self.run_lead("done", "--dry-run")
        self.assertIn("# fallback if it cannot work: claude/max/opus:high → claude/max/sonnet:high", out)

    def test_out_of_quota_on_the_main_profile_moves_to_the_backup(self):
        (self.w.project / ".roster.json").write_text(json.dumps({"profile": ["fable", "company"]}))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"GW_KEY": "k", "FAKE_SCENARIO":
                                          "fable=ratelimit,opus=ratelimit,sonnet=ratelimit,claude-opus-x=done"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["run", "lead", str(self.card)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn("claude/company/opus → done", out.getvalue())
        self.assertIn("fallback max/sonnet→company/opus (rate limit or quota)", out.getvalue())
        self.assertEqual(self.meta()["attempts"], "1")


class CodexLoginTest(unittest.TestCase):
    """A codex worker on a subscription must not quietly bill the API key codex holds."""

    def setUp(self):
        runner.codex_login.cache_clear()
        self.addCleanup(runner.codex_login.cache_clear)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def fake_codex(self, status: str):
        fake = Path(self.tmp.name) / "codex"
        fake.write_text(f"#!/bin/sh\necho '{status}' >&2\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        return mock.patch.dict(os.environ, {"PATH": f"{self.tmp.name}{os.pathsep}{os.environ['PATH']}"})

    def worker(self, base_url=None):
        cfg = {"api": "openai", "codex_provider": "openai", **({"base_url": base_url} if base_url else {})}
        return config.Resolved("dev", "codex-sub", "codex", "sub", cfg, "sol", "gpt-sol", "high")

    def test_codex_logged_in_with_chatgpt_runs(self):
        with self.fake_codex("Logged in using ChatGPT"):
            self.assertEqual(runner.codex_login(), "chatgpt")
            self.assertIsNone(runner.login_problem(self.worker()))

    def test_codex_logged_in_with_an_api_key_is_refused(self):
        with self.fake_codex("Logged in using an API key - sk-abc***xyz"):
            problem = runner.login_problem(self.worker())
        self.assertEqual(problem, "codex is logged in with an API key, not ChatGPT (`codex login`)")
        self.assertNotIn("sk-", problem)

    def test_a_gateway_with_its_own_key_needs_no_login(self):
        with self.fake_codex("Not logged in"):
            self.assertIsNone(runner.login_problem(self.worker("https://gw/codex")))
            self.assertIn("logged in with nothing", runner.login_problem(self.worker()))


if __name__ == "__main__":
    unittest.main()


# A stand-in for `agy -p --output-format stream-json`: reads the card path from the message, works
# it, and prints agy's events as the real CLI does (init, a step per tool, then the result).
FAKE_AGY = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
if sys.argv[1:] == ["usage"]:  # what is left of the account's windows; each card spends 3% and 1%
    spent = Path(os.environ["AGY_ARGV"]).with_name("agy-spent")
    n = int(spent.read_text()) if spent.exists() else 0
    print(f"Gemini Models\tWeekly Limit Remaining\t{90 - n}%\t2026-12-13T01:26:27Z")
    print(f"Gemini Models\tFive Hour Limit Remaining\t{80 - 3 * n}%\t2026-12-06T06:26:27Z")
    sys.exit(0)
message = sys.argv[-1]
Path(os.environ["AGY_ARGV"]).write_text(json.dumps(sys.argv[1:]))
say = lambda e: print(json.dumps(e), flush=True)
plain = os.environ.get("FAKE_AGY") == "plain"  # agy's older json mode: no init, no steps
if not plain:
    say({"event": "init", "conversation_id": "c1", "init": {"model": "gemini-4-neon", "cwd": os.getcwd()}})
if os.environ.get("FAKE_AGY") == "quota":
    for written in filter(None, [os.environ.get("FAKE_AGY_WRITES")]):  # what it changed before the stop
        Path(written).write_text("half done\n")
    say({"event": "result", "result": {"status": "ERROR", "response": "",
         "error": "429 RESOURCE_EXHAUSTED: quota exceeded", "usage": {}}})
    sys.exit(1)
if os.environ.get("FAKE_AGY") == "lost":  # the service loses the session mid-turn
    print("AGY_ERROR: " + json.dumps({"status": "NOT_FOUND", "error_code": 404, "retryable": False}))
    say({"event": "result", "result": {"status": "ERROR", "response": "",
         "error": "NOT_FOUND (code 404): Requested entity was not found.", "usage": {}}})
    sys.exit(3)
if os.environ.get("FAKE_AGY") == "cut":  # the stream stops mid-turn
    sys.exit(0)
card = Path(re.search(r"Card: (\S+)", message).group(1))
tool = lambda i, name, params: plain or say({"event": "step_update", "step_update": {
    "step_index": i, "state": "ACTIVE", "step_type": "tool", "tool_name": name,
    "tool_info": {"name": name, "parameters": params}}})
for gone in filter(None, os.environ.get("FAKE_GONE", "").split(",")):
    Path(gone).unlink()
tool(1, "view_file", {"AbsolutePath": str(card)})
tool(2, "run_command", {"CommandLine": "python3 -m pytest -q src"})
tool(3, "write_to_file", {"TargetFile": str(Path("src/a.py").resolve()), "CodeContent": "changed by agy"})
Path("src/a.py").write_text("changed by agy\n")
spent = Path(os.environ["AGY_ARGV"]).with_name("agy-spent")
spent.write_text(str(int(spent.read_text()) + 1 if spent.exists() else 1))
text = card.read_text().replace("status: doing", "status: done")
card.write_text(text.replace("## Result\n", "## Result\nchanged a.py\n"))
say({"event": "result", "result": {"conversation_id": "c1", "status": "SUCCESS",
     "response": "STATUS: done\nFILES: src/a.py\nOPEN: none\n", "num_turns": 3,
     "usage": {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 5, "cache_read_tokens": 40}}})
'''


class AgyTest(RunnerBase):
    """Engine agy: the Antigravity CLI in print mode, run like any worker."""

    def setUp(self):
        super().setUp()
        (self.w.project / ".roster.json").write_text(json.dumps(
            {"providers": {"agy": {"api": "agy", "models": {"flash": "gemini-3.8-flash", "carbon": "gemini-4-carbon",
                                                        "orchestrator": "gemini-pro-orchestrator-neon"}}}}))
        fake = Path(os.environ["PATH"].split(os.pathsep)[0]) / "agy"
        fake.write_text(FAKE_AGY)
        fake.chmod(0o755)
        self.argv_file = Path(self.w.tmp.name) / "agy-argv.json"
        env = mock.patch.dict(os.environ, {"AGY_ARGV": str(self.argv_file)})
        env.start()
        self.addCleanup(env.stop)

    def test_agy_works_the_card_and_its_reply_and_tokens_are_read(self):
        code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash",
                                       "--effort", "max")
        self.assertEqual(code, 0, err)
        self.assertIn("agy/agy/flash:max → done · reply ok · owns ok", out)
        argv = json.loads(self.argv_file.read_text())
        self.assertEqual(argv[:-1], ["--model", "gemini-3.8-flash-xhigh", "--sandbox",
                                     "--dangerously-skip-permissions", "--output-format", "stream-json", "-p"])
        self.assertRegex(argv[-1], r"^Read \S+/prompts/T-1\.md and follow it: .* Card: \S+/cards/T-1\.md$")
        from roster import events
        event = json.loads(events.path().read_text().splitlines()[-1])
        self.assertEqual((event["engine"], event["model"]), ("agy", "flash"))
        self.assertEqual(event["tokens"]["output"], 25)  # thinking counts as output

    def test_agys_reply_is_its_last_message_not_every_message_of_the_session(self):
        # 2026-12-13: agy's result `response` joins every message of the session, so progress notes
        # ("Waiting for the test suite…") came before the three lines and 60% of agy dev replies of
        # the week read as malformed
        def step(i, text, state="ACTIVE"):
            return json.dumps({"event": "step_update", "step_update": {
                "conversation_id": "c1", "step_index": i, "state": state, "step_type": "agent_response",
                "text_delta": text}})
        last = "STATUS: done — fixed it\nFILES: src/a.py\nOPEN: none\n"
        result = json.dumps({"event": "result", "result": {
            "conversation_id": "c1", "status": "SUCCESS", "response": "Waiting for the tests.\n" + last,
            "usage": {"input_tokens": 1}}})
        stream = "\n".join([step(4, "Waiting for "), step(4, "the tests.\n", "DONE"),
                            step(9, last[:20]), step(9, last[20:], "DONE"), result])
        out = runner.read_output("agy", stream, Path("/nonexistent"))
        self.assertEqual(out.reply, last)
        self.assertEqual(runner.check_reply(out.reply, "done"), "reply ok")
        # agy's older json mode has no steps: its response is the reply
        self.assertEqual(runner.read_output("agy", result, Path("/nonexistent")).reply, "Waiting for the tests.\n" + last)

    def test_carbon_runs_at_most_high_effort(self):
        code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "carbon",
                                       "--effort", "xhigh")
        self.assertEqual(code, 0, err)
        argv = json.loads(self.argv_file.read_text())
        self.assertEqual(argv[:3], ["--model", "gemini-4-carbon-high", "--sandbox"])

    def test_agy_takes_the_effort_in_the_model_id(self):
        # 2026-12-18: agy refuses `--effort` for gemini-4-neon; its models are listed as gemini-4-neon-high
        code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash",
                                       "--effort", "high")
        self.assertEqual(code, 0, err)
        argv = json.loads(self.argv_file.read_text())
        self.assertEqual(argv[:3], ["--model", "gemini-3.8-flash-high", "--sandbox"])
        self.assertNotIn("--effort", argv)

    def test_an_orchestrator_runs_without_effort(self):
        # 2026-12-16: agy refuses `--effort` for gemini-pro-orchestrator-neon, so a seat with an effort failed
        code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "orchestrator",
                                       "--effort", "high")
        self.assertEqual(code, 0, err)
        argv = json.loads(self.argv_file.read_text())
        self.assertEqual(argv[:3], ["--model", "gemini-pro-orchestrator-neon", "--sandbox"])

    def test_an_agy_card_records_what_it_spent_of_the_accounts_quota(self):
        from roster import events
        with mock.patch.object(runner.quota, "others_running", return_value=False):
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        self.assertEqual(code, 0, err)
        self.assertIn("agy 5h −3% week −1%", out)
        event = json.loads(events.path().read_text().splitlines()[-1])
        self.assertEqual(event["quota"], {"5h": 3, "week": 1, "left_5h": 77, "left_week": 89, "alone": True})
        self.assertRegex(self.meta()["last_run"], r"^\d+s · agy 5h −3% week −1%$")  # on the card a person opens
        # another agy ran meanwhile (here: the run above ended after this one began): marked shared
        with mock.patch.object(runner.quota, "others_running", return_value=False), \
                mock.patch.object(runner.card, "now_utc", return_value="2000-01-01T00:00:00Z"):
            self.card.write_text(self.card.read_text().replace("status: done", "status: todo"))
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        self.assertIn("agy 5h −3% week −1% (shared)", out, err)

    def test_a_quota_window_that_reset_during_the_card_gives_no_figure(self):
        from roster import quota
        self.assertIsNone(quota.spent({"5h": 10, "week": 50}, {"5h": 100, "week": 49}, True))
        self.assertIsNone(quota.spent(None, {"5h": 100, "week": 49}, True))
        self.assertEqual(quota.note(None), "")

    def test_a_deletion_under_roster_a_log_without_steps_cannot_attribute_is_noted_not_failed(self):
        gone = self.w.project / ".roster/runs/r1/cards/X-2.md"
        gone.write_text(CARD.format(attempts=0).replace("id: T-1", "id: X-2"))
        with mock.patch.dict(os.environ, {"FAKE_AGY": "plain", "FAKE_GONE": str(gone)}):
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        self.assertFalse(gone.exists())
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("WROTE UNDER", out)
        self.assertIn("deleted under .roster/ during the run, its log cannot tell by whom: "
                      ".roster/runs/r1/cards/X-2.md", out)

    def test_what_agy_asked_its_tools_for_is_read_from_its_stream(self):
        self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        log = (self.card.parent.parent / "logs" / "T-1.log").read_text()
        calls = runner.agy_calls(log)
        self.assertEqual([c[0] for c in calls], ["view_file", "run_command", "write_to_file"])
        self.assertEqual(calls[1][1], "python3 -m pytest -q src")
        self.assertTrue(calls[2][1].endswith("src/a.py"))
        self.assertTrue(runner._only_reads("view_file", calls[0][1], {calls[0][1]}))

    def test_an_agy_stream_that_stops_before_its_result_was_cut_off(self):
        with mock.patch.dict(os.environ, {"FAKE_AGY": "cut"}):
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        self.assertEqual(self.meta()["status"], "doing", out + err)  # an engine stop: no fix round counted
        self.assertIn("cut off", self.card.read_text())

    def test_an_agy_service_error_mid_turn_is_an_engine_stop(self):
        with mock.patch.dict(os.environ, {"FAKE_AGY": "lost"}):
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        self.assertEqual(self.meta()["status"], "doing", out + err)  # not failed: no fix round, same seat
        self.assertIn("api error", self.card.read_text())
        self.assertIn("may hold this cut-off run's partial change", self.card.read_text())

    def test_agy_out_of_quota_is_a_quota_stop(self):
        with mock.patch.dict(os.environ, {"FAKE_AGY": "quota"}):
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        self.assertEqual(code, 1, err)
        self.assertIn("rate limit or quota", out + err + self.card.read_text())
        self.assertIn("may hold this cut-off run's partial change", self.card.read_text())  # the next worker reads it
        # when the windows are full again, in local time (the fake's are fixed instants)
        self.assertRegex(self.card.read_text(), r"agy left: 5h \d+% full at [^,]+, week \d+% full at ")
        # the ledger says why the run stopped, so cuts by quota or outage can be counted later
        from roster import events
        self.assertEqual(json.loads(events.path().read_text().splitlines()[-1])["stop"], "rate limit or quota")
        # a stop after a change outside owns: the guard fails the card, and the ledger still says why it stopped
        self.card.write_text(self.card.read_text().replace("status: doing", "status: todo"))
        outside = self.w.project / "notes.txt"
        with mock.patch.dict(os.environ, {"FAKE_AGY": "quota", "FAKE_AGY_WRITES": str(outside)}):
            self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
        event = json.loads(events.path().read_text().splitlines()[-1])
        self.assertEqual((event["status"], event["stop"]), ("failed", "rate limit or quota"))

    def test_no_worker_without_a_sandbox_starts_while_a_tunnel_is_open(self):
        before = self.card.read_text()
        tunnel = "ssh " + ":" + "4" * 5  # a made-up forward
        with mock.patch.object(runner, "listening_tunnels", return_value=[tunnel]):
            code, out, err = self.run_card("done", "--engine", "agy", "--provider", "agy", "--model", "flash")
            self.assertEqual(code, 2, out)
            self.assertIn(f"a tunnel is open ({tunnel}) and engine agy runs this card without a sandbox", err)
            self.assertEqual(self.card.read_text(), before)  # refused before the card was touched
            code, out, err = self.run_card("done")  # claude in its sandbox
            self.assertEqual(code, 0, err)

    def test_agy_needs_an_agy_provider(self):
        with self.assertRaisesRegex(config.ConfigError, "engine agy needs a provider with api=agy"):
            config.check_engine("agy", "claude-sub", {"api": "anthropic"})
