import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from roster import events, lessons

REVIEW = """---
id: {cid}.review
role: reviewer
status: done
attempts: 1
owns: []
---
## Result
Verdict: changes-requested
{lines}

## Previous review
{previous}
"""


class LessonsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def review(self, run, cid, lines, previous=""):
        cards = self.root / ".roster" / "runs" / run / "cards"
        cards.mkdir(parents=True, exist_ok=True)
        (cards / f"{cid}.review.md").write_text(REVIEW.format(cid=cid, lines=lines, previous=previous))

    def test_a_kind_the_reviewer_wrote_wins_over_a_guess(self):
        self.assertEqual(lessons.kind_of("query", "a deadlock in the transaction"), "query")
        self.assertEqual(lessons.kind_of("made-up", "x"), "other")
        self.assertEqual(lessons.kind_of(None, "a deadlock in the transaction"), "concurrency")
        self.assertEqual(lessons.kind_of(None, "the block is rendered twice"), "logic")  # `block` is no lock
        self.assertEqual(lessons.kind_of(None, "README still says port 8080"), "docs")

    def test_a_kind_found_in_two_runs_is_a_lesson_with_its_examples(self):
        self.review("261101-a", "10-x", "P1 [concurrency] a.ts:3 — lock held over the HTTP call — 2 requests → deadlock\n"
                                        "P2 [style] a.ts:9 — name")
        self.review("261102-b", "20-y", "P0 b.ts:1 — deadlock after ER_DUP_ENTRY — retry → stuck",
                    previous="P1 [concurrency] a.ts:3 — lock held over the HTTP call — 2 requests → deadlock")
        self.review("261102-b", "30-z", "P1 [docs] README.md:4 — says 8080")
        out = []
        with mock.patch.object(events, "read", lambda: []):
            lessons.lessons(self.root, out=out.append)
        text = "\n".join(out)
        self.assertIn("5 findings and main-session fixes in 2 runs", text)
        self.assertIn("concurrency     2    1    2     0     0", text)
        self.assertIn("concurrency — in 2 runs · what usually stops it: a check that flags new shared locks", text)
        self.assertIn("  P0 261102-b/20-y.review: b.ts:1 — deadlock after ER_DUP_ENTRY", text)
        self.assertNotIn("docs — in", text)  # one run only
        self.assertNotIn("style — in", text)

    def test_what_the_main_session_fixed_by_hand_counts_too(self):
        self.review("261101-a", "10-x", "P2 [docs] a.md:1 — wording")
        fixed = [{"kind": "fixed", "project": str(self.root.resolve()), "run": r, "card": "10-x",
                  "what": "added the missing index on posts.created_at"} for r in ("261101-a", "261103-c")]
        out = []
        with mock.patch.object(events, "read", lambda: fixed):
            lessons.lessons(self.root, out=out.append)
        self.assertIn("query — in 2 runs", "\n".join(out))
        self.assertIn("  fix 261101-a/10-x: added the missing index", "\n".join(out))

    def test_a_retro_names_the_kinds_that_came_back_from_earlier_runs(self):
        self.review("261101-a", "10-x", "P1 [query] a.ts:1 — no index on created_at — 1M rows → scan")
        self.review("261105-b", "20-y", "P1 [query] b.ts:2 — reads on the writer\nP2 [style] b.ts:3 — name")
        root = str(self.root.resolve())
        ledger = [{"kind": "run", "project": root, "run": "261105-b", "card": "20-y", "role": "dev",
                   "attempts": 2, "seconds": 3600, "cost": 1.5, "status": "done"},
                  {"kind": "run", "project": root, "run": "261105-b", "card": "20-y.review", "role": "reviewer",
                   "attempts": 1, "seconds": 600, "cost": None, "status": "done"},
                  {"kind": "fixed", "project": root, "run": "261105-b", "card": "20-y", "what": "typo in README"}]
        out = []
        with mock.patch.object(events, "read", lambda: ledger):
            lessons.retro(self.root, "261105-b", out=out.append)
        text = "\n".join(out)
        self.assertIn("2 worker runs, 1.2 h, $1.50 (+1 unpriced)", text)
        self.assertIn("cards that needed a fix round: 1 of 1 (20-y)", text)
        self.assertIn("main session: 1 fixes by hand, 0 accepted", text)
        self.assertIn("- query: 1 P1", text)
        self.assertIn("## Came back from earlier runs (turn into a check?)", text)
        self.assertIn("- query: also in 1 earlier runs · an EXPLAIN check", text)
        self.assertNotIn("- style: also", text)

    def test_labels_go_into_the_ledger_with_the_counts(self):
        found = events.findings("Verdict: changes-requested\nP1 [query] a:1 — x\n- P2 [weird] b:2 — y\nP2 c:3 — z\n")
        self.assertEqual((found["p1"], found["p2"]), (1, 2))
        self.assertEqual(found["labels"], {"P1:query": 1, "P2:other": 1})
        self.assertNotIn("labels", events.findings("Verdict: approve\n"))


if __name__ == "__main__":
    unittest.main()
