"""The app table: apps.json with the user's file merged over it, each
entry held to the rules (entry_ok) and read into an App (apps_table), and
the routes (ROUTES).

An entry is checked once, as the merged JSON object, and then read into
its model; the rest of the checker and the installer work on the App. A
field set to null or false counts as not set, as it always has in
apps.json."""

import dataclasses
import json
import os

from . import jsonio
from .text import home_path_ok, notes_ok, pkg_name_ok, tool_name_ok

APP_ENTRY_MAX = 65536


@dataclasses.dataclass(frozen=True)
class Route:
    """What an app's source means: how its versions compare (vercmp, or
    exact as strings), where its newest version comes from (repo, feed or
    mise), what tells the installed one (pacman, mise or manifest), whether
    it may switch to another package or build its recipe, and the section
    its row shows in unless the app names one."""
    versions: str
    newest: str
    installed: str
    switch: bool
    section: str
    build: bool


ROUTES = {
    "repo": Route("vercmp", "repo", "pacman", switch=True, section="desktop", build=True),
    "vendor-pkg": Route("vercmp", "feed", "pacman", switch=True, section="desktop", build=False),
    "indicator": Route("vercmp", "feed", "pacman", switch=False, section="desktop", build=False),
    "mise": Route("exact", "mise", "mise", switch=False, section="cli", build=False),
    "self": Route("exact", "feed", "manifest", switch=False, section="plugin", build=False),
}
# The route of a source no route names: it has none of the facts.
NO_ROUTE = Route("", "", "", switch=False, section="", build=False)

FILE_SOURCES = ("repo", "vendor-pkg", "indicator", "mise")

DROP_WHY = ("a pkg, installed or tool name with characters Omabump does not accept, an appImage or npmPackage "
            "that is not a ~/ path Omabump accepts, an updateBlocked or selfUpdate too long, a source other than "
            "repo, vendor-pkg, mise or indicator, a build that is not true or false, a section other than desktop "
            "or cli, or a releaseNotes that is not an https link Omabump accepts")


def route(source):
    """The Route of source; NO_ROUTE for anything no route names."""
    return ROUTES.get(source, NO_ROUTE) if isinstance(source, str) else NO_ROUTE


def string_versions(source):
    return route(source).versions == "exact"


def row_section(row):
    """The section of a status.json row: the one it names, else its
    source's, else desktop."""
    s = row.get("section")
    if s in ("desktop", "cli", "plugin"):
        return s
    return route(row.get("source")).section or "desktop"


def _given(v):
    """A field that is set: null and false count as not set."""
    return v is not None and v is not False


def _flatten(v):
    out = []
    for x in v:
        if isinstance(x, list):
            out.extend(_flatten(x))
        else:
            out.append(x)
    return out


def per_arch(value, arch):
    """A value given per architecture: a string, or an object keyed by
    `uname -m`; "" when there is none for this one."""
    if isinstance(value, dict):
        value = value.get(arch)
    return value if isinstance(value, str) else ""


# --- the model -----------------------------------------------------------------------


FEED_TEXT = ("type", "path", "pattern", "repo", "command", "package", "name")


@dataclasses.dataclass(frozen=True)
class Feed:
    """An entry's feed: where its newest version comes from. error says
    why the feed cannot be read at all (it is no object, or a field of it
    is no string); the check reports it as the row's error. is_object is
    False for a feed that is no object."""
    type: str = ""
    url: str | dict = ""
    path: str = ""
    pattern: str = ""
    repo: str = ""
    command: str = ""
    package: str = ""
    name: str = ""
    error: str = ""
    is_object: bool = True

    @classmethod
    def from_json(cls, v):
        if v is None:
            return None
        if not isinstance(v, dict):
            return cls(error="the feed in apps.json is not an object", is_object=False)
        fields = {}
        for key in FEED_TEXT:
            x = v.get(key)
            if isinstance(x, str):
                fields[key] = x
            elif _given(x):
                return cls(error=f"the feed's {key} in apps.json is not a string")
        url = v.get("url")
        return cls(url=url if isinstance(url, (str, dict)) else "", **fields)


@dataclasses.dataclass(frozen=True)
class Checksum:
    """Where a vendor package's digest is published: the word apps.json
    gives ("feed": beside the file in the feed's own document), or with
    is_list a sha256sum-style list at url (per architecture)."""
    word: str = ""
    is_list: bool = False
    url: str | dict = ""
    algo: str = "sha256"
    has_url: bool = False

    @classmethod
    def from_json(cls, v):
        if isinstance(v, str):
            return cls(word=v)
        if isinstance(v, dict):
            algo = v.get("algo")
            if not _given(algo):
                algo = "sha256"
            elif not isinstance(algo, str):
                algo = jsonio.compact(algo)
            url = v.get("url")
            return cls(is_list=True, url=url if isinstance(url, (str, dict)) else "", algo=algo, has_url="url" in v)
        return None

    @property
    def declared(self):
        return self.word == "feed" or (self.is_list and self.has_url)


def _text(e, key):
    v = e.get(key)
    return v if isinstance(v, str) else ""


@dataclasses.dataclass(frozen=True)
class App:
    """One entry of the app table (docs/internals.md, apps.json fields).
    installed and tools are the names as given, installed None when the
    entry gives none (an empty list names no package, not pkg);
    release_notes is None when the entry names no link (a github-release
    feed's own is used) and "" when it turns links off."""
    pkg: str
    source: str
    label: str = ""
    section_given: str | None = None
    build: bool = False
    installed: tuple | None = None
    tools: tuple = ()
    feed: Feed | None = None
    user_feed: bool = False
    vendor_pkg: str | dict = ""
    checksum: Checksum | None = None
    update_blocked: str = ""
    self_update: str = ""
    app_image: str = ""
    npm_package: str = ""
    release_notes: str | None = None
    config_dir: str = ""
    icon: str = ""
    icon_light: str = ""

    @classmethod
    def from_entry(cls, e, user_feed=False):
        """The App of an apps.json entry that entry_ok takes."""
        label = e.get("label")
        installed = e.get("installed")
        tool = e.get("tool")
        notes = e.get("releaseNotes")
        vendor = e.get("vendorPkg")
        pkg = e.get("pkg", "")
        return cls(
            pkg=pkg, source=e.get("source", ""), label=label if isinstance(label, str) else pkg,
            section_given=e.get("section") if e.get("section") in ("desktop", "cli") else None,
            build=e.get("build") is True, installed=tuple(installed) if isinstance(installed, list) else None,
            tools=tuple(_flatten([tool])) if _given(tool) else (), feed=Feed.from_json(e.get("feed")),
            user_feed=user_feed, vendor_pkg=vendor if isinstance(vendor, (str, dict)) else "",
            checksum=Checksum.from_json(e.get("checksum")), update_blocked=_text(e, "updateBlocked").rstrip("\n"),
            self_update=_text(e, "selfUpdate"), app_image=_text(e, "appImage"), npm_package=_text(e, "npmPackage"),
            release_notes=notes if isinstance(notes, str) else None if notes is None else "",
            config_dir=_text(e, "configDir"), icon=_text(e, "icon"), icon_light=_text(e, "iconLight"))

    @property
    def section(self):
        """The section it names, else its route's."""
        return self.section_given or route(self.source).section or "desktop"

    @property
    def build_allowed(self):
        """Build now may build its recipe."""
        return route(self.source).build and self.build

    @property
    def has_feed(self):
        """The entry gives a feed object. A field of it may still be wrong:
        reading the feed reports that as the row's error."""
        return self.feed is not None and self.feed.is_object

    def self_update_text(self, label):
        """What Updates itself says to do: selfUpdate, or open the app
        (by the row's label)."""
        return self.self_update or f"open {label} to update"


SELF_APP = App(pkg="self:omabump", label="Omabump", source="self",
               feed=Feed(type="github-release", repo="vladkarok/omabump"))


# --- the rules and the table -------------------------------------------------------------


def entry_ok(e):
    """The rules an entry is held to, on the merged JSON object."""
    pkg = e.get("pkg")
    src = e.get("source")
    pkg_ok = pkg_name_ok(pkg)
    id_ok = pkg_ok or (isinstance(pkg, str) and pkg.startswith("mise:") and pkg_name_ok(pkg[5:]))
    if not id_ok or not (pkg_ok or src == "mise"):
        return False
    if not (isinstance(src, str) and src in FILE_SOURCES):
        return False
    build = e.get("build")
    if _given(build) and not isinstance(build, bool):
        return False
    section = e.get("section") if _given(e.get("section")) else "cli"
    if section not in ("desktop", "cli"):
        return False
    if src == "mise" and section != "cli":
        return False
    installed = e.get("installed") if _given(e.get("installed")) else []
    if not isinstance(installed, list) or not all(pkg_name_ok(x) for x in installed):
        return False
    tool = e.get("tool")
    if not all(tool_name_ok(t) for t in (_flatten([tool]) if _given(tool) else [])):
        return False
    for key, limit in (("updateBlocked", 200), ("selfUpdate", 100)):
        v = e.get(key) if _given(e.get(key)) else ""
        if not (isinstance(v, str) and len(v) <= limit):
            return False
    for key in ("appImage", "npmPackage"):
        v = e.get(key) if _given(e.get(key)) else ""
        if v != "" and not (src != "mise" and home_path_ok(v)):
            return False
    notes = e.get("releaseNotes") if _given(e.get("releaseNotes")) else ""
    return notes == "" or notes_ok(notes)


def _size(e):
    return len(json.dumps(e, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "surrogatepass"))


def user_apps_ok(path, err):
    """The user's apps.json as a list when it is one JSON array, else None
    (with a line on err when the file is there)."""
    if not os.path.isfile(path):
        return None
    try:
        doc = jsonio.read(path)
    except jsonio.JsonError:
        doc = None
    if isinstance(doc, list):
        return doc
    err(f"ignoring {path}: not a JSON array")
    return None


def apps_table(shipped_path, user_path, err):
    """The app table, a list of App, or [] when the shipped file cannot be
    read. The user's entries are merged over the shipped ones by pkg, field
    by field. Each entry the rules refuse is named on err."""
    user = user_apps_ok(user_path, err)
    try:
        shipped = jsonio.read(shipped_path)
    except jsonio.JsonError:
        return []
    if not isinstance(shipped, list):
        return []
    by = {}
    user_feed = set()
    for e, mine in [(e, False) for e in shipped] + [(e, True) for e in user or []]:
        if not isinstance(e, dict) or not isinstance(e.get("pkg"), str):
            continue
        by[e["pkg"]] = {**by.get(e["pkg"], {}), **e}
        if mine and "feed" in e:
            user_feed.add(e["pkg"])
    out = []
    for pkg, e in by.items():
        if e.get("disabled") is True:
            continue
        if not entry_ok(e):
            err(f"ignoring app {jsonio.compact(pkg)}: {DROP_WHY}")
        elif _size(e) > APP_ENTRY_MAX:
            err(f"ignoring app {jsonio.compact(pkg)}: its entry is larger than {APP_ENTRY_MAX} bytes")
        else:
            out.append(App.from_entry(e, pkg in user_feed))
    return out
