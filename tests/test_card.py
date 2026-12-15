import tempfile
import threading
import unittest
from pathlib import Path

from roster import card
from roster.card import CardError

TEXT = """---
id: T-1
role: dev
status: todo
updated: 2026-01-01T00:00:00Z
attempts: 0
owns:
  - src/a.py
  - tests/
tags: [x, y]
---
# T-1

## Goal
Do it.

## Result

## Blockers / Questions
- Assumed: nothing

## Notes
keep me
"""


class CardTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "T-1.md"
        self.path.write_text(TEXT)

    def test_parse(self):
        meta, body = card.read(self.path)
        self.assertEqual(meta["id"], "T-1")
        self.assertEqual(meta["owns"], ["src/a.py", "tests/"])
        self.assertEqual(meta["tags"], ["x", "y"])
        self.assertEqual(card.section(body, "## Goal"), "Do it.")
        self.assertEqual(card.section(body, "## Result"), "")

    def test_set_fields_rewrites_only_those_lines(self):
        card.set_fields(self.path, {"status": "doing", "attempts": 1, "extra": "new"})
        meta, _ = card.read(self.path)
        self.assertEqual((meta["status"], meta["attempts"], meta["extra"]), ("doing", "1", "new"))
        self.assertEqual(meta["owns"], ["src/a.py", "tests/"])
        self.assertEqual(self.path.read_text().count("\n"), TEXT.count("\n") + 1)

    def test_a_reader_never_sees_a_card_half_written_while_roster_rewrites_it(self):
        # advisors side by side: one worker's card is rewritten while the other reads every card
        self.path.chmod(0o640)
        stop = threading.Event()
        errors = []

        def read_all_the_time():
            while not stop.is_set():
                try:
                    card.read(self.path)
                except CardError as exc:
                    errors.append(exc)

        reader = threading.Thread(target=read_all_the_time)
        reader.start()
        try:
            for i in range(300):
                card.set_fields(self.path, {"attempts": i})
                card.set_section(self.path, "## Result", f"run {i}")
                card.add_blocker(self.path, f"note {i}")
        finally:
            stop.set()
            reader.join()
        self.assertEqual(errors, [])
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), oct(0o640))  # the card keeps its mode

    def test_add_blocker_appends_inside_its_section(self):
        card.add_blocker(self.path, "roster: something")
        _, body = card.read(self.path)
        self.assertEqual(card.section(body, "## Blockers / Questions"),
                         "- Assumed: nothing\n- roster: something")
        self.assertEqual(card.section(body, "## Notes"), "keep me")

    def test_add_blocker_creates_the_section_when_missing(self):
        self.path.write_text("---\nid: T-2\n---\n# T-2\n")
        card.add_blocker(self.path, "x")
        _, body = card.read(self.path)
        self.assertEqual(card.section(body, "## Blockers / Questions"), "- x")

    def test_set_section_replaces_one_section_only(self):
        card.set_section(self.path, "## Result", "new result\nline 2")
        _, body = card.read(self.path)
        self.assertEqual(card.section(body, "## Result"), "new result\nline 2")
        self.assertEqual(card.section(body, "## Goal"), "Do it.")
        self.assertEqual(card.section(body, "## Blockers / Questions"), "- Assumed: nothing")

    def test_set_section_inserts_a_missing_one_before_another(self):
        card.set_section(self.path, "## Fix round 1", "P1 x", before="## Result")
        _, body = card.read(self.path)
        self.assertLess(body.index("## Fix round 1"), body.index("## Result"))
        self.assertEqual(card.section(body, "## Fix round 1"), "P1 x")
        card.set_section(self.path, "## Appendix", "a")
        self.assertTrue(self.path.read_text().endswith("keep me\n\n## Appendix\na\n"))

    def test_frontmatter_is_required(self):
        with self.assertRaisesRegex(CardError, "no frontmatter"):
            card.parse("# no frontmatter")
        with self.assertRaisesRegex(CardError, "not closed"):
            card.parse("---\nid: x\n")


if __name__ == "__main__":
    unittest.main()
