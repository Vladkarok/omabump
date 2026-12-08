"""Omarchy's package repo [omarchy]: its Server from pacman-conf, and its
database, read once a check as text (repo_server_find, repo_load)."""

import os
import re

from . import procs
from .i18n import part
from .text import full_version_ok, pkg_name_ok

REPO_NAME = "omarchy"
REPO_DB_MAX = "8M"
REPO_DESC_MAX = 64 * 1024 * 1024
REPO_FIELD_MAX = 128
_SERVER = re.compile(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%+-]+)*")
_SUM = re.compile(r"[0-9a-f]{64}")
_REST = re.compile(r"([a-z0-9_]+)\.pkg\.tar\.(zst|xz|gz|bz2|lz4)")
_KEY = re.compile(r"%[A-Z0-9]+%")


def entry_ok(name, version, file, sum_, arch):
    if len(name) > REPO_FIELD_MAX or len(version) > REPO_FIELD_MAX:
        return False
    if not (pkg_name_ok(name) and full_version_ok(version) and _SUM.fullmatch(sum_)):
        return False
    if "/" in file or ".." in file:
        return False
    prefix = f"{name}-{version}-"
    if not file.startswith(prefix):
        return False
    m = _REST.fullmatch(file[len(prefix):])
    return bool(m) and m.group(1) in ("any", arch)


def db_entries(text, arch):
    """The (name, version, file, sha256) of each package desc in the
    database's text (bsdtar -xO of it) that entry_ok takes."""
    out = []
    fn = nm = vr = sh = ""
    bad = False
    key = ""

    def flush():
        nonlocal fn, nm, vr, sh, bad
        if not bad and fn and nm and vr and sh:
            out.append((nm, vr, fn, sh))
        fn = nm = vr = sh = ""
        bad = False

    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    for line in lines:
        if line.endswith("\r"):
            line = line[:-1]
        if _KEY.fullmatch(line):
            key = line
            if key == "%FILENAME%":
                flush()
            continue
        if line == "":
            key = ""
            continue
        if key == "%FILENAME%":
            bad = bad or fn != ""
            fn = line
        elif key == "%NAME%":
            bad = bad or nm != ""
            nm = line
        elif key == "%VERSION%":
            bad = bad or vr != ""
            vr = line
        elif key == "%SHA256SUM%":
            bad = bad or sh != ""
            sh = line
    flush()
    taken = []
    for name, version, file, sum_ in out:
        # The bash reads each line with IFS=tab: a field holding a tab
        # splits there, and entry_ok refuses what that leaves.
        fields = [f for f in "\t".join((name, version, file, sum_)).split("\t") if f != ""]
        if len(fields) < 4:
            fields += [""] * (4 - len(fields))
        name, version, file = fields[0], fields[1], fields[2]
        sum_ = "\t".join(fields[3:])
        if entry_ok(name, version, file, sum_, arch):
            taken.append((name, version, file, sum_))
    return taken


class Repo:
    """repo_load's answer: state ready, none or failed; server; error and
    error_parts; entries name -> (version, file, sha256), or None for a name
    listed twice."""

    def __init__(self):
        self.state = ""
        self.server = ""
        self.error = ""
        self.error_parts = []
        self.entries = {}

    def server_find(self):
        """0 found, 1 no such repo (or no https Server), 2 pacman-conf could
        not read pacman.conf."""
        self.server = ""
        self.error_parts = []
        r = procs.run(["pacman-conf", "--repo", REPO_NAME, "Server"], timeout=10, kill_after=None)
        errtext = r.err.decode("utf-8", "surrogateescape")
        notconf = f"repo '{REPO_NAME}' not configured"
        if r.rc and notconf not in errtext:
            lines = errtext.split("\n")
            if errtext.endswith("\n"):
                lines.pop()
            why = next((line for line in lines if notconf not in line), "")
            why = "".join(c for c in why if " " <= c <= "~")[:200]
            if not why:
                why = f"exit {r.rc}"
            self.error = f"pacman-conf could not read pacman.conf: {why}"
            self.error_parts = []
            return 2
        servers = r.text.rstrip("\n")
        if not servers:
            self.error = f"No [{REPO_NAME}] repo in pacman.conf"
            self.error_parts = part("note.noRepo", REPO_NAME)
            return 1
        for line in servers.split("\n"):
            if line.endswith("/"):
                line = line[:-1]
            if _SERVER.fullmatch(line) and ".." not in line:
                self.server = line
                return 0
        self.error = f"No https Server for [{REPO_NAME}] in pacman.conf"
        self.error_parts = part("note.noHttpsServer", REPO_NAME)
        return 1

    def load(self, net, scratch_dir, arch):
        self.entries = {}
        self.error = ""
        rc = self.server_find()
        if rc == 2:
            self.state = "failed"
            return False
        if rc:
            self.state = "none"
            return False
        db = os.path.join(scratch_dir, "repo.db")
        try:
            with open(db, "wb") as f:
                r = net.fetch(["-fsSL", f"{self.server}/{REPO_NAME}.db"], max_size=REPO_DB_MAX, stdout_file=f)
            rc = r.rc
            if rc == 0:
                t = procs.run(["bsdtar", "-xOf", db], timeout=30, kill_after=5, capture_err=False,
                              limit=REPO_DESC_MAX)
                entries = db_entries(t.out.decode("utf-8", "surrogateescape"), arch) if t.rc == 0 else []
        finally:
            try:
                os.unlink(db)
            except OSError:
                pass
        if rc:
            self.state = "failed"
            self.error = f"could not fetch Omarchy's repo database from {self.server} (curl exit {rc})"
            return False
        if not entries:
            self.state = "failed"
            self.error = f"Omarchy's repo database from {self.server} could not be read"
            return False
        for name, version, file, sum_ in entries:
            if name in self.entries:
                self.entries[name] = None
            else:
                self.entries[name] = (version, file, sum_)
        self.state = "ready"
        return True

    def lookup(self, name):
        """(version, file, sha256) of the repo's package, or None."""
        if self.state != "ready":
            return None
        return self.entries.get(name)
