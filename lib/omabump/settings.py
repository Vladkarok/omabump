"""The widget's settings in shell.json (load_quiet), and the omarchy-pkgs
pin of pins.json (load_pins), each read into its model once."""

import dataclasses
import os
import re

from . import jsonio
from .env import PLUGIN_ID
from .text import app_id_ok, ref_ok, skip_version_ok
from .vercmp import newer

QUIET_MAX = 200
SHELL_MAX = 1048576
# The most characters of skippedVersions handed to the shell: it goes as one
# argument, which Linux keeps under 128 KiB, escapes included.
SKIPS_MAX = 20000
_HEX40 = re.compile(r"[0-9a-f]{40}")
# The shell bar's sections, in the order they run along it, and tray.
BAR_SECTIONS = ("left", "centerBegin", "center", "centerEnd", "right", "tray")


def _flag(v):
    """A setting's flag: a boolean, or "true" or "false" in any letter
    case with blanks around it, as the shell's settings editor may write
    it; None for anything else (not set)."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "false"):
            return s == "true"
    return None


@dataclasses.dataclass
class Settings:
    """The widget's entry in shell.json: muted rows, skipped versions, and
    the notify, showCli and buildAhead flags (None when not set)."""
    muted: list = dataclasses.field(default_factory=list)
    skipped: dict = dataclasses.field(default_factory=dict)
    notify: bool | None = None
    show_cli: bool | None = None
    build_ahead: bool | None = None


def _entry(doc):
    """The widget's entry in shell.json: in a section of the bar's layout,
    the shell's own in the order they run along the bar (BarModel.js
    sections), then any other a later shell adds; or in the plugins list;
    {} when it has none."""
    found = []
    bar = doc.get("bar")
    layout = bar.get("layout") if isinstance(bar, dict) else None
    if isinstance(layout, dict):
        keys = [k for k in BAR_SECTIONS if k in layout] + [k for k in layout if k not in BAR_SECTIONS]
        for k in keys:
            v = layout[k]
            if isinstance(v, list):
                found.extend(v)
    plugins = doc.get("plugins")
    if isinstance(plugins, list):
        found.extend(plugins)
    return next((e for e in found if isinstance(e, dict) and e.get("id") == PLUGIN_ID), {})


def skips_with(shell_json, left):
    """(skippedVersions, why): the setting as shell.json has it now, whole,
    with each {row id: version} of left merged in, for the shell to save;
    None and why when it cannot be read or holds no entry of the widget. A
    skip that is there of a version newer than left's stays."""
    try:
        with open(shell_json, "rb") as f:
            data = f.read(SHELL_MAX + 1)
    except OSError as e:
        return None, f"cannot read {shell_json}: {e.strerror}"
    if len(data) > SHELL_MAX:
        return None, f"{shell_json} is larger than 1 MiB"
    try:
        doc = jsonio.loads(jsonio.decode(data))
    except jsonio.JsonError:
        return None, f"{shell_json} is not JSON"
    entry = _entry(doc) if isinstance(doc, dict) else {}
    if not entry:
        return None, f"{shell_json} has no Omabump widget"
    skips = entry.get("skippedVersions")
    skips = dict(skips) if isinstance(skips, dict) else {}
    for row, version in left.items():
        have = skips.get(row)
        if not (skip_version_ok(have) and newer(have, version)):
            skips[row] = version
    if len(jsonio.compact(skips)) > SKIPS_MAX:
        return None, f"skippedVersions in {shell_json} is too large"
    if len(skips) > QUIET_MAX:
        return None, f"{shell_json} would skip more than {QUIET_MAX} versions"
    return skips, ""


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
    try:
        doc = jsonio.loads(jsonio.decode(data))
    except jsonio.JsonError:
        err(f"ignoring {shell_json}: not JSON")
        return s
    entry = _entry(doc) if isinstance(doc, dict) else {}
    muted = entry.get("mutedApps")
    muted = [m for m in muted if isinstance(m, str)] if isinstance(muted, list) else []
    skipped = entry.get("skippedVersions")
    skipped = [(k, v) for k, v in skipped.items() if isinstance(v, str)] if isinstance(skipped, dict) else []
    if len(muted) > QUIET_MAX or len(skipped) > QUIET_MAX:
        err(f"{shell_json}: more than {QUIET_MAX} muted or skipped entries; using the first {QUIET_MAX}")
    for i in muted[:QUIET_MAX]:
        if "\n" in i:
            continue
        if app_id_ok(i):
            s.muted.append(i)
        else:
            err(f"ignoring muted id {jsonio.compact(i)}")
    for k, v in skipped[:QUIET_MAX]:
        if "\t" in k + v or "\n" in k + v:
            continue
        if app_id_ok(k) and skip_version_ok(v):
            s.skipped[k] = v
        else:
            err(f"ignoring skipped entry {jsonio.compact(k + '=' + v)}")
    s.muted = sorted(set(s.muted))
    s.notify, s.show_cli, s.build_ahead = (_flag(entry.get(k)) for k in ("notify", "showCli", "buildAhead"))
    return s


@dataclasses.dataclass
class Pins:
    """pins.json's omarchy-pkgs pin: base (the 40-hex commit, "" when
    there is none to use), follow (master instead of a pin), ref (where
    the pinned commit is fetched from) and error (why the pin cannot be
    used)."""
    base: str = ""
    follow: bool = False
    ref: str = ""
    error: str = ""
    # The commit is the user's pins.json's, not the shipped one: Build now
    # needs it on origin's ref (pkgs.Clone.pin_on_origin).
    user_commit: bool = False


def load_pins(shipped, user, err):
    """The pin of the shipped pins.json with the user's merged over it,
    key by key within omarchyPkgs."""
    user_pins = {}
    if os.path.isfile(user):
        try:
            doc = jsonio.read(user)
        except jsonio.JsonError:
            doc = None
        if isinstance(doc, dict):
            user_pins = doc.get("omarchyPkgs")
        else:
            err(f"ignoring {user}: not a JSON object")
    try:
        shipped_doc = jsonio.read(shipped)
    except jsonio.JsonError:
        shipped_doc = None
    pins = shipped_doc.get("omarchyPkgs") if isinstance(shipped_doc, dict) else None
    # A user's value replaces the shipped one, unless both are objects:
    # those are merged.
    if user_pins is not None and user_pins is not False:
        pins = {**pins, **user_pins} if isinstance(pins, dict) and isinstance(user_pins, dict) else user_pins
    if pins is None or pins is False or not isinstance(shipped_doc, dict):
        pins = {}
    p = Pins()
    if not isinstance(pins, dict):
        p.error = "omarchyPkgs in pins.json is not an object"
        return p

    def field(name, default):
        v = pins.get(name)
        if v is None or v is False:
            return default
        if not isinstance(v, str):
            p.error = f"omarchyPkgs.{name} in pins.json is not a string"
            return None
        return v

    follow = field("follow", "")
    if follow is None:
        return p
    if follow == "master":
        return Pins(follow=True, ref="refs/heads/master")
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
    shipped_pins = shipped_doc.get("omarchyPkgs")
    shipped_base = shipped_pins.get("commit") if isinstance(shipped_pins, dict) else None
    p.user_commit = base.lower() != (shipped_base.lower() if isinstance(shipped_base, str) else None)
    return p
