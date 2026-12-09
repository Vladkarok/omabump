"""A row's life: read from status.json once (Stored), derived from what is
known about the app (derive), and written back (Row.to_json).

derive makes every row the same way, in one order: the installed version;
what the route can do on this machine; Update off; the newest version; on
a repo row the repo's version and why Build now could not run; the rules
(rules.row_derive); the release notes link; the error. The installed
version is read by the caller (installed.Installed). The rest comes from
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

from . import procs
from .apps import App, route
from .feeds import release_notes_url
from .i18n import NOT_CHECKED, english
from .rules import HOLD_CLAUSE, apply_blocked, build_why, row_derive, row_quiet, update_blocked
from .text import clean_text
from .tools import missing_tools, repo_missing


@dataclasses.dataclass
class Row:
    """One row's facts, as the route read them and the rules derive them.
    from_ is where latest came from (feed, repo, mise); a parts field is
    a note's clauses (i18n.part), [] for none, the one form a note takes
    until Row.to_json words it in English. route_ok is whether the
    route can install here at all; installable whether Update can install
    a newer version now (on a repo row, the repo's), as status.json says."""
    pkg: str
    source: str
    app: App
    label: str
    installed_name: str = ""
    installed: str = ""
    latest: str = ""
    from_: str = ""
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
    mise_update: bool = False
    feed_error: str = ""
    feed_read: bool = False
    feed_tag: str = ""
    route_error: str = ""
    repo_new: bool = False
    route_ok: bool = False
    repo_why_parts: list = dataclasses.field(default_factory=list)
    build_from: str = ""
    build_reason_parts: list = dataclasses.field(default_factory=list)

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
    vendorVersion at all (rows from before 0.2.0 do not). checking marks a
    row a running check carried over from the last one (state.write_check)."""
    pkg: str = ""
    label: str = ""
    source: str = ""
    section: str = ""
    installed_name: str = ""
    installed: str = ""
    latest: str = ""
    version_from: str = ""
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
        return cls(**{name: _READ_AS[kind](r.get(key)) for name, (key, kind) in ROW_FIELDS.items()},
                   vendor_given=v is not None and v is not False)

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
    check that could not read it again: stale, with no Update, and why."""
    r = {k: v for k, v in r.items() if k != "checking"}
    r.update(stale=True, installable=False, error=error)
    return r


# --- this machine ----------------------------------------------------------------------


class Here:
    """What this machine says, read offline and at most once a run: the
    tools a route needs, 7z, whether Omabump runs from its own clone, and
    which repo a package was installed from. arch is `uname -m`'s."""

    def __init__(self, env, arch):
        self.env, self.arch = env, arch
        self._repo_tools = self._build_tools = None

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
        note (parts), [] for no reason known."""


def _take(row, reading):
    """Sets on row each field of a reading, by its name (as asdict has
    them: a reading's lists are copies)."""
    for name, value in dataclasses.asdict(reading).items():
        setattr(row, name, value)


# --- the derivation --------------------------------------------------------------------


def derive(app, got, stored: Stored, readings: Readings, settings):
    """The Row of app installed as got ((installed name, version)), from
    readings, the last check's stored row (Stored) and the user's settings
    (mute and skip)."""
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
    row.blocked = update_blocked(app, row.self_updating)
    apply_blocked(row)
    if reads_feed(app):
        _take(row, readings.newest(row, stored))
    if row.repo_route:
        _take(row, readings.repo(row, stored))
        build_why(row, app.build_allowed, row.blocked, here.build_tools(), readings.recipe(row, stored))
    row_derive(row, settings, here.has_7z, readings.repo_error)
    _release_notes(row, stored)
    row.error = error_text(app.table_error, row.route_error, row.feed_error)
    return row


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
    row.unchecked = row.unread = True
    row.note_parts = NOT_CHECKED
    row.build_note_from = ""
    row.build_note_parts = []
    row_quiet(row, settings, row.update, row.latest, row.installed)
