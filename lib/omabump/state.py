"""status.json and the other state files (the status.json section of
omabump-common): status_load, status_row, row_order, check_failed,
run_recent, the two writers, and save_json."""

import os
import re
import secrets
import string

from . import jqlike
from .apps import route_rank, route_section

STATUS_SCHEMA = 1
DUE_SLACK_SEC = 30
_ALNUM = string.ascii_letters + string.digits


def _name(prefix):
    return prefix + "".join(secrets.choice(_ALNUM) for _ in range(6))


def mktemp(directory, prefix):
    """mktemp DIR/PREFIXXXXXXX: a new file of mode 0600."""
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
    """save_json: the JSON value as `jq .` writes it, in one rename."""
    return write_replace(jqlike.pretty(value), path, tmpdir, ".state.")


# --- reading -----------------------------------------------------------------------


def status_ok(doc):
    return (isinstance(doc, dict) and doc.get("schemaVersion") == STATUS_SCHEMA
            and not isinstance(doc.get("schemaVersion"), bool)
            and isinstance(doc.get("apps"), list)
            and all(isinstance(r, dict) and isinstance(r.get("pkg"), str) for r in doc["apps"]))


def status_load(path, finished=False):
    """The status.json document when it has this shape (and, finished, no
    check running or killed running), else None."""
    try:
        if os.path.getsize(path) == 0:
            return None
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    try:
        docs = jqlike.loads_all(jqlike.decode(data.replace(b"\0", b"")))
    except jqlike.JqError:
        return None
    if len(docs) != 1 or not status_ok(docs[0]):
        return None
    if finished and docs[0].get("checking") is True:
        return None
    return docs[0]


def status_row(doc, pkg):
    """The row of pkg, {} when there is none."""
    for r in doc.get("apps", []) if isinstance(doc, dict) else []:
        if isinstance(r, dict) and r.get("pkg") == pkg:
            return r
    return {}


def row_order(rows, order):
    pos = {}
    for i, p in enumerate(order):
        pos.setdefault(p, i)
    return sorted(rows, key=lambda r: (route_rank(r), pos.get(r.get("pkg"), 1e9)))


def row_unread(r):
    if "unread" in r:
        return r.get("unread") is True
    return r.get("unchecked") is True and r.get("note") == "Not checked yet"


def status_apps(doc, mise):
    apps = doc.get("apps")
    if not isinstance(apps, list):
        return []
    return [a for a in apps if isinstance(a, dict) and (mise == 1 or route_section(a) != "cli")]


def check_failed(doc, muted, mise):
    apps = status_apps(doc, mise)

    def is_muted(a):
        return jqlike.tostring(a.get("pkg")) in muted

    def all_muted(source):
        rows = [a for a in apps if a.get("source") == source and a.get("selfUpdating") is not True]
        return len(rows) > 0 and all(is_muted(a) for a in rows)
    pk = doc.get("omarchyPkgs")
    perr = jqlike.field_text(pk.get("error") if isinstance(pk, dict) else None)
    return (jqlike.field_text(doc.get("runError")) != ""
            or (perr != "" and any(a.get("ahead") is True and not is_muted(a) for a in apps))
            or (mise == 1 and jqlike.field_text(doc.get("miseError")) != "" and not all_muted("mise"))
            or any(jqlike.field_text(a.get("error")) != "" and not is_muted(a) for a in apps)
            or doc.get("checking") is True)


def run_recent(now, last, window):
    now, last, window = str(now), str(last), str(window)
    if not (re.fullmatch(r"[0-9]{1,12}", now) and re.fullmatch(r"[0-9]{1,12}", last)
            and re.fullmatch(r"[0-9]{1,9}", window)):
        return False
    now, last, window = int(now), int(last), int(window)
    return now >= last and now - last < window - DUE_SLACK_SEC


# --- writing -----------------------------------------------------------------------


def write_check(path, tmpdir, rows, *, final, at, started, retry, run_error, commit, pkgs_error, pkgs_note,
                mise_error, previous, order, pkgs_note_parts, following):
    """status_write_check: rows checked so far, the rest of the previous
    run's kept (flagged checking while the run lasts) until the final
    write."""
    done = [r.get("pkg") for r in rows]
    apps = list(rows)
    if final != 1:
        for r in previous.get("apps", []):
            if r.get("pkg") not in done:
                r = dict(r)
                r["checking"] = final == 0
                apps.append(r)
    apps = row_order(apps, order)
    inv = previous.get("inventoryAt")
    doc = {
        "schemaVersion": STATUS_SCHEMA, "checkedAt": at, "checking": final == 0, "startedAt": started,
        "inventoryAt": started if final == 1 else (inv if isinstance(inv, str) else ""),
        "runError": run_error, "retry": retry == 1,
        "omarchyPkgs": {"commit": commit, "following": following, "error": pkgs_error, "note": pkgs_note,
                        "noteParts": pkgs_note_parts},
        "miseError": mise_error, "apps": apps,
    }
    return write_replace(jqlike.pretty(doc), path, tmpdir, ".status.")


def write_local(path, tmpdir, previous, table, changes, inventory_at):
    order = [a.get("pkg") for a in table]
    icons = {}
    for a in table:
        def mark(k):
            v = a.get(k)
            return jqlike.tostring(v if jqlike.truthy(v) else "")
        icons[a.get("pkg")] = {"icon": mark("icon"), "iconLight": mark("iconLight")}
    apps = list(previous.get("apps", []))
    for c in changes:
        if any(r.get("pkg") == c.get("pkg") for r in apps):
            apps = [c if r.get("pkg") == c.get("pkg") else r for r in apps]
        else:
            apps.append(c)
    out = []
    for r in apps:
        p = r.get("pkg")
        if isinstance(p, str) and p in icons:
            r = {**r, **icons[p]}
        out.append(r)
    out = [r for r in out if r.get("_drop") is not True]
    doc = dict(previous)
    doc["inventoryAt"] = inventory_at
    doc["apps"] = row_order(out, order)
    return write_replace(jqlike.pretty(doc), path, tmpdir, ".status.")
