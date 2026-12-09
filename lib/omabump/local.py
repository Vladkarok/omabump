"""omabump-check --local: read the installed versions again and nothing
else, without the network, and derive each row again from what the last
check stored."""

import shutil

from . import procs, state
from .apps import SELF_APP, apps_table, route
from .i18n import NOT_CHECKED
from .installed import Installed
from .mise import Mise
from .tools import missing_tools, repo_missing
from .rules import (Row, apply_blocked, build_why, repo_derive, row_json, row_past, row_newer, row_quiet,
                    row_switchable, self_updating_row, skip_ended, update_blocked)
from .text import clean_text

# Its exits: a check is needed to read what changed; no status.json of a
# finished check of this release to start from; pacman is running.
FULL_CHECK_EXIT, NO_STATUS_EXIT, PACMAN_BUSY_EXIT = 80, 81, 82


def _parts(v):
    return v if isinstance(v, list) else []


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
        lr = LocalRows(settings)
        changes = {}
        need_full = False
        for app in table + [SELF_APP]:
            if not with_cli and app.section == "cli":
                continue
            pkg, source = app.pkg, app.source
            if source == "mise" and not (with_cli and not mise.inventory_error):
                continue
            got = installed.of(app)
            if got is None:
                changes[pkg] = None
                continue
            name, inst = clean_text(got[0]), clean_text(got[1])
            row, why = lr.row(app, pkg, source, previous.row(pkg), name, inst)
            if row is not None:
                changes[pkg] = {**row, "skipEnded": skip_ended(settings, row)}
            if why:
                err(f"omabump-check: {why}; a full check is needed")
                need_full = True
        if env.pacman_busy():
            return busy()
        if not state.write_local(env.status_file, tmp, previous, table, changes, at):
            return 1
        return FULL_CHECK_EXIT if need_full else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class LocalRows:
    def __init__(self, settings):
        self.settings = settings
        self._missing = None
        self._repo_missing = None

    def missing(self):
        if self._missing is None:
            self._missing = missing_tools()
        return self._missing

    def row(self, app, pkg, source, prev, name, installed):
        """(row or None, why)."""
        have_7z = (lambda: shutil.which("7z") is not None)
        settings = self.settings
        self_ = name.startswith("~/")
        label = app.label
        if prev == {}:
            r = Row(pkg, source, app, label)
            r.installed_name, r.installed = name, installed
            r.self_updating = self_
            r.unchecked = r.unread = True
            r.note, r.note_parts = "Not checked yet", NOT_CHECKED
            row_quiet(r, settings, False, "", installed)
            r.blocked = update_blocked(app, self_)
            why = f"{pkg}{' ' + installed if installed else ''} is installed since the last check"
            return row_json(r), why

        p_source = state.row_text(prev, "source")
        p_name = state.row_text(prev, "installedName")
        p_installed = state.row_text(prev, "installed")
        p_latest = state.row_text(prev, "latest")
        p_from = state.row_text(prev, "versionFrom")
        p_installable = prev.get("installable") is True
        p_unchecked = prev.get("unchecked") is True
        p_self = prev.get("selfUpdating") is True
        p_unread = prev.get("unread") is True
        p_repo = state.row_text(prev, "repoVersion")
        p_vendor = state.row_vendor(prev)
        p_note = state.row_text(prev, "note")
        p_ahead = prev.get("ahead") is True
        p_build_note = state.row_text(prev, "buildNote")
        p_build_from = state.row_text(prev, "buildNoteFrom")
        p_note_parts = _parts(prev.get("noteParts"))
        p_build_note_parts = _parts(prev.get("buildNoteParts"))
        p_repo_failed = prev.get("repoFailed") is True

        if p_source != source:
            return None, f"{pkg} has another source in the app table"
        if name == p_name and installed == p_installed:
            return None, ""

        if self_ != p_self:
            blocked = update_blocked(app, self_)
            row = dict(prev)
            row.update({"installedName": name, "installed": installed, "selfUpdating": self_,
                        "updateAvailable": False, "installable": False, "switchable": False, "held": False,
                        "skipped": False, "unchecked": True, "note": "Not checked yet", "noteParts": NOT_CHECKED,
                        "omarchyUpdate": False, "blocked": blocked != "", "holdClause": "", "unread": True,
                        "ahead": False, "buildable": False, "buildNote": "", "buildNoteFrom": "",
                        "buildNoteParts": []})
            return row, f"{pkg} is installed as {name} now"

        if self_:
            if p_unread:
                row = dict(prev)
                row.update({"installedName": name, "installed": installed})
                return row, f"{pkg}{' ' + installed if installed else ''} is not checked yet"
            r = Row(pkg, source, app, label)
            self_updating_row(r, have_7z, name, installed, p_latest)
            why = ""
            if not r.unchecked and p_latest and row_past(installed, p_latest, ""):
                r.update, r.unchecked, r.unread = False, True, True
                r.note, r.note_parts = "Not checked yet", NOT_CHECKED
                why = f"{pkg} {installed} is past the last known {p_latest}"
            row = dict(prev)
            row.update({"installedName": name, "installed": installed, "updateAvailable": r.update,
                        "unchecked": r.unchecked, "note": clean_text(r.note), "noteParts": r.note_parts,
                        "unread": r.unread})
            if not r.update:
                row["skipped"] = False
            if name != p_name:
                why = f"{pkg} is installed as {name} now"
            return row, why

        if route(source).newest == "mise":
            row = dict(prev)
            if name == p_name and p_latest and installed == p_latest:
                row.update({"installed": installed, "updateAvailable": False, "skipped": False})
                return row, f"{pkg} reached {installed}"
            row.update({"installedName": name, "installed": installed, "updateAvailable": False, "skipped": False,
                        "installable": False, "unchecked": True, "note": "Not checked yet",
                        "noteParts": NOT_CHECKED, "unread": True})
            if name != p_name:
                row.update({"latest": "", "versionFrom": ""})
            return row, f"{pkg} is {name} {installed} now"

        if route(source).newest == "repo":
            r = Row(pkg, source, app, label)
            r.installed_name, r.installed = name, installed
            r.repo_failed = p_repo_failed
            r.repo_version, r.vendor_version = p_repo, p_vendor
            r.blocked = update_blocked(app, False)
            if self._repo_missing is None:
                self._repo_missing = repo_missing()
            r.note, r.note_parts = self._repo_missing
            r.installable = not r.note
            apply_blocked(r)
            if not r.repo_version:
                r.installable = False
                r.note, r.note_parts = p_note, p_note_parts
            recipe_why, recipe_parts = "", []
            if p_build_from == "recipe":
                recipe_why, recipe_parts = p_build_note, p_build_note_parts
            line, parts = self.missing()
            build_why(r, app.build_allowed, r.blocked, line, recipe_why, parts, recipe_parts)
            repo_derive(r, "")
            switchable = row_switchable(source, name, pkg, r.route_ok, r.update, r.installable, r.repo_version,
                                        installed)
            past = bool(r.latest) and row_past(installed, r.latest, r.from_)
            row = dict(prev)
            row.update({"installedName": name, "installed": installed, "updateAvailable": r.update, "held": r.held,
                        "installable": r.installable, "switchable": switchable, "note": clean_text(r.note),
                        "noteParts": r.note_parts, "holdClause": r.hold_clause, "latest": r.latest,
                        "versionFrom": r.from_, "ahead": r.ahead, "buildable": r.buildable,
                        "buildNote": clean_text(r.build_note), "buildNoteFrom": r.build_note_from,
                        "buildNoteParts": r.build_note_parts})
            if not r.update:
                row["skipped"] = False
            if past:
                row.update({"updateAvailable": False, "switchable": False, "skipped": False, "ahead": False,
                            "buildable": False, "unchecked": True, "note": "Not checked yet",
                            "noteParts": NOT_CHECKED, "unread": True})
            why = ""
            if past:
                why = f"{pkg} {installed} is past the last known {p_latest}"
            elif name != p_name:
                why = f"{pkg} is installed as {name} now"
            elif p_unchecked:
                why = f"{pkg} {installed} is not checked yet"
            elif r.ahead and not p_ahead:
                why = f"{pkg} {installed} is behind the vendor's {r.vendor_version} again"
            return row, why

        update = bool(p_latest) and row_newer(p_latest, installed, p_from)
        installable = p_installable
        switchable = row_switchable(source, name, pkg, installable, update, installable, p_latest, installed)
        past = bool(p_latest) and row_past(installed, p_latest, p_from)
        row = dict(prev)
        row.update({"installedName": name, "installed": installed, "updateAvailable": update,
                    "switchable": switchable})
        if not update:
            row["skipped"] = False
        if past:
            row.update({"updateAvailable": False, "switchable": False, "skipped": False, "unchecked": True,
                        "note": "Not checked yet", "noteParts": NOT_CHECKED, "unread": True})
        why = ""
        if past:
            why = f"{pkg} {installed} is past the last known {p_latest}"
        elif name != p_name:
            why = f"{pkg} is installed as {name} now"
        elif p_unchecked:
            why = f"{pkg} {installed} is not checked yet"
        return row, why
