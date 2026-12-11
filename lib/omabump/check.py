"""omabump-check: compare each installed app with the newest version it
could be updated to, and record the result for the bar panel. Never
installs anything."""

import fnmatch
import os
import re
import shutil
import signal
import sys
import time
import traceback

from . import due, local, procs, state
from .check_lock import CHECK_DEADLINE_SEC, KILL_AFTER_SEC, CheckLock, Moment, NoCheck
from .apps import SELF_APP, apps_table, route
from .env import Env
from .feeds import FeedError, Net, feed_request, feed_version
from .installed import Installed
from .mise import Mise
from .notify import Notifications
from .pkgs import Recipes
from .repo import Repo, repo_has_no
from .row import Here, MiseNewest, Newest, RepoReading, Stored, derive, kept_stale, reads_feed, reads_repo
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
DAY_OLD_SEC = 1441 * 60


class Exit(BaseException):
    """Ends the run with a status, as bash's exit does."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def err(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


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
    def __init__(self, env, opts, pins, lock):
        self.env = env
        self.o = opts
        self.pins = pins
        self.lock = lock
        # When the run was asked for: --follow needs a check from after it.
        self.asked = Moment.now()
        self.tmp = None
        self.status_done = False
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
            raise Exit(NOT_DUE_EXIT)
        try:
            due.write_attempt(env.attempt_file, now_s, o.retry)
        except OSError as e:
            err(f"omabump-check: {env.attempt_file}: {e.strerror}")
            raise Exit(1)
        self.lock.drop_local()
        sys.stdout.write("due\n")
        sys.stdout.flush()
        return now_s

    # --- the run -------------------------------------------------------------

    def start(self):
        env, o = self.env, self.o
        msg = env.paths_load()
        if msg:
            err(msg)
            raise Exit(1)
        os.makedirs(env.state_dir, exist_ok=True)
        try:
            if o.follow:
                self.follow()
            # The lock's moment, before the settings are read: a --follow
            # run asked for after this is one this check did not read them
            # for.
            self.lock.take("local" if o.local else "wait" if o.wait else "if_due" if o.if_due else "check")
        except NoCheck as e:
            err(e.why)
            raise Exit(e.code)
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

    def follow(self):
        """--follow, the panel's Refresh: it runs a check only when no check
        that started after it was asked for (self.asked) answers it
        (CheckLock.follow). Then it says "started" on stdout and becomes the
        same check without --follow, under the deadline (timeout, as the
        panel runs every other check), and hands that check the lock it
        holds (CheckLock.hand_over)."""
        o = self.o
        # The setting as it is after the wait (the check this run starts
        # warns of a bad shell.json itself).
        self.lock.follow(self.asked, lambda: o.with_cli if o.with_cli is not None else load_quiet(
            self.env.shell_json, lambda line: None).show_cli is not False)
        if shutil.which("timeout") is None:
            # Before "started": the panel counts a started check as one
            # that ran.
            err("omabump-check: timeout: command not found")
            raise Exit(1)
        sys.stdout.write("started\n")
        sys.stdout.flush()
        try:
            procs.become(["timeout", "-k", str(KILL_AFTER_SEC), str(CHECK_DEADLINE_SEC),
                          os.path.join(self.env.plugin_dir, "bin", "omabump-check")]
                         + (["--no-notify"] if o.notify is False else [])
                         + (["--no-cli"] if o.with_cli is False else []), env={**os.environ, **self.lock.hand_over()})
        except OSError as e:
            err(f"omabump-check: timeout: {e.strerror}")
            raise Exit(1)

    def cleanup(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None

    def check(self, now_s):
        env, o = self.env, self.o
        previous = state.status_load(env.status_file) or state.Status()
        self.previous = previous
        self.mise_note = ""
        self.started = state.now_iso(now_s)
        # TERM, INT and HUP end the run by procs.Signalled (main), and the
        # lock takes the record this writes as running with it.
        procs.stop_on_signals()
        self.lock.started(self.with_cli)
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
        found = [self.installed_now(app) for app in table + [SELF_APP] if self.with_cli or app.section != "cli"]
        pacman_err = clean_text(self.installed.pacman_error[:200]) if self.installed.pacman_error else ""
        if pacman_err:
            # pacman -Q failed while pacman was not busy: keep previous pacman
            # rows as stale and surface the inventory failure instead of wiping
            # the list or reporting "all current".
            for r in previous.apps:
                if route(Stored.read(r).source).installed == "pacman":
                    self.rows.append(kept_stale(r, pacman_err))
        self.readings.prefetch([(app, got) for app, got, busy in found
                                if not (pacman_err and route(app.source).installed == "pacman")])
        for app, got, busy in found:
            if pacman_err and route(app.source).installed == "pacman":
                continue
            self.check_row(app, got, busy)
        # status.json is written twice a check, at its start and here (or
        # once more by a run that stops early, main): every write makes
        # every row's view, and every bar's panel reads the file again.
        self.write_status(state.DONE, why=pacman_err)
        self.status_done = True
        self.lock.completed()

    # --- status.json ----------------------------------------------------------

    def write_status(self, phase, why=""):
        at = state.now_iso() if phase == state.DONE else self.previous_at
        r = self.recipes
        pkgs = state.OmarchyPkgs(commit=r.commit, following=self.pins.follow, error=clean_text(r.error),
                                 note_parts=r.note_parts)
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

    def installed_now(self, app):
        """(app, got, busy): how the app is installed (Installed.of), and
        when it is not, whether pacman was mid-transaction as it was read,
        before the feeds' downloads give pacman time to finish."""
        got = self.installed.of(app)
        return app, got, got is None and self.env.pacman_busy()

    def check_row(self, app, got, busy):
        """The app's row, installed as got, in self.rows; busy: pacman was
        mid-transaction when got was read (installed_now)."""
        stored = self.previous.row(app.pkg)
        if got is None:
            # Not installed, or not read while pacman changed it: then the
            # last check's row, as it was.
            if busy and route(app.source).installed == "pacman" and stored != {}:
                self.rows.append(kept_stale(
                    stored, "pacman was in the middle of a transaction, so the installed version was not read"))
            return
        r = derive(app, got, Stored.read(stored), self.readings, self.settings)
        if self.notifications is not None and not self.notifications.row(r):
            raise Exit(1)
        self.rows.append(r.to_json())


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
        # server_find's answer (0 found, 1 none, 2 pacman-conf failed),
        # when prefetch asked it.
        self.repo_server_rc = None

    def prefetch(self, found):
        """Downloads side by side, before any row is derived, what derive
        downloads first for the apps found installed ((app, got) pairs,
        got None for not installed): each feed's first document
        (feeds.feed_request; a command feed runs in its row's turn) and,
        with a repo row, Omarchy's repo database once pacman-conf named its
        Server. The rows then take those answers (Net.fetch): the same
        requests as one row after another, made at once. GitHub's API
        (a feed's fallback), mise and bsdtar stay in their row's turn."""
        requests = []
        for app, got in found:
            if got is not None and reads_feed(app):
                args = feed_request(app, self.net.arch)
                if args is not None:
                    requests.append((args, "8M"))
        if any(got is not None and reads_repo(app, got) for app, got in found):
            self.repo_server_rc = self.repo_db.server_find()
            if self.repo_server_rc == 0:
                requests.append(self.repo_db.db_request())
        if requests:
            self.net.prefetch(requests)

    @property
    def repo_error(self):
        return self.repo_db.error

    def mise(self, row, stored):
        m = self.mise_.row(row.installed_name, row.installed)
        answer = dict(note_parts=m["note_parts"], route_ok=m["route_ok"], unchecked=m["unchecked"])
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
            db.load(self.net, self.net.arch, self.repo_server_rc)
        found = db.lookup(row.pkg)
        version = found[0] if found else ""
        why = []
        if db.state == "none":
            why = db.error_parts
        elif db.state == "ready" and not version:
            why = repo_has_no(row.pkg)
        return RepoReading(vendor, version, db.state not in ("none", "ready"), why, row.stale, row.feed_error)

    def recipe(self, row, stored):
        # Only while Build now's setting is on: derive asks only for a row
        # nothing else keeps from building.
        return self.recipes.why_not(row.pkg, row.vendor_version, self.now) if self.build_ahead else []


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
    rc = 0
    with CheckLock(env.state_dir, env.run_file) as lock:
        c = Checker(env, opts, pins, lock)
        try:
            try:
                c.start()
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
            # The run's code is set: a second signal while it winds up does
            # not change it (bash's EXIT trap), nor cuts the lock's settling
            # of the record short.
            procs.ignore_signals()
            if c.status_done:
                # A signal just after status.json said the check completed:
                # its record says so too.
                lock.completed()
            if c.tmp is not None and not c.status_done and not opts.local:
                # The run dies half way: the EXIT trap's write.
                try:
                    c.write_status(state.STOPPED, f"The check stopped early (exit {rc})")
                except Exception:
                    pass
        finally:
            c.cleanup()
    return rc
