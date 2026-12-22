"""omabump-check --local: read the installed versions again and nothing
else, without the network, and derive each row again as a check would,
from what the last check read (Kept).

A row whose installed version changed is derived again (row.derive);
one that the last check's facts cannot speak for reads "Not checked yet"
(row.not_checked). Either way, when only a check can tell what the row is
now (it is new, past the newest version the last check knew, ahead of the
repo again, installed under another name, ...), the refresh says why and
exits FULL_CHECK_EXIT, and the panel starts a check."""

import os
import shutil

from . import procs, repo, state
from .apps import SELF_APP, apps_table, route
from .installed import Installed
from .mise import Mise
from .row import Here, MiseNewest, Newest, RepoReading, Stored, derive, feed_failed_error, not_checked
from .rules import row_past, update_blocked
from .text import clean_text

# Its exits: a check is needed to read what changed; no status.json of a
# finished check of this release to start from; pacman is running.
FULL_CHECK_EXIT, NO_STATUS_EXIT, PACMAN_BUSY_EXIT = 80, 81, 82


def refresh(env, settings, with_cli, err):
    """The local refresh, under the check's and the local refresh's locks:
    its exit code. Each line it has to say goes to err."""
    def busy():
        err(f"omabump-check: pacman is running ({env.pacman_lock}); nothing changed, a later try reads the "
            "installed versions")
        return PACMAN_BUSY_EXIT
    if env.pacman_busy():
        return busy()
    previous = state.status_load(env.status_file, finished=True, current=True)
    if previous is None:
        err("omabump-check: no status.json of a finished check to start from; a full check is needed")
        return NO_STATUS_EXIT
    tmp = state.mkdtemp(env.state_dir, ".run.")
    try:
        procs.stop_on_signals()
        at = state.now_iso()
        table = apps_table(env.shipped_apps, env.user_apps, err)
        mise = Mise(env, None)
        if with_cli:
            mise.timeout, mise.offline = 30, True
            mise.load(False, table)
            if mise.inventory_error:
                err(f"omabump-check: {mise.inventory_error}; the mise rows stay as they were")
        if env.pacman_busy():
            return busy()
        installed = Installed(env, mise.ls)
        readings = Kept(Here(env, os.uname().machine))
        changes = {}
        need_full = False
        for app in table + [SELF_APP]:
            if not with_cli and app.section == "cli":
                continue
            if route(app.source).installed == "mise" and mise.inventory_error:
                continue
            got = installed.of(app)
            if installed.pacman_error:
                err(f"omabump-check: {installed.pacman_error}; nothing changed")
                return 1
            if got is None:
                changes[app.pkg] = None
                continue
            got = (clean_text(got[0]), clean_text(got[1]))
            row, why = refreshed(app, got, previous.row(app.pkg), readings, settings)
            if row is not None:
                changes[app.pkg] = row
            if why:
                err(f"omabump-check: {why}; a full check is needed")
                need_full = True
        if env.pacman_busy() or installed.saw_busy:
            return busy()
        if not state.write_local(env.status_file, tmp, previous, table, changes, at):
            return 1
        return FULL_CHECK_EXIT if need_full else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def refreshed(app, got, stored_row, readings, settings):
    """(the row as status.json holds it, or None to keep the stored one;
    why a full check is needed, "" when none is) for app installed as got
    ((installed name, version)), where stored_row is the last check's row
    ({} for none)."""
    pkg = app.pkg
    name, installed = got
    stored = Stored.read(stored_row)
    if not stored_row:
        row = derive(app, got, stored, readings, settings)
        not_checked(row, settings)
        return row.to_json(), f"{pkg}{' ' + installed if installed else ''} is installed since the last check"
    if stored.source != app.source:
        return None, f"{pkg} has another source in the app table"
    if name == stored.installed_name and installed == stored.installed:
        r = route(app.source)
        blocked = bool(update_blocked(app, name.startswith("~/")))
        rb = (readings.here.rollback_version(name, installed, app.companions)
              if (r.packaged and not name.startswith("~/") and not blocked and name and installed) else "")
        if rb == stored.rollback_version:
            return None, ""
        updated = dict(stored_row)
        updated["rollbackVersion"] = rb
        return updated, ""
    row = derive(app, got, stored, readings, settings)
    moved = name != stored.installed_name
    if row.self_updating != stored.self_updating:
        why = f"{pkg} is installed as {name} now"
    elif route(app.source).newest == "mise":
        if not moved and stored.latest and installed == stored.latest:
            return row.to_json(), f"{pkg} reached {installed}"
        why = f"{pkg} is {name} {installed} now"
    elif stored.unread:
        why = f"{pkg}{' ' + installed if installed else ''} is not checked yet"
    elif row.latest and not row.unchecked and row_past(row.installed, row.latest, row.from_):
        why = f"{pkg} {installed} is past the last known {stored.latest}"
    else:
        why = ""
        if moved:
            why = f"{pkg} is installed as {name} now"
        elif stored.unchecked and not row.self_updating:
            why = f"{pkg} {installed} is not checked yet"
        elif row.ahead and not stored.ahead:
            why = f"{pkg} {installed} is behind the vendor's {row.vendor_version} again"
        return row.to_json(), why
    not_checked(row, settings)
    return row.to_json(), why


class Kept:
    """The readings a local refresh makes (row.Readings): what the last
    check read from the network, as its stored row says, and the machine's
    own answers (here) read again. A mise tool's newest version is known
    only while the tool is at it. Nothing is read again, so the row stays
    as stale as it was, with the error it had."""
    repo_error = ""

    def __init__(self, here):
        self.here = here

    def mise(self, row, stored):
        as_it_was = dict(stale=stored.stale, feed_error=stored.error)
        same = row.installed_name == stored.installed_name
        if same and stored.latest and row.installed == stored.latest:
            # At the version the last check offered: current.
            return MiseNewest(row.installed, "mise", route_ok=True, **as_it_was)
        if same:
            return MiseNewest(stored.latest, stored.version_from, unchecked=True, **as_it_was)
        return MiseNewest(unchecked=True, **as_it_was)

    def newest(self, row, stored):
        return Newest(stored.latest, stored.version_from, stored.stale, stored.error)

    def repo(self, row, stored):
        why = []
        if not stored.repo_version and not stored.repo_failed:
            why = repo.why_again(stored.note_parts, row.pkg)
        # A feed the repo answered for left its error in the note.
        error = stored.error or (feed_failed_error(stored.note_parts) if stored.repo_version else "")
        return RepoReading(stored.vendor, stored.repo_version, stored.repo_failed, why, stored.stale, error)

    def recipe(self, row, stored):
        if stored.build_note_from == "recipe":
            return stored.build_note_parts
        return []
