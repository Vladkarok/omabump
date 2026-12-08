"""What is installed of an app (installed_app in omabump-common): a mise
tool's active version, Omabump's own manifest, an npm package or AppImage
that updates itself, or a pacman package."""

import os
import re
import shutil
import stat

from . import jqlike, procs
from .apps import route
from .mise import active
from .text import bash_read, home_path_ok, skip_version_ok, version_ok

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
    text = jqlike.read_file(path)
    if text is None:
        return None
    try:
        docs = jqlike.loads_all(text)
    except jqlike.JqError:
        return None
    vals = [d.get("version") for d in docs if isinstance(d, dict) and isinstance(d.get("version"), str)]
    v = jqlike.subst("\n".join(vals))
    return v if skip_version_ok(v) else None


class Installed:
    """installed_from for one run: pacman's list of installed packages read
    once, on first need."""

    def __init__(self, env, mise_ls):
        self.env = env
        self.mise_ls = mise_ls
        self._pacman = None

    def pacman_line(self, name):
        if self._pacman is None:
            # A listing taken while pacman is busy can miss a package being
            # replaced; ask per name then, as bash does, row by row.
            busy = self.env.pacman_busy()
            r = procs.run(["pacman", "-Q"])
            if r.rc == 0 and not busy and not self.env.pacman_busy():
                table = {}
                for line in r.text.split("\n"):
                    first = line.split(" ", 1)[0]
                    if first and first not in table:
                        table[first] = line
                self._pacman = table
            else:
                self._pacman = False
        if self._pacman is False:
            r = procs.run(["pacman", "-Q", "--", name])
            if r.rc != 0:
                return None
            line = jqlike.subst(r.text)
            return line if line.split(" ", 1)[0] == name else None
        return self._pacman.get(name)

    def package(self, names):
        for name in names:
            if not name:
                continue
            line = self.pacman_line(name)
            if line is not None:
                return line
        return None

    def self_version(self):
        text = jqlike.read_file(os.path.join(self.env.plugin_dir, "manifest.json"))
        if text is None:
            return ""
        try:
            docs = jqlike.loads_all(text)
        except jqlike.JqError:
            return ""
        out = []
        for d in docs:
            v = jqlike.index(d, "version") if isinstance(d, (dict, type(None))) else None
            if not isinstance(d, (dict, type(None))):
                return ""
            out.append(jqlike.raw(v if jqlike.truthy(v) else ""))
        return jqlike.subst("\n".join(out))

    def appimage(self, app):
        rel = app.get("appImage")
        rel = rel if isinstance(rel, str) else ""
        if not home_path_ok(rel):
            return None
        path = home_file(self.env.home, rel, APPIMAGE_MAX_BYTES)
        if path is None:
            return None
        return f"{rel} {appimage_version(path) or ''}"

    def npm(self, app):
        rel = app.get("npmPackage")
        rel = rel if isinstance(rel, str) else ""
        if not home_path_ok(rel):
            return None
        path = home_file(self.env.home, rel + "/package.json", NPM_PACKAGE_MAX_BYTES)
        if path is None:
            return None
        return f"{rel} {npm_package_version(path) or ''}"

    def of(self, app):
        """(installed name, version) of the app, or None when it is not
        installed."""
        source = app.get("source")
        source = source if jqlike.truthy(source) else ""
        if route(source, "installed", "mise"):
            a = active(app, self.mise_ls)
            if a is None:
                return None
            line = f"{a[0]} {a[1]}".split("\n")[0]
            if not line:
                return None
        elif route(source, "installed", "manifest"):
            v = self.self_version()
            if not version_ok(v):
                return None
            line = f"omabump {v}"
        else:
            inst = app.get("installed")
            names = inst if jqlike.truthy(inst) else [app.get("pkg")]
            names = " ".join(jqlike.tostring(n) if n is not None else "" for n in names).split()
            npm = app.get("npmPackage")
            image = app.get("appImage")
            line = None
            if isinstance(npm, str) and npm:
                line = self.npm(app)
            if line is None:
                line = self.package(names)
            if line is None and isinstance(image, str) and image:
                line = self.appimage(app)
            if line is None:
                return None
        _, name, version = bash_read(f"{jqlike.tostring(source)} {line}", 3)
        return name, version
