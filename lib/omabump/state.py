"""status.json and the other state files: the status model (Status, its
omarchyPkgs and its rows), status_load, check_failed, the times it holds,
the two writers, and save_json.

status.json is read here into a Status once, and written here from one;
the rest of the checker and the installer work on its attributes. Rows are
kept as dicts (StatusRow) of their facts: a check carries the last check's
rows over as they are while it runs, and the local refresh changes a few
fields of each, so a row passes through without being rebuilt. Every
write adds what the panel reads, made from those facts (view.py): each
row's view and the check's failures."""

import dataclasses
import datetime
import os
import secrets
import string
from typing import TypedDict

from . import apps, jsonio, view

# 2 since the panel reads each row's view. A file of 1 (0.5.1 and before)
# holds the same facts without the views: the checker and the installer
# read its facts, but it is no check for the panel, --if-due or --local.
STATUS_SCHEMA = 2
FACTS_SCHEMAS = (1, 2)
# The slack that lets the bars on several monitors agree on one check
# (due.run_recent; the panel's Model.dueSlackSec, which tests/qml.sh reads
# here).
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
    noteParts: list
    buildNoteParts: list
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
    checking: bool
    view: dict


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
    """status.json's omarchyPkgs: the omarchy-pkgs pin the check used."""
    commit: str = ""
    following: bool = False
    error: str = ""
    note: str = ""
    note_parts: list = dataclasses.field(default_factory=list)

    @classmethod
    def from_json(cls, v):
        """Any value: a file that holds no object here starts from no
        commit."""
        if not isinstance(v, dict):
            return cls()
        parts = v.get("noteParts")
        return cls(commit=_text(v.get("commit")), following=v.get("following") is True, error=_text(v.get("error")),
                   note=_text(v.get("note")), note_parts=parts if isinstance(parts, list) else [])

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
    # The file's schemaVersion; to_json writes STATUS_SCHEMA whatever it is.
    schema: int = STATUS_SCHEMA

    @classmethod
    def from_json(cls, doc):
        """The Status of a parsed status.json, or None when it is not one:
        a schemaVersion of FACTS_SCHEMAS and every row an object with a pkg.
        A field of another type reads as not set."""
        if not isinstance(doc, dict):
            return None
        apps, version = doc.get("apps"), doc.get("schemaVersion")
        if isinstance(version, bool) or version not in FACTS_SCHEMAS or not isinstance(apps, list):
            return None
        if not all(isinstance(r, dict) and isinstance(r.get("pkg"), str) for r in apps):
            return None
        return cls(checked_at=_text(doc.get("checkedAt")), checking=doc.get("checking") is True,
                   started_at=_text(doc.get("startedAt")), inventory_at=_text(doc.get("inventoryAt")),
                   run_error=_text(doc.get("runError")), retry=doc.get("retry") is True,
                   omarchy_pkgs=OmarchyPkgs.from_json(doc.get("omarchyPkgs")), mise_error=_text(doc.get("miseError")),
                   apps=apps, schema=version)

    def to_json(self):
        """The file, with what the panel reads made from the facts: each
        row's view (a view the row held is made again) and the failures."""
        commit = self.omarchy_pkgs.commit
        apps = [{**r, "view": view.row_view(r, commit)} for r in self.apps]
        return {"schemaVersion": STATUS_SCHEMA, "checkedAt": self.checked_at, "checking": self.checking,
                "startedAt": self.started_at, "inventoryAt": self.inventory_at, "runError": self.run_error,
                "retry": self.retry, "omarchyPkgs": self.omarchy_pkgs.to_json(), "miseError": self.mise_error,
                "failures": failures(self), "apps": apps}

    def row(self, pkg) -> StatusRow:
        """The row of pkg, {} when there is none."""
        return next((r for r in self.apps if r["pkg"] == pkg), {})


def temp_name(prefix):
    """prefix and 6 random letters or digits: a name for a scratch file."""
    return prefix + "".join(secrets.choice(_ALNUM) for _ in range(6))


def mktemp(directory, prefix):
    """A new file of mode 0600 named temp_name(prefix)."""
    for _ in range(100):
        path = os.path.join(directory, temp_name(prefix))
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        os.close(fd)
        return path
    raise OSError("mktemp: no free name")


def mkdtemp(directory, prefix):
    for _ in range(100):
        path = os.path.join(directory, temp_name(prefix))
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


def status_load(path, finished=False, current=False):
    """The Status in status.json when it is one (and, finished, no check
    is running or was killed running; current, of STATUS_SCHEMA), else
    None. A file of schema 1 still holds the last check's facts, which a
    check starts from and the installer reads; only current asks for a
    check of this release."""
    try:
        status = Status.from_json(jsonio.read(path))
    except jsonio.JsonError:
        return None
    if status is None or (finished and status.checking) or (current and status.schema != STATUS_SCHEMA):
        return None
    return status


def _section(row):
    s = row.get("section")
    return s if s in apps.SECTIONS else "desktop"


def row_order(rows, order):
    """The rows by section (desktop, cli, plugin), then by their place in
    order (the app table's)."""
    pos = {}
    for i, p in enumerate(order):
        pos.setdefault(p, i)
    return sorted(rows, key=lambda r: (apps.SECTIONS.index(_section(r)), pos.get(r.get("pkg"), len(pos))))


def shown_rows(status, with_cli):
    """The rows the panel shows: the CLI rows only with Show CLI tools on."""
    return [r for r in status.apps if with_cli or _section(r) != "cli"]


def failures(status):
    """Why the check failed as a whole, first first, as status.json's
    failures has them: each {text, rows, cli}. The run's own error;
    omarchy-pkgs', about the rows the vendor is ahead on (a check fetches
    it only for those); mise's, about the mise rows (a self-updating copy
    takes no route of its source), cli. Which of them count is
    failure_counts'."""
    out = []
    if status.run_error:
        out.append({"text": status.run_error, "rows": [], "cli": False})
    ahead = [r["pkg"] for r in status.apps if r.get("ahead") is True]
    if status.omarchy_pkgs.error and ahead:
        out.append({"text": status.omarchy_pkgs.error, "rows": ahead, "cli": False})
    if status.mise_error:
        mise = [r["pkg"] for r in status.apps if r.get("source") == "mise" and r.get("selfUpdating") is not True]
        out.append({"text": status.mise_error, "rows": mise, "cli": True})
    return out


def failure_counts(failure, shown, muted, with_cli):
    """Whether a failure (failures') counts, with these rows shown (by
    pkg) and these muted: unless every row it names (none: it is about the
    whole check) is muted or not shown, and a cli one only while Show CLI
    tools is on. The rule check_failed retries a check by; the
    panel applies the same one (Model.failureCounts), on the cases in
    tests/shared-rules.json."""
    if failure["cli"] and not with_cli:
        return False
    return not failure["rows"] or any(p in shown and p not in muted for p in failure["rows"])


def check_failed(status, muted, with_cli):
    """Whether the last check failed, as the panel counts it: a failure of
    the check that counts (failure_counts), an unmuted row's error, or a
    run killed while it checked."""
    rows = shown_rows(status, with_cli)
    shown = {r["pkg"] for r in rows}
    return (any(failure_counts(f, shown, muted, with_cli) for f in failures(status))
            or any(isinstance(r.get("error"), str) and r["error"] != "" and r["pkg"] not in muted for r in rows)
            or status.checking)


def now_iso(epoch=None):
    """A time as status.json holds it: ISO 8601, to the second, with the
    local offset; now, or epoch seconds."""
    t = datetime.datetime.now() if epoch is None else datetime.datetime.fromtimestamp(epoch)
    return t.astimezone().isoformat(timespec="seconds")


def date_epoch(text):
    """The epoch seconds of a time status.json holds, as the checker
    writes them (an ISO 8601 time with its offset, now_iso, or
    UTC's Z), None for any other text: a time with no offset names no
    moment."""
    try:
        t = datetime.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return int(t.timestamp()) if t.tzinfo is not None else None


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
