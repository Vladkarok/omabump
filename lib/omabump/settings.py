"""The widget's settings in shell.json (load_quiet), and the omarchy-pkgs
pin of pins.json (pkgs_pin)."""

import os
import re

from . import jqlike
from .env import PLUGIN_ID
from .text import app_id_ok, ref_ok, skip_version_ok

QUIET_MAX = 200
SHELL_MAX = 1048576
_HEX40 = re.compile(r"[0-9a-f]{40}")


def _flag(v):
    """load_quiet's flag: a boolean, or "true"/"false" in any case and
    blanks; else None."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        s = re.sub(r"^\s+", "", v)
        s = re.sub(r"\s+$", "", s)
        s = "".join(c.lower() if "A" <= c <= "Z" else c for c in s)
        if s in ("true", "false"):
            return s
    return None


def _entry(doc):
    """The widget's entry of one shell.json document, as load_quiet's jq
    reads it."""
    found = []
    bar = jqlike.get(doc, "bar") if isinstance(doc, dict) else None
    layout = jqlike.get(bar, "layout") if isinstance(bar, dict) else None
    if isinstance(layout, dict):
        for side in ("left", "center", "right"):
            v = layout.get(side)
            if isinstance(v, list):
                found.extend(v)
    plugins = doc.get("plugins") if isinstance(doc, dict) else None
    if isinstance(plugins, list):
        found.extend(plugins)
    entry = next((e for e in found if isinstance(e, dict) and e.get("id") == PLUGIN_ID), {})
    muted_v = entry.get("mutedApps")
    muted = [m for m in muted_v if isinstance(m, str)] if isinstance(muted_v, list) else []
    skipped_v = entry.get("skippedVersions")
    skipped = [(k, v) for k, v in skipped_v.items() if isinstance(v, str)] if isinstance(skipped_v, dict) else []

    def flag(key):
        f = _flag(entry.get(key))
        return f if f is not None else ""

    cap = ""
    if len(muted) > QUIET_MAX or len(skipped) > QUIET_MAX:
        cap = f"more than {QUIET_MAX} muted or skipped entries; using the first {QUIET_MAX}"
    return {"muted": muted[:QUIET_MAX], "skipped": skipped[:QUIET_MAX], "cap": cap,
            "notify": flag("notify"), "showCli": flag("showCli"), "buildAhead": flag("buildAhead")}


class Settings:
    """Muted rows, skipped versions and the notify, showCli and buildAhead
    settings (each "true", "false" or "" when unset)."""

    def __init__(self):
        self.muted = []
        self.skipped = {}
        self.notify = ""
        self.show_cli = ""
        self.build_ahead = ""

    def is_muted(self, pkg):
        return pkg in self.muted


def load_quiet(shell_json, err):
    """Reads the settings, saying on err (a callable taking a line) what it
    ignores."""
    s = Settings()
    if not os.path.isfile(shell_json):
        return s
    try:
        with open(shell_json, "rb") as f:
            data = f.read(SHELL_MAX + 1)
    except OSError:
        data = b""
    if len(data) > SHELL_MAX:
        err(f"ignoring {shell_json}: larger than 1 MiB")
        return s
    text = jqlike.decode(data)
    try:
        docs = jqlike.loads_all(text)
    except jqlike.JqError:
        err(f"ignoring {shell_json}: not JSON")
        return s
    entries = [_entry(d) for d in docs]
    # Several documents give several lines, as jq prints one per document.
    for e in entries:
        if e["cap"]:
            err(f"{shell_json}: {e['cap']}")
    s.notify = "\n".join(e["notify"] for e in entries)
    s.show_cli = "\n".join(e["showCli"] for e in entries)
    s.build_ahead = "\n".join(e["buildAhead"] for e in entries)
    ids = []
    for e in entries:
        for i in e["muted"]:
            if "\n" in i:
                continue
            if app_id_ok(i):
                ids.append(i)
            else:
                err(f"ignoring muted id {jqlike.dumps(i)}")
    pairs = []
    for e in entries:
        for k, v in e["skipped"]:
            if "\t" in k + v or "\n" in k + v:
                continue
            if app_id_ok(k) and skip_version_ok(v):
                pairs.append((k, v))
            else:
                err(f"ignoring skipped entry {jqlike.dumps(k + '=' + v)}")
    s.muted = sorted(set(ids))
    for k, v in pairs:
        s.skipped[k] = v
    return s


class Pins:
    """pkgs_pin's answer: base (the 40-hex commit, "" when unusable),
    follow, ref and error."""

    def __init__(self):
        self.base = ""
        self.follow = False
        self.ref = ""
        self.error = ""


def load_pins(shipped, user, err):
    p = Pins()
    user_doc = None
    if os.path.isfile(user):
        try:
            docs = jqlike.loads_all(jqlike.read_file(user) or "")
        except jqlike.JqError:
            docs = []
        if len(docs) == 1 and isinstance(docs[0], dict):
            user_doc = docs[0]
        else:
            err(f"ignoring {user}: not a JSON object")
    # `. * ($user[0] // {}) | .omarchyPkgs // {}` over the shipped file:
    # anything but an object there fails the jq, and the pin reads as {}.
    try:
        shipped_doc = jqlike.loads_one(jqlike.read_file(shipped) or "")
    except jqlike.JqError:
        shipped_doc = None
    pins = {}
    if isinstance(shipped_doc, dict):
        merged = jqlike.merge_deep(shipped_doc, user_doc if user_doc is not None else {})
        pins = merged.get("omarchyPkgs")
        if not jqlike.truthy(pins):
            pins = {}
    if not isinstance(pins, dict):
        p.error = "omarchyPkgs in pins.json is not an object"
        return p

    def field(name, default):
        v = pins.get(name)
        if not jqlike.truthy(v):
            v = default
        if not isinstance(v, str):
            p.error = f"omarchyPkgs.{name} in pins.json is not a string"
            return None
        # $(...) drops trailing newlines.
        return v.rstrip("\n")

    follow = field("follow", "")
    if follow is None:
        return p
    if follow == "master":
        p.follow = True
        p.ref = "refs/heads/master"
        return p
    if follow:
        p.error = f"omarchyPkgs.follow '{follow}' is not \"master\""
        return p
    base = field("commit", "")
    if base is None:
        return p
    ref = field("ref", "refs/heads/master")
    if ref is None:
        return p
    if not ref_ok(ref):
        p.error = f"the omarchy-pkgs pin ref '{ref}' is not a refs/ name"
        return p
    p.ref = ref
    if not _HEX40.fullmatch(base):
        p.error = f"the omarchy-pkgs pin '{base}' is not a 40-hex commit"
        return p
    p.base = base
    return p
