"""omabump-check: compare each installed app with the newest version it
could be updated to, and record the result for the bar panel. Never
installs anything."""

import collections
import fcntl
import fnmatch
import os
import re
import shutil
import signal
import sys
import time
import traceback

from . import due, local, procs, state
from .apps import SELF_APP, apps_table, route
from .env import Env
from .feeds import FeedError, Net, feed_version
from .installed import Installed
from .mise import Mise
from .notify import Notifications
from .pkgs import Recipes
from .repo import Repo, repo_has_no
from .row import Here, MiseNewest, Newest, RepoReading, Stored, derive, kept_stale
from .rules import vendor_ahead
from .settings import load_pins, load_quiet
from .text import clean_text

USAGE = """usage: omabump-check [--no-notify] [--no-cli] [--wait] [--retry]
       omabump-check --follow [--no-notify] [--no-cli]
       omabump-check --if-due --interval SEC [--no-notify] [--no-cli]
       omabump-check --local [--no-cli]
       omabump-check --help | -h"""
HELP = USAGE + """

Compares each installed app with the newest version it could be updated
to and writes status.json for the bar panel. Installs nothing.

  (no mode)    check now; exit 75 when another check holds the lock
  --wait       wait up to 11 min for a check that holds the lock, then check
  --follow     the panel's Refresh: wait up to 11 min for a check that holds
               the lock; exit 77 when a check that started after this run
               was asked for, with the CLI tools if this run would read
               them, has completed (or, past the wait, still runs), else
               say "started" and check, the 10 min deadline from then
  --if-due     check only when one is due, SEC after the last one started
               (says "due" first); else exit 76
  --local      reread the installed versions offline (exit 80: a check is
               needed, 81: no check to start from, 82: pacman is busy)
  --no-notify  no desktop notification
  --no-cli     leave the CLI tools out
  --retry      count this check as the retry of a failed one"""
NOT_DUE_EXIT = 76
# What --follow exits with when a check that started after it was asked
# for answers it (Scheduler.answeredExit): it ran nothing.
ANSWERED_EXIT = 77
# The check's lock a --follow run hands to the check it execs: the fd
# number, which that check takes as its own lock (Locks.take).
LOCK_FD_ENV = "OMABUMP_CHECK_LOCK_FD"
# The deadline --follow puts its check under once its wait is over, as
# the panel puts every other check under it (Scheduler.checkDeadlineSec
# and killAfterSec): TERM, then KILL this much later.
CHECK_DEADLINE_SEC = 600
KILL_AFTER_SEC = 10
DAY_OLD_SEC = 1441 * 60


class Exit(BaseException):
    """Ends the run with a status, as bash's exit does."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def err(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


# --- locks ------------------------------------------------------------------------


def lock_open(path):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)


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


def flock(fd, wait=0.0):
    """flock -n (wait 0) or flock -w WAIT on fd. As flock(1)'s, the wait
    sleeps in the kernel and ends the moment the lock is let go, for every
    run that waits on it at once (--follow counts on that), until SIGALRM
    ends it. A wait therefore runs in the main thread of a process that
    starts no other: signal.signal works there only, and only there does
    the alarm reach the wait (the checker starts no thread)."""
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


def _handed_lock(path):
    """The check's lock (path) a --follow run took and handed to this run
    on exec (LOCK_FD_ENV), held again here, or None. The variable goes
    either way, and the fd is not passed on to the commands the run starts:
    none of them may hold the lock after the check."""
    text = os.environ.pop(LOCK_FD_ENV, "")
    if not re.fullmatch(r"[0-9]{1,6}", text):
        return None
    fd = int(text)
    try:
        st, want = os.fstat(fd), os.stat(path)
        if (st.st_dev, st.st_ino) == (want.st_dev, want.st_ino) and _take(fd):
            os.set_inheritable(fd, False)
            return fd
    except OSError:
        pass
    # A lock of another file (the state directory made anew) is closed
    # here, for the commands the check starts not to inherit it (the
    # timeout that execs this check holds it until the check ends): only an
    # fd inherited as the lock is (Python opens none inheritable), never
    # stdin, stdout or stderr.
    try:
        if fd > 2 and os.get_inheritable(fd):
            close(fd)
    except OSError:
        pass
    return None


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


# The check-run record: "<boot id> <CLOCK_BOOTTIME ns> <cli 0|1> running|done",
# the start of the last check that took the lock, whether it read the CLI
# tools, and whether it completed.
Run = collections.namedtuple("Run", "began with_cli done")
_RUN = re.compile(r"([0-9a-f-]{1,64}) ([0-9]{1,20}) ([01]) (running|done)\n?")


def read_run(path):
    """The check-run record (Run), or None."""
    try:
        with open(path, "rb") as f:
            m = _RUN.fullmatch(f.read(128).decode("ascii", "replace"))
    except OSError:
        return None
    return Run(Moment(m[1], int(m[2])), m[3] == "1", m[4] == "done") if m else None


def write_run(path, run):
    """Records a check's start, then its completion, under the lock, with a
    rename (a --follow run whose wait ran out reads it without the lock).
    Only --follow reads it, and runs a check on any doubt, so a write that
    fails is no failure."""
    text = f"{run.began.boot} {run.began.ns} {int(run.with_cli)} {'done' if run.done else 'running'}\n"
    state.write_replace(text, path, os.path.dirname(path), ".state.")


def close(fd):
    if fd is not None:
        try:
            os.close(fd)
        except OSError:
            pass


class Locks:
    """The check's lock, which one run holds at a time, and the local
    refresh's, which a check takes while it waits for the check's or
    decides whether it is due, so a local refresh does not start under
    it."""

    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.check_fd = self.local_fd = None

    def _open_local(self):
        # tests/qml.sh reads the waits on it as flock(self.local_fd, N).
        self.local_fd = lock_open(os.path.join(self.state_dir, ".local.lock"))

    def take(self, o):
        """The locks the run's mode takes (o: Options); exits 75 when
        another run holds them. --local takes both at once or none;
        --wait waits up to 11 min for the check's; --if-due keeps the local
        refresh's until it knows whether a check is due (drop_local); a
        plain check waits for the local refresh's only while another
        check runs, and holds the check's at once when a --follow run
        handed it over (_handed_lock)."""
        path = os.path.join(self.state_dir, ".check.lock")
        handed = _handed_lock(path)
        if handed is not None and not (o.local or o.wait or o.if_due or o.follow):
            self.check_fd = handed
            return
        close(handed)
        self.check_fd = lock_open(path)
        if o.local:
            self._open_local()
            if not flock(self.local_fd) or not flock(self.check_fd):
                err("omabump-check: a check or another local refresh is running; no local refresh ran")
                raise Exit(75)
        elif o.wait:
            if not flock(self.check_fd):
                err("Waiting for the running check to end...")
                if not flock(self.check_fd, 660):
                    err("omabump-check: the running check held the lock for over 11 min; no check ran")
                    raise Exit(75)
        elif o.if_due:
            self._open_local()
            flock(self.local_fd, 130)
            if not flock(self.check_fd):
                err("omabump-check: another check is running and will write status.json; no check ran")
                raise Exit(75)
        elif not flock(self.check_fd):
            self._open_local()
            flock(self.local_fd, 130)
            if not flock(self.check_fd):
                err("omabump-check: another check is running and will write status.json; no check ran "
                    "(--wait runs one after it)")
                raise Exit(75)
            self.drop_local()

    def follow(self):
        """--follow's wait: up to 11 min for a check that holds the check's
        lock. Whether it holds the lock now; it keeps it (Checker.follow)."""
        self.check_fd = lock_open(os.path.join(self.state_dir, ".check.lock"))
        return flock(self.check_fd, 660)

    def drop_local(self):
        close(self.local_fd)
        self.local_fd = None

    def close(self):
        close(self.check_fd)
        self.drop_local()
        self.check_fd = None


# --- the scratch sweep -------------------------------------------------------------


def _entries(directory, pattern):
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    return [os.path.join(directory, n) for n in names if fnmatch.fnmatchcase(n, pattern)]


def _rm(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.unlink(path)
    except OSError:
        pass


def _day_old(path, now):
    try:
        return now - os.lstat(path).st_mtime >= DAY_OLD_SEC
    except OSError:
        return False


def sweep(env):
    for pattern in (".run.*", ".status.*", ".state.*"):
        for p in _entries(env.state_dir, pattern):
            _rm(p)
    now = time.time()
    for d in (env.state_dir, env.cache_dir):
        for pattern in (".mise.??????", ".mise-select.??????", ".feed.??????", ".repo.??????"):
            for p in _entries(d, pattern):
                if _day_old(p, now):
                    _rm(p)
    for p in _entries(os.path.join(env.cache_dir, "packages"), "*.part"):
        if os.path.isfile(p) and not os.path.islink(p) and _day_old(p, now):
            _rm(p)
    for p in _entries(os.path.join(env.cache_dir, "scratch"), "tmp.??????????"):
        if _day_old(p, now):
            _rm(p)


# --- the run -----------------------------------------------------------------------


class Options:
    def __init__(self):
        self.notify = self.with_cli = None
        self.wait = self.follow = self.local = self.retry = self.if_due = False
        self.interval = ""


def parse(argv):
    o = Options()
    args = list(argv)
    while args:
        a = args.pop(0)
        if a == "--no-notify":
            o.notify = False
        elif a == "--no-cli":
            o.with_cli = False
        elif a == "--wait":
            o.wait = True
        elif a == "--follow":
            o.follow = True
        elif a == "--local":
            o.local = True
        elif a == "--retry":
            o.retry = True
        elif a == "--if-due":
            o.if_due = True
        elif a == "--interval":
            if not args:
                return None
            o.interval = args.pop(0)
        else:
            return None
    if o.local and (o.wait or o.retry or o.if_due):
        return None
    if o.follow and (o.local or o.wait or o.retry or o.if_due):
        return None
    if o.if_due:
        if not re.fullmatch(r"[1-9][0-9]{0,8}", o.interval) or o.wait or o.retry:
            return None
    elif o.interval:
        return None
    return o


class Checker:
    def __init__(self, env, opts, pins):
        self.env = env
        self.o = opts
        self.pins = pins
        self.locks = Locks(env.state_dir)
        # When the run was asked for: --follow needs a check from after it.
        self.asked = Moment.now()
        self.tmp = None
        self.status_done = False
        # When this run took the check's lock: its check-run record's,
        # which main removes unless the check completed.
        self.began = None
        self.rows = []

    # --- whether a check is due ----------------------------------------------

    def due(self):
        """Exits NOT_DUE_EXIT unless a check is due (due.is_due). The run's
        start (epoch seconds) when it is."""
        env, o = self.env, self.o
        now_s = int(time.time())
        status = state.status_load(env.status_file)
        is_due, o.retry = due.is_due(status, due.read_attempt(env.attempt_file, now_s), now_s, int(o.interval),
                                     self.settings.muted, self.with_cli)
        if not is_due:
            self.locks.close()
            raise Exit(NOT_DUE_EXIT)
        try:
            due.write_attempt(env.attempt_file, now_s, o.retry)
        except OSError as e:
            err(f"omabump-check: {env.attempt_file}: {e.strerror}")
            raise Exit(1)
        self.locks.drop_local()
        sys.stdout.write("due\n")
        sys.stdout.flush()
        return now_s

    # --- the run -------------------------------------------------------------

    def run(self):
        env, o = self.env, self.o
        msg = env.paths_load()
        if msg:
            err(msg)
            raise Exit(1)
        os.makedirs(env.state_dir, exist_ok=True)
        if o.follow:
            self.follow()
        self.locks.take(o)
        # Before the settings are read: a --follow run asked for after this
        # is one this check did not read them for (answers).
        self.began = Moment.now()
        self.settings = load_quiet(env.shell_json, err)
        s = self.settings
        self.notify = o.notify if o.notify is not None else s.notify is not False
        self.with_cli = o.with_cli if o.with_cli is not None else s.show_cli is not False
        self.build_ahead = s.build_ahead is True
        now_s = self.due() if o.if_due else None
        sweep(env)
        if o.local:
            raise Exit(local.refresh(env, self.settings, self.with_cli, err))
        self.check(now_s)

    def answers(self, run, with_cli):
        """Whether the check run records answers this --follow run: it
        started after the request, and read the CLI tools if this one would."""
        return run is not None and run.began.after(self.asked) and (run.with_cli or not with_cli)

    def follow(self):
        """--follow, the panel's Refresh: it needs a check that started
        after it was asked for (self.asked), and runs one only when no such
        check has completed. It waits for the lock (Locks.follow); then,
        holding it, it reads the check-run record (read_run): a check that
        started after the request, with the CLI tools if this one would read
        them, and completed answers it, and it exits ANSWERED_EXIT. Else it
        says "started" on stdout and becomes the same check without
        --follow, under the deadline (timeout, as the panel runs every other
        check), and hands that check the lock it holds (LOCK_FD_ENV): no
        other run can take the lock in between, so every run that waited
        with it finds this check done and leaves the answer to it, however
        late it wakes. A check that stops before it completes removes the
        record (main), so a run that waited with it runs a check of its
        own. A wait that runs out exits ANSWERED_EXIT too when the record's
        check answers it, running or completed (a check that then fails
        says so in status.json, as any other's does), else 75."""
        o = self.o
        waited = self.locks.follow()
        # The setting as it is now, after the wait (the check this run
        # starts warns of a bad shell.json itself).
        with_cli = o.with_cli if o.with_cli is not None else load_quiet(
            self.env.shell_json, lambda line: None).show_cli is not False
        if not waited:
            run = read_run(self.env.run_file)
            self.locks.close()
            if self.answers(run, with_cli):
                err("omabump-check: a check that started after this one was asked for "
                    + ("has completed" if run.done else "is running") + "; no check ran")
                raise Exit(ANSWERED_EXIT)
            err("omabump-check: the running check held the lock for over 11 min; no check ran")
            raise Exit(75)
        run = read_run(self.env.run_file)
        if self.answers(run, with_cli) and run.done:
            self.locks.close()
            err("omabump-check: a check that started after this one was asked for has completed; no check ran")
            raise Exit(ANSWERED_EXIT)
        if shutil.which("timeout") is None:
            # Before "started": the panel counts a started check as one
            # that ran.
            err("omabump-check: timeout: command not found")
            raise Exit(1)
        sys.stdout.write("started\n")
        sys.stdout.flush()
        fd = self.locks.check_fd
        os.set_inheritable(fd, True)
        try:
            procs.become(["timeout", "-k", str(KILL_AFTER_SEC), str(CHECK_DEADLINE_SEC),
                          os.path.join(self.env.plugin_dir, "bin", "omabump-check")]
                         + (["--no-notify"] if o.notify is False else [])
                         + (["--no-cli"] if o.with_cli is False else []), env={**os.environ, LOCK_FD_ENV: str(fd)})
        except OSError as e:
            err(f"omabump-check: timeout: {e.strerror}")
            raise Exit(1)

    def cleanup(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None
        self.locks.close()

    def check(self, now_s):
        env, o = self.env, self.o
        previous = state.status_load(env.status_file) or state.Status()
        self.previous = previous
        self.mise_note = ""
        self.started = state.now_iso(now_s)
        # TERM, INT and HUP end the run by procs.Signalled (main), which
        # removes the record this writes as running.
        procs.stop_on_signals()
        # Under the lock, so a --follow run that waits reads it (follow).
        write_run(env.run_file, Run(self.began, self.with_cli, False))
        self.rows = []
        self.order = []
        self.tmp = state.mkdtemp(env.state_dir, ".run.")
        self.recipes = Recipes(env, self.pins, previous.omarchy_pkgs.commit, self.tmp)
        self.notifications = Notifications(env, self.tmp, self.build_ahead) if self.notify else None
        self.previous_at = previous.checked_at
        net = Net()

        table = apps_table(env.shipped_apps, env.user_apps, err)
        self.order = [a.pkg for a in table]
        self.write_status(state.RUNNING)
        mise = Mise(env, net)
        if self.with_cli:
            mise.load(True, table)
        if self.with_cli and mise.inventory_error:
            # mise could not list the tools: the last check's mise rows,
            # as they were.
            self.mise_note = clean_text(mise.inventory_error[:200])
            for r in previous.apps:
                if route(Stored.read(r).source).installed == "mise":
                    self.rows.append(kept_stale(r, self.mise_note))
        self.readings = Fresh(Here(env, net.arch), net, mise, self.recipes, self.build_ahead, int(time.time()))
        self.installed = Installed(env, mise.ls)
        for app in table + [SELF_APP]:
            if not self.with_cli and app.section == "cli":
                continue
            self.check_row(app)
        self.write_status(state.DONE)
        self.status_done = True
        write_run(env.run_file, Run(self.began, self.with_cli, True))

    # --- status.json ----------------------------------------------------------

    def write_status(self, phase, why=""):
        at = state.now_iso() if phase == state.DONE else self.previous_at
        r = self.recipes
        pkgs = state.OmarchyPkgs(commit=r.commit, following=self.pins.follow, error=clean_text(r.error),
                                 note=clean_text(r.note), note_parts=r.note_parts)
        ok = state.write_check(
            self.env.status_file, self.tmp, self.rows, phase=phase, at=at, started=self.started, retry=self.o.retry,
            run_error=clean_text(why), pkgs=pkgs, mise_error=self.mise_note, previous=self.previous,
            order=self.order)
        # A status that cannot be written fails the run; the stopping
        # run's own write only tries.
        if not ok and phase != state.STOPPED:
            raise Exit(1)
        return ok

    # --- a row ----------------------------------------------------------------

    def check_row(self, app):
        got = self.installed.of(app)
        stored = self.previous.row(app.pkg)
        if got is None:
            # Not installed, or not read while pacman changed it: then the
            # last check's row, as it was.
            if self.env.pacman_busy() and route(app.source).installed == "pacman" and stored != {}:
                self.rows.append(kept_stale(
                    stored, "pacman was in the middle of a transaction, so the installed version was not read"))
            return
        r = derive(app, got, Stored.read(stored), self.readings, self.settings)
        if self.notifications is not None and not self.notifications.row(r):
            raise Exit(1)
        self.rows.append(r.to_json())
        self.write_status(state.RUNNING)


class Fresh:
    """The readings a check makes (row.Readings): the feeds, mise
    outdated, Omarchy's repo database (fetched at the first repo row) and,
    while Build now's setting is on, the recipes of the rows it could
    build. A reading that fails gives the version the last check read,
    stale."""

    def __init__(self, here, net, mise, recipes, build_ahead, now):
        self.here, self.net, self.mise_, self.recipes = here, net, mise, recipes
        self.build_ahead, self.now = build_ahead, now
        self.repo_db = Repo()

    @property
    def repo_error(self):
        return self.repo_db.error

    def mise(self, row, stored):
        m = self.mise_.row(row.installed_name, row.installed)
        answer = dict(note=m["note"], note_parts=m["note_parts"], route_ok=m["route_ok"], unchecked=m["unchecked"])
        if m["feed_error"]:
            # The last known version, and mise's offer of it while the
            # same version is installed.
            return MiseNewest(stored.latest, stored.version_from, True, m["feed_error"], **answer,
                              mise_update=stored.installed == row.installed and stored.update)
        return MiseNewest(m["latest"], m["from"], **answer, mise_update=m["mise_update"])

    def newest(self, row, stored):
        tag = []
        try:
            latest = feed_version(row.app, self.net, tag)
        except FeedError as e:
            return Newest(stored.latest, stored.version_from, True, str(e))
        return Newest(latest, "feed", feed_read=True, feed_tag=tag[0] if tag else "")

    def repo(self, row, stored):
        vendor = row.latest if not row.feed_error else stored.vendor
        db = self.repo_db
        if not db.state:
            db.load(self.net, self.net.arch)
        found = db.lookup(row.pkg)
        version = found[0] if found else ""
        why, why_parts = "", []
        if db.state == "none":
            why, why_parts = db.error, db.error_parts
        elif db.state == "ready" and not version:
            why, why_parts = repo_has_no(row.pkg)
        return RepoReading(vendor, version, db.state not in ("none", "ready"), why, why_parts, row.stale,
                           row.feed_error)

    def recipe(self, row, stored):
        if (self.build_ahead and row.app.build_allowed and not row.blocked and not self.here.build_tools()[0]
                and vendor_ahead(row.installed, row.repo_version, row.vendor_version, row.repo_failed)):
            return self.recipes.why_not(row.pkg, row.vendor_version, self.now)
        return "", []


def main(argv):
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    if any(a in ("--help", "-h") and (i == 0 or argv[i - 1] != "--interval") for i, a in enumerate(argv)):
        print(HELP)
        return 0
    env = Env()
    pins = load_pins(env.shipped_pins, env.user_pins, err)
    opts = parse(argv)
    if opts is None:
        err(USAGE)
        return 2
    c = Checker(env, opts, pins)
    rc = 0
    try:
        try:
            c.run()
        except Exit as e:
            rc = e.code
        except procs.Signalled as e:
            # As a bash script killed by it: 143 for TERM, 130 for INT,
            # 129 for HUP, and the commands it ran stopped with it.
            procs.stop_all()
            rc = 128 + e.signum
        except Exception:
            traceback.print_exc()
            rc = 1
        # The run's code is set: a second signal while it winds up does not
        # change it (bash's EXIT trap).
        procs.ignore_signals()
        if c.tmp is not None and not c.status_done and not opts.local:
            # The run dies half way: the EXIT trap's write.
            try:
                c.write_status(state.STOPPED, f"The check stopped early (exit {rc})")
            except Exception:
                pass
        run = read_run(env.run_file) if c.began is not None else None
        if run is not None and run.began == c.began and not run.done:
            # Under the lock still: a check that did not complete answers
            # no --follow run, not even one whose wait runs out; one that
            # did (a signal just after status.json said so) says it did.
            # An earlier check's record, which this one never replaced,
            # stays as it is.
            try:
                if c.status_done:
                    write_run(env.run_file, Run(c.began, c.with_cli, True))
                else:
                    os.unlink(env.run_file)
            except OSError:
                pass
    finally:
        c.cleanup()
    return rc
