"""Which run of omabump-check checks: the check's lock, which one run holds
at a time; the local refresh's, which a check takes while it waits for the
check's or decides whether it is due, so a local refresh does not start
under it; the check-run record, which tells a --follow run (the panel's
Refresh) whether a check that started after it was asked for answers it;
and the lock a --follow run hands to the check it becomes.

    with CheckLock(state_dir, run_file) as lock:
        lock.take(mode)              # or NoCheck(BUSY_EXIT, why)
        lock.follow(asked, wants_cli)   # or NoCheck(ANSWERED_EXIT | BUSY_EXIT, why)
        lock.started(with_cli)       # the record: running
        lock.completed()             # the record: done

Leaving the block lets both locks go and settles the record: a check that
started and did not complete takes its record with it, so that it answers
no --follow run, not even one whose wait runs out."""

import collections
import fcntl
import os
import re
import signal
import stat
import sys
import time

from . import state

# What a run exits with when another holds the lock it needs (Scheduler's
# lockBusyExit), and a --follow run that a check that started after it was
# asked for answers (Scheduler.answeredExit): it ran nothing.
BUSY_EXIT = 75
ANSWERED_EXIT = 77
# The checker's deadlines and waits, here alone on the checker's side;
# Scheduler.js holds the panel's copy, which tests/qml.sh holds to these.
# A check runs under CHECK_DEADLINE_SEC (the panel's run, or --follow's
# once its wait is over) and a local refresh under LOCAL_DEADLINE_SEC:
# TERM then, and KILL KILL_AFTER_SEC later (timeout -k).
CHECK_DEADLINE_SEC = 600
LOCAL_DEADLINE_SEC = 120
KILL_AFTER_SEC = 10
# How long --wait and --follow wait for the check's lock: past a check's
# deadline and its KILL. And how long a check waits for the local
# refresh's: as long as a local refresh can run.
CHECK_WAIT_SEC = 660
LOCAL_WAIT_SEC = LOCAL_DEADLINE_SEC + KILL_AFTER_SEC
# The check's lock a --follow run hands to the check it execs: the fd
# number, which that check takes as its own lock (take).
LOCK_FD_ENV = "OMABUMP_CHECK_LOCK_FD"
MODES = ("check", "wait", "if_due", "local")


class NoCheck(Exception):
    """This run checks nothing: it exits with code, and says why."""

    def __init__(self, code, why):
        super().__init__(code, why)
        self.code, self.why = code, "omabump-check: " + why


class Moment(collections.namedtuple("Moment", "boot ns")):
    """A moment as every process of this boot reads it alike: the boot's id
    and CLOCK_BOOTTIME, which no change of the wall clock moves. Moments of
    different boots, or of an unknown one, are not ordered (after)."""

    @classmethod
    def now(cls):
        try:
            with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
                boot = f.read(64).strip()
        except (OSError, ValueError):
            boot = ""
        return cls(boot, time.clock_gettime_ns(time.CLOCK_BOOTTIME))

    def after(self, other):
        return self.boot != "" and self.boot == other.boot and self.ns >= other.ns


class CheckLock:
    """The locks in state_dir and the check-run record at run_file. wait
    and local_wait are the longest waits for the check's lock and the local
    refresh's (CHECK_WAIT_SEC, LOCAL_WAIT_SEC). A wait sleeps in the kernel
    and ends the moment the lock is let go, for every run that waits on it
    at once, until SIGALRM ends it: so it runs in the main thread of a
    process that starts no other (the checker starts none), and an alarm
    of the process's own stays set across it."""

    def __init__(self, state_dir, run_file, wait=CHECK_WAIT_SEC, local_wait=LOCAL_WAIT_SEC):
        self.run_file, self.wait, self.local_wait = run_file, wait, local_wait
        self._check_path = os.path.join(state_dir, ".check.lock")
        self._local_path = os.path.join(state_dir, ".local.lock")
        self.check_fd = self.local_fd = None
        # When this run took the check's lock: its record's start.
        self.began = None
        self._run = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._settle()
        self.close()
        return False

    # --- the locks -----------------------------------------------------------

    def take(self, mode):
        """The locks the mode (MODES) takes; NoCheck(BUSY_EXIT) when another
        run holds them. local takes both at once or none; wait waits for
        the check's; if_due keeps the local refresh's until it knows
        whether a check is due (drop_local); check waits for the local
        refresh's only while another check runs, and holds the check's at
        once when a --follow run handed it over (LOCK_FD_ENV)."""
        if mode not in MODES:
            raise ValueError(mode)
        handed = self._handed()
        if handed is not None and mode == "check":
            self.check_fd = handed
            self.began = Moment.now()
            return
        _close(handed)
        self.check_fd = _open(self._check_path)
        if mode == "local":
            self.local_fd = _open(self._local_path)
            if not _flock(self.local_fd) or not _flock(self.check_fd):
                raise NoCheck(BUSY_EXIT, "a check or another local refresh is running; no local refresh ran")
        elif mode == "wait":
            if not _flock(self.check_fd):
                _say("Waiting for the running check to end...")
                if not _flock(self.check_fd, self.wait):
                    raise NoCheck(BUSY_EXIT, f"the running check held the lock for over {CHECK_WAIT_SEC // 60} min; no check ran")
        elif mode == "if_due":
            self.local_fd = _open(self._local_path)
            _flock(self.local_fd, self.local_wait)
            if not _flock(self.check_fd):
                raise NoCheck(BUSY_EXIT, "another check is running and will write status.json; no check ran")
        elif not _flock(self.check_fd):
            self.local_fd = _open(self._local_path)
            _flock(self.local_fd, self.local_wait)
            if not _flock(self.check_fd):
                raise NoCheck(BUSY_EXIT, "another check is running and will write status.json; no check ran "
                                         "(--wait runs one after it)")
            self.drop_local()
        self.began = Moment.now()

    def follow(self, asked, wants_cli):
        """--follow: it needs a check that started after it was asked for
        (asked, a Moment), with the CLI tools if wants_cli() says it would
        read them (asked after the wait: the setting as it is then). It
        waits for the check's lock; holding it, it returns when no such
        check has completed: this run checks, and hands the lock to that
        check (hand_over), so no other run takes it in between and every
        run that waited with it finds the check done, however late it
        wakes. Else NoCheck(ANSWERED_EXIT). A wait that runs out answers
        too when the record's check would, running or completed (a check
        that then fails says so in status.json, as any other's does), else
        NoCheck(BUSY_EXIT)."""
        self.check_fd = _open(self._check_path)
        holds = _flock(self.check_fd, self.wait)
        with_cli = wants_cli()
        run = _read_run(self.run_file)
        answers = run is not None and run.began.after(asked) and (run.with_cli or not with_cli)
        if holds and not (answers and run.done):
            return
        self.close()
        if answers:
            raise NoCheck(ANSWERED_EXIT, "a check that started after this one was asked for "
                          + ("has completed" if run.done else "is running") + "; no check ran")
        raise NoCheck(BUSY_EXIT, f"the running check held the lock for over {CHECK_WAIT_SEC // 60} min; no check ran")

    def hand_over(self):
        """The environment entry that hands the check's lock this run holds
        to the command it execs (procs.become), whose take holds it again."""
        os.set_inheritable(self.check_fd, True)
        return {LOCK_FD_ENV: str(self.check_fd)}

    def drop_local(self):
        _close(self.local_fd)
        self.local_fd = None

    def close(self):
        _close(self.check_fd)
        self.drop_local()
        self.check_fd = None

    def _handed(self):
        """The check's lock a --follow run took and handed to this run on
        exec, held again here, or None. The variable goes either way, and
        the fd is not passed on to the commands the run starts: none of
        them may hold the lock after the check."""
        text = os.environ.pop(LOCK_FD_ENV, "")
        if not re.fullmatch(r"[0-9]{1,6}", text):
            return None
        fd = int(text)
        # Never stdin, stdout or stderr, nor what is no lock file at all (a
        # pipe, a terminal): the variable is ignored, the fd left alone.
        try:
            st = os.fstat(fd)
        except OSError:
            return None
        if fd <= 2 or not stat.S_ISREG(st.st_mode):
            return None
        try:
            want = os.stat(self._check_path)
            if (st.st_dev, st.st_ino) == (want.st_dev, want.st_ino) and _flock(fd):
                os.set_inheritable(fd, False)
                return fd
        except OSError:
            pass
        # A lock of another file (the state directory made anew) is closed
        # here, for the commands the check starts not to inherit it (the
        # timeout that execs this check holds it until the check ends): only
        # an fd inherited as the lock is (Python opens none inheritable).
        try:
            if os.get_inheritable(fd):
                _close(fd)
        except OSError:
            pass
        return None

    # --- the check-run record ------------------------------------------------

    def started(self, with_cli):
        """Records this run's check as running, under the check's lock, so
        that a --follow run that waits reads it."""
        self._run = _Run(self.began, with_cli, False)
        _write_run(self.run_file, self._run)

    def completed(self):
        """Records this run's check as done, once: it answers a --follow
        run asked for before it began."""
        if self._run is not None and not self._run.done:
            self._run = self._run._replace(done=True)
            _write_run(self.run_file, self._run)

    def _settle(self):
        """Under the lock still, as the run ends: a check that did not
        complete answers no --follow run; one that did (a signal just after
        completed) says it did. An earlier check's record, which this one
        never replaced, stays as it is."""
        if self._run is None:
            return
        found = _read_run(self.run_file)
        if found is None or found.began != self._run.began or found.done:
            return
        try:
            if self._run.done:
                _write_run(self.run_file, self._run)
            else:
                os.unlink(self.run_file)
        except OSError:
            pass


# The check-run record: "<boot id> <CLOCK_BOOTTIME ns> <cli 0|1> running|done",
# the start of the last check that took the lock, whether it read the CLI
# tools, and whether it completed.
_Run = collections.namedtuple("_Run", "began with_cli done")
_RUN = re.compile(r"([0-9a-f-]{1,64}) ([0-9]{1,20}) ([01]) (running|done)\n?")


def _read_run(path):
    try:
        with open(path, "rb") as f:
            m = _RUN.fullmatch(f.read(128).decode("ascii", "replace"))
    except OSError:
        return None
    return _Run(Moment(m[1], int(m[2])), m[3] == "1", m[4] == "done") if m else None


def _write_run(path, run):
    """With a rename: a --follow run whose wait ran out reads it without
    the lock. Only --follow reads it, and checks on any doubt, so a write
    that fails is no failure."""
    text = f"{run.began.boot} {run.began.ns} {int(run.with_cli)} {'done' if run.done else 'running'}\n"
    state.write_replace(text, path, os.path.dirname(path), ".state.")


# --- flock ------------------------------------------------------------------------


def _open(path):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)


def _close(fd):
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


def _say(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


class _GaveUp(Exception):
    """The wait for a lock ran out (SIGALRM)."""


_waiting = False


def _give_up(signum, frame):
    if _waiting:
        raise _GaveUp


def _take(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _flock(fd, wait=0.0):
    """flock -n (wait 0) or flock -w WAIT on fd, as flock(1) takes it."""
    global _waiting
    if _take(fd):
        return True
    if wait <= 0:
        return False
    # An alarm the process set stays set: its handler and what is left of
    # its time come back after the wait (at once, when that ran out in it,
    # so one due before the wait ends fires as it ends).
    old = signal.signal(signal.SIGALRM, _give_up)
    old_left, old_every = signal.getitimer(signal.ITIMER_REAL)
    began = time.monotonic()
    try:
        try:
            _waiting = True
            signal.setitimer(signal.ITIMER_REAL, wait)
            fcntl.flock(fd, fcntl.LOCK_EX)
        finally:
            _waiting = False
            signal.setitimer(signal.ITIMER_REAL, 0)
    except _GaveUp:
        pass
    finally:
        signal.signal(signal.SIGALRM, old)
        if old_left > 0:
            signal.setitimer(signal.ITIMER_REAL, max(old_left - (time.monotonic() - began), 1e-6), old_every)
    # Taken, or the alarm came first (maybe just as it was taken): a lock
    # this fd holds is taken again at once.
    return _take(fd)
