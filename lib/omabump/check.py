"""omabump-check: compare each installed app with the newest version it
could be updated to, and record the result for the bar panel. Never
installs anything. The Python port of bin/omabump-check; the comments
there say why each step is as it is."""

import datetime
import fcntl
import fnmatch
import os
import re
import shutil
import signal
import sys
import time
import traceback

from . import jqlike, procs, state
from .apps import SELF_APP, app_label, apps_table, build_allowed, has_feed, route, route_section
from .env import Env
from .feeds import FeedError, Net, feed_version, per_arch, release_notes_url
from .i18n import Catalog, part, parts_cat
from .installed import Installed
from .mise import Mise
from .pkgs import (Clone, build_hold, missing_tools, recipe_blocker_parts, recipe_blocker_text, repo_missing,
                   tail1)
from .repo import Repo
from .rules import (Row, announce_action, apply_blocked, build_why, row_derive, row_json, self_update_parts,
                    update_blocked, vendor_ahead)
from .settings import load_pins, load_quiet
from .text import clean_text, upper_first

USAGE = """usage: omabump-check [--no-notify] [--no-cli] [--wait] [--retry]
       omabump-check --if-due --interval SEC [--no-notify] [--no-cli]
       omabump-check --local [--no-cli]"""
FULL_CHECK_EXIT, NO_STATUS_EXIT, PACMAN_BUSY_EXIT = 80, 81, 82
NOT_DUE_EXIT, RETRY_SEC = 76, 300
PKGS_BUSY_NOTE = "The omarchy-pkgs clone is busy with an update; Build now reads its recipe when asked"
DAY_OLD_SEC = 1441 * 60


class Exit(BaseException):
    """Ends the run with a status, as bash's exit does."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def err(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def now_iso(epoch=None):
    t = datetime.datetime.now() if epoch is None else datetime.datetime.fromtimestamp(epoch)
    return t.astimezone().isoformat(timespec="seconds")


_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}([+-][0-9]{2}:[0-9]{2}|Z)")


def date_epoch(text):
    """`date -d TEXT +%s`, "" when date cannot read it: in process for the
    times this checker writes, by date itself for any other text."""
    if _ISO.fullmatch(text):
        try:
            return str(int(datetime.datetime.fromisoformat(text).timestamp()))
        except ValueError:
            pass
    r = procs.run(["date", "-d", text, "+%s"], capture_err=False)
    out = jqlike.subst(r.text)
    return out if r.rc == 0 else ""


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
    def __init__(self, env, opts):
        self.env = env
        self.o = opts
        self.check_fd = self.local_fd = None
        self.tmp = None
        self.status_done = False
        self.rows = []
        self.signal_code = None

    # --- signals -------------------------------------------------------------

    def traps(self):
        def handler(code):
            def h(signum, frame):
                procs.stop_all()
                raise Exit(code)
            return h
        signal.signal(signal.SIGTERM, handler(143))
        signal.signal(signal.SIGINT, handler(130))
        signal.signal(signal.SIGHUP, handler(129))

    # --- the locks -----------------------------------------------------------

    def take_locks(self):
        env, o = self.env, self.o
        self.check_fd = lock_open(os.path.join(env.state_dir, ".check.lock"))
        if o.local:
            self.local_fd = lock_open(os.path.join(env.state_dir, ".local.lock"))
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
            self.local_fd = lock_open(os.path.join(env.state_dir, ".local.lock"))
            flock(self.local_fd, 130)
            if not flock(self.check_fd):
                err("omabump-check: another check is running and will write status.json; no check ran")
                raise Exit(75)
        elif not flock(self.check_fd):
            self.local_fd = lock_open(os.path.join(env.state_dir, ".local.lock"))
            flock(self.local_fd, 130)
            if not flock(self.check_fd):
                err("omabump-check: another check is running and will write status.json; no check ran "
                    "(--wait runs one after it)")
                raise Exit(75)
            close(self.local_fd)
            self.local_fd = None

    # --- whether a check is due ----------------------------------------------

    def due(self):
        env, o = self.env, self.o
        now_s = int(time.time())
        started_at = checked_at = ""
        file_retry = failed = False
        doc = state.status_load(env.status_file)
        if doc is not None:
            started_at = jqlike.field_text(doc.get("startedAt")).split("\n", 1)[0]
            checked_at = jqlike.field_text(doc.get("checkedAt")).split("\n", 1)[0]
            file_retry = doc.get("retry") is True
            failed = state.check_failed(doc, self.settings.muted, 1 if self.with_cli else 0)
        run_s = date_epoch(started_at) if started_at else ""
        if not run_s and checked_at:
            run_s = date_epoch(checked_at)
        attempt_s, attempt_retry = "", "0"
        try:
            if os.path.getsize(env.attempt_file) > 0:
                with open(env.attempt_file, "rb") as f:
                    line = f.read().decode("utf-8", "surrogateescape")
                from .text import bash_read
                attempt_s, attempt_retry = bash_read(line, 2)
        except OSError:
            pass
        if not (re.fullmatch(r"[0-9]{1,12}", attempt_s) and re.fullmatch(r"[01]", attempt_retry)
                and int(attempt_s) <= now_s):
            attempt_s, attempt_retry = "", "0"
        last_s, retried = run_s, file_retry
        if attempt_s and (not run_s or int(attempt_s) >= int(run_s)):
            if not run_s or int(attempt_s) > int(run_s):
                failed, retried = True, False
            if attempt_retry == "1":
                retried = True
            last_s = attempt_s
        window = int(o.interval)
        if failed and not retried:
            window = min(window, RETRY_SEC)
            o.retry = True
        if state.run_recent(now_s, last_s, window):
            close(self.check_fd)
            close(self.local_fd)
            self.check_fd = self.local_fd = None
            raise Exit(NOT_DUE_EXIT)
        try:
            with open(env.attempt_file, "w") as f:
                f.write(f"{now_s} {1 if o.retry else 0}\n")
        except OSError as e:
            err(f"omabump-check: {env.attempt_file}: {e.strerror}")
            raise Exit(1)
        close(self.local_fd)
        self.local_fd = None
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
        self.take_locks()
        self.settings = load_quiet(env.shell_json, err)
        s = self.settings
        self.notify = o.notify if o.notify is not None else s.notify != "false"
        self.with_cli = o.with_cli if o.with_cli is not None else s.show_cli != "false"
        self.build_ahead = s.build_ahead == "true"
        now_s = self.due() if o.if_due else None
        sweep(env)
        if o.local:
            from .local import local_refresh
            local_refresh(self)
        self.check(now_s)

    def mkrun(self):
        self.tmp = state.mkdtemp(self.env.state_dir, ".run.")

    def cleanup(self):
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            self.tmp = None

    def check(self, now_s):
        env, o = self.env, self.o
        previous = state.status_load(env.status_file) or {"apps": []}
        notified = {}
        try:
            if os.path.getsize(env.notified_file) > 0:
                docs = jqlike.loads_all(jqlike.read_file(env.notified_file) or "")
                if len(docs) == 1 and isinstance(docs[0], dict):
                    notified = docs[0]
        except (OSError, jqlike.JqError):
            pass
        self.previous = previous
        self.notified = notified
        try:
            commit = jqlike.index(previous.get("omarchyPkgs"), "commit")
        except jqlike.JqError as e:
            # As the bash checker's jq read of it under set -e: the run
            # ends here, before it writes anything.
            text = jqlike.subst(jqlike.read_file(env.status_file) or "")
            err(f"jq: error (at <stdin>:{text.count(chr(10)) + 1}): {e}")
            raise Exit(5)
        self.pkgs_state = ""
        self.pkgs_commit = jqlike.subst(jqlike.raw(commit if jqlike.truthy(commit) else ""))
        self.pkgs_error = self.pkgs_note = self.mise_note = ""
        self.pkgs_note_parts = []
        self.pkgs_error_parts = []
        self.started = now_iso(now_s)
        self.rows = []
        self.order = []
        self.mkrun()
        self.traps()
        at = previous.get("checkedAt")
        self.previous_at = jqlike.subst(jqlike.raw(at if jqlike.truthy(at) else ""))
        self.missing_line, self.missing_parts = missing_tools()
        self.repo_missing = None
        self.clone = Clone(env, self.pins)
        self.net = Net()
        self.repo = Repo()
        self.catalog = None
        self.have_7z = lambda: shutil.which("7z") is not None

        table = apps_table(env.shipped_apps, env.user_apps, err)
        self.order = [a.get("pkg") for a in table]
        self.write_status(0)
        self.mise = Mise(env, self.net)
        if self.with_cli:
            self.mise.load(True, table)
        if self.with_cli and self.mise.inventory_error:
            self.mise_note = clean_text(self.mise.inventory_error[:200])
            for r in previous.get("apps", []):
                if r.get("source") == "mise":
                    r = {k: v for k, v in r.items() if k != "checking"}
                    r["stale"] = True
                    r["installable"] = False
                    r["error"] = self.mise_note
                    self.rows.append(r)
        self.now = int(time.time())
        self.installed = Installed(env, self.mise.ls)
        for app in table + [SELF_APP]:
            if not self.with_cli and route_section(app) == "cli":
                continue
            self.check_row(app)
        self.write_status(1)
        self.status_done = True

    # --- status.json ----------------------------------------------------------

    def write_status(self, final, why=""):
        at = now_iso() if final == 1 else self.previous_at
        ok = state.write_check(
            self.env.status_file, self.tmp, self.rows, final=final, at=at, started=self.started,
            retry=1 if self.o.retry else 0, run_error=clean_text(why), commit=self.pkgs_commit,
            pkgs_error=clean_text(self.pkgs_error), pkgs_note=clean_text(self.pkgs_note),
            mise_error=self.mise_note, previous=self.previous, order=self.order,
            pkgs_note_parts=self.pkgs_note_parts, following=bool(self.pins.follow))
        # A status that cannot be written fails the run, as under set -e;
        # the dying run's own write (2) only tries.
        if not ok and final != 2:
            raise Exit(1)
        return ok

    # --- omarchy-pkgs ----------------------------------------------------------

    def pkgs_ready(self):
        if not self.pkgs_state:
            if not self.clone.take_lock():
                self.pkgs_state = "busy"
                self.pkgs_note, self.pkgs_note_parts = PKGS_BUSY_NOTE, part("note.pkgsBusy")
            else:
                commit, errtext = self.clone.fetch()
                self.pkgs_commit = commit or ""
                if commit is not None:
                    self.pkgs_state = "ready"
                    self.clone.base = commit
                else:
                    self.pkgs_state = "failed"
                    last = tail1(errtext)
                    self.pkgs_error = f"Could not fetch omarchy-pkgs: {last}"
                    self.pkgs_error_parts = part("build.pkgsFetchFailed", last)
                self.clone.drop_lock()
        return self.pkgs_state == "ready"

    def recipe_read(self, pkg, version):
        if not self.pkgs_ready():
            if self.pkgs_state != "busy":
                return self.pkgs_error, self.pkgs_error_parts
            return "", []
        base = self.clone.base
        blocker, why = self.clone.blocker(base, pkg)
        age = None
        if blocker == "":
            age, why = self.clone.release_age(base, pkg)
        if blocker is None or (blocker == "" and age is None):
            return (f"Could not read Omarchy's {pkg} recipe: {why}", part("build.recipeUnreadable", pkg, why))
        if blocker:
            return recipe_blocker_text(blocker, pkg), recipe_blocker_parts(blocker, pkg)
        return build_hold(self.env, pkg, version, age, self.now, self.tmp)

    # --- a row ----------------------------------------------------------------

    def say(self, key, *args):
        if self.catalog is None:
            self.catalog = Catalog(self.env.i18n_dir, self.env.language_file)
        return self.catalog.say(key, *args)

    def say_parts(self, parts):
        if self.catalog is None:
            self.catalog = Catalog(self.env.i18n_dir, self.env.language_file)
        return self.catalog.say_parts(parts)

    def notice_text(self, row, kind, shown):
        if kind == "ahead":
            return self.say("notify.released", row.label, shown), self.say("notify.aheadBody")
        summary = self.say("notify.available", row.label, shown)
        if row.self_updating:
            body = self.say("notify.bodyNote", row.installed, self.say_parts(self_update_parts(row.app, row.label)))
        elif row.installable:
            body = self.say("notify.bodyOpen", row.installed)
        else:
            why = row.note if row.note_parts is None else self.say_parts(row.note_parts)
            body = self.say("notify.bodyNote", row.installed, upper_first(why))
        return summary, body

    def announce(self, row, key, version, kind, shown, update, *opts):
        v = self.notified.get(key)
        announced = jqlike.subst(jqlike.raw(v if jqlike.truthy(v) else ""))
        action = announce_action(row.source, update, row.error, row.quiet, version, announced)
        if not action:
            return
        if action == "send":
            summary, body = self.notice_text(row, kind, shown)
            r = procs.run(["notify-send", "-a", "Omabump", *opts, "--", clean_text(summary), clean_text(body)])
            if r.rc != 0:
                return
        self.notified = dict(self.notified)
        self.notified[key] = version
        if not state.save_json(self.notified, self.env.notified_file, self.tmp):
            raise Exit(1)

    def prev_fields(self, pkg):
        p = state.status_row(self.previous, pkg)

        def t(v):
            return jqlike.tostring(v if jqlike.truthy(v) else "").split("\n", 1)[0]
        vendor = p.get("vendorVersion")
        if not jqlike.truthy(vendor):
            vendor = p.get("latest") if p.get("versionFrom") == "feed" else ""
        notes = p.get("releaseNotes")
        notes_v = p.get("releaseNotesVersion")
        return {
            "latest": t(p.get("latest")), "from": t(p.get("versionFrom")), "installed": t(p.get("installed")),
            "update": p.get("updateAvailable") is True, "vendor": jqlike.tostring(vendor).split("\n", 1)[0],
            "notes": notes.split("\n", 1)[0] if isinstance(notes, str) else "",
            "notes_version": notes_v.split("\n", 1)[0] if isinstance(notes_v, str) else "",
        }

    def check_row(self, app):
        env = self.env
        pkg, source = app.get("pkg"), app.get("source")
        source = source if isinstance(source, str) else ""
        if not self.with_cli and source == "mise":
            return
        got = self.installed.of(app)
        if got is None:
            if env.pacman_busy() and route(source, "installed", "pacman"):
                prev = state.status_row(self.previous, pkg)
                if prev != {}:
                    prev = {k: v for k, v in prev.items() if k != "checking"}
                    prev["stale"] = True
                    prev["installable"] = False
                    prev["error"] = "pacman was in the middle of a transaction, so the installed version was not read"
                    self.rows.append(prev)
            return
        label = app_label(app)
        row = Row(pkg, source, app, label)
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
            row.installable, row.mise_update, row.request = m["installable"], m["mise_update"], m["request"]
            row.feed_error, row.unchecked = m["feed_error"], m["unchecked"]
        elif kind == "vendor-pkg":
            if shutil.which("sudo") is None or shutil.which("curl") is None:
                row.note = "Missing: sudo or curl; sudo pacman -S --needed base-devel curl"
                row.note_parts = parts_cat(part("note.missingSudoCurl"), part("note.installWith", "base-devel curl"))
            elif not per_arch(app.get("vendorPkg"), self.net.arch).startswith("https://"):
                row.note = f"No https vendor package for {self.net.arch}"
                row.note_parts = part("note.noVendorPkg", self.net.arch)
            elif not checksum_declared(app):
                row.note, row.note_parts = "No published checksum for the vendor package", part("note.noChecksum")
            else:
                row.installable = True
        elif kind == "repo":
            self.repo_route_base(row)
        elif kind == "self":
            if self.self_git_managed():
                row.installable = True
            else:
                row.note, row.note_parts = "Local checkout, update it with git", part("note.localCheckout")
        elif kind == "indicator":
            row.note, row.note_parts = "No supported install path", part("note.noInstallPath")
            if procs.run(["pacman", "-Qqn", "--", row.installed_name], capture_err=False).rc == 0:
                row.omarchy_update = True
                row.note, row.note_parts = "Updates with omarchy update", part("note.omarchyUpdate")
            elif self.feed_type(app) == "aur-rpc":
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

        if route(source, "newest", "feed") or (route(source, "newest", "repo") and has_feed(app)):
            try:
                row.latest = feed_version(app, self.net, tag_out)
                row.from_ = "feed"
                feed_read = True
            except FeedError as e:
                row.latest = ""
                row.feed_error = str(e)
        if row.feed_error:
            row.latest, row.from_, row.stale = p["latest"], p["from"], True
            if route(source, "newest", "mise") and p["installed"] == row.installed:
                row.mise_update = p["update"]

        if not row.self_updating and route(source, "newest", "repo"):
            row.vendor_version = row.latest if not row.feed_error else p["vendor"]
            if not self.repo.state:
                self.repo.load(self.net, self.tmp, self.net.arch)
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
            may_build = build_allowed(app)
            recipe_why, recipe_parts = "", []
            if (self.build_ahead and may_build and not row.blocked and not self.missing_line
                    and vendor_ahead(row.installed, row.repo_version, row.vendor_version, row.repo_failed)):
                recipe_why, recipe_parts = self.recipe_read(pkg, row.vendor_version)
            build_why(row, may_build, row.blocked, self.missing_line, recipe_why, self.missing_parts, recipe_parts)

        row_derive(row, self.settings, self.have_7z, self.repo.error)

        if row.update and row.from_ == "feed" and row.latest:
            tag = prev = ""
            if feed_read and tag_out and tag_out[0]:
                tag = jqlike.subst((tag_out[0] + "\n").encode("utf-8", "surrogateescape")[:256]
                                   .decode("utf-8", "surrogateescape"))
            if not feed_read and p["notes_version"] == row.latest:
                prev = p["notes"]
            found = release_notes_url(app, row.latest, tag, prev)
            if found:
                row.release_notes, row.release_notes_version = found[1], row.latest
                row.release_notes_changelog = found[0] == "changelog"

        lines = [x for x in (row.route_error + "\n" + row.feed_error).split("\n") if x]
        row.error = clean_text(";".join(lines).replace(";", "; "))[:240]

        if self.notify and not row.held:
            shown, version, announces = row.latest, row.latest, True
            if route(source, "newest", "repo") and not row.self_updating:
                announces, version = row.repo_new, row.repo_version
                if row.ahead:
                    shown = row.repo_version
            if announces:
                self.announce(row, pkg, version, "update", shown, row.update)
        if self.notify and self.build_ahead and row.buildable and not row.repo_new:
            self.announce(row, f"ahead:{pkg}", row.vendor_version, "ahead", row.vendor_version, True, "-u", "low")

        self.rows.append(row_json(row))
        self.write_status(0)

    def feed_type(self, app):
        """`jq -r '.feed.type // ""'` of the entry: a feed that is no
        object fails the read, and jq says so on stderr."""
        try:
            ftype = jqlike.index(app.get("feed"), "type")
        except jqlike.JqError as e:
            err(f"jq: error (at <stdin>:1): {e}")
            return ""
        return jqlike.subst(jqlike.raw(ftype)) if jqlike.truthy(ftype) else ""

    def repo_route_base(self, row):
        if self.repo_missing is None:
            self.repo_missing = repo_missing()
        row.note, row.note_parts = self.repo_missing
        row.installable = not row.note

    def self_git_managed(self):
        d = os.path.join(self.env.plugins_dir, "io.github.vladkarok.omabump")
        if os.path.islink(d) or not os.path.isdir(os.path.join(d, ".git")):
            return False
        return os.path.realpath(d) == os.path.realpath(self.env.plugin_dir)


def checksum_declared(app):
    c = app.get("checksum")
    return (isinstance(c, str) and c == "feed") or (isinstance(c, dict) and "url" in c)


def main(argv):
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    env = Env()
    pins = load_pins(env.shipped_pins, env.user_pins, err)
    opts = parse(argv)
    if opts is None:
        err(USAGE)
        return 2
    c = Checker(env, opts)
    c.pins = pins
    rc = 0
    try:
        try:
            c.run()
        except Exit as e:
            rc = e.code
        except Exception:
            traceback.print_exc()
            rc = 1
        # The run's code is set: a second signal while it winds up does not
        # change it (bash's EXIT trap).
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        if c.tmp is not None and not c.status_done and not opts.local:
            # The run dies half way: the EXIT trap's write.
            try:
                c.write_status(2, f"The check stopped early (exit {rc})")
            except Exception:
                pass
    finally:
        c.cleanup()
        close(c.check_fd)
        close(c.local_fd)
    return rc
