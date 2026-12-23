"""A row's life: read from status.json once (Stored), derived from what is
known about the app (derive), and written back (Row.to_json).

derive makes every row the same way, in one order: the installed version;
what the route can do on this machine; Update off; the newest version; on
a repo row the repo's version; the rules (a newer version, Update, the
hold, Build now and the recipe it needs read, Switch, mute and skip); the
release notes link; the error. The installed version is read by the
caller (installed.Installed). The rest comes from
Readings (a typed interface: each reading returns a Newest, MiseNewest or
RepoReading, which derive takes on the row), whose two adapters are the
check's (check.Fresh: the feeds, mise, Omarchy's repo and the recipes,
read now) and the local refresh's (local.Kept: what the last check read
of them, from its stored row). What the machine itself says (Here: the
tools, 7z, Omabump's own clone, which repo a package came from) both read
now, offline."""

import dataclasses
import re
import shutil
from typing import Protocol, runtime_checkable

from . import procs, rollback
from .apps import App, route
from .feeds import release_notes_url
from .i18n import NOT_CHECKED, english, part, parts_cat
from .rules import (HOLD_CLAUSE, row_newer, row_quiet, self_update_parts, switch_target_ok, update_blocked,
                    vendor_ahead)
from .text import clean_text, upstream_part, version_ok
from .tools import missing_tools, repo_missing
from .vercmp import newer


@dataclasses.dataclass
class Row:
    """One row's facts, as the route read them and the rules derive them.
    from_ is where latest came from (feed, repo, mise); a parts field is
    a note's clauses (i18n.part), [] for none, the one form a note takes
    until Row.to_json words it in English. route_ok is whether the
    route can install here at all; installable whether Update can install
    a newer version now (on a repo row, the repo's), as status.json says;
    update_version the version Update installs, from update_from, both ""
    while it installs none (update_target)."""
    pkg: str
    source: str
    app: App
    label: str
    installed_name: str = ""
    installed: str = ""
    latest: str = ""
    from_: str = ""
    update_version: str = ""
    update_from: str = ""
    update: bool = False
    installable: bool = False
    stale: bool = False
    switchable: bool = False
    skipped: bool = False
    unchecked: bool = False
    held: bool = False
    omarchy_update: bool = False
    self_updating: bool = False
    unread: bool = False
    ahead: bool = False
    buildable: bool = False
    repo_failed: bool = False
    muted: bool = False
    quiet: bool = False
    error: str = ""
    skip_ended: str = ""
    blocked: str = ""
    note_parts: list = dataclasses.field(default_factory=list)
    repo_version: str = ""
    vendor_version: str = ""
    build_note_from: str = ""
    build_note_parts: list = dataclasses.field(default_factory=list)
    release_notes: str = ""
    release_notes_version: str = ""
    release_notes_changelog: bool = False
    rollback_version: str = ""
    mise_update: bool = False
    feed_error: str = ""
    feed_read: bool = False
    feed_tag: str = ""
    route_error: str = ""
    repo_new: bool = False
    route_ok: bool = False
    repo_why_parts: list = dataclasses.field(default_factory=list)

    @property
    def repo_route(self):
        """The newest version is Omarchy's repo's (a self-updating copy
        takes no route)."""
        return route(self.source).newest == "repo" and not self.self_updating

    def to_json(self):
        """The row as status.json holds it: every field of ROW_FIELDS but
        checking (state.write_check marks that). A field is the Row's of
        that name, a text through clean_text, unless the table below gives
        it: the app's, the route's, the release notes link only whole, and
        each note in English, worded from its parts (i18n.english)."""
        notes, notes_version, changelog = self.release_notes, self.release_notes_version, self.release_notes_changelog
        if not (notes and notes_version):
            notes = notes_version = ""
        if not (notes and changelog):
            changelog = False
        app = self.app
        given = {
            "section": app.section, "switch_route": route(self.source).switch, "icon": app.icon,
            "icon_light": app.icon_light, "version_from": self.from_, "blocked": self.blocked != "",
            "note": clean_text(english(self.note_parts)), "build_note": clean_text(english(self.build_note_parts)),
            "hold_clause": clean_text(english(HOLD_CLAUSE)) if self.held else "",
            "release_notes": notes, "release_notes_version": clean_text(notes_version),
            "release_notes_changelog": changelog,
        }
        # The Row's fields by name, its lists copies; the app is left out
        # (asdict would copy it whole), and getattr by a name read from a
        # table is what tests/sudo-surface.py refuses.
        facts = dataclasses.asdict(dataclasses.replace(self, app=None))
        out = {}
        for name, (key, kind) in ROW_FIELDS.items():
            if name == "checking":
                continue
            if name in given:
                out[key] = given[name]
            else:
                out[key] = clean_text(facts[name]) if kind is str else facts[name]
        return out


def update_target(update, installable, repo_version, latest, frm):
    """(the version Update installs, where it is from): the repo's on a row
    Omarchy's repo has a version of, whatever newer one the vendor has,
    else the row's newest (latest, from frm). ("", "") while Update
    installs nothing: no newer version, or no way to install it here. The
    one home of this rule: derive writes its answer on the row, and
    Stored.read asks it for a row from before those fields."""
    if not (update and installable):
        return "", ""
    return (repo_version, "repo") if repo_version else (latest, frm)


# --- a stored row ----------------------------------------------------------------------


def _text(v):
    """A text field: its first line, "" when it is no text."""
    return v.split("\n", 1)[0] if isinstance(v, str) else ""


def _parts(v):
    """A list of parts ({key, args}); anything else in it is dropped."""
    return [p for p in v if isinstance(p, dict) and isinstance(p.get("key"), str)] if isinstance(v, list) else []


@dataclasses.dataclass(frozen=True)
class Stored:
    """A row of status.json as the checker reads it, and the one list of a
    row's fields: each field here is one of the file's, named in camelCase
    (or by its "json" metadata), of its type: a text (str), a flag (bool)
    or a list of parts (list). Row.to_json writes these fields and
    docs/internals.md lists them: tests/py/test_rows.py holds both to
    them.

    Each is read once: a text as its first line ("" when it is no text), a
    flag True only when it is true, a list of parts without what is no
    part. vendor_given, no field of the file, is whether the row has a
    vendorVersion at all (rows from before 0.2.0 do not). A row with no
    updateVersion (0.8.2's and before) gets the one its other facts give
    (update_target). checking marks a row a running check carried over from
    the last one (state.write_check)."""
    pkg: str = ""
    label: str = ""
    source: str = ""
    section: str = ""
    installed_name: str = ""
    installed: str = ""
    latest: str = ""
    version_from: str = ""
    update_version: str = ""
    update_from: str = ""
    repo_version: str = ""
    vendor_version: str = ""
    vendor_given: bool = dataclasses.field(default=False, metadata={"json": None})
    build_note: str = ""
    build_note_from: str = ""
    hold_clause: str = ""
    note: str = ""
    error: str = ""
    skip_ended: str = ""
    icon: str = ""
    icon_light: str = ""
    release_notes: str = ""
    release_notes_version: str = ""
    rollback_version: str = ""
    note_parts: list = dataclasses.field(default_factory=list)
    build_note_parts: list = dataclasses.field(default_factory=list)
    switch_route: bool = False
    repo_failed: bool = False
    update: bool = dataclasses.field(default=False, metadata={"json": "updateAvailable"})
    installable: bool = False
    ahead: bool = False
    buildable: bool = False
    held: bool = False
    switchable: bool = False
    stale: bool = False
    unchecked: bool = False
    unread: bool = False
    skipped: bool = False
    blocked: bool = False
    omarchy_update: bool = False
    self_updating: bool = False
    release_notes_changelog: bool = False
    checking: bool = False

    @classmethod
    def read(cls, r):
        """The Stored of a status.json row (a dict; {} for no row)."""
        v = r.get("vendorVersion")
        s = cls(**{name: _READ_AS[kind](r.get(key)) for name, (key, kind) in ROW_FIELDS.items()},
                vendor_given=v is not None and v is not False)
        if "updateVersion" in r:
            return s
        version, frm = update_target(s.update, s.installable and not s.self_updating, s.repo_version, s.latest,
                                     s.version_from)
        return dataclasses.replace(s, update_version=version, update_from=frm)

    @property
    def vendor(self):
        """The vendor's version the row holds: its vendorVersion, or in a
        row from before that field its latest when that came from the
        feed."""
        if self.vendor_given:
            return self.vendor_version
        return self.latest if self.version_from == "feed" else ""


def _json_name(f):
    """A Stored field's name in status.json, None for one that is none."""
    if "json" in f.metadata:
        return f.metadata["json"]
    head, *rest = f.name.split("_")
    return head + "".join(w.capitalize() for w in rest)


# How Stored.read reads a field of each type.
_READ_AS = {str: _text, bool: lambda v: v is True, list: _parts}
# A row's fields, from Stored: {name on Stored: (name in status.json, type)}.
ROW_FIELDS = {f.name: (_json_name(f), f.type) for f in dataclasses.fields(Stored) if _json_name(f)}
if not all(kind in _READ_AS for _, kind in ROW_FIELDS.values()):
    raise TypeError("a field of row.Stored is no str, bool or list")


def kept_stale(r, error):
    """A row of the last check (a status.json dict) kept as it was, for a
    check that could not read it again: stale, with no Update, Build now or
    Switch, and why."""
    r = {k: v for k, v in r.items() if k != "checking"}
    r.update(stale=True, installable=False, updateVersion="", updateFrom="", buildable=False, switchable=False,
             error=error)
    return r


# --- this machine ----------------------------------------------------------------------


class Here:
    """What this machine says, read offline and at most once a run: the
    tools a route needs, 7z, whether Omabump runs from its own clone, and
    which repo a package was installed from. arch is `uname -m`'s."""

    def __init__(self, env, arch):
        self.env, self.arch = env, arch
        self._repo_tools = self._build_tools = None
        self._cache_index = None
        self._pkg_ver_cache = {}

    def has(self, tool):
        return shutil.which(tool) is not None

    def has_7z(self):
        return self.has("7z")

    def repo_tools(self):
        """The note (parts) of what the repo route lacks, [] for none."""
        if self._repo_tools is None:
            self._repo_tools = repo_missing()
        return self._repo_tools

    def build_tools(self):
        """The note (parts) of what building a recipe lacks, [] for none."""
        if self._build_tools is None:
            self._build_tools = missing_tools()
        return self._build_tools

    def own_clone(self):
        return self.env.self_git_managed()

    def from_sync_repo(self, name):
        """The package is installed from a repo pacman syncs (omarchy
        update updates it)."""
        return procs.run(["pacman", "-Qqn", "--", name], capture_err=False).rc == 0

    def from_aur(self, name):
        """The package is installed from no repo pacman syncs: the AUR's,
        which omarchy update updates."""
        return procs.run(["pacman", "-Qqm", "--", name], capture_err=False).rc == 0

    def _installed_pkg_version(self, name):
        if name not in self._pkg_ver_cache:
            r = procs.run(["pacman", "-Q", "--", name], capture_err=False)
            parts = r.line.split(" ", 1) if r.rc == 0 and r.line else []
            self._pkg_ver_cache[name] = parts[1] if len(parts) == 2 and parts[0] == name else ""
        return self._pkg_ver_cache[name]

    def rollback_version(self, name, installed, companions=()):
        """The newest version strictly older than installed that Rollback
        can install (rollback.find_rollback_set: signed in pacman's CacheDir,
        or in Omabump's record, with each installed companion at the same
        version), or "" when there is none. Read offline: whether the server
        still has a recorded version, the run finds out."""
        if not name or not installed:
            return ""
        if self._cache_index is None:
            self._cache_index = rollback.scan_cache_dirs(self.env.pacman_cache_dirs(), self.arch)
        records = {n: rollback.record_read(self.env.state_dir, n, self.arch) for n in (name, *companions) if n}
        if name not in self._cache_index and not records[name]:
            return ""
        comp_installed = []
        for comp in companions:
            if comp and comp != name:
                ver = self._installed_pkg_version(comp)
                if ver:
                    comp_installed.append((comp, ver))
        found = rollback.find_rollback_set(name, installed, comp_installed, self._cache_index, records)
        return found[0] if found is not None else ""


# --- the readings ----------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Newest:
    """A row's newest version as a reading has it: latest and where it came
    from (from_); stale and feed_error when it is the last known one, for
    the feed could not be read (now or by the last check); feed_read and
    feed_tag (the tag it named) when the feed was read now."""
    latest: str = ""
    from_: str = ""
    stale: bool = False
    feed_error: str = ""
    feed_read: bool = False
    feed_tag: str = ""


@dataclasses.dataclass(frozen=True)
class MiseNewest(Newest):
    """A mise row's newest version, with what only mise says of it: a note
    (note_parts: a pin, a request held back, a check skipped), whether
    Update can install it (route_ok), whether mise offers it (mise_update)
    and whether it was asked at all (unchecked)."""
    note_parts: list = dataclasses.field(default_factory=list)
    route_ok: bool = False
    mise_update: bool = False
    unchecked: bool = False


@dataclasses.dataclass(frozen=True)
class RepoReading:
    """A repo row's versions in Omarchy's repo and the vendor's: the repo's
    (repo_version, "" when it has none), whether the repo could not be read
    (repo_failed), why it has none (repo_why_parts, a note), and the
    vendor's newest (vendor_version). stale and feed_error are the row's
    once this reading is taken: the check's leave what its feed reading
    said, the local refresh's are the stored row's."""
    vendor_version: str = ""
    repo_version: str = ""
    repo_failed: bool = False
    repo_why_parts: list = dataclasses.field(default_factory=list)
    stale: bool = False
    feed_error: str = ""


@runtime_checkable
class Readings(Protocol):
    """What derive reads of an app besides its installed version: each
    reading returned for the row derived so far (row, which a reading
    reads and never changes) and the row the last check left for the app
    (stored, a Stored, empty for none)."""
    here: Here
    # Why Omarchy's repo could not be read ("" when it was).
    repo_error: str

    def mise(self, row: Row, stored: Stored) -> MiseNewest:
        """A mise row's newest version."""

    def newest(self, row: Row, stored: Stored) -> Newest:
        """The newest version from the app's feed, or the last known one."""

    def repo(self, row: Row, stored: Stored) -> RepoReading:
        """A repo row's versions, after its newest (feed) reading."""

    def recipe(self, row: Row, stored: Stored) -> list:
        """Why Omarchy's recipe cannot build the vendor's release, as a
        note (parts), [] for no reason known. Asked only of a row Build now
        could build but for the recipe: ahead, its entry lets it build,
        Update is not off and the build tools are there."""


def _take(row, reading):
    """Sets on row each field of a reading, by its name (as asdict has
    them: a reading's lists are copies)."""
    for name, value in dataclasses.asdict(reading).items():
        setattr(row, name, value)


# --- the derivation --------------------------------------------------------------------


def derive(app, got, stored: Stored, readings: Readings, settings):
    """The Row of app installed as got ((installed name, version)), from
    readings, the last check's stored row (Stored) and the user's settings
    (mute and skip). Every rule that makes a row is here, in the order it
    applies; rules.py holds the ones the installer and the notifications
    apply too."""
    here = readings.here
    row = Row(app.pkg, app.source, app, app.label)
    row.installed_name, row.installed = got
    # A copy that updates itself takes no route.
    row.self_updating = self_updating_name(row.installed_name)
    r = route(app.source)
    if not row.self_updating:
        r.can_install(row, here)
        if r.newest == "mise":
            _take(row, readings.mise(row, stored))
    # Update off: the route installs nothing, and the note says why first.
    row.blocked = update_blocked(app, row.self_updating)
    if row.blocked:
        row.route_ok = False
        row.note_parts = parts_cat(part("note.updateOff", row.blocked), row.note_parts)
    if reads_feed(app):
        _take(row, readings.newest(row, stored))

    # Whether there is a newer version (update) and Update can install it
    # (installable): as mise says on a mise row.
    row.update, row.installable = row.mise_update, row.route_ok
    if row.self_updating:
        # Compared as it is, when its version is a release's; its note says
        # how it updates.
        have, why = row.installed, ""
        if have == "":
            why = ("note.versionUnknownNpm" if row.installed_name == app.npm_package
                   else "note.versionUnknown7z" if here.has_7z() else "note.versionUnknownNo7z")
        elif not ("0" <= have[0] <= "9"):
            why = "note.notRelease"
        elif not version_ok(have):
            why = "note.preRelease"
        row.unchecked = why != ""
        row.update = not why and row.latest != "" and newer(row.latest, have)
        row.note_parts = parts_cat(part(why) if why else [], self_update_parts(app, row.label))
    elif row.repo_route:
        _take(row, readings.repo(row, stored))
        installed, repo_version, vendor = row.installed, row.repo_version, row.vendor_version
        repo_up = upstream_part(repo_version) if repo_version else ""
        row.repo_new = repo_version != "" and newer(repo_version, installed)
        row.ahead = vendor_ahead(installed, repo_version, vendor, row.repo_failed)
        # The newest version: the vendor's while it is ahead of the repo,
        # else the repo's (its full version when its pkgrel moved).
        if row.ahead:
            row.latest, row.from_ = vendor, "feed"
        elif row.repo_new:
            if vendor == repo_up and newer(vendor, upstream_part(installed)):
                row.latest, row.from_ = vendor, "feed"
            else:
                row.latest, row.from_ = repo_version, "repo"
        elif vendor and (not repo_version or not newer(repo_up, vendor)):
            row.latest, row.from_ = vendor, "feed"
        elif repo_version:
            row.latest, row.from_ = repo_version, "repo"
        else:
            row.latest, row.from_ = "", ""
        # Update installs the repo's version; a repo that could not be read
        # may have the vendor's.
        row.update = row.repo_new or row.ahead or (row.repo_failed and vendor_ahead(installed, "", vendor))
        row.installable = row.route_ok and row.repo_new
        # What the last check knew the repo to have, a pending update still,
        # stays offered while the repo cannot be read and no feed names a
        # newer one: shown as last known, with the error and no Update.
        known = stored.repo_version or (stored.latest if stored.version_from == "repo" else "")
        if row.repo_failed and not row.update and stored.source == row.source and newer(known, installed):
            row.latest, row.from_, row.update, row.stale = known, "repo", True, True
        # The repo answered for the feed: no error, but the note keeps why.
        feed_failed = []
        if row.feed_error and repo_version:
            feed_failed = feed_failed_note(row.feed_error)
            row.feed_error = ""
            if not row.ahead:
                row.stale = False
        if row.ahead and not row.repo_new and row.route_ok and repo_version:
            row.held = True
            row.note_parts = parts_cat(HOLD_CLAUSE, row.note_parts)
        if not repo_version and row.repo_why_parts:
            row.note_parts = parts_cat(row.note_parts, row.repo_why_parts)
        row.note_parts = parts_cat(row.note_parts, feed_failed)
        if row.repo_failed and (row.update or row.feed_error or not vendor):
            row.route_error = readings.repo_error
        # Build now builds a release ahead, unless a reason is in the way:
        # the first of them, from the most basic on (buildNoteFrom). The
        # recipe is read only when nothing before it is.
        if row.ahead:
            if not app.build_allowed:
                row.build_note_from, row.build_note_parts = "entry", part("note.notInRepo")
            elif row.blocked:
                row.build_note_from, row.build_note_parts = "off", part("note.updateOff", row.blocked)
            elif here.build_tools():
                row.build_note_from, row.build_note_parts = "tools", here.build_tools()
            elif recipe := readings.recipe(row, stored):
                row.build_note_from, row.build_note_parts = "recipe", recipe
            else:
                row.buildable = True
    elif row.latest and r.newest != "mise":
        row.update = row_newer(row.latest, row.installed, row.from_)
    row.update_version, row.update_from = update_target(row.update, row.installable, row.repo_version, row.latest,
                                                        row.from_)

    # Switch installs the version the route offers under the app's own name
    # over a package of another name, where Update does not: the route's
    # version, newer than the installed one or not, so never Update's.
    target = row.repo_version if r.newest == "repo" else row.latest
    row.switchable = (r.switch and not row.self_updating and row.installed_name != row.pkg and row.route_ok
                      and not row.update_version and switch_target_ok(row.installed, target))
    if r.packaged and not row.self_updating and not row.blocked and row.installed_name and row.installed:
        row.rollback_version = here.rollback_version(row.installed_name, row.installed, app.companions)
    _quiet(row, settings)
    _release_notes(row, stored)
    row.error = error_text(app.table_error, row.route_error, row.feed_error)
    return row


def _quiet(row, settings):
    """The row's mute and skip. A skip is held against the version Update
    installs, whatever newer one the vendor has, else the newest."""
    row_quiet(row, settings, row.update, row.update_version or row.latest, row.installed)


def feed_failed_note(error):
    """The note of a repo row whose feed could not be read while the repo
    answered for it."""
    return part("row.checkFailed", error_text(error))


def feed_failed_error(note_parts):
    """The feed's error in such a note, as a check left it, "" for none."""
    return next((p["args"][0] for p in note_parts if p["key"] == "row.checkFailed" and isinstance(p.get("args"), list)
                 and p["args"] and isinstance(p["args"][0], str)), "")


def self_updating_name(installed_name):
    """An installed name that is a copy updating itself (an AppImage's or
    npm package's path under ~)."""
    return installed_name.startswith("~/")


def reads_feed(app):
    """derive reads the app's feed (Readings.newest): a feed route, or a
    repo route with a feed."""
    r = route(app.source)
    return r.newest == "feed" or (r.newest == "repo" and app.has_feed)


def reads_repo(app, got):
    """derive reads Omarchy's repo (Readings.repo) for the app installed as
    got: a repo route, unless the copy updates itself (Row.repo_route)."""
    return route(app.source).newest == "repo" and not self_updating_name(got[0])


def _release_notes(row, stored):
    """The link to the notes of the newer version the feed names: by the
    tag the feed read, or the link the last check found for it."""
    if not (row.update and row.from_ == "feed" and row.latest):
        return
    tag = prev = ""
    if row.feed_read:
        # At most 256 bytes of it, as the panel's link takes it.
        tag = row.feed_tag.encode("utf-8", "surrogateescape")[:256].decode("utf-8", "surrogateescape")
    elif stored.release_notes_version == row.latest:
        prev = stored.release_notes
    found = release_notes_url(row.app, row.latest, tag, prev)
    if found:
        row.release_notes, row.release_notes_version = found[1], row.latest
        row.release_notes_changelog = found[0] == "changelog"


def error_text(*errors):
    """A row's error: each line of each error, joined by "; ", at most 240
    characters. An error made this way comes out the same again."""
    lines = [x for x in "\n".join(errors).split("\n") if x]
    return clean_text(re.sub(r";(?! )", "; ", ";".join(lines)))[:240]


def not_checked(row, settings):
    """The row as no check has read it yet: its versions, and no Update,
    Switch or Build now, nothing held and no note but that."""
    row.update = row.installable = row.switchable = row.held = row.omarchy_update = False
    row.ahead = row.buildable = False
    row.update_version = row.update_from = ""
    row.unchecked = row.unread = True
    row.note_parts = NOT_CHECKED
    row.build_note_from = ""
    row.build_note_parts = []
    _quiet(row, settings)
