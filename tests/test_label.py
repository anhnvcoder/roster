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

    def test_refuses_without_a_change_or_a_label(self):
        code, _, err = self.roster("label", str(self.card), "--gate", "risky")
        self.assertEqual(code, 2)
        self.assertIn("no uncommitted change", err)
        code, _, err = self.roster("label", str(self.card))
        self.assertIn("give --gate", err)
