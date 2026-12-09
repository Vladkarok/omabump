"""The rules that turn what a route read into a row (row.Row): row_derive,
repo_derive, self_updating_row, row_quiet and the skip rules, and the ones
the installer shares: the version comparisons, update_blocked,
switch_target_ok, vendor_ahead and announce_action."""

from .apps import route, string_versions
from .i18n import part, parts_cat
from .text import full_version_ok, upstream_part, version_ok
from .vercmp import newer


def row_have(installed, frm):
    return upstream_part(installed) if frm == "feed" else installed


def row_newer(latest, installed, frm):
    return newer(latest, row_have(installed, frm))


def row_past(installed, latest, frm):
    return newer(row_have(installed, frm), latest)


def update_blocked(app, self_updating):
    """updateBlocked's reason, "" when Update is not off."""
    return "" if self_updating else app.update_blocked


def apply_blocked(row):
    """Update off: the route installs nothing, and the note says why
    first."""
    if not row.blocked:
        return
    row.route_ok = False
    row.note = f"Update off: {row.blocked}" + (f"; {row.note}" if row.note else "")
    row.note_parts = parts_cat(part("note.updateOff", row.blocked), row.note_parts)


def switch_target_ok(installed, target):
    return target != "" and not newer(installed, target)


def row_switchable(source, name, pkg, *, route_ok, update, installable, target, installed):
    return (route(source).switch and name != pkg and route_ok
            and not (update and installable) and switch_target_ok(installed, target))


def vendor_ahead(installed, repo_version, vendor_version, repo_failed=False):
    return (not repo_failed and vendor_version != "" and newer(vendor_version, upstream_part(installed))
            and (repo_version == "" or newer(vendor_version, upstream_part(repo_version))))


def self_update_parts(app, label):
    if app.self_update:
        return part("note.updatesItself", app.self_update)
    return part("note.updatesItselfOpen", label)


def self_updating_row(row, have_7z, name, have, latest):
    """Sets update, unchecked, note and note_parts of a copy that updates
    itself."""
    app, label = row.app, row.label
    why = why_key = ""
    row.update = row.unchecked = False
    if have == "":
        row.unchecked = True
        if name == app.npm_package:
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
    row.note = (f"{why}; " if why else "") + f"Updates itself: {app.self_update_text(label)}"
    row.note_parts = parts_cat(part(why_key) if why_key else [], self_update_parts(app, label))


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
        row.build_reason_parts = missing_parts
    elif recipe_why:
        row.build_from, row.build_reason = "recipe", recipe_why
        row.build_reason_parts = recipe_why_parts


def repo_derive(row, repo_error):
    """A repo row's newest version (the vendor's while it is ahead of the
    repo, else the repo's), whether Update installs the repo's
    (installable), is held for the repo or Build now could build, and its
    note."""
    row.repo_new = row.ahead = row.buildable = row.held = False
    row.build_note = row.build_note_from = row.hold_clause = ""
    row.build_note_parts = []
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
    row.installable = row.route_ok and row.repo_new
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
        row.note_parts = parts_cat(row.note_parts, row.repo_why_parts)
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


def skip_has_ended(source, update, latest, skip, installed):
    """Whether the skip of version skip is over: a newer version than it is
    the newest, or it is installed. The row's skipEnded (the view's
    skipOver) is then the skipped version."""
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
    row.skip_ended = skip if skip_has_ended(row.source, update, latest, skip, installed) else ""
    row.quiet = row.muted or row.skipped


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
    """The rules on what the readings left on row: whether it has a newer
    version (update), Update can install it (installable), Switch can
    run, and its mute and skip."""
    row.update = row.mise_update
    row.repo_new = row.ahead = row.buildable = False
    row.build_note = row.build_note_from = row.hold_clause = ""
    row.build_note_parts = []
    row.installable = row.route_ok
    if row.self_updating:
        self_updating_row(row, have_7z, row.installed_name, row.installed, row.latest)
    elif route(row.source).newest == "repo":
        repo_derive(row, repo_error)
    elif row.latest and route(row.source).newest != "mise":
        if row_newer(row.latest, row.installed, row.from_):
            row.update = True
    target = row.repo_version if route(row.source).newest == "repo" else row.latest
    row.switchable = (row_switchable(row.source, row.installed_name, row.pkg, route_ok=row.route_ok,
                                     update=row.update, installable=row.installable, target=target,
                                     installed=row.installed) and not row.self_updating)
    row_quiet(row, settings, row.update, row.latest, row.installed)
