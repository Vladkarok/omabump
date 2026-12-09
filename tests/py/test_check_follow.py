"""omabump-check --follow, the panel's Refresh: it needs a check that
started after it was asked for, and runs one only when none such has
completed by the time it holds the lock (check_lock.CheckLock).

Followers: real runs of bin/omabump-check in a world of stub tools, two
and three at once behind a check that holds the lock, one of them held
back (SIGSTOP) until the others are done, and two started together with
the lock free: one check runs for all of them, the others exit
ANSWERED_EXIT. Follow: CheckLock's own interface, with a short wait where
a real run waits 11 min: what answers a --follow run, the lock a run hands
to its check, the check-run record a check that stops early takes with
it, and an alarm of the process's own that the wait keeps."""

import contextlib
import fcntl
import io
import os
import signal
import subprocess
import sys
import time
from unittest import mock

from omabump.check_lock import (ANSWERED_EXIT, BUSY_EXIT, CHECK_WAIT_SEC, LOCAL_WAIT_SEC, LOCK_FD_ENV, CheckLock,
                                 Moment, NoCheck)
from unit_helpers import Scratch

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHECK = os.path.join(ROOT, "bin", "omabump-check")
STATE = "state/omarchy/plugins/io.github.vladkarok.omabump"


class Follow(Scratch):
    def lock(self, wait=0.2):
        lock = CheckLock(self.dir, self.path("check-run"), wait=wait, local_wait=wait)
        self.addCleanup(lock.close)
        return lock

    def check(self, done=False, with_cli=True):
        """Another run's check that holds the lock, its record running, or
        done."""
        lock = self.lock()
        lock.take("check")
        lock.started(with_cli)
        if done:
            lock.completed()
        return lock

    def follow(self, asked, with_cli=True):
        """A --follow run asked for at asked: None when it checks (holding
        the lock), else its exit and what it says."""
        lock = self.lock()
        try:
            lock.follow(asked, lambda: with_cli)
        except NoCheck as e:
            self.assertIsNone(lock.check_fd)
            return e.code, e.why
        # It holds the lock, for the check it becomes.
        fd = os.open(self.path(".check.lock"), os.O_WRONLY)
        self.addCleanup(os.close, fd)
        with self.assertRaises(BlockingIOError):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock.close()
        return None

    def test_a_lock_held_past_the_wait_by_a_check_from_before_the_request_runs_nothing_and_exits_75(self):
        self.check()
        self.assertEqual(self.follow(Moment.now()),
                         (BUSY_EXIT, "omabump-check: the running check held the lock for over 11 min; no check ran"))

    def test_a_lock_held_past_the_wait_by_a_check_from_after_the_request_answers_it(self):
        asked = Moment.now()
        holder = self.check()
        self.assertEqual(self.follow(asked), (ANSWERED_EXIT, "omabump-check: a check that started after this one "
                                                             "was asked for is running; no check ran"))
        holder.completed()
        self.assertIn("has completed; no check ran", self.follow(asked)[1])

    def test_once_it_holds_the_lock_a_completed_check_from_after_the_request_answers_it(self):
        asked = Moment.now()
        with self.check(done=True):
            pass
        self.assertEqual(self.follow(asked), (ANSWERED_EXIT, "omabump-check: a check that started after this one "
                                                             "was asked for has completed; no check ran"))
        # And it let the lock go.
        self.lock().take("check")

    def test_once_it_holds_the_lock_a_check_from_before_the_request_or_still_running_answers_nothing(self):
        with self.check(done=True):
            pass
        self.assertIsNone(self.follow(Moment.now()))
        # A check killed before it could settle its record.
        asked = Moment.now()
        self.check().close()
        self.assertIsNone(self.follow(asked))

    def test_no_answer_from_a_check_of_another_boot_or_without_the_cli_tools_this_run_would_read(self):
        asked = Moment.now()
        with self.check(done=True, with_cli=False):
            pass
        for moment, with_cli in ((Moment("another-boot", 0), False), (Moment("", 0), False), (asked, True)):
            self.assertIsNone(self.follow(moment, with_cli), (moment, with_cli))
        # A check without them answers a run that would not read them.
        self.assertEqual(self.follow(asked, with_cli=False)[0], ANSWERED_EXIT)

    def test_a_check_that_does_not_complete_takes_its_record_with_it(self):
        asked = Moment.now()
        with self.check():
            pass
        self.assertFalse(os.path.exists(self.path("check-run")))
        with self.assertRaises(RuntimeError):
            with self.check():
                raise RuntimeError
        self.assertFalse(os.path.exists(self.path("check-run")))
        # A run that never checked leaves the last check's record as it was.
        with self.check(done=True):
            pass
        with self.lock() as lock:
            lock.take("local")
        self.assertEqual(self.follow(asked)[0], ANSWERED_EXIT)

    def test_a_record_it_cannot_read_answers_nothing(self):
        asked = Moment.now()
        self.assertRegex(asked.boot, r"^[0-9a-f-]{36}$")
        for text in ("", "456 done", f"{asked.boot} 456 1 done extra", f"{asked.boot} x 1 done",
                     f"{asked.boot} 4 2 done", f"{asked.boot} 456 1 ok", f"{asked.boot} -1 1 done"):
            self.put("check-run", text)
            self.assertIsNone(self.follow(Moment(asked.boot, 0)), text)
        # Ordered only within one known boot.
        self.assertTrue(Moment("b", 2).after(Moment("b", 1)))
        self.assertFalse(Moment("b", 2).after(Moment("c", 1)))
        self.assertFalse(Moment("", 2).after(Moment("", 1)))

    def test_a_run_waits_11_min_unless_told(self):
        self.assertEqual((CheckLock(self.dir, "").wait, CHECK_WAIT_SEC), (660, 660))
        self.assertEqual(CheckLock(self.dir, "").local_wait, LOCAL_WAIT_SEC)

    def test_each_wait_is_the_one_the_run_was_told(self):
        # Scheduler.js's deadlines cover CHECK_WAIT_SEC and LOCAL_WAIT_SEC
        # (tests/qml.sh): no mode waits for longer, or for the other one.
        waits = []

        def busy(fd, wait=0.0):
            waits.append(wait)
            return False
        lock = CheckLock(self.dir, self.path("check-run"), wait=7, local_wait=3)
        self.addCleanup(lock.close)
        want = {"local": [0.0], "wait": [0.0, 7], "if_due": [3, 0.0], "check": [0.0, 3, 0.0]}
        with mock.patch("omabump.check_lock._flock", busy), contextlib.redirect_stderr(io.StringIO()):
            for mode, mode_waits in want.items():
                waits.clear()
                with self.assertRaises(NoCheck):
                    lock.take(mode)
                lock.close()
                self.assertEqual(waits, mode_waits, mode)
            waits.clear()
            with self.assertRaises(NoCheck):
                lock.follow(Moment.now(), lambda: True)
            self.assertEqual(waits, [7])

    def test_a_plain_check_takes_the_lock_it_was_handed_and_passes_it_on_to_nothing(self):
        follower = self.lock()
        follower.follow(Moment.now(), lambda: True)
        handed, fd = follower.hand_over(), follower.check_fd
        self.assertTrue(os.get_inheritable(fd))
        # It execs: the fd is the check's.
        follower.check_fd = None
        check = self.lock()
        with mock.patch.dict(os.environ, handed):
            check.take("check")
            self.assertNotIn(LOCK_FD_ENV, os.environ)
        self.assertEqual(check.check_fd, fd)
        self.assertFalse(os.get_inheritable(fd))
        # Any other mode lets a handed lock go and takes its own.
        handed = check.hand_over()
        check.check_fd = None
        with mock.patch.dict(os.environ, handed):
            self.lock().take("local")

    def test_a_handed_fd_of_another_file_is_no_lock(self):
        other = os.open(self.path("other"), os.O_WRONLY | os.O_CREAT, 0o644)
        self.addCleanup(os.close, other)
        lock = self.lock()
        with mock.patch.dict(os.environ, {LOCK_FD_ENV: str(other)}):
            lock.take("check")
        self.assertNotEqual(lock.check_fd, other)
        os.fstat(other)
        lock.close()
        # Inherited, as a handed lock is, it is closed (its number may be
        # the lock's own now), also when the lock file is gone; stdout
        # never is.
        ino = os.fstat(other).st_ino

        def still_other(fd):
            try:
                return os.fstat(fd).st_ino == ino
            except OSError:
                return False
        for state_dir in (self.dir, self.path("gone")):
            inherited = os.open(self.path("other"), os.O_WRONLY)
            os.set_inheritable(inherited, True)
            lock = CheckLock(state_dir, "")
            self.addCleanup(lock.close)
            with mock.patch.dict(os.environ, {LOCK_FD_ENV: str(inherited)}):
                with contextlib.suppress(FileNotFoundError):
                    lock.take("check")
            self.assertFalse(still_other(inherited), state_dir)
            lock.close()
        with mock.patch.dict(os.environ, {LOCK_FD_ENV: "1"}):
            self.lock().take("check")
        os.fstat(1)

    def test_a_handed_fd_that_is_no_lock_file_is_left_alone(self):
        # stdout, even when it is the lock file: never taken, never closed.
        lock_file = os.open(self.path(".check.lock"), os.O_WRONLY | os.O_CREAT, 0o644)
        self.addCleanup(os.close, lock_file)
        sys.stdout.flush()
        saved = os.dup(1)
        try:
            os.dup2(lock_file, 1)
            lock = self.lock()
            with mock.patch.dict(os.environ, {LOCK_FD_ENV: "1"}):
                lock.take("check")
            self.assertNotEqual(lock.check_fd, 1)
            lock.close()
            self.assertEqual(os.fstat(1).st_ino, os.fstat(lock_file).st_ino)
        finally:
            os.dup2(saved, 1)
            os.close(saved)
        # A pipe, inherited as a handed lock is: not closed.
        r, w = os.pipe()
        self.addCleanup(os.close, w)
        self.addCleanup(os.close, r)
        os.set_inheritable(r, True)
        with mock.patch.dict(os.environ, {LOCK_FD_ENV: str(r)}):
            self.lock().take("check")
        os.fstat(r)
        # Completed before it started a check: nothing to record.
        self.lock().completed()
        self.assertFalse(os.path.exists(self.path("check-run")))

    def test_the_wait_keeps_an_alarm_of_the_process(self):
        fired = []
        old = signal.signal(signal.SIGALRM, lambda *_: fired.append(time.monotonic()))
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        self.check()
        signal.setitimer(signal.ITIMER_REAL, 0.5)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(NoCheck) as e:
            self.lock(0.1).take("wait")
        self.assertEqual((e.exception.code, err.getvalue()), (BUSY_EXIT, "Waiting for the running check to end...\n"))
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
        self.env.pop(LOCK_FD_ENV, None)
        self.lock = self.path(STATE, ".check.lock")
        self.asked = Moment.now()

    def check_lock(self):
        lock = CheckLock(self.path(STATE), self.path(STATE, "check-run"))
        self.addCleanup(lock.close)
        return lock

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

    def stopped(self, pid):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "T":
                    return
            time.sleep(0.01)
        self.fail(f"{pid} never stopped")

    def ends(self, runs):
        out = []
        for p in runs:
            stdout, stderr = p.communicate(timeout=60)
            out.append((p.returncode, stdout.decode(), stderr.decode()))
        return out

    def one_check(self, ends):
        codes = sorted(rc for rc, _, _ in ends)
        self.assertEqual(codes, [0] + [ANSWERED_EXIT] * (len(ends) - 1), ends)
        for rc, stdout, _ in ends:
            self.assertEqual(stdout, "started\n" if rc == 0 else "", ends)
        # The check that ran recorded itself done.
        with self.assertRaises(NoCheck) as e:
            self.check_lock().follow(self.asked, lambda: False)
        self.assertIn("has completed", e.exception.why)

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
        # Stopped before the lock goes: a run the signal finds just as it is
        # let go may take the lock first and stop holding it.
        self.stopped(runs[2].pid)
        os.close(holder)
        first = self.ends(runs[:2])
        os.kill(runs[2].pid, signal.SIGCONT)
        self.one_check(first + self.ends(runs[2:]))

    def test_two_started_together_with_the_lock_free(self):
        self.one_check(self.ends([self.follower(), self.follower()]))

    def test_one_asked_for_while_a_check_runs_gets_one_of_its_own(self):
        # The check that held the lock started before it was asked for.
        with self.check_lock() as holder:
            holder.take("check")
            holder.started(True)
            run = self.follower()
            self.waiting(1)
            holder.completed()
        self.assertEqual([rc for rc, _, _ in self.ends([run])], [0])

    def test_a_check_that_stops_early_answers_no_one(self):
        # status.json cannot be written: the check fails after it recorded
        # itself running, and takes the record with it, so that a run whose
        # wait ran out does not count it.
        os.makedirs(self.path(STATE, "status.json"))
        p = subprocess.run([CHECK, "--no-notify"], env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=60)
        self.assertNotEqual(p.returncode, 0, p.stderr)
        self.assertFalse(os.path.exists(self.path(STATE, "check-run")), p.stderr)
        # Each run that waited behind it runs a check of its own.
        holder = self.hold()
        runs = [self.follower(), self.follower()]
        self.waiting(2)
        os.close(holder)
        self.assertEqual([stdout for _, stdout, _ in self.ends(runs)], ["started\n", "started\n"])


if __name__ == "__main__":
    sys.exit("run through tests/py/run")
