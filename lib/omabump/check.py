"""omabump-check: compare each installed app with the newest version it
could be updated to, and record the result for the bar panel. Never
installs anything."""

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
from .apps import SELF_APP, apps_table, per_arch, route
from .env import Env
from .feeds import FeedError, Net, feed_version, release_notes_url
from .i18n import part, parts_cat
from .installed import Installed
from .mise import Mise
from .notify import Notifications
from .pkgs import Recipes
from .tools import missing_tools, repo_missing
from .repo import Repo
from .rules import Row, apply_blocked, build_why, row_derive, row_json, update_blocked, vendor_ahead
from .settings import load_pins, load_quiet
from .text import clean_text

USAGE = """usage: omabump-check [--no-notify] [--no-cli] [--wait] [--retry]
       omabump-check --if-due --interval SEC [--no-notify] [--no-cli]
       omabump-check --local [--no-cli]"""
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


# --- locks ------------------------------------------------------------------------


def lock_open(path):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)


def flock(fd, wait=0.0):
    """flock -n (wait 0) or flock -w WAIT on fd."""
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)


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

    def _local(self):
        self.local_fd = lock_open(os.path.join(self.state_dir, ".local.lock"))
        return self.local_fd

    def take(self, o):
        """The locks the run's mode takes (o: Options); exits 75 when
        another run holds them. --local takes both at once or none;
        --wait waits up to 11 min for the check's; --if-due keeps the local
        refresh's until it knows whether a check is due (drop_local); a
        plain check waits for the local refresh's only while another
        check runs."""
        self.check_fd = lock_open(os.path.join(self.state_dir, ".check.lock"))
        if o.local:
            if not flock(self._local()) or not flock(self.check_fd):
                err("omabump-check: a check or another local refresh is running; no local refresh ran")
                raise Exit(75)
        elif o.wait:
            if not flock(self.check_fd):
                err("Waiting for the running check to end...")
                if not flock(self.check_fd, 660):
                    err("omabump-check: the running check held the lock for over 11 min; no check ran")
                    raise Exit(75)
        elif o.if_due:
            flock(self._local(), 130)
            if not flock(self.check_fd):
                err("omabump-check: another check is running and will write status.json; no check ran")
                raise Exit(75)
        elif not flock(self.check_fd):
            flock(self._local(), 130)
            if not flock(self.check_fd):
                err("omabump-check: another check is running and will write status.json; no check ran "
                    "(--wait runs one after it)")
                raise Exit(75)
            self.drop_local()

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
        self.wait = self.local = self.retry = self.if_due = False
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
        self.locks.take(o)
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
        self.rows = []
        self.order = []
        self.tmp = state.mkdtemp(env.state_dir, ".run.")
        self.recipes = Recipes(env, self.pins, previous.omarchy_pkgs.commit, self.tmp)
        self.notifications = Notifications(env, self.tmp, self.build_ahead) if self.notify else None
        # TERM, INT and HUP end the run by procs.Signalled (main).
        procs.stop_on_signals()
        self.previous_at = previous.checked_at
        self.missing_line, self.missing_parts = missing_tools()
        self.repo_missing = None
        self.net = Net()
        self.repo = Repo()
        self.have_7z = lambda: shutil.which("7z") is not None

        table = apps_table(env.shipped_apps, env.user_apps, err)
        self.order = [a.pkg for a in table]
        self.write_status(state.RUNNING)
        self.mise = Mise(env, self.net)
        if self.with_cli:
            self.mise.load(True, table)
        if self.with_cli and self.mise.inventory_error:
            self.mise_note = clean_text(self.mise.inventory_error[:200])
            for r in previous.apps:
                if r.get("source") == "mise":
                    r = {k: v for k, v in r.items() if k != "checking"}
                    r["stale"] = True
                    r["installable"] = False
                    r["error"] = self.mise_note
                    self.rows.append(r)
        self.now = int(time.time())
        self.installed = Installed(env, self.mise.ls)
        for app in table + [SELF_APP]:
            if not self.with_cli and app.section == "cli":
                continue
            self.check_row(app)
        self.write_status(state.DONE)
        self.status_done = True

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

    def prev_fields(self, pkg):
        """What the last check found for pkg, its texts on one line."""
        p = self.previous.row(pkg)
        return {
            "latest": state.row_text(p, "latest"), "from": state.row_text(p, "versionFrom"),
            "installed": state.row_text(p, "installed"), "update": p.get("updateAvailable") is True,
            "vendor": state.row_vendor(p), "notes": state.row_text(p, "releaseNotes"),
            "notes_version": state.row_text(p, "releaseNotesVersion"),
        }

    def check_row(self, app):
        env = self.env
        pkg, source = app.pkg, app.source
        if not self.with_cli and source == "mise":
            return
        got = self.installed.of(app)
        if got is None:
            if env.pacman_busy() and route(source).installed == "pacman":
                prev = self.previous.row(pkg)
                if prev != {}:
                    prev = {k: v for k, v in prev.items() if k != "checking"}
                    prev["stale"] = True
                    prev["installable"] = False
                    prev["error"] = "pacman was in the middle of a transaction, so the installed version was not read"
                    self.rows.append(prev)
            return
        row = Row(pkg, source, app, app.label)
        row.installed_name, row.installed = got
        p = self.prev_fields(pkg)
        feed_read = False
        tag_out = []
        if row.installed_name.startswith("~/"):
            row.self_updating = True
            kind = "self-updating"
        else:
            kind = source
        if kind == "mise":
            m = self.mise.row(row.installed_name, row.installed)
            row.latest, row.from_, row.note, row.note_parts = m["latest"], m["from"], m["note"], m["note_parts"]
            row.installable, row.mise_update = m["installable"], m["mise_update"]
            row.feed_error, row.unchecked = m["feed_error"], m["unchecked"]
        elif kind == "vendor-pkg":
            if shutil.which("sudo") is None or shutil.which("curl") is None:
                row.note = "Missing: sudo or curl; sudo pacman -S --needed base-devel curl"
                row.note_parts = parts_cat(part("note.missingSudoCurl"), part("note.installWith", "base-devel curl"))
            elif not per_arch(app.vendor_pkg, self.net.arch).startswith("https://"):
                row.note = f"No https vendor package for {self.net.arch}"
                row.note_parts = part("note.noVendorPkg", self.net.arch)
            elif not (app.checksum and app.checksum.declared):
                row.note, row.note_parts = "No published checksum for the vendor package", part("note.noChecksum")
            else:
                row.installable = True
        elif kind == "repo":
            self.repo_route_base(row)
        elif kind == "self":
            if self.env.self_git_managed():
                row.installable = True
            else:
                row.note, row.note_parts = "Local checkout, update it with git", part("note.localCheckout")
        elif kind == "indicator":
            row.note, row.note_parts = "No supported install path", part("note.noInstallPath")
            if procs.run(["pacman", "-Qqn", "--", row.installed_name], capture_err=False).rc == 0:
                row.omarchy_update = True
                row.note, row.note_parts = "Updates with omarchy update", part("note.omarchyUpdate")
            elif app.has_feed and app.feed.type == "aur-rpc":
                if procs.run(["pacman", "-Qqm", "--", row.installed_name], capture_err=False).rc == 0:
                    row.omarchy_update = True
                    row.note, row.note_parts = "Updates with omarchy update (AUR)", part("note.omarchyUpdateAur")
                else:
                    row.note += ", version from AUR"
                    row.note_parts = part("note.noInstallPathAur")
        elif kind != "self-updating":
            row.route_error = f"unknown source '{source}'"
        row.blocked = update_blocked(app, row.self_updating)
        apply_blocked(row)

        if route(source).newest == "feed" or (route(source).newest == "repo" and app.has_feed):
            try:
                row.latest = feed_version(app, self.net, tag_out)
                row.from_ = "feed"
                feed_read = True
            except FeedError as e:
                row.latest = ""
                row.feed_error = str(e)
        if row.feed_error:
            row.latest, row.from_, row.stale = p["latest"], p["from"], True
            if route(source).newest == "mise" and p["installed"] == row.installed:
                row.mise_update = p["update"]

        if not row.self_updating and route(source).newest == "repo":
            row.vendor_version = row.latest if not row.feed_error else p["vendor"]
            if not self.repo.state:
                self.repo.load(self.net, self.net.arch)
            found = self.repo.lookup(pkg)
            row.repo_version = found[0] if found else ""
            row.repo_why, row.repo_why_parts, row.repo_failed = "", [], False
            if self.repo.state == "none":
                row.repo_why, row.repo_why_parts = self.repo.error, self.repo.error_parts
            elif self.repo.state == "ready":
                if not row.repo_version:
                    row.repo_why, row.repo_why_parts = f"Omarchy's repo has no {pkg}", part("note.repoHasNo", pkg)
            else:
                row.repo_failed = True
            may_build = app.build_allowed
            recipe_why, recipe_parts = "", []
            if (self.build_ahead and may_build and not row.blocked and not self.missing_line
                    and vendor_ahead(row.installed, row.repo_version, row.vendor_version, row.repo_failed)):
                recipe_why, recipe_parts = self.recipes.why_not(pkg, row.vendor_version, self.now)
            build_why(row, may_build, row.blocked, self.missing_line, recipe_why, self.missing_parts, recipe_parts)

        row_derive(row, self.settings, self.have_7z, self.repo.error)

        if row.update and row.from_ == "feed" and row.latest:
            tag = prev = ""
            if feed_read and tag_out:
                # At most 256 bytes of it, as the panel's link takes it.
                tag = tag_out[0].encode("utf-8", "surrogateescape")[:256].decode("utf-8", "surrogateescape")
            if not feed_read and p["notes_version"] == row.latest:
                prev = p["notes"]
            found = release_notes_url(app, row.latest, tag, prev)
            if found:
                row.release_notes, row.release_notes_version = found[1], row.latest
                row.release_notes_changelog = found[0] == "changelog"

        lines = [x for x in (row.route_error + "\n" + row.feed_error).split("\n") if x]
        row.error = clean_text(";".join(lines).replace(";", "; "))[:240]

        if self.notifications is not None and not self.notifications.row(row):
            raise Exit(1)

        self.rows.append(row_json(row))
        self.write_status(state.RUNNING)

    def repo_route_base(self, row):
        if self.repo_missing is None:
            self.repo_missing = repo_missing()
        row.note, row.note_parts = self.repo_missing
        row.installable = not row.note



def main(argv):
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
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
    finally:
        c.cleanup()
    return rc
