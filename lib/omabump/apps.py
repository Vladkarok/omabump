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
from .i18n import part, parts_cat
from .text import home_path_ok, notes_ok, pkg_name_ok, tool_name_ok

APP_ENTRY_MAX = 65536


FILE_SOURCES = ("repo", "vendor-pkg", "indicator", "mise")

DROP_WHY = ("a pkg, installed, companions or tool name with characters Omabump does not accept, an appImage or "
            "npmPackage that is not a ~/ path Omabump accepts, an updateBlocked or selfUpdate too long, a source other "
            "than repo, vendor-pkg, mise or indicator, a build that is not true or false, a section other than desktop "
            "or cli, or a releaseNotes that is not an https link Omabump accepts")


def string_versions(source):
    return route(source).versions == "exact"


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


# --- the routes ---------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Route:
    """What an app's source means: how its versions compare (vercmp, or
    exact as strings), where its newest version comes from (repo, feed or
    mise), what tells the installed one (pacman, mise or manifest), whether
    it may switch to another package or build its recipe, and the section
    its row shows in unless the app names one.

    And what it answers for its rows, so no code asks for a source by name:
    whether Update can install through it on this machine (ready), what
    Update does (update_tip: a key of i18n/en.json and the version it
    names, the row's newest, the repo's, or none), how a current row with
    nothing else to say updates (plain_tip), why Update refuses every row
    of it (no_update, of the row's label), whether the app restarts to use
    what Update installed (restart), and whether it is Omabump's own
    (own)."""
    name: str
    versions: str
    newest: str
    installed: str
    switch: bool
    section: str
    build: bool
    ready: object = None
    update_tip: tuple = ("tip.update", "latest")
    plain_tip: str = ""
    no_update: str = ""
    restart: bool = True
    own: bool = False

    @property
    def packaged(self):
        """What is installed is a pacman package (its version has a pkgrel,
        its name may be another package's)."""
        return self.installed == "pacman"

    def can_install(self, row, here):
        """Sets what the route can do for row on this machine (offline):
        row.route_ok, the note that says why not (row.note_parts),
        row.omarchy_update, and row.route_error for a source no route names.
        here is the machine (row.Here). A mise row's answer comes with its
        newest version (Mise.row) instead."""
        if self.ready is not None:
            self.ready(row, here)


def _repo_ready(row, here):
    row.note_parts = here.repo_tools()
    row.route_ok = not row.note_parts


def _vendor_ready(row, here):
    app = row.app
    if not (here.has("sudo") and here.has("curl")):
        row.note_parts = parts_cat(part("note.missingSudoCurl"), part("note.installWith", "base-devel curl"))
    elif not per_arch(app.vendor_pkg, here.arch).startswith("https://"):
        row.note_parts = part("note.noVendorPkg", here.arch)
    elif not (app.checksum and app.checksum.declared):
        row.note_parts = part("note.noChecksum")
    else:
        row.route_ok = True


def _indicator_ready(row, here):
    app = row.app
    row.note_parts = part("note.noInstallPath")
    if here.from_sync_repo(row.installed_name):
        row.omarchy_update = True
        row.note_parts = part("note.omarchyUpdate")
    elif app.has_feed and app.feed.type == "aur-rpc":
        if here.from_aur(row.installed_name):
            row.omarchy_update = True
            row.note_parts = part("note.omarchyUpdateAur")
        else:
            row.note_parts = part("note.noInstallPathAur")


def _own_ready(row, here):
    if here.own_clone():
        row.route_ok = True
    else:
        row.note_parts = part("note.localCheckout")


def _no_route_ready(row, here):
    row.route_error = f"unknown source '{row.source}'"


REPO = Route("repo", "vercmp", "repo", "pacman", switch=True, section="desktop", build=True, ready=_repo_ready,
             update_tip=("tip.updateRepo", "repo"), plain_tip="tip.repo")
VENDOR = Route("vendor-pkg", "vercmp", "feed", "pacman", switch=True, section="desktop", build=False,
               ready=_vendor_ready, update_tip=("tip.updateVendorPkg", "latest"), plain_tip="tip.vendorPkg")
INDICATOR = Route("indicator", "vercmp", "feed", "pacman", switch=False, section="desktop", build=False,
                  ready=_indicator_ready,
                  no_update="{label} has no Update here: omarchy update updates it when pacman or the AUR has its "
                            "package, else update it the way you installed it")
MISE = Route("mise", "exact", "mise", "mise", switch=False, section="cli", build=False,
             update_tip=("tip.updateMise", None), plain_tip="tip.mise", restart=False)
OWN = Route("self", "exact", "feed", "manifest", switch=False, section="plugin", build=False, ready=_own_ready,
            update_tip=("tip.updatePlugin", None), own=True)
# Each source and its route: the one place a source's name is read.
ROUTES = {r.name: r for r in (REPO, VENDOR, INDICATOR, MISE, OWN)}
# The panel's sections, in its order: each row is in one (its route's).
SECTIONS = ("desktop", "cli", "plugin")
# The route of a source no route names: it has none of the facts.
NO_ROUTE = Route("", "", "", "", switch=False, section="", build=False, ready=_no_route_ready)


def route(source):
    """The Route of source; NO_ROUTE for anything no route names."""
    return ROUTES.get(source, NO_ROUTE) if isinstance(source, str) else NO_ROUTE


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
    companions: tuple = ()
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
    # Why the user's apps.json entry for it was not taken (apps_table):
    # the row's error.
    table_error: str = ""

    @classmethod
    def from_entry(cls, e, user_feed=False):
        """The App of an apps.json entry that entry_ok takes."""
        label = e.get("label")
        installed = e.get("installed")
        companions = e.get("companions")
        tool = e.get("tool")
        notes = e.get("releaseNotes")
        vendor = e.get("vendorPkg")
        pkg = e.get("pkg", "")
        return cls(
            pkg=pkg, source=e.get("source", ""), label=label if isinstance(label, str) else pkg,
            section_given=e.get("section") if e.get("section") in ("desktop", "cli") else None,
            build=e.get("build") is True, installed=tuple(installed) if isinstance(installed, list) else None,
            companions=tuple(companions) if isinstance(companions, list) else (),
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
    companions = e.get("companions") if _given(e.get("companions")) else []
    if (not isinstance(companions, list) or not all(pkg_name_ok(x) and x != pkg for x in companions)
            or (companions and src != "repo")):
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
    except jsonio.JsonError as e:
        err(f"ignoring {path}: invalid JSON ({e})")
        return None
    if isinstance(doc, list):
        return doc
    err(f"ignoring {path}: not a JSON array")
    return None


def source_change(shipped, mine):
    """Why the user's entry mine may not be merged over the shipped entry
    of the same pkg, or "": it takes a shipped repo app off the repo. A
    shipped repo app is installed from Omarchy's repo, its package signed;
    a user's apps.json could otherwise make it a vendor-pkg row, whose
    package nothing signs, without the row saying so. The user can still
    add an entry of their own under a pkg Omabump does not ship."""
    if shipped is None or shipped.get("source") != "repo" or "source" not in mine or mine["source"] == "repo":
        return ""
    new = jsonio.compact(mine["source"])[:40]
    return (f"it changes the source Omabump ships, Omarchy's repo with its signed package, from \"repo\" to {new}; "
            "Omabump keeps its own entry (add yours under a pkg Omabump does not ship)")


def repo_names(shipped):
    """The package names shipped repo entries name: each one's pkg,
    installed and companion names."""
    out = set()
    for e in shipped:
        if not isinstance(e, dict) or e.get("source") != "repo":
            continue
        if isinstance(e.get("pkg"), str):
            out.add(e["pkg"])
        inst = e.get("installed")
        if isinstance(inst, list):
            out.update(x for x in inst if isinstance(x, str))
        comp = e.get("companions")
        if isinstance(comp, list):
            out.update(x for x in comp if isinstance(x, str))
    return out


def repo_name_taken(names, merged):
    """Why the user's entry, merged as merged, may not stand, or "": under
    a source other than "repo" it names, as its pkg or among its installed
    names, a package a shipped repo entry names (names, repo_names). It
    would otherwise reach that package (Update or --switch of it, found by
    that name) from a route whose package nothing signs, with the shipped
    entry disabled or not."""
    if merged.get("source") == "repo":
        return ""
    inst = merged.get("installed")
    named = [merged.get("pkg")] + (inst if isinstance(inst, list) else [])
    hit = next((n for n in named if isinstance(n, str) and n in names), None)
    if hit is None:
        return ""
    src = jsonio.compact(merged.get("source", ""))[:40]
    return (f"it names {jsonio.compact(hit)}, a package Omabump ships from Omarchy's repo with its signed package, "
            f"under the source {src}; name it only under \"source\": \"repo\"")


def apps_table(shipped_path, user_path, err):
    """The app table, a list of App, or [] when the shipped file cannot be
    read. The user's entries are merged over the shipped ones by pkg, field
    by field, except one that takes a shipped repo entry off the repo
    (source_change), or that names a shipped repo package under another
    source (repo_name_taken): that one is ignored, named on err and in the
    row's error. Each entry the rules refuse is named on err. Your
    apps.json is configuration you trust (its command feeds run as you):
    this keeps a slip in it from moving a signed package to an unsigned
    route, it is no boundary against it."""
    user = user_apps_ok(user_path, err)
    try:
        shipped = jsonio.read(shipped_path)
    except jsonio.JsonError:
        return []
    if not isinstance(shipped, list):
        return []
    by = {}
    user_feed = set()
    shipped_by = {}
    refused = {}
    names = repo_names(shipped)
    for e, mine in [(e, False) for e in shipped] + [(e, True) for e in user or []]:
        if not isinstance(e, dict) or not isinstance(e.get("pkg"), str):
            continue
        why = ""
        if mine:
            why = (source_change(shipped_by.get(e["pkg"]), e)
                   or repo_name_taken(names, {**by.get(e["pkg"], {}), **e}))
        if not mine:
            shipped_by[e["pkg"]] = {**shipped_by.get(e["pkg"], {}), **e}
        elif why:
            refused[e["pkg"]] = f"your apps.json entry is ignored: {why}"
            err(f"ignoring your apps.json entry for {jsonio.compact(e['pkg'])}: {why}")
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
            app = App.from_entry(e, pkg in user_feed)
            if pkg in refused:
                app = dataclasses.replace(app, table_error=refused[pkg])
            out.append(app)
    return out
