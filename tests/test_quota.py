import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from roster import events, quota

DAY = 24 * 3600


class SpareQuotaTest(unittest.TestCase):
    """Whether a subscription can carry an extra reviewer nobody asked for by name."""

    def week(self, left, days, short=100):
        return quota.tight({"5h": (short, None), "week": (left, time.time() + days * DAY)})

    def test_a_week_with_less_left_than_time_to_go_has_nothing_to_spare(self):
        self.assertRegex(self.week(33, 5), r"^week 33% left, full at ")
        self.assertIsNone(self.week(33, 1))  # it would go unused
        self.assertIsNone(self.week(60, 6.9))  # over half is plenty, however early in the week
        self.assertIsNotNone(self.week(7, 0.1))  # one long review could end it

    def test_a_short_five_hour_window_holds_a_reviewer_back(self):
        self.assertEqual(self.week(90, 6, short=29), "5h 29% left")

    def test_nothing_reported_holds_nobody_back(self):
        self.assertIsNone(quota.tight({}))

    def test_codex_says_it_in_its_newest_session_and_claude_in_the_ledger(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
                os.environ, {"CODEX_HOME": tmp, "XDG_STATE_HOME": f"{tmp}/state"}):
            self.assertEqual((quota.windows_left("codex"), quota.windows_left("claude")), ({}, {}))
            soon, past = int(time.time()) + DAY, int(time.time()) - 60
            def session(name, week, age, resets=soon):
                path = Path(tmp) / "sessions/2026" / f"rollout-{name}.jsonl"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"payload": {"rate_limits": {
                    "primary": {"used_percent": 13.0, "window_minutes": 300, "resets_at": past},
                    "secondary": {"used_percent": week, "window_minutes": 10080, "resets_at": resets}}}})
                    if week is not None else "{}\n")
                os.utime(path, (time.time() - age,) * 2)
            session("old", 20.0, 300)
            session("last", 93.0, 200)
            session("empty", None, 100)  # a session that never got an answer names no window
            self.assertEqual(quota.windows_left("codex"), {"5h": (100, None), "week": (7, soon)})
            run = lambda **q: events.record("run", Path(tmp), "r1", "T-1", engine="claude", quota=q)
            run(week=1, left_week=12, alone=True)  # from before refill times were kept: may be long past
            self.assertEqual(quota.windows_left("claude"), {})
            run(week=1, left_week=12, alone=True, resets={"week": soon})
            self.assertEqual(quota.windows_left("claude"), {"week": (12, soon)})


if __name__ == "__main__":
    unittest.main()
