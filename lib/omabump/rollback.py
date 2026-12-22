"""The version Rollback goes back to, and where its package comes from:
pacman's CacheDir, or the record of what Omabump installed from Omarchy's
repo, whose packages are downloaded again (route_repo.install_rollback).

In a CacheDir only regular files with a sibling regular .sig file count:
pacman -U on a local archive does not require a signature under
LocalFileSigLevel = Optional, so Omabump offers and runs Rollback only for
packages signed by a key pacman trusts.

The record is a file of yours, one per package, that anything running as
you can write, so nothing in it is trusted: it names a version, a file and
a sha256, held to the rules of the repo's own database (repo.entry_ok), and
never a URL. What it names is downloaded from the server pacman is
configured with, and must carry a signature pacman trusts.
"""

import os
import re
import stat
from typing import NamedTuple

from . import jsonio, repo
from .text import full_version_ok, pkg_name_ok
from .vercmp import newer, vercmp

# The entries a package's record keeps, and the most bytes read of one.
RECORD_KEEP = 3
RECORD_MAX = 65536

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


class Entry(NamedTuple):
    """One package of the record: what the repo's database said of it when
    Omabump installed it."""
    version: str
    file: str
    sha256: str


class Item(NamedTuple):
    """One package of a rollback: name, installed at installed, goes back
    to version. path and sig are pacman's cached files, "" when the package
    has to be downloaded: then file and sha256 are the record's."""
    name: str
    installed: str
    version: str
    path: str = ""
    sig: str = ""
    file: str = ""
    sha256: str = ""


def record_file(state_dir, name):
    """The record of the package name (one pkg_name_ok takes: no "/")."""
    return f"{state_dir}/rollback/{name}.json"


def record_read(state_dir, name, arch):
    """The record's entries, the last installed first: those a repo's
    database could hold for name on arch. Anything else in the file, and a
    file that is no such list, counts as nothing."""
    if not pkg_name_ok(name):
        return []
    path = record_file(state_dir, name)
    if not os.path.isfile(path):
        return []
    try:
        doc = jsonio.read(path, RECORD_MAX)
    except jsonio.JsonError:
        return []
    out = []
    for e in doc if isinstance(doc, list) else ():
        got = [e.get(k) for k in Entry._fields] if isinstance(e, dict) else [None]
        if (all(isinstance(v, str) for v in got) and repo.entry_ok(name, *got, arch)
                and all(got[0] != kept.version for kept in out)):
            out.append(Entry(*got))
    return out[:RECORD_KEEP]


def record_with(entries, entry):
    """The record, as its file holds it, once entry is installed: it comes
    first, in place of an earlier one of its version."""
    kept = [entry, *(e for e in entries if e.version != entry.version)]
    return [e._asdict() for e in kept[:RECORD_KEEP]]


def _older(name, installed, cache_index, records):
    """The Items of name older than installed, newest first; a version both
    in pacman's cache and in the record comes from the cache, offline."""
    have = [Item(name, installed, ver, path, sig) for ver, path, sig in cache_index.get(name, ())]
    cached = {it.version for it in have}
    have += [Item(name, installed, e.version, file=e.file, sha256=e.sha256) for e in records.get(name, ())
             if e.version not in cached]
    return sorted((it for it in have if newer(installed, it.version)), key=lambda it: _VerKey(it.version),
                  reverse=True)


def find_rollback_set(pkg_name, installed_version, companions_installed, cache_index, records=None):
    """The newest version strictly older than installed_version for pkg_name
    in pacman's cache (cache_index, scan_cache_dirs' answer) or the record
    (records, {name: record_read's answer}), together with each installed
    companion at exactly that version (split packages such as opencode and
    opencode-desktop), found the same way.

    Returns (version, [Item, ...]), pkg_name's first, or None."""
    if not pkg_name or not installed_version:
        return None
    records = records or {}
    for item in _older(pkg_name, installed_version, cache_index, records):
        group = [item]
        for comp_name, comp_ver in companions_installed:
            if not comp_name or comp_name == pkg_name or not comp_ver or comp_ver == item.version:
                continue
            # None when the companion is older than this version already:
            # going back to it would leave the split packages apart, or
            # need the companion updated.
            match = next((it for it in _older(comp_name, comp_ver, cache_index, records)
                          if it.version == item.version), None)
            if match is None:
                break
            group.append(match)
        else:
            return item.version, group
    return None
