"""omabump-check --follow, the panel's Refresh: it needs a check that
started after it was asked for, and runs one only when none such has
completed by the time it holds the lock (Checker.follow).

Followers: real runs of bin/omabump-check in a world of stub tools, two
and three at once behind a check that holds the lock, one of them held
back (SIGSTOP) until the others are done, and two started together with
the lock free: one check runs for all of them, the others exit
ANSWERED_EXIT. Follow: the wait that runs out, where a real run would wait
its whole 11 min; the lock a run hands to its check; the check-run record;
and an alarm of the process's own that the wait keeps."""

import contextlib
import fcntl
import io
import os
import signal
import subprocess
import sys
import time
import types
from unittest import mock

from omabump import check
from unit_helpers import Scratch

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHECK = os.path.join(ROOT, "bin", "omabump-check")
STATE = "state/omarchy/plugins/io.github.vladkarok.omabump"


class Follow(Scratch):
    def held(self):
        fd = os.open(self.path(".check.lock"), os.O_WRONLY | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(os.close, fd)
        return fd

    def checker(self):
        env = types.SimpleNamespace(state_dir=self.dir, run_file=self.path("check-run"), plugin_dir=ROOT)
        c = check.Checker(env, check.parse(["--follow"]), None)
        self.addCleanup(c.locks.close)
        return c

    def run_out(self, c):
        """c.follow() with its wait cut to 0.2 s: the exit, the waits asked
        for and stderr."""
        waits = []
        real = check.flock

        def short(fd, wait=0.0):
            waits.append(wait)
            return real(fd, min(wait, 0.2))
        err = io.StringIO()
        with mock.patch.object(check, "flock", short), contextlib.redirect_stderr(err):
            with self.assertRaises(check.Exit) as e:
                c.follow()
        return e.exception.code, waits, err.getvalue()

    def test_a_lock_held_past_the_wait_by_a_check_from_before_the_request_runs_nothing_and_exits_75(self):
        self.held()
        c = self.checker()
        check.write_run(c.env.run_file, c.asked_ns - 1, False)
        code, waits, err = self.run_out(c)
        self.assertEqual((code, waits), (75, [660]))
        self.assertIn("held the lock for over 11 min; no check ran", err)

    def test_a_lock_held_past_the_wait_by_a_check_from_after_the_request_answers_it(self):
        self.held()
        c = self.checker()
        check.write_run(c.env.run_file, c.asked_ns + 1, False)
        code, _, err = self.run_out(c)
        self.assertEqual(code, check.ANSWERED_EXIT)
        self.assertIn("started after this one was asked for is running; no check ran", err)

    def test_once_it_holds_the_lock_a_completed_check_from_after_the_request_answers_it(self):
        c = self.checker()
        check.write_run(c.env.run_file, c.asked_ns + 1, True)
        code, _, err = self.run_out(c)
        self.assertEqual(code, check.ANSWERED_EXIT)
        self.assertIn("has completed; no check ran", err)
        # And it let the lock go.
        self.assertIsNone(c.locks.check_fd)
        fcntl.flock(self.held(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_wait_that_ends_keeps_the_lock_for_the_check(self):
        locks = check.Locks(self.dir)
        self.addCleanup(locks.close)
        self.assertTrue(locks.follow())
        fd = os.open(self.path(".check.lock"), os.O_WRONLY)
        self.addCleanup(os.close, fd)
        with self.assertRaises(BlockingIOError):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_plain_check_takes_the_lock_it_was_handed_and_passes_it_on_to_nothing(self):
        handed = os.open(self.path(".check.lock"), os.O_WRONLY | os.O_CREAT, 0o644)
        self.addCleanup(check.close, handed)
        fcntl.flock(handed, fcntl.LOCK_EX)
        locks = check.Locks(self.dir)
        with mock.patch.dict(os.environ, {check.LOCK_FD_ENV: str(handed)}):
            locks.take(check.parse([]))
            self.assertNotIn(check.LOCK_FD_ENV, os.environ)
        self.assertEqual(locks.check_fd, handed)
        self.assertFalse(os.get_inheritable(handed))

    def test_a_handed_fd_of_another_file_is_no_lock(self):
        other = os.open(self.path("other"), os.O_WRONLY | os.O_CREAT, 0o644)
        self.addCleanup(check.close, other)
        locks = check.Locks(self.dir)
        self.addCleanup(locks.close)
        with mock.patch.dict(os.environ, {check.LOCK_FD_ENV: str(other)}):
            locks.take(check.parse([]))
        self.assertNotEqual(locks.check_fd, other)

    def test_the_check_run_record(self):
        path = self.path("check-run")
        self.assertIsNone(check.read_run(path))
        check.write_run(path, 123, False)
        self.assertEqual(check.read_run(path), (123, False))
        check.write_run(path, 456, True)
        self.assertEqual(check.read_run(path), (456, True))
        for text in ("", "456", "456 done extra", "x done", "456 ok", "-1 done"):
            with open(path, "w") as f:
                f.write(text)
            self.assertIsNone(check.read_run(path), text)

    def test_the_wait_keeps_an_alarm_of_the_process(self):
        fired = []
        old = signal.signal(signal.SIGALRM, lambda *_: fired.append(time.monotonic()))
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        self.held()
        fd = os.open(self.path(".check.lock"), os.O_WRONLY)
        self.addCleanup(os.close, fd)
        signal.setitimer(signal.ITIMER_REAL, 0.5)
        self.assertFalse(check.flock(fd, 0.1))
        left, _ = signal.getitimer(signal.ITIMER_REAL)
        self.assertTrue(0.2 < left <= 0.4, left)
        time.sleep(0.6)
        self.assertEqual(len(fired), 1)


class Followers(Scratch):
    """Real --follow runs: how many checks ran for them (exit 0), and that
    every other one was answered (exit 77)."""

    def setUp(self):
        super().setUp()
        for name, text in (("pacman", "exit 1"), ("pacman-conf", f'echo "{self.dir}/pacman-db/"'),
                           ("curl", "exit 7"), ("git", "exit 1"), ("sudo", "exit 1"), ("mise", 'echo "{}"')):
            self.put(f"bin/{name}", f"#!/bin/sh\n{text}\n", 0o755)
        os.makedirs(self.path("pacman-db"))
        os.makedirs(self.path("home"))
        os.makedirs(self.path(STATE))
        self.env = {**os.environ, "HOME": self.path("home"), "XDG_STATE_HOME": self.path("state"),
                    "XDG_CONFIG_HOME": self.path("config"), "XDG_CACHE_HOME": self.path("cache"),
                    "PATH": self.path("bin") + os.pathsep + os.environ.get("PATH", "")}
        self.env.pop(check.LOCK_FD_ENV, None)
        self.lock = self.path(STATE, ".check.lock")

    def follower(self):
        p = subprocess.Popen([CHECK, "--follow", "--no-notify"], env=self.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(lambda: p.poll() is None and (p.kill(), p.wait()))
        return p

    def hold(self):
        fd = os.open(self.lock, os.O_WRONLY | os.O_CREAT, 0o644)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def waiting(self, n):
        """Until n runs wait on the lock (/proc/locks: a blocked flock)."""
        ino = os.stat(self.lock).st_ino
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with open("/proc/locks") as f:
                if sum(1 for line in f if "->" in line and f":{ino} " in line) >= n:
                    return
            time.sleep(0.02)
        self.fail(f"{n} runs never waited on the lock")

    def ends(self, runs):
        out = []
        for p in runs:
            stdout, stderr = p.communicate(timeout=60)
            out.append((p.returncode, stdout.decode(), stderr.decode()))
        return out

    def one_check(self, ends):
        codes = sorted(rc for rc, _, _ in ends)
        self.assertEqual(codes, [0] + [check.ANSWERED_EXIT] * (len(ends) - 1), ends)
        for rc, stdout, _ in ends:
            self.assertEqual(stdout, "started\n" if rc == 0 else "", ends)
        self.assertEqual(check.read_run(self.path(STATE, "check-run"))[1], True)

    def behind_a_check(self, n):
        holder = self.hold()
        runs = [self.follower() for _ in range(n)]
        self.waiting(n)
        os.close(holder)
        self.one_check(self.ends(runs))

    def test_two_behind_a_check(self):
        self.behind_a_check(2)

    def test_three_behind_a_check(self):
        self.behind_a_check(3)

    def test_one_held_back_past_the_check_the_others_ran(self):
        holder = self.hold()
        runs = [self.follower() for _ in range(3)]
        self.waiting(3)
        os.kill(runs[2].pid, signal.SIGSTOP)
        os.close(holder)
        first = self.ends(runs[:2])
        os.kill(runs[2].pid, signal.SIGCONT)
        self.one_check(first + self.ends(runs[2:]))

    def test_two_started_together_with_the_lock_free(self):
        self.one_check(self.ends([self.follower(), self.follower()]))

    def test_one_asked_for_while_a_check_runs_gets_one_of_its_own(self):
        # The check that held the lock started before it was asked for.
        holder = self.hold()
        check.write_run(self.path(STATE, "check-run"), time.time_ns(), False)
        run = self.follower()
        self.waiting(1)
        check.write_run(self.path(STATE, "check-run"), time.time_ns() - 10 ** 9, True)
        os.close(holder)
        self.assertEqual([rc for rc, _, _ in self.ends([run])], [0])


if __name__ == "__main__":
    sys.exit("run through tests/py/run")
