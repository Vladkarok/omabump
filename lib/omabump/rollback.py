"""Previous signed package archives in pacman's CacheDir, for Rollback.

Only regular files with a sibling regular .sig file count: pacman -U on a
local archive does not require a signature under LocalFileSigLevel = Optional,
so Omabump offers and runs Rollback only for cached packages signed by a key
pacman trusts.
"""

import os
import re
import stat

from .text import full_version_ok, pkg_name_ok
from .vercmp import newer, vercmp

_PKG_SUFFIX = re.compile(r"\.pkg\.tar(?:\.(?:zst|xz|gz|bz2|lz4|lzo|lz))?\Z")


def parse_pkg_filename(filename):
    """Parses a pacman package archive filename into (pkg, full_version, arch),
    or None. In Arch packaging neither pkgver nor pkgrel contains '-', so
    splitting the stem from the right on 3 hyphens is unambiguous even for
    hyphenated package names (e.g. opencode-desktop-2.5.1-1-x86_64)."""
    if not isinstance(filename, str) or "/" in filename:
        return None
    m = _PKG_SUFFIX.search(filename)
    if not m:
        return None
    stem = filename[:m.start()]
    parts = stem.rsplit("-", 3)
    if len(parts) != 4:
        return None
    name, pkgver, pkgrel, arch = parts
    version = f"{pkgver}-{pkgrel}"
    if not pkg_name_ok(name) or not full_version_ok(version) or not arch:
        return None
    return name, version, arch


def _is_regular(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode)


def scan_cache_dirs(cache_dirs, arch):
    """Scans pacman cache directories once and returns {pkg: [(version, path, sig), ...]}
    for every regular package archive of matching arch ('any' or arch) that has
    a sibling regular .sig file. Entries per pkg are sorted newest-first."""
    by_pkg = {}
    seen_ver = {}
    allowed_arch = {arch, "any"} if arch else {"any"}
    for directory in cache_dirs:
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        name_set = set(names)
        for fname in sorted(names):
            if fname.endswith(".sig"):
                continue
            sig_name = fname + ".sig"
            if sig_name not in name_set:
                continue
            parsed = parse_pkg_filename(fname)
            if parsed is None:
                continue
            pkg, version, farch = parsed
            if farch not in allowed_arch:
                continue
            path = os.path.join(directory, fname)
            sig = os.path.join(directory, sig_name)
            if not (_is_regular(path) and _is_regular(sig)):
                continue
            key = (pkg, version)
            if key in seen_ver:
                continue
            seen_ver[key] = True
            by_pkg.setdefault(pkg, []).append((version, path, sig))
    for pkg, items in by_pkg.items():
        items.sort(key=lambda it: _VerKey(it[0]), reverse=True)
    return by_pkg


class _VerKey:
    """Sort key using pacman's vercmp order."""
    __slots__ = ("v",)

    def __init__(self, v):
        self.v = v

    def __lt__(self, other):
        return vercmp(self.v, other.v) < 0

    def __eq__(self, other):
        return vercmp(self.v, other.v) == 0


def find_rollback_set(pkg_name, installed_version, companions_installed, cache_index):
    """Finds the newest cached version strictly older than installed_version
    for pkg_name, together with matching cached archives for any installed
    companion package whose installed version is newer than that candidate
    (split packages such as opencode and opencode-desktop).

    Returns (target_version, [(name, installed_ver, path, sig), ...]) or None."""
    if not pkg_name or not installed_version:
        return None
    candidates = [it for it in cache_index.get(pkg_name, ()) if newer(installed_version, it[0])]
    if not candidates:
        return None
    for ver, path, sig in candidates:
        group = [(pkg_name, installed_version, path, sig)]
        ok = True
        for comp_name, comp_ver in companions_installed:
            if not comp_name or comp_name == pkg_name or not comp_ver:
                continue
            if comp_ver == ver:
                continue
            if not newer(comp_ver, ver):
                # Companion is already older than this candidate: rolling primary
                # to ver would leave split packages mismatched or require upgrading
                # the companion.
                ok = False
                break
            match = next((it for it in cache_index.get(comp_name, ()) if it[0] == ver), None)
            if match is None:
                ok = False
                break
            group.append((comp_name, comp_ver, match[1], match[2]))
        if ok:
            return ver, group
    return None
