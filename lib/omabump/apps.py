"""The app table: apps.json with the user's file merged over it, each
entry held to the rules (apps_table), and the routes (route_table)."""

import os

from . import jqlike
from .text import (home_path_ok, notes_ok, pkg_name_ok, tool_name_ok)

APP_ENTRY_MAX = 65536

# route: versions, newest, installed, switch, section, build
ROUTES = {
    "repo": ("vercmp", "repo", "pacman", "yes", "desktop", "yes"),
    "vendor-pkg": ("vercmp", "feed", "pacman", "yes", "desktop", "no"),
    "indicator": ("vercmp", "feed", "pacman", "no", "desktop", "no"),
    "mise": ("exact", "mise", "mise", "no", "cli", "no"),
    "self": ("exact", "feed", "manifest", "no", "plugin", "no"),
}
_FACTS = ("versions", "newest", "installed", "switch", "section", "build")
FILE_SOURCES = ("repo", "vendor-pkg", "indicator", "mise")

SELF_APP = {"pkg": "self:omabump", "label": "Omabump", "source": "self",
            "feed": {"type": "github-release", "repo": "vladkarok/omabump"}}

DROP_WHY = ("a pkg, installed or tool name with characters Omabump does not accept, an appImage or npmPackage "
            "that is not a ~/ path Omabump accepts, an updateBlocked or selfUpdate too long, a source other than "
            "repo, vendor-pkg, mise or indicator, a build that is not true or false, a section other than desktop "
            "or cli, or a releaseNotes that is not an https link Omabump accepts")


def route(source, fact, value):
    """True when the route of source has fact at value; a source no route
    names has none."""
    r = ROUTES.get(source) if isinstance(source, str) else None
    return r is not None and r[_FACTS.index(fact)] == value


def route_fact(source, fact):
    r = ROUTES.get(source) if isinstance(source, str) else None
    return r[_FACTS.index(fact)] if r else None


def string_versions(source):
    return route(source, "versions", "exact")


def route_section(obj):
    """The section of a row or entry: the one it names, else its
    source's, else desktop."""
    s = obj.get("section")
    if s in ("desktop", "cli", "plugin"):
        return s
    src = obj.get("source")
    if isinstance(src, str) and src in ROUTES:
        return ROUTES[src][4]
    return "desktop"


def route_rank(obj):
    return {"desktop": 0, "cli": 1, "plugin": 2}[route_section(obj)]


def build_allowed(app):
    return route(app.get("source"), "build", "yes") and app.get("build") is True


def has_feed(app):
    return isinstance(app.get("feed"), dict)


def entry_ok(e):
    """jq_name_rules' entry_ok."""
    pkg = e.get("pkg")
    src = e.get("source")
    pkg_ok = pkg_name_ok(pkg)
    id_ok = pkg_ok or (isinstance(pkg, str) and pkg.startswith("mise:") and pkg_name_ok(pkg[5:]))
    if not id_ok or not (pkg_ok or src == "mise"):
        return False
    if not (isinstance(src, str) and src in FILE_SOURCES):
        return False
    build = e.get("build")
    if jqlike.truthy(build) and not isinstance(build, bool):
        return False
    section = e.get("section")
    section = section if jqlike.truthy(section) else "cli"
    if section not in ("desktop", "cli"):
        return False
    if src == "mise" and section != "cli":
        return False
    installed = e.get("installed")
    installed = installed if jqlike.truthy(installed) else []
    if not isinstance(installed, list) or not all(pkg_name_ok(x) for x in installed):
        return False
    tool = e.get("tool")
    tools = _flatten([tool]) if jqlike.truthy(tool) else []
    if not all(tool_name_ok(t) for t in tools):
        return False
    for key, limit in (("updateBlocked", 200), ("selfUpdate", 100)):
        v = e.get(key)
        v = v if jqlike.truthy(v) else ""
        if not (isinstance(v, str) and len(v) <= limit):
            return False
    for key in ("appImage", "npmPackage"):
        v = e.get(key)
        v = v if jqlike.truthy(v) else ""
        if v != "" and not (src != "mise" and home_path_ok(v)):
            return False
    notes = e.get("releaseNotes")
    notes = notes if jqlike.truthy(notes) else ""
    if notes != "" and not notes_ok(notes):
        return False
    return True


def _flatten(v):
    out = []
    for x in v:
        if isinstance(x, list):
            out.extend(_flatten(x))
        else:
            out.append(x)
    return out


def user_apps_ok(path, err):
    """The user's apps.json as a list when it is one JSON array, else None
    (with a line on err when the file is there)."""
    if not os.path.isfile(path):
        return None
    try:
        docs = jqlike.loads_all(jqlike.read_file(path) or "")
    except jqlike.JqError:
        docs = []
    if len(docs) == 1 and isinstance(docs[0], list):
        return docs[0]
    err(f"ignoring {path}: not a JSON array")
    return None


def apps_table(shipped_path, user_path, err):
    """The app table, or [] when the shipped file cannot be read. Each
    entry the rules refuse is named on err."""
    user = user_apps_ok(user_path, err)
    try:
        shipped = jqlike.loads_one(jqlike.read_file(shipped_path) or "")
    except jqlike.JqError:
        return []
    if isinstance(shipped, dict):
        shipped = list(shipped.values())
    if not isinstance(shipped, list):
        return []
    merged = []
    for a in shipped:
        if isinstance(a, dict):
            a = dict(a)
            a.pop("_userFeed", None)
            merged.append(a)
    for a in (user or []):
        if isinstance(a, dict):
            a = dict(a)
            a.pop("_userFeed", None)
            if "feed" in a:
                a["_userFeed"] = True
            merged.append(a)
    order, by = [], {}
    for a in merged:
        pkg = a.get("pkg")
        if not isinstance(pkg, str):
            continue
        if pkg in by:
            by[pkg] = {**by[pkg], **a}
        else:
            order.append(pkg)
            by[pkg] = a
    table = [by[p] for p in order if by[p].get("disabled") is not True]
    out = []
    for e in table:
        if not entry_ok(e):
            err(f"ignoring app {jqlike.dumps(e.get('pkg'))}: {DROP_WHY}")
        elif jqlike.utf8len(e) > APP_ENTRY_MAX:
            err(f"ignoring app {jqlike.dumps(e.get('pkg'))}: its entry is larger than {APP_ENTRY_MAX} bytes")
        else:
            out.append(e)
    return out


def app_label(app):
    """`.label // .pkg` as jq -r prints it, trailing newlines dropped."""
    v = app.get("label")
    if not jqlike.truthy(v):
        v = app.get("pkg")
    return jqlike.subst(jqlike.raw(v))


def self_update_text(app, label):
    t = app.get("selfUpdate")
    t = t if isinstance(t, str) else ""
    return t if t else f"open {label} to update"
