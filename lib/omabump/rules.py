"""The row rules more than one module applies: the version comparisons,
update_blocked, switch_target_ok, vendor_ahead and self_update_parts, which
the installer and the notifications share with row.derive (which holds the
rest of the rules that make a row), row_quiet and the skip rules, which
row.not_checked applies too, and announce_action."""

from .apps import string_versions
from .i18n import part
from .text import full_version_ok, upstream_part
from .vercmp import newer

# The clause a held row's note starts with (the row's holdClause).
HOLD_CLAUSE = part("note.notInRepo")


def row_have(installed, frm):
    return upstream_part(installed) if frm == "feed" else installed


def row_newer(latest, installed, frm):
    return newer(latest, row_have(installed, frm))


def row_past(installed, latest, frm):
    return newer(row_have(installed, frm), latest)


def update_blocked(app, self_updating):
    """updateBlocked's reason, "" when Update is not off."""
    return "" if self_updating else app.update_blocked


def switch_target_ok(installed, target):
    return target != "" and not newer(installed, target)


def vendor_ahead(installed, repo_version, vendor_version, repo_failed=False):
    return (not repo_failed and vendor_version != "" and newer(vendor_version, upstream_part(installed))
            and (repo_version == "" or newer(vendor_version, upstream_part(repo_version))))


def feed_below_repo(repo_version, vendor_version):
    """Whether the vendor's feed sorts below the release Omarchy's repo has
    already: a feed that stays so (a vendor that went from dates to 1.0)
    can never show a newer release. The live canary's check of the shipped
    feeds."""
    return repo_version != "" and vendor_version != "" and newer(upstream_part(repo_version), vendor_version)


def self_update_parts(app, label):
    if app.self_update:
        return part("note.updatesItself", app.self_update)
    return part("note.updatesItselfOpen", label)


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
