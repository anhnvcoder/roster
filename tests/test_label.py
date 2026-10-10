import contextlib
import io
import json

from roster import cli
from tests.test_runner import RunnerBase


class LabelTest(RunnerBase):
    def roster(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_a_real_card_becomes_a_case_in_the_projects_own_sets(self):
        (self.w.project / "src" / "a.py").write_text("changed by the worker\n")
        self.w.global_path.write_text(json.dumps({**json.loads(self.w.global_path.read_text()),
                                                  "tiers": {"junior": {}, "mid": {}}}))
        code, out, err = self.roster("label", str(self.card), "--gate", "plain", "--tier", "junior")
        self.assertEqual(code, 0, err)
        evals_dir = self.w.project / ".roster" / "evals"
        self.assertIn("+changed by the worker", (evals_dir / "gate" / "diffs" / "T-1.diff").read_text())
        self.assertEqual(json.loads((evals_dir / "gate" / "labels.json").read_text())["T-1"]["judgment"], False)
        self.assertEqual(json.loads((evals_dir / "staffing" / "labels.json").read_text()), {"T-1": "junior"})
        self.assertTrue((evals_dir / "staffing" / "cards" / "T-1.md").is_file())

    def test_a_staffing_case_is_the_card_as_it_was_before_the_work(self):
        # opus55 D-1 was kept with its two fix rounds, which made it look harder than it was
        self.w.global_path.write_text(json.dumps({**json.loads(self.w.global_path.read_text()),
                                                  "tiers": {"junior": {}, "senior": {}}}))
        self.card.write_text("""---
id: T-1
role: dev
status: done
updated: 2026-01-02T00:00:00Z
attempts: 3
owns:
  - src/
staffing: escalated mid → senior (fix round 1)
tier_used: senior
review: pattern
review_p: 0.14
---
# T-1

## Goal
Write the brief. review: judgment — facts for a public video

## Fix round 1 — review findings (from `T-1-review.md`)
P1 wrong claim

## Read first
- x

## Result
Did it.

## Blockers / Questions
- Assumed: y
""")
        code, _, err = self.roster("label", str(self.card), "--tier", "senior")
        self.assertEqual(code, 0, err)
        kept = (self.w.project / ".roster/evals/staffing/cards/T-1.md").read_text()
        self.assertEqual(kept, """---
id: T-1
role: dev
status: todo
updated: 2026-01-02T00:00:00Z
attempts: 0
owns:
  - src/
---
# T-1

## Goal
Write the brief. review: judgment — facts for a public video

## Read first
- x

## Result

## Blockers / Questions
""")

    def test_refuses_without_a_change_or_a_label(self):
        code, _, err = self.roster("label", str(self.card), "--gate", "risky")
        self.assertEqual(code, 2)
        self.assertIn("no uncommitted change", err)
        code, _, err = self.roster("label", str(self.card))
        self.assertIn("give --gate", err)
