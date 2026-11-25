import tempfile
import time
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
