"""omabump.due: whether a check is due (--if-due), from status.json and the
attempt record, and the retry of a failed one. tests/shared-rules.json
holds run_recent to the panel's Scheduler.localDue."""

import unittest

from omabump import due, state
from unit_helpers import Scratch

NOW = 1767225600
HOUR = 3600


def status(started, *, retry=False, error="", schema=state.STATUS_SCHEMA, checking=False):
    """A last check that started at started (epoch seconds, None for no
    time), its row's error saying whether it failed."""
    return state.Status(started_at=state.now_iso(started) if started is not None else "", retry=retry,
                        checking=checking, schema=schema, apps=[{"pkg": "a", "error": error}])


def is_due(st, attempt=None, interval=HOUR, muted=()):
    return due.is_due(st, attempt, NOW, interval, list(muted), True)


class RunRecent(unittest.TestCase):
    def test_within_the_window_less_the_slack(self):
        self.assertTrue(due.run_recent(1000, 990, 60))
        self.assertFalse(due.run_recent(1000, 960, 60))
        self.assertFalse(due.run_recent(1000, 1001, 60))
        self.assertFalse(due.run_recent(1000, None, 60))


class IsDue(unittest.TestCase):
    def test_no_check_yet_is_due(self):
        self.assertEqual(is_due(None), (True, False))

    def test_an_interval_after_the_last_check(self):
        self.assertEqual(is_due(status(NOW - 600)), (False, False))
        self.assertEqual(is_due(status(NOW - HOUR + 29)), (True, False))
        self.assertEqual(is_due(status(NOW - HOUR + 31)), (False, False))

    def test_a_failed_check_is_retried_after_five_minutes(self):
        self.assertEqual(is_due(status(NOW - 200, error="feed down")), (False, True))
        self.assertEqual(is_due(status(NOW - due.RETRY_SEC, error="feed down")), (True, True))

    def test_a_failure_on_a_muted_row_does_not_count(self):
        self.assertEqual(is_due(status(NOW - due.RETRY_SEC, error="feed down"), muted=["a"]), (False, False))

    def test_a_retry_that_failed_again_waits_the_whole_interval(self):
        self.assertEqual(is_due(status(NOW - due.RETRY_SEC, error="feed down", retry=True)), (False, False))
        self.assertEqual(is_due(status(NOW - HOUR, error="feed down", retry=True)), (True, False))

    def test_a_check_killed_while_it_ran_counts_as_failed(self):
        self.assertEqual(is_due(status(NOW - due.RETRY_SEC, checking=True)), (True, True))

    def test_an_attempt_after_the_last_check_wrote_nothing_failed(self):
        self.assertEqual(is_due(status(NOW - HOUR), attempt=(NOW - 200, False)), (False, True))
        self.assertEqual(is_due(status(NOW - HOUR), attempt=(NOW - due.RETRY_SEC, False)), (True, True))
        # The attempt was a retry already: the whole interval.
        self.assertEqual(is_due(status(NOW - HOUR), attempt=(NOW - due.RETRY_SEC, True)), (False, False))
        self.assertEqual(is_due(None, attempt=(NOW - 200, False)), (False, True))

    def test_the_attempt_of_the_last_check_itself(self):
        self.assertEqual(is_due(status(NOW - 600), attempt=(NOW - 600, False)), (False, False))
        self.assertEqual(is_due(status(NOW - 600), attempt=(NOW - 900, False)), (False, False))

    def test_a_status_of_an_older_schema_is_due_at_once(self):
        self.assertEqual(is_due(status(NOW - 10, schema=1), attempt=(NOW - 10, False)), (True, False))

    def test_the_check_time_when_the_start_is_unknown(self):
        st = status(None)
        st.checked_at = state.now_iso(NOW - 600)
        self.assertEqual(is_due(st), (False, False))
        st.checked_at = "yesterday"
        self.assertEqual(is_due(st), (True, False))


class Attempt(Scratch):
    def read(self, text):
        return due.read_attempt(self.put("attempt", text), NOW)

    def test_read_back_as_written(self):
        path = self.path("attempt")
        due.write_attempt(path, NOW - 5, True)
        self.assertEqual(due.read_attempt(path, NOW), (NOW - 5, True))
        due.write_attempt(path, NOW, False)
        self.assertEqual(due.read_attempt(path, NOW), (NOW, False))

    def test_anything_else_is_no_attempt(self):
        for text in ("", "x 1\n", f"{NOW} 2\n", f"{NOW}\n", f"{NOW} 1 extra\n", f"{NOW + 1} 0\n",
                     "1234567890123 0\n"):
            self.assertIsNone(self.read(text), text)
        self.assertIsNone(due.read_attempt(self.path("none"), NOW))

    def test_only_its_first_line(self):
        self.assertEqual(self.read(f"{NOW - 1} 0\nwhatever\n"), (NOW - 1, False))


if __name__ == "__main__":
    unittest.main()
