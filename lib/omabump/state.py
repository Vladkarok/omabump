"""status.json and the other state files: the status model (Status, its
omarchyPkgs and its rows), status_load, check_failed, run_recent, the two
writers, and save_json.

status.json is read here into a Status once, and written here from one;
the rest of the checker and the installer work on its attributes. Rows are
kept as dicts (StatusRow): a check carries the last check's rows over as
they are while it runs, and the local refresh changes a few fields of
each, so a row passes through without being rebuilt."""

import dataclasses
import os
import secrets
import string
from typing import TypedDict

from . import jsonio
from .apps import row_section

STATUS_SCHEMA = 1
DUE_SLACK_SEC = 30
_ALNUM = string.ascii_letters + string.digits

# The phases of a check's write: rows still being read, the final write,
# and the write of a run that stops early.
RUNNING, DONE, STOPPED = "running", "done", "stopped"


class StatusRow(TypedDict, total=False):
    """One row of status.json, as docs/internals.md lists its fields and
    the panel reads them."""
    pkg: str
    label: str
    source: str
    section: str
    switchRoute: bool
    installedName: str
    installed: str
    latest: str
    versionFrom: str
    repoVersion: str
    repoFailed: bool
    vendorVersion: str
    updateAvailable: bool
    installable: bool
    ahead: bool
    buildable: bool
    buildNote: str
    buildNoteFrom: str
    held: bool
    holdClause: str
    note: str
    error: str
    noteParts: list | None
    buildNoteParts: list | None
    switchable: bool
    stale: bool
    unchecked: bool
    unread: bool
    skipped: bool
    skipEnded: str
    blocked: bool
    omarchyUpdate: bool
    selfUpdating: bool
    icon: str
    iconLight: str
    releaseNotes: str
    releaseNotesVersion: str
    releaseNotesChangelog: bool
    request: str
    checking: bool


def _text(v):
    return v if isinstance(v, str) else ""


def row_text(row, key):
    """A text field of a row, its first line; "" when it is not text."""
    return _text(row.get(key)).split("\n", 1)[0]


def row_vendor(row):
    """The vendor's version a row holds: its vendorVersion, or in a row
    from before that field (0.2.0) its latest when that came from the
    feed."""
    v = row.get("vendorVersion")
    if v is None or v is False:
        v = row.get("latest") if row.get("versionFrom") == "feed" else ""
    return v.split("\n", 1)[0] if isinstance(v, str) else ""


@dataclasses.dataclass
class OmarchyPkgs:
    """status.json's omarchyPkgs: the omarchy-pkgs pin the check used.
    note_parts is None in a file from a checker before parts."""
    commit: str = ""
    following: bool = False
    error: str = ""
    note: str = ""
    note_parts: list | None = dataclasses.field(default_factory=list)

    @classmethod
    def from_json(cls, v):
        """Any value: a file that holds no object here starts from no
        commit."""
        if not isinstance(v, dict):
            return cls()
        parts = v.get("noteParts")
        return cls(commit=_text(v.get("commit")), following=v.get("following") is True, error=_text(v.get("error")),
                   note=_text(v.get("note")), note_parts=parts if isinstance(parts, list) else None)

    def to_json(self):
        return {"commit": self.commit, "following": self.following, "error": self.error, "note": self.note,
                "noteParts": self.note_parts}


@dataclasses.dataclass
class Status:
    """The last check's result (docs/internals.md, status.json)."""
    checked_at: str = ""
    checking: bool = False
    started_at: str = ""
    inventory_at: str = ""
    run_error: str = ""
    retry: bool = False
    omarchy_pkgs: OmarchyPkgs = dataclasses.field(default_factory=OmarchyPkgs)
    mise_error: str = ""
    apps: list[StatusRow] = dataclasses.field(default_factory=list)

    @classmethod
    def from_json(cls, doc):
        """The Status of a parsed status.json, or None when it is not one:
        schemaVersion 1 and every row an object with a pkg. A field of
        another type reads as not set."""
        if not isinstance(doc, dict):
            return None
        apps, version = doc.get("apps"), doc.get("schemaVersion")
        if isinstance(version, bool) or version != STATUS_SCHEMA or not isinstance(apps, list):
            return None
        if not all(isinstance(r, dict) and isinstance(r.get("pkg"), str) for r in apps):
            return None
        return cls(checked_at=_text(doc.get("checkedAt")), checking=doc.get("checking") is True,
                   started_at=_text(doc.get("startedAt")), inventory_at=_text(doc.get("inventoryAt")),
                   run_error=_text(doc.get("runError")), retry=doc.get("retry") is True,
                   omarchy_pkgs=OmarchyPkgs.from_json(doc.get("omarchyPkgs")), mise_error=_text(doc.get("miseError")),
                   apps=apps)

    def to_json(self):
        return {"schemaVersion": STATUS_SCHEMA, "checkedAt": self.checked_at, "checking": self.checking,
                "startedAt": self.started_at, "inventoryAt": self.inventory_at, "runError": self.run_error,
                "retry": self.retry, "omarchyPkgs": self.omarchy_pkgs.to_json(), "miseError": self.mise_error,
                "apps": self.apps}

    def row(self, pkg) -> StatusRow:
        """The row of pkg, {} when there is none."""
        return next((r for r in self.apps if r["pkg"] == pkg), {})


def _name(prefix):
    return prefix + "".join(secrets.choice(_ALNUM) for _ in range(6))


def mktemp(directory, prefix):
    """A new file of mode 0600 named prefix and 6 random letters or digits."""
    for _ in range(100):
        path = os.path.join(directory, _name(prefix))
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        os.close(fd)
        return path
    raise OSError("mktemp: no free name")


def mkdtemp(directory, prefix):
    for _ in range(100):
        path = os.path.join(directory, _name(prefix))
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            continue
        return path
    raise OSError("mktemp: no free name")


def write_replace(text, path, tmpdir, prefix):
    """Writes the text beside nothing else and renames it over path; False
    when it could not."""
    tmp = None
    try:
        tmp = mktemp(tmpdir, prefix)
        with open(tmp, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
        os.replace(tmp, path)
        return True
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return False


def save_json(value, path, tmpdir):
    """The JSON value, indented, in one rename."""
    return write_replace(jsonio.pretty(value), path, tmpdir, ".state.")


# --- reading -----------------------------------------------------------------------


def status_load(path, finished=False):
    """The Status in status.json when it is one (and, finished, no check
    is running or was killed running), else None."""
    try:
        status = Status.from_json(jsonio.read(path))
    except jsonio.JsonError:
        return None
    if status is None or (finished and status.checking):
        return None
    return status


def row_order(rows, order):
    """The rows by section (desktop, cli, plugin), then by their place in
    order (the app table's)."""
    pos = {}
    for i, p in enumerate(order):
        pos.setdefault(p, i)
    rank = {"desktop": 0, "cli": 1, "plugin": 2}
    return sorted(rows, key=lambda r: (rank[row_section(r)], pos.get(r.get("pkg"), len(pos))))


def shown_rows(status, with_cli):
    """The rows the panel shows: the CLI rows only with Show CLI tools on."""
    return [r for r in status.apps if with_cli or row_section(r) != "cli"]


def _error(v):
    """A row's error counts when it is set: any value but null, false, 0,
    "" or an empty list, as the widget reads one too."""
    return bool(v)


def check_failed(status, muted, with_cli):
    """Whether the last check failed, as the panel counts it: the run, an
    unmuted row, omarchy-pkgs while an unmuted row is ahead, mise's
    inventory unless every mise row is muted, or a run killed while it
    checked."""
    rows = shown_rows(status, with_cli)

    def is_muted(r):
        return r.get("pkg") in muted

    def all_muted(source):
        found = [r for r in rows if r.get("source") == source and r.get("selfUpdating") is not True]
        return len(found) > 0 and all(is_muted(r) for r in found)
    return (status.run_error != ""
            or (status.omarchy_pkgs.error != "" and any(r.get("ahead") is True and not is_muted(r) for r in rows))
            or (with_cli and status.mise_error != "" and not all_muted("mise"))
            or any(_error(r.get("error")) and not is_muted(r) for r in rows)
            or status.checking)


def run_recent(now, last, window):
    """Whether a run at last (epoch seconds, None for none) is within
    window seconds of now, less the slack that lets the bars on several
    monitors agree on one check."""
    return last is not None and now >= last and now - last < window - DUE_SLACK_SEC


# --- writing -----------------------------------------------------------------------


def write_check(path, tmpdir, rows, *, phase, at, started, retry, run_error, pkgs, mise_error, previous, order):
    """A check's status.json: the rows checked so far and, until the final
    write, the rest of the previous run's (flagged checking while the run
    lasts)."""
    apps = list(rows)
    if phase != DONE:
        done = {r.get("pkg") for r in rows}
        apps += [{**r, "checking": phase == RUNNING} for r in previous.apps if r.get("pkg") not in done]
    status = Status(checked_at=at, checking=phase == RUNNING, started_at=started,
                    inventory_at=started if phase == DONE else previous.inventory_at, run_error=run_error,
                    retry=retry, omarchy_pkgs=pkgs, mise_error=mise_error, apps=row_order(apps, order))
    return write_replace(jsonio.pretty(status.to_json()), path, tmpdir, ".status.")


def write_local(path, tmpdir, previous, table, changes, inventory_at):
    """The local refresh's status.json: the previous one with changes
    (pkg: its new row, or None to drop it) and each row's icons from the
    app table again."""
    icons = {a.pkg: {"icon": a.icon, "iconLight": a.icon_light} for a in table}
    rows = []
    for r in previous.apps:
        r = changes.get(r["pkg"], r)
        if r is not None:
            rows.append(r)
    old = {r["pkg"] for r in previous.apps}
    rows += [r for p, r in changes.items() if p not in old and r is not None]
    rows = [{**r, **icons[r["pkg"]]} if r["pkg"] in icons else r for r in rows]
    status = dataclasses.replace(previous, inventory_at=inventory_at, apps=row_order(rows, [a.pkg for a in table]))
    return write_replace(jsonio.pretty(status.to_json()), path, tmpdir, ".status.")
