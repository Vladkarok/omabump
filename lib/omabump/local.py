"""omabump-check --local: read the installed versions again and nothing
else, without the network (local_refresh and local_row in
bin/omabump-check)."""

import os
import time

from . import jqlike, state
from .apps import SELF_APP, app_label, apps_table, build_allowed, route, route_section
from .i18n import NOT_CHECKED, parts_cat
from .installed import Installed
from .mise import Mise
from .pkgs import missing_tools, repo_missing
from .rules import (Row, apply_blocked, build_why, repo_derive, row_json, row_past, row_newer, row_quiet,
                    row_switchable, self_row, skip_ended, update_blocked)
from .text import clean_text


def _t(v):
    """A field as the bash reads it back: `.x // "" | tostring`, its first
    line."""
    return jqlike.tostring(v if jqlike.truthy(v) else "").split("\n", 1)[0]


def _parts(v):
    return v if isinstance(v, list) else None


def local_refresh(c):
    from .check import Exit, err, now_iso
    env = c.env

    def busy():
        err(f"omabump-check: pacman is running ({env.pacman_lock}); nothing changed, a later try reads the "
            "installed versions")
        raise Exit(82)
    if env.pacman_busy():
        busy()
    previous = state.status_load(env.status_file, finished=True)
    if previous is None:
        err("omabump-check: no status.json of a finished check to start from; a full check is needed")
        raise Exit(81)
    c.mkrun()
    c.traps()
    at = now_iso()
    table = apps_table(env.shipped_apps, env.user_apps, err)
    mise = Mise(env, None)
    if c.with_cli:
        mise.timeout, mise.offline = 30, True
        mise.load(False, table)
        if mise.inventory_error:
            err(f"omabump-check: {mise.inventory_error}; the mise rows stay as they were")
    if env.pacman_busy():
        busy()
    installed = Installed(env, mise.ls)
    lr = LocalRows(c)
    changes = []
    need_full = False
    for app in table + [SELF_APP]:
        if not c.with_cli and route_section(app) == "cli":
            continue
        pkg, source = app.get("pkg"), app.get("source")
        if source == "mise" and not (c.with_cli and not mise.inventory_error):
            continue
        got = installed.of(app)
        if got is None:
            changes.append({"pkg": pkg, "_drop": True})
            continue
        prev = state.status_row(previous, pkg)
        name, inst = clean_text(got[0]), clean_text(got[1])
        row, why = lr.row(app, pkg, source if isinstance(source, str) else "", prev, name, inst)
        if row is not None:
            row = dict(row)
            row["skipEnded"] = skip_ended(c.settings, row)
            changes.append(row)
        if why:
            err(f"omabump-check: {why}; a full check is needed")
            need_full = True
    if env.pacman_busy():
        busy()
    if not state.write_local(env.status_file, c.tmp, previous, table, changes, at):
        raise Exit(1)
    raise Exit(80 if need_full else 0)


class LocalRows:
    def __init__(self, c):
        self.c = c
        self._missing = None
        self._repo_missing = None
        self.have_7z = c.have_7z if hasattr(c, "have_7z") else None

    def missing(self):
        if self._missing is None:
            self._missing = missing_tools()
        return self._missing

    def row(self, app, pkg, source, prev, name, installed):
        """(row or None, why)."""
        import shutil
        have_7z = (lambda: shutil.which("7z") is not None)
        settings = self.c.settings
        self_ = name.startswith("~/")
        label = app_label(app)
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

        p_source = _t(prev.get("source"))
        p_name = _t(prev.get("installedName"))
        p_installed = _t(prev.get("installed"))
        p_latest = _t(prev.get("latest"))
        p_from = _t(prev.get("versionFrom"))
        p_installable = prev.get("installable") is True
        p_unchecked = prev.get("unchecked") is True
        p_self = prev.get("selfUpdating") is True
        p_unread = state.row_unread(prev)
        p_repo = _t(prev.get("repoVersion"))
        vendor = prev.get("vendorVersion")
        if not jqlike.truthy(vendor):
            vendor = prev.get("latest") if prev.get("versionFrom") == "feed" else ""
        p_vendor = jqlike.tostring(vendor).split("\n", 1)[0]
        p_vendor_known = "vendorVersion" in prev or prev.get("versionFrom") != "repo"
        p_note = _t(prev.get("note"))
        p_ahead = prev.get("ahead") is True
        p_build_note = _t(prev.get("buildNote"))
        p_build_from = _t(prev.get("buildNoteFrom"))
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
            self_row(r, have_7z, name, installed, p_latest)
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

        if route(source, "newest", "mise"):
            row = dict(prev)
            if name == p_name and p_latest and installed == p_latest:
                row.update({"installed": installed, "updateAvailable": False, "skipped": False})
                return row, f"{pkg} reached {installed}"
            row.update({"installedName": name, "installed": installed, "updateAvailable": False, "skipped": False,
                        "installable": False, "unchecked": True, "note": "Not checked yet",
                        "noteParts": NOT_CHECKED, "unread": True})
            if name != p_name:
                row.update({"latest": "", "versionFrom": "", "request": ""})
            return row, f"{pkg} is {name} {installed} now"

        if route(source, "newest", "repo"):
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
            build_why(r, build_allowed(app), r.blocked, line, recipe_why, parts, recipe_parts)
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
            elif not p_vendor_known and not r.update:
                why = (f"{pkg} reached {p_latest}, the newest Omarchy's repo had; the vendor's newest is not "
                       "known here")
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
