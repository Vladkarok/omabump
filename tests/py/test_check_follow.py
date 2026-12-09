"""omabump-check --follow, the panel's Refresh: it needs a check that
started after it was asked for, and runs one only when none such has
completed by the time it holds the lock (Checker.follow).

Followers: real runs of bin/omabump-check in a world of stub tools, two
and three at once behind a check that holds the lock, one of them held
back (SIGSTOP) until the others are done, and two started together with
the lock free: one check runs for all of them, the others exit
ANSWERED_EXIT. Follow: the wait that runs out, where a real run would wait
its whole 11 min; the lock a run hands to its check; the check-run record,
whose moments a change of the wall clock does not move, and whose check
answers only a run that wants no more CLI tools than it read; and an alarm
of the process's own that the wait keeps."""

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

    def checker(self, *args):
        env = types.SimpleNamespace(state_dir=self.dir, run_file=self.path("check-run"), plugin_dir=ROOT,
                                    shell_json=self.path("shell.json"))
        c = check.Checker(env, check.parse(["--follow", *args]), None)
        self.addCleanup(c.locks.close)
        return c

    def record(self, c, offset_ns, done, with_cli=True, boot=None):
        """A check-run record of a check that started offset_ns after c was
        asked for."""
        began = check.Moment(c.asked.boot if boot is None else boot, c.asked.ns + offset_ns)
        check.write_run(c.env.run_file, check.Run(began, with_cli, done))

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
        self.record(c, -1, False)
        code, waits, err = self.run_out(c)
        self.assertEqual((code, waits), (75, [660]))
        self.assertIn("held the lock for over 11 min; no check ran", err)

    def test_a_lock_held_past_the_wait_by_a_check_from_after_the_request_answers_it(self):
        self.held()
        c = self.checker()
        self.record(c, 1, False)
        code, _, err = self.run_out(c)
        self.assertEqual(code, check.ANSWERED_EXIT)
        self.assertIn("started after this one was asked for is running; no check ran", err)
        c = self.checker()
        self.record(c, 1, True)
        self.assertIn("has completed; no check ran", self.run_out(c)[2])

    def test_once_it_holds_the_lock_a_completed_check_from_after_the_request_answers_it(self):
        c = self.checker()
        self.record(c, 1, True)
        code, _, err = self.run_out(c)
        self.assertEqual(code, check.ANSWERED_EXIT)
        self.assertIn("has completed; no check ran", err)
        # And it let the lock go.
        self.assertIsNone(c.locks.check_fd)
        fcntl.flock(self.held(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_no_answer_from_a_check_of_another_boot_or_without_the_cli_tools_this_run_would_read(self):
        for args, record in (([], {"boot": "another-boot"}), ([], {"with_cli": False}),
                             (["--no-cli"], {"boot": ""})):
            c = self.checker(*args)
            self.record(c, 1, True, **record)
            self.assertFalse(c.answers(check.read_run(c.env.run_file), c.o.with_cli is not False), (args, record))
        # A check without them answers a run that would not read them.
        c = self.checker("--no-cli")
        self.record(c, 1, True, with_cli=False)
        self.assertTrue(c.answers(check.read_run(c.env.run_file), False))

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
        # Inherited, as a handed lock is, it is closed; stdout never is.
        inherited = os.open(self.path("other"), os.O_WRONLY)
        os.set_inheritable(inherited, True)
        with mock.patch.dict(os.environ, {check.LOCK_FD_ENV: str(inherited)}):
            self.assertIsNone(check._handed_lock(self.path(".check.lock")))
        with self.assertRaises(OSError):
            os.fstat(inherited)
        # And so it is when the lock file is gone.
        inherited = os.open(self.path("other"), os.O_WRONLY)
        os.set_inheritable(inherited, True)
        with mock.patch.dict(os.environ, {check.LOCK_FD_ENV: str(inherited)}):
            self.assertIsNone(check._handed_lock(self.path("gone", ".check.lock")))
        with self.assertRaises(OSError):
            os.fstat(inherited)
        with mock.patch.dict(os.environ, {check.LOCK_FD_ENV: "1"}):
            self.assertIsNone(check._handed_lock(self.path(".check.lock")))
        os.fstat(1)

    def test_the_check_run_record(self):
        path = self.path("check-run")
        self.assertIsNone(check.read_run(path))
        now = check.Moment.now()
        self.assertRegex(now.boot, r"^[0-9a-f-]{36}$")
        for run in (check.Run(now, True, False), check.Run(check.Moment(now.boot, 7), False, True)):
            check.write_run(path, run)
            self.assertEqual(check.read_run(path), run)
        self.assertEqual(os.listdir(self.dir), ["check-run"])
        for text in ("", "456 done", f"{now.boot} 456 1 done extra", f"{now.boot} x 1 done", f"{now.boot} 4 2 done",
                     f"{now.boot} 456 1 ok", f"{now.boot} -1 1 done"):
            with open(path, "w") as f:
                f.write(text)
            self.assertIsNone(check.read_run(path), text)
        # Ordered only within one known boot.
        self.assertTrue(check.Moment("b", 2).after(check.Moment("b", 1)))
        self.assertFalse(check.Moment("b", 2).after(check.Moment("c", 1)))
        self.assertFalse(check.Moment("", 2).after(check.Moment("", 1)))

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
        self.assertEqual(codes, [0] + [check.ANSWERED_EXIT] * (len(ends) - 1), ends)
        for rc, stdout, _ in ends:
            self.assertEqual(stdout, "started\n" if rc == 0 else "", ends)
        self.assertTrue(check.read_run(self.path(STATE, "check-run")).done)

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
        holder = self.hold()
        began = check.Moment.now()
        check.write_run(self.path(STATE, "check-run"), check.Run(began, True, False))
        run = self.follower()
        self.waiting(1)
        check.write_run(self.path(STATE, "check-run"), check.Run(began, True, True))
        os.close(holder)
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
