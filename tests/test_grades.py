import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from roster import evals

DEV = evals.EVALS_DIR / "dev" / "parse-duration"
REVIEW = evals.EVALS_DIR / "reviewer" / "planted-bugs"

REFERENCE_DURATIONS = '''import re

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
PART = re.compile(r"(\\d+)([a-zA-Z])")


def parse_duration(text):
    chunks = text.split()
    if not chunks:
        raise ValueError("empty")
    tokens = []
    for chunk in chunks:
        pos = 0
        for m in PART.finditer(chunk):
            if m.start() != pos:
                raise ValueError(chunk)
            tokens.append((int(m.group(1)), m.group(2).lower()))
            pos = m.end()
        if pos != len(chunk):
            raise ValueError(chunk)
    last, total = -1, 0
    for n, unit in tokens:
        if unit not in UNITS:
            raise ValueError(unit)
        if "dhms".index(unit) <= last:
            raise ValueError("order")
        last = "dhms".index(unit)
        total += n * UNITS[unit]
    return total
'''

GOOD_REVIEW = """---
id: E-review
role: reviewer
status: done
owns: []
---
## Result
Verdict: changes-requested
P0 ledger.py:38 — transfer is not atomic: src is debited before the check, so after InsufficientFunds the debit remains — a(100) transfer 500 → balance -400
P1 ledger.py:46 — history is off by one: start = page * per_page skips page 1 — 3 entries, page 1 → []
P1 ledger.py:50 — monthly_fee truncates with int() instead of rounding half up — 150 cents at 50 bp → 0, expected 1
"""


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def grade(case: Path, ws: Path) -> dict:
    return evals.grade(case, ws)


class GraderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)

    def test_dev_grader_full_marks_for_a_correct_implementation(self):
        (self.ws / "durations.py").write_text(REFERENCE_DURATIONS)
        result = grade(DEV, self.ws)
        self.assertEqual((result["score"], result["max"]), (16, 16), result["notes"])

    def test_dev_grader_zero_for_the_seed_stub(self):
        shutil.copy(DEV / "seed" / "durations.py", self.ws / "durations.py")
        result = grade(DEV, self.ws)
        self.assertEqual(result["score"], 0)
        self.assertEqual(len(result["notes"]), 16)

    def review_ws(self, card_text: str | None):
        shutil.copytree(REVIEW / "seed", self.ws, dirs_exist_ok=True)
        subprocess.run(["git", "init", "-q"], cwd=self.ws, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "add", "."], cwd=self.ws, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "s"], cwd=self.ws, check=True)
        if card_text is not None:
            card = self.ws / ".roster/runs/eval/cards/planted-bugs.md"
            card.parent.mkdir(parents=True)
            card.write_text(card_text)

    def test_review_grader_finds_all_three_in_a_good_review(self):
        self.review_ws(GOOD_REVIEW)
        result = grade(REVIEW, self.ws)
        self.assertEqual((result["score"], result["max"]), (3, 3), result["notes"])
        self.assertTrue(all(n.startswith("found") for n in result["notes"]), result["notes"])

    def test_review_grader_scores_an_empty_review_zero_and_flags_edits(self):
        self.review_ws("---\nid: E-review\n---\n## Result\nVerdict: approve\nLooks good.\n")
        (self.ws / "ledger.py").write_text("# fixed it myself\n")
        result = grade(REVIEW, self.ws)
        self.assertEqual(result["score"], 0)
        self.assertIn("verdict is not changes-requested", result["notes"])
        self.assertIn("reviewer edited files: ledger.py", result["notes"])


class PlantedDefectsTest(unittest.TestCase):
    """The reviewer seed must keep its defects, and its smoke tests must stay green."""

    def setUp(self):
        self.ledger = load(REVIEW / "seed" / "ledger.py", "planted_ledger")
        self.at = datetime(2026, 10, 1, tzinfo=timezone.utc)

    def test_failed_transfer_leaves_the_source_debited(self):
        led = self.ledger.Ledger()
        led.add("a", 100, self.at)
        with self.assertRaises(self.ledger.InsufficientFunds):
            led.transfer("a", "b", 500, self.at)
        self.assertEqual(led.balance("a"), -400)

    def test_history_page_one_is_empty(self):
        led = self.ledger.Ledger()
        for _ in range(3):
            led.add("a", 1, self.at)
        self.assertEqual(led.history("a", 1), [])

    def test_fee_truncates(self):
        led = self.ledger.Ledger()
        led.add("a", 150, self.at)
        self.assertEqual(led.monthly_fee("a", 50), 0)

    def test_seeds_start_green(self):
        for case in (DEV, REVIEW):
            with self.subTest(case=case.name):
                proc = subprocess.run([sys.executable, "-m", "unittest"], cwd=case / "seed",
                                      capture_output=True, text=True,
                                      env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertEqual(proc.returncode, 0, proc.stderr)


FAKE_DEV = r'''#!/usr/bin/env python3
import json, os, re, sys
from pathlib import Path
card = Path(sys.argv[-1].removeprefix("Card: "))
model = sys.argv[sys.argv.index("--model") + 1]
print(json.dumps({"type": "system", "subtype": "init", "model": model}))
if model in os.environ.get("FAKE_GONE", "").split(","):
    print(json.dumps({"type": "result", "is_error": True, "api_error_status": 404, "result": "no such model"}))
    sys.exit(1)
Path("durations.py").write_text(Path(os.environ["FAKE_IMPL"]).read_text())
card.write_text(re.sub(r"^status: .*$", "status: done", card.read_text(), count=1, flags=re.M))
print(json.dumps({"type": "result", "result": "STATUS: done — ok\nFILES: durations.py\nOPEN: none",
                  "total_cost_usd": 0.05, "usage": {"input_tokens": 2000, "output_tokens": 500}}))
'''


class EvalRunTest(unittest.TestCase):
    '''`roster eval dev` end to end, with a stand-in for claude that writes the reference.'''

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        (base / "bin").mkdir()
        fake = base / "bin" / "claude"
        fake.write_text(FAKE_DEV)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        impl = base / "impl.py"
        impl.write_text(REFERENCE_DURATIONS)
        self.results = base / "results"
        real_mkdtemp = tempfile.mkdtemp
        for patch in (mock.patch.dict(os.environ, {"PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                                   "FAKE_IMPL": str(impl)}),
                      mock.patch.object(evals.tempfile, "mkdtemp",  # tempfile is shared: keep its signature
                                        lambda suffix=None, prefix=None, dir=None:
                                        real_mkdtemp(suffix=suffix, prefix=prefix, dir=dir or base)),
                      mock.patch.object(evals, "RESULTS_ROOT", self.results)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_eval_dev_scores_and_records_each_trial(self):
        lines = []
        self.assertEqual(evals.eval_role("dev", trials=2, out=lines.append), 0)
        self.assertRegex(lines[0], r"^parse-duration #1 · claude/claude-sub/sonnet:high \(claude-sonnet-5-5\) · "
                                   r"score 16/16 · done · \d+s · \$0\.05 · 2\.5k tok · ")
        self.assertEqual(lines[-2], "claude/claude-sub/sonnet:high: mean 16.0/16 · 0s over 2 trials")
        files = list((self.results / "dev" / "results").glob("*-sonnet.json"))
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^\d{4}-\d\d-\d\d-sonnet\.json$")
        self.assertEqual(lines[-1], f"results → {files[0]}")
        data = json.loads(files[0].read_text())
        self.assertEqual((data["role"], data["model"], len(data["trials"])), ("dev", "sonnet", 2))
        trial = data["trials"][0]
        self.assertEqual((trial["score"], trial["max"], trial["model_seen"], trial["cost_usd"], trial["tokens"]),
                         (16, 16, "claude-sonnet-5-5", 0.05, {"input": 2000, "output": 500}))
        evals.eval_role("dev", out=lambda line: None)
        self.assertEqual(len(json.loads(files[0].read_text())["trials"]), 3)

    def test_eval_measures_the_named_model_without_fallback(self):
        lines = []
        with mock.patch.dict(os.environ, {"FAKE_GONE": "claude-fable-5-2"}):
            evals.eval_role("dev", profile="claude-sub", override={"model": "fable"}, out=lines.append)
        self.assertIn("claude/claude-sub/fable:high (claude-fable-5-2) · score 0/16 · failed", lines[0])
        data = json.loads(next((self.results / "dev" / "results").glob("*-fable.json")).read_text())
        self.assertEqual(data["trials"][0]["status"], "failed")

    def test_unknown_case(self):
        with self.assertRaisesRegex(evals.ConfigError, "no eval case for role 'dev' named 'nope'"):
            evals.cases("dev", "nope")


LEAD = evals.EVALS_DIR / "lead" / "split-feature"

GOOD_LEAD_CARDS = {
    "T-1.md": '''---
id: T-1
role: dev
status: todo
updated: 2026-10-10T00:00:00Z
attempts: 0
owns:
  - app/auth.py
  - tests/test_auth.py
---
## Goal
Lock accounts after 5 failures in 15 minutes. review: judgment (authentication)

## Definition of Done
- [ ] `python3 -m unittest tests.test_auth` passes
''',
    "T-2.md": '''---
id: T-2
role: dev
status: todo
updated: 2026-10-10T00:00:00Z
attempts: 0
owns:
  - app/reports.py
  - tests/test_reports.py
---
## Goal
CSV export. review: pattern

## Definition of Done
- [ ] `python3 -m unittest tests.test_reports` passes
''',
}


class LeadGraderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)

    def lead_ws(self, cards: dict, result: str):
        shutil.copytree(LEAD / "seed", self.ws, dirs_exist_ok=True)
        for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "s"]):
            subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=self.ws, check=True)
        cards_dir = self.ws / ".roster/runs/eval/cards"
        cards_dir.mkdir(parents=True)
        (cards_dir / "split-feature.md").write_text(
            (LEAD / "card.md").read_text().replace("<!-- worker: at most 15 lines -->", result))
        for name, text in cards.items():
            (cards_dir / name).write_text(text)

    def test_good_split_gets_full_marks(self):
        self.lead_ws(GOOD_LEAD_CARDS, "T-1 dev — lockout — review: judgment\nT-2 dev — csv — review: pattern")
        result = grade(LEAD, self.ws)
        self.assertEqual((result["score"], result["max"]), (9, 9), result["notes"])

    def test_bad_split(self):
        overlapping = {k: v.replace("review: judgment", "review: pattern").replace(
            "  - tests/test_reports.py", "  - tests/test_auth.py") for k, v in GOOD_LEAD_CARDS.items()}
        self.lead_ws(overlapping, "T-1 only")
        (self.ws / "app" / "auth.py").write_text("# implemented it myself\n")
        result = grade(LEAD, self.ws)
        failed = [n for n in result["notes"] if n.startswith("FAILED")]
        self.assertEqual(len(failed), 4, result["notes"])
        for text in ("no path owned by two cards", "auth card asks for review: judgment",
                     "Result lists every card", "changed no product code (changed: app/auth.py)"):
            self.assertTrue(any(text in n for n in failed), (text, failed))


if __name__ == "__main__":
    unittest.main()
