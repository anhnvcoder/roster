import json
import os
import unittest
from pathlib import Path

from roster import card, config, drafts
from roster.config import ConfigError
from tests.test_config import World


class DraftsTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        cwd = os.getcwd()
        os.chdir(self.w.project)
        self.addCleanup(os.chdir, cwd)

    def test_a_draft_lead_points_at_the_ticket_files_and_waits_for_the_main_session(self):
        (self.w.project / "tickets").mkdir()
        (self.w.project / "tickets" / "TKT-1.md").write_text("\n# TKT-1 Export the monthly report\n\nbody\n")
        out = []
        drafts.draft(self.w.load(), "tkt-1-export", [Path("tickets/TKT-1.md")], out.append)
        [lead] = (self.w.project / ".roster" / "runs").glob("*-tkt-1-export/cards/00-plan.md")
        meta, body = card.read(lead)
        self.assertEqual((meta["role"], meta["status"]), ("lead", "todo"))
        self.assertTrue(meta["owns"][0].endswith("-tkt-1-export/cards/"))
        self.assertIn("# 00-plan — TKT-1 Export the monthly report", body)
        self.assertIn("read in full before anything\nelse: `tickets/TKT-1.md`", body)
        self.assertIn("main session: add what the files cannot say", body)
        self.assertIn("then `roster run lead", out[0])
        with self.assertRaises(ConfigError):  # the same run twice
            drafts.draft(self.w.load(), "tkt-1-export", [Path("tickets/TKT-1.md")], out.append)

    def test_a_draft_refuses_a_file_outside_the_project_or_a_bad_slug(self):
        with self.assertRaises(ConfigError):
            drafts.draft(self.w.load(), "x", [Path("/etc/hosts")], print)
        (self.w.project / "spec.md").write_text("# spec\n")
        with self.assertRaisesRegex(ConfigError, "not a slug"):
            drafts.draft(self.w.load(), "Bad Slug", [Path("spec.md")], print)

    def test_an_explore_card_walks_the_feature_map_when_the_project_has_one(self):
        out = []
        drafts.explore(self.w.load(), "release-explore", "http://127.0.0.1:3000", out.append)
        [tester] = (self.w.project / ".roster" / "runs").glob("*-release-explore/cards/10-explore.md")
        meta, body = card.read(tester)
        self.assertEqual(meta["role"], "tester")
        self.assertTrue(meta["owns"][0].endswith("/evidence/10-explore/"))
        self.assertIn("Walk the product's main flows", body)
        self.assertIn("(no feature_map in .roster.json", out[0])
        self.assertIn("`Gate: PASS` (nothing found) or `Gate: FAIL`", body)
        (self.w.project / "docs").mkdir(exist_ok=True)
        (self.w.project / "docs" / "features.md").write_text("# Features\n")
        (self.w.project / ".roster.json").write_text(json.dumps({"feature_map": "docs/features.md"}))
        drafts.explore(self.w.load(), "release-explore-2", "make up", out.append)
        [tester] = (self.w.project / ".roster" / "runs").glob("*-release-explore-2/cards/10-explore.md")
        self.assertIn("Walk every feature of `docs/features.md`", tester.read_text())


if __name__ == "__main__":
    unittest.main()
