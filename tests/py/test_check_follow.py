"""omabump.check's --follow wait (Locks.follow), where a contract case
would have to hold the lock for its whole 11 min: a lock held past the
wait runs nothing and exits 75, and a wait that ends lets the lock go, so
that the check after it takes it as any other run does."""

import contextlib
import fcntl
import io
import os
from unittest import mock

from omabump import check
from unit_helpers import Scratch


class Follow(Scratch):
    def held(self):
        fd = os.open(self.path(".check.lock"), os.O_WRONLY | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)
        return fd

    def test_a_lock_held_past_the_wait_runs_nothing_and_exits_75(self):
        self.held()
        waits = []
        real = check.flock

        def short(fd, wait=0.0):
            waits.append(wait)
            return real(fd, min(wait, 0.2))
        err = io.StringIO()
        locks = check.Locks(self.dir)
        self.addCleanup(locks.close)
        with mock.patch.object(check, "flock", short), contextlib.redirect_stderr(err):
            with self.assertRaises(check.Exit) as e:
                locks.follow()
        self.assertEqual((e.exception.code, waits), (75, [660]))
        self.assertIn("held the lock for over 11 min; no check ran", err.getvalue())

    def test_a_wait_that_ends_lets_the_lock_go(self):
        locks = check.Locks(self.dir)
        locks.follow()
        self.assertIsNone(locks.check_fd)
        fd = os.open(self.path(".check.lock"), os.O_WRONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
