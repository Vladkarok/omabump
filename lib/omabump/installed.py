"""What is installed of an app (Installed): a mise
tool's active version, Omabump's own manifest, an npm package or AppImage
that updates itself, or a pacman package."""

import os
import re
import shutil
import stat

from . import jsonio, procs
from .apps import route
from .mise import active
from .text import home_path_ok, skip_version_ok, version_ok

APPIMAGE_MAX_BYTES = 2 * 1024 * 1024 * 1024
NPM_PACKAGE_MAX_BYTES = 1024 * 1024
DESKTOP_MAX = 65536
_SIZE = re.compile(r"[0-9]{1,12}")
_VERSION_LINE = re.compile(r"X-AppImage-Version[ \t]*=")


def home_file(home, rel, limit):
    """The full path of ~/<rel> when it is a regular, non-empty file of
    yours, not a symlink, of at most limit bytes; None otherwise."""
    if rel.startswith("~/"):
        rel = rel[2:]
    path = f"{home}/{rel}"
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_size == 0 or st.st_uid != os.getuid():
        return None
    if not _SIZE.fullmatch(str(st.st_size)) or st.st_size > limit:
        return None
    return path


def desktop_version(text):
    """X-AppImage-Version of the one [Desktop Entry] group, or None."""
    group = ""
    entries = found = 0
    v = ""
    for line in text.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        if line.startswith("["):
            group = line.rstrip(" \t")
            if group == "[Desktop Entry]":
                entries += 1
            continue
        if group == "[Desktop Entry]" and _VERSION_LINE.match(line):
            v = re.sub(r"^[^=]*=[ \t]*", "", line, count=1)
            v = v.rstrip(" \t")
            found += 1
    if entries != 1 or found != 1:
        return None
    return v


def appimage_version(path):
    if shutil.which("7z") is None:
        return None
    r = procs.run(["7z", "e", "-so", "-r-", "-x!*/*", "--", path, "*.desktop"], timeout=20, kill_after=5,
                  capture_err=False, limit=DESKTOP_MAX + 1)
    if r.rc != 0:
        return None
    out = r.out.replace(b"\0", b"").rstrip(b"\n")
    if len(out) > DESKTOP_MAX:
        return None
    v = desktop_version(out.decode("utf-8", "surrogateescape"))
    if v is None:
        return None
    if len(v) >= 2 and v[0] in "vV" and "0" <= v[1] <= "9":
        v = v[1:]
    return v if skip_version_ok(v) else None


def npm_package_version(path):
    """The version a package.json names, or None."""
    v = jsonio.read_object(path).get("version")
    return v if skip_version_ok(v) else None


class Installed:
    """installed_from for one run: pacman's list of installed packages read
    once, on first need."""

    def __init__(self, env, mise_ls):
        self.env = env
        self.mise_ls = mise_ls
        self._pacman = None
        self.pacman_error = ""
        self.saw_busy = False

    def pacman_line(self, name):
        if self._pacman is None:
            # A listing taken while pacman is busy can miss a package being
            # replaced; ask per name then, row by row. When pacman is not
            # busy and pacman -Q fails, record the inventory error instead of
            # silently reporting every package as uninstalled.
            busy = self.env.pacman_busy()
            r = procs.run(["pacman", "-Q"])
            busy_after = self.env.pacman_busy()
            if busy or busy_after:
                self.saw_busy = True
            if r.rc == 0 and not busy and not busy_after:
                table = {}
                for line in r.text.split("\n"):
                    first = line.split(" ", 1)[0]
                    if first and first not in table:
                        table[first] = line
                self._pacman = table
            elif not busy and not busy_after and (r.rc >= 126 or r.eline != ""):
                detail = r.eline.split("\n", 1)[0].strip()
                self.pacman_error = f"pacman -Q failed (exit {r.rc}): {detail}" if detail else f"pacman -Q failed (exit {r.rc})"
                self._pacman = {}
            else:
                self._pacman = False
        if self._pacman is False:
            r = procs.run(["pacman", "-Q", "--", name])
            if self.env.pacman_busy():
                self.saw_busy = True
            if r.rc != 0:
                if (r.rc >= 126 or (r.eline != "" and "was not found" not in r.etext)) and not self.saw_busy:
                    detail = r.eline.split("\n", 1)[0].strip()
                    self.pacman_error = f"pacman -Q failed (exit {r.rc}): {detail}" if detail else f"pacman -Q failed (exit {r.rc})"
                    self._pacman = {}
                return None
            line = r.line
            return line if line.split(" ", 1)[0] == name else None
        return self._pacman.get(name)

    def package(self, names):
        """(name, version) of the first of names pacman has installed."""
        for name in names:
            line = self.pacman_line(name)
            if line is not None:
                name, _, version = line.partition(" ")
                return name, version
        return None

    def self_version(self):
        """The version in Omabump's own manifest.json, "" when it names
        none."""
        v = jsonio.read_object(os.path.join(self.env.plugin_dir, "manifest.json")).get("version")
        return v if isinstance(v, str) else ""

    def appimage(self, app):
        rel = app.app_image
        if not home_path_ok(rel):
            return None
        path = home_file(self.env.home, rel, APPIMAGE_MAX_BYTES)
        if path is None:
            return None
        return rel, appimage_version(path) or ""

    def npm(self, app):
        rel = app.npm_package
        if not home_path_ok(rel):
            return None
        path = home_file(self.env.home, rel + "/package.json", NPM_PACKAGE_MAX_BYTES)
        if path is None:
            return None
        return rel, npm_package_version(path) or ""

    def of(self, app):
        """(installed name, version) of the app, or None when it is not
        installed."""
        if route(app.source).installed == "mise":
            a = active(app, self.mise_ls)
            if a is None:
                return None
            tool, version = a
            return tool, version.split("\n", 1)[0].strip(" \t")
        if route(app.source).installed == "manifest":
            v = self.self_version()
            return ("omabump", v) if version_ok(v) else None
        got = None
        if app.npm_package:
            got = self.npm(app)
        if got is None:
            got = self.package(app.installed if app.installed is not None else (app.pkg,))
        if got is None and app.app_image:
            got = self.appimage(app)
        return got
