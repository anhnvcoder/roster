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

    def test_a_finding_a_later_round_marks_resolved_is_not_counted_again(self):
        # a retro: round 2's Result listed round 1's P1 as "— resolved", and the retro
        # counted it as a new P1 of the run
        self.review("261101-a", "10-x", "No new findings. Previous review:\n"
                                        "- P1 [logic] queries.ts:84 onlineManager — resolved: seeded at :95\n"
                                        "- P2 [concurrency] a.tsx:108 — resolved as proposed",
                    previous="P1 [logic] queries.ts:84 — onlineManager starts true")
        found = lessons.review_findings(self.root)
        self.assertEqual([(f["severity"], f["text"][:12]) for f in found], [("P1", "queries.ts:8")])
        self.assertNotIn("resolved", found[0]["text"])

    def test_a_status_line_without_a_kind_beside_named_findings_is_not_counted(self):
        self.review("261212-p", "10b", "P1 [errors] capture.py:218 — SIGINT before the run dir\n"
                                       "P1 cũ khi Popen vừa tạo con đã sửa.")
        self.assertEqual([f["kind"] for f in lessons.review_findings(self.root)], ["errors"])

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
                   "attempts": 1, "seconds": 600, "cost": None, "status": "done", "missed_earlier": 2, "from_fix": 1},
                  {"kind": "fixed", "project": root, "run": "261105-b", "card": "20-y", "what": "typo in README"}]
        out = []
        with mock.patch.object(events, "read", lambda: ledger):
            lessons.retro(self.root, "261105-b", out=out.append)
        text = "\n".join(out)
        self.assertIn("2 worker runs, 1.2 h, $1.50 (+1 unpriced)", text)
        self.assertIn("cards that needed a fix round: 1 of 1 (20-y)", text)
        self.assertIn("main session: 1 fixes by hand, 0 accepted", text)
        self.assertIn("later review rounds: 2 findings on lines the round before had read unchanged, "
                      "1 on lines a fix changed", text)
        self.assertIn("- query: 1 P1", text)
        self.assertIn("## Came back from earlier runs (turn into a check?)", text)
        self.assertIn("- query: also in 1 earlier runs · a usual stop for this kind: an EXPLAIN check", text)
        self.assertIn("    this run: P1 20-y.review: b.ts:2 — reads on the writer", text)
        self.assertIn("    earlier: P1 261101-a/10-x.review: a.ts:1 — no index on created_at", text)
        self.assertNotIn("- style: also", text)

    def test_a_kind_no_words_matched_is_no_lesson_that_came_back(self):
        # `logic` is also where a finding goes when nothing in its words names a kind: two such
        # findings are not one mistake that came back (a retro, 2026-11-30)
        self.review("261101-a", "10-x", "P1 a.ts:1 — the total skips the last page")
        self.review("261105-b", "20-y", "P1 b.ts:2 — the badge shows yesterday's count")
        root = str(self.root.resolve())
        ledger = [{"kind": "run", "project": root, "run": "261105-b", "card": "20-y", "role": "dev",
                   "attempts": 1, "seconds": 60, "cost": 0.1, "status": "done"}]
        out = []
        with mock.patch.object(events, "read", lambda: ledger):
            lessons.retro(self.root, "261105-b", out=out.append)
        text = "\n".join(out)
        self.assertIn("- logic: 1 P1", text)
        self.assertNotIn("Came back", text)
        self.review("261106-c", "30-z", "P1 [logic] c.ts:1 — off by one in the page count")
        self.review("261107-d", "40-w", "P1 [logic] d.ts:1 — off by one again")
        out = []
        with mock.patch.object(events, "read", lambda: [{**ledger[0], "run": "261107-d"}]):
            lessons.retro(self.root, "261107-d", out=out.append)
        self.assertIn("- logic: also in 1 earlier runs", "\n".join(out))  # a kind the reviewer wrote counts

    def test_a_hand_fix_of_a_p2_is_no_serious_mistake_that_came_back(self):
        root = str(self.root.resolve())
        ledger = [{"kind": "run", "project": root, "run": r, "card": "20-y", "role": "dev", "attempts": 1,
                   "seconds": 60, "cost": 0.1, "status": "done"} for r in ("261101-a", "261105-b")]
        ledger += [{"kind": "fixed", "project": root, "run": r, "card": "20-y",
                    "what": f"{p} comment in snapshot-writer: names the new migration"}
                   for r, p in (("261101-a", "final review P2:"), ("261105-b", "P2"))]
        out = []
        with mock.patch.object(events, "read", lambda: ledger):
            lessons.retro(self.root, "261105-b", out=out.append)
        self.assertNotIn("Came back", "\n".join(out))

    def test_labels_go_into_the_ledger_with_the_counts(self):
        found = events.findings("Verdict: changes-requested\nP1 [query] a:1 — x\n- P2 [weird] b:2 — y\nP2 c:3 — z\n")
        # beside named findings an unnamed line is a status line: in 11 such reviews of 367, all 19 were
        self.assertEqual((found["p1"], found["p2"]), (1, 1))
        self.assertEqual(found["labels"], {"P1:query": 1, "P2:other": 1})
        self.assertNotIn("labels", events.findings("Verdict: approve\n"))


if __name__ == "__main__":
    unittest.main()
