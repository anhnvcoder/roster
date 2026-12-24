import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from roster import checks


class EvidenceScriptTest(unittest.TestCase):
    def test_errexit_spelled_as_a_long_option_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            card_path = Path(tmp) / ".roster/runs/r1/cards/T-1.md"
            card_path.parent.mkdir(parents=True)
            card_path.write_text("---\nid: T-1\n---\n")
            evidence = card_path.parent.parent / "evidence" / "T-1"
            evidence.mkdir(parents=True)
            (evidence / "long.sh").write_text("#!/bin/bash\nset -o errexit -o nounset -o pipefail\nmake | grep -v x\n")
            (evidence / "loose.sh").write_text("#!/bin/bash\nset -o pipefail\nmake | grep -v x\n")
            found = checks.evidence_scripts(card_path, time.time() - 60)
            self.assertEqual(len(found), 1)
            self.assertIn("loose.sh", found[0])

    def test_a_check_whose_failure_only_drops_its_echo_is_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            card_path = Path(tmp) / ".roster/runs/r1/cards/T-1.md"
            card_path.parent.mkdir(parents=True)
            card_path.write_text("---\nid: T-1\n---\n")
            evidence = card_path.parent.parent / "evidence" / "T-1"
            evidence.mkdir(parents=True)
            script = evidence / "verify.sh"
            script.write_text("#!/bin/bash\nset -euo pipefail\ncmp a b && echo same\n"
                              "! grep -q 'x && y' log && echo none\necho DONE\n")
            found = checks.evidence_scripts(card_path, time.time() - 60)
            self.assertEqual(len(found), 1)
            self.assertIn("verify.sh:3: ", found[0])
            self.assertIn("(lines 3, 4)", found[0])
            script.write_text("#!/bin/bash\nset -euo pipefail\ncmp a b\necho same\n"
                              "cmp a b && echo same || exit 1\n"
                              "if cmp a b && echo same; then :; fi\n"
                              "run \"cmp a b && echo same\"\n"
                              "case $1 in x) [ \"$rc\" = 0 ] && echo ok ;; esac\n"
                              "# cmp a b && echo same\ncmp a b && echo same\n")
            self.assertEqual(checks.evidence_scripts(card_path, time.time() - 60), [])


class MentionTest(unittest.TestCase):
    """Card ids and roster in what a card adds: people read the project without the cards."""

    def tree(self, root: Path) -> str:
        git = lambda *a: subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)
        git("add", "-A")
        return git("write-tree").stdout.strip()

    def test_a_card_id_or_roster_in_an_added_line_is_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            cards = root / ".roster/runs/r1/cards"
            cards.mkdir(parents=True)
            for cid in ("10a-kinship-engine", "30-final-check"):
                (cards / f"{cid}.md").write_text(f"---\nid: {cid}\n---\n")
            (root / ".gitignore").write_text(".roster/\nplans/\n")
            (root / "docs").mkdir()
            (root / "docs/a.md").write_text("Old line that says roster.\n")  # there before: not this card's
            (root / "plans").mkdir()
            base = self.tree(root)
            (root / "docs/a.md").write_text("Old line that says roster.\n"
                                            "Checked by 30-final-check.\n"
                                            "Ran by Roster before review.\n"
                                            "The engine lives in 10a.\n")
            (root / "biome.json").write_text('{"files": {"includes": ["**", "!.roster"]}}\n')
            (root / "plans/p.md").write_text("one roster run per phase\n")  # ignored: never in a tree
            head = self.tree(root)
            path = cards / "10a-kinship-engine.md"
            path.write_text(f"---\nid: 10a-kinship-engine\nowns:\n  - docs/\n  - biome.json\n"
                            f"base_tree: {base}\nhead_tree: {head}\n---\n")
            found = checks.mentions(SimpleNamespace(project_root=root), path)
            self.assertEqual([f.split(" — ")[0] for f in found],
                             ["docs/a.md:2: names card 30-final-check", "docs/a.md:3: names roster"])
            self.assertIn("worker rule 3", found[0])


if __name__ == "__main__":
    unittest.main()
