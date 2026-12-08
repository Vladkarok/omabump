"""The rules that turn what a route read into a row (the rows section of
omabump-common): row_derive, repo_derive, self_row, row_quiet and the
skip rules, announce_action, and row_json, the one place a whole row is
built."""

from . import jqlike
from .apps import ROUTES, route, self_update_text, string_versions
from .i18n import part, parts_cat
from .text import clean_text, full_version_ok, upstream_part, version_ok
from .vercmp import newer


class Row:
    """One row's facts, the bash checker's row variables."""

    def __init__(self, pkg, source, app, label):
        self.pkg, self.source, self.app, self.label = pkg, source, app, label
        self.installed_name = self.installed = ""
        self.latest = self.from_ = ""
        self.update = self.installable = self.stale = self.switchable = False
        self.skipped = self.unchecked = self.held = self.omarchy_update = False
        self.self_updating = self.unread = self.ahead = self.buildable = self.repo_failed = False
        self.muted = self.quiet = False
        self.error = self.note = self.skip_end = self.blocked = self.hold_clause = ""
        self.note_parts = []
        self.repo_version = self.vendor_version = ""
        self.build_note = self.build_note_from = ""
        self.build_note_parts = []
        self.release_notes = self.release_notes_version = ""
        self.release_notes_changelog = False
        self.mise_update = False
        self.request = self.feed_error = self.route_error = ""
        self.repo_new = False
        self.route_ok = False
        self.repo_why = ""
        self.repo_why_parts = []
        self.build_reason = self.build_from = ""
        self.build_reason_parts = []


def row_have(installed, frm):
    return upstream_part(installed) if frm == "feed" else installed


def row_newer(latest, installed, frm):
    return newer(latest, row_have(installed, frm))


def row_past(installed, latest, frm):
    return newer(row_have(installed, frm), latest)


def update_blocked(app, self_updating):
    """updateBlocked's reason, "" when Update is not off."""
    v = app.get("updateBlocked")
    why = jqlike.subst(jqlike.raw(v if jqlike.truthy(v) else ""))
    if self_updating or not why:
        return ""
    return why


def apply_blocked(row):
    if not row.blocked:
        return
    row.installable = False
    row.note = f"Update off: {row.blocked}" + (f"; {row.note}" if row.note else "")
    row.note_parts = parts_cat(part("note.updateOff", row.blocked), row.note_parts)


def switch_target_ok(installed, target):
    return target != "" and not newer(installed, target)


def row_switchable(source, name, pkg, route_ok, update, installable, target, installed):
    return (route(source, "switch", "yes") and name != pkg and route_ok
            and not (update and installable) and switch_target_ok(installed, target))


def vendor_ahead(installed, repo_version, vendor_version, repo_failed=False):
    return (not repo_failed and vendor_version != "" and newer(vendor_version, upstream_part(installed))
            and (repo_version == "" or newer(vendor_version, upstream_part(repo_version))))


def self_update_parts(app, label):
    t = app.get("selfUpdate")
    t = t if isinstance(t, str) else ""
    return part("note.updatesItself", t) if t else part("note.updatesItselfOpen", label)


def self_row(row, have_7z, name, have, latest):
    """Sets update, unchecked, note and note_parts of a copy that updates
    itself."""
    app, label = row.app, row.label
    why = why_key = ""
    row.update = row.unchecked = False
    npm = app.get("npmPackage")
    npm = npm if isinstance(npm, str) else ""
    if have == "":
        row.unchecked = True
        if name == npm:
            why, why_key = "Version unknown: its package.json names none", "note.versionUnknownNpm"
        elif have_7z():
            why, why_key = "Version unknown: 7z could not read it from the AppImage", "note.versionUnknown7z"
        else:
            why, why_key = ("Version unknown: install 7zip to read it (sudo pacman -S --needed 7zip)",
                            "note.versionUnknownNo7z")
    elif not ("0" <= have[0] <= "9"):
        row.unchecked = True
        why, why_key = "Not a release number, not compared with the feed's", "note.notRelease"
    elif not version_ok(have):
        row.unchecked = True
        why, why_key = "Pre-release build, not compared with the feed's stable releases", "note.preRelease"
    elif latest and newer(latest, have):
        row.update = True
    row.note = (f"{why}; " if why else "") + f"Updates itself: {self_update_text(app, label)}"
    row.note_parts = parts_cat(part(why_key) if why_key else "", self_update_parts(app, label))


def build_why(row, may_build, blocked, missing_line, recipe_why, missing_parts, recipe_why_parts):
    row.build_reason, row.build_from, row.build_reason_parts = "", "", []
    if not may_build:
        row.build_from, row.build_reason, row.build_reason_parts = "entry", "Not in Omarchy's repo yet", \
            part("note.notInRepo")
    elif blocked:
        row.build_from, row.build_reason, row.build_reason_parts = "off", f"Update off: {blocked}", \
            part("note.updateOff", blocked)
    elif missing_line:
        row.build_from, row.build_reason = "tools", missing_line
        row.build_reason_parts = _bash_parts(missing_parts)
    elif recipe_why:
        row.build_from, row.build_reason = "recipe", recipe_why
        row.build_reason_parts = _bash_parts(recipe_why_parts)


def _bash_parts(p):
    """${x:-null} of a parts value: "" stands for unset."""
    return None if p == "" else p


def repo_derive(row, repo_error):
    row.repo_new = row.ahead = row.buildable = row.held = False
    row.build_note = row.build_note_from = row.hold_clause = ""
    row.build_note_parts = []
    row.route_ok = row.installable
    repo_up = upstream_part(row.repo_version) if row.repo_version else ""
    installed, repo_version, vendor_version = row.installed, row.repo_version, row.vendor_version
    if repo_version and newer(repo_version, installed):
        row.repo_new = True
    if vendor_ahead(installed, repo_version, vendor_version, row.repo_failed):
        row.ahead = True
    if row.ahead:
        row.latest, row.from_ = vendor_version, "feed"
    elif row.repo_new:
        if vendor_version == repo_up and newer(vendor_version, upstream_part(installed)):
            row.latest, row.from_ = vendor_version, "feed"
        else:
            row.latest, row.from_ = repo_version, "repo"
    elif vendor_version and (not repo_version or not newer(repo_up, vendor_version)):
        row.latest, row.from_ = vendor_version, "feed"
    elif repo_version:
        row.latest, row.from_ = repo_version, "repo"
    else:
        row.latest, row.from_ = "", ""
    row.update = row.repo_new or row.ahead
    if row.repo_failed and vendor_ahead(installed, "", vendor_version):
        row.update = True
    if not row.repo_new:
        row.installable = False
    if row.feed_error and repo_version:
        row.feed_error = ""
        if not row.ahead:
            row.stale = False
    if row.ahead:
        if not row.build_reason:
            row.buildable = True
        else:
            row.build_note, row.build_note_from = row.build_reason, row.build_from
            row.build_note_parts = row.build_reason_parts
    if row.ahead and not row.repo_new and row.route_ok and repo_version:
        row.held = True
        row.hold_clause = "Not in Omarchy's repo yet"
        row.note = row.hold_clause + (f"; {row.note}" if row.note else "")
        row.note_parts = parts_cat(part("note.notInRepo"), row.note_parts)
    if not repo_version and row.repo_why:
        row.note = (f"{row.note}; " if row.note else "") + row.repo_why
        row.note_parts = parts_cat(row.note_parts, _bash_parts(row.repo_why_parts))
    if row.repo_failed and (row.update or row.feed_error or not vendor_version):
        row.route_error = repo_error


# --- the settings' mute and skip ----------------------------------------------


def skip_beside(latest, skip):
    if full_version_ok(skip) and not full_version_ok(latest):
        return upstream_part(skip)
    return skip


def row_skipped(source, update, latest, skip):
    if not (update and skip and latest):
        return False
    if string_versions(source):
        return latest == skip
    return not newer(latest, skip_beside(latest, skip))


def skip_over(source, update, latest, skip, installed):
    have = installed
    if not (skip and latest):
        return False
    if not full_version_ok(skip):
        have = upstream_part(installed)
    if string_versions(source):
        return not row_skipped(source, update, latest, skip)
    return newer(latest, skip_beside(latest, skip)) or not newer(skip, have)


def row_quiet(row, settings, update, latest, installed):
    row.muted = row.pkg in settings.muted
    skip = settings.skipped.get(row.pkg, "")
    row.skipped = row_skipped(row.source, update, latest, skip)
    row.skip_end = skip if skip_over(row.source, update, latest, skip, installed) else ""
    row.quiet = row.muted or row.skipped


def skip_ended(settings, prow):
    """skipEnded of a row given as status.json holds it."""
    pkg = jqlike.tostring(prow.get("pkg"))
    source = _text(prow.get("source"))
    update = prow.get("updateAvailable") is True
    latest = _text(prow.get("latest"))
    installed = _text(prow.get("installed"))
    r = Row(pkg, source, {}, "")
    row_quiet(r, settings, update, latest, installed)
    return r.skip_end


def _text(v):
    """`.x // "" | tostring` as bash reads it back from one line."""
    v = v if jqlike.truthy(v) else ""
    return jqlike.tostring(v)


def announce_action(source, update, error, quiet, latest, announced):
    if not (update and not error):
        return ""
    if announced:
        if string_versions(source):
            if latest == announced:
                return ""
        elif not newer(latest, announced):
            return ""
    return "record" if quiet else "send"


def row_derive(row, settings, have_7z, repo_error):
    row.update = row.mise_update
    row.repo_new = row.ahead = row.buildable = False
    row.build_note = row.build_note_from = row.hold_clause = ""
    row.build_note_parts = []
    row.route_ok = row.installable
    if row.self_updating:
        self_row(row, have_7z, row.installed_name, row.installed, row.latest)
    elif route(row.source, "newest", "repo"):
        repo_derive(row, repo_error)
    elif row.latest and not route(row.source, "newest", "mise"):
        if row_newer(row.latest, row.installed, row.from_):
            row.update = True
    target = row.repo_version if route(row.source, "newest", "repo") else row.latest
    row.switchable = (row_switchable(row.source, row.installed_name, row.pkg, row.route_ok, row.update,
                                     row.installable, target, row.installed) and not row.self_updating)
    row_quiet(row, settings, row.update, row.latest, row.installed)


def row_json(row):
    notes, notes_version, changelog = row.release_notes, row.release_notes_version, row.release_notes_changelog
    if not (notes and notes_version):
        notes = notes_version = ""
    if not (notes and changelog):
        changelog = False
    app = row.app
    section = app.get("section")
    if section not in ("desktop", "cli"):
        r = ROUTES.get(row.source)
        section = r[4] if r else "desktop"

    def icon(key):
        v = app.get(key)
        return jqlike.tostring(v if jqlike.truthy(v) else "")
    return {
        "pkg": row.pkg, "label": clean_text(row.label), "source": row.source,
        "installedName": clean_text(row.installed_name), "installed": clean_text(row.installed),
        "latest": clean_text(row.latest), "versionFrom": row.from_,
        "updateAvailable": row.update, "installable": row.installable, "error": clean_text(row.error),
        "note": clean_text(row.note), "stale": row.stale, "switchable": row.switchable,
        "skipped": row.skipped, "skipEnded": row.skip_end, "unchecked": row.unchecked,
        "held": row.held, "omarchyUpdate": row.omarchy_update, "blocked": row.blocked != "",
        "selfUpdating": row.self_updating, "icon": icon("icon"), "iconLight": icon("iconLight"),
        "holdClause": clean_text(row.hold_clause), "unread": row.unread,
        "section": section, "switchRoute": route(row.source, "switch", "yes"),
        "repoVersion": clean_text(row.repo_version), "vendorVersion": clean_text(row.vendor_version),
        "ahead": row.ahead, "buildable": row.buildable, "buildNote": clean_text(row.build_note),
        "buildNoteFrom": row.build_note_from, "noteParts": row.note_parts,
        "buildNoteParts": row.build_note_parts if row.build_note_parts != "" else [],
        "repoFailed": row.repo_failed, "releaseNotes": notes, "releaseNotesVersion": clean_text(notes_version),
        "releaseNotesChangelog": changelog,
    }
