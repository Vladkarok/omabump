"""Whether a check is due (omabump-check --if-due): an interval after the
last one started, or RETRY_SEC after one that failed, the retry. The last
one is status.json's, or the attempt record's when that is newer: a run
that wrote no status.json still counts, as failed."""

import re

from . import state

RETRY_SEC = 300


def run_recent(now, last, window):
    """Whether a run at last (epoch seconds, None for none) is within
    window seconds of now, less the slack that lets the bars on several
    monitors agree on one check. The panel's Scheduler.localDue is its
    opposite, on the cases in tests/shared-rules.json."""
    return last is not None and now >= last and now - last < window - state.DUE_SLACK_SEC


def read_attempt(path, now):
    """The attempt record, "<epoch> <0|1, a retry>": (epoch, retry), or
    None when there is none, it says something else, or it is from after
    now."""
    try:
        with open(path, "rb") as f:
            fields = f.read().decode("utf-8", "surrogateescape").split("\n", 1)[0].split()
    except OSError:
        return None
    if (len(fields) == 2 and re.fullmatch(r"[0-9]{1,12}", fields[0]) and fields[1] in ("0", "1")
            and int(fields[0]) <= now):
        return int(fields[0]), fields[1] == "1"
    return None


def write_attempt(path, now, retry):
    """Records this run's start; OSError when it cannot."""
    with open(path, "w") as f:
        f.write(f"{now} {1 if retry else 0}\n")


def is_due(status, attempt, now, interval, muted, with_cli):
    """(due, retry): whether a check is due at now (epoch seconds), and
    whether it is the retry of a failed one. status is the last check's
    Status (None for none), attempt read_attempt's, interval the timer's
    seconds; muted and with_cli say which failures count (state.check_failed).

    A file of an older schema (0.5.1's, or written by its checker still
    running when this release came in) is due at once, whatever the last
    attempt says: the panel shows nothing until a check of this release
    writes it. Its poll asks once a minute, and a run that finds the lock
    taken leaves on it."""
    run = None
    status_retry = failed = False
    outdated = status is not None and status.schema != state.STATUS_SCHEMA
    if status is not None and not outdated:
        for at in (status.started_at, status.checked_at):
            at = at.split("\n", 1)[0]
            run = state.date_epoch(at) if at else None
            if run is not None:
                break
        status_retry = status.retry
        failed = state.check_failed(status, muted, with_cli)
    last, retried = run, status_retry
    if attempt is not None and (run is None or attempt[0] >= run):
        if run is None or attempt[0] > run:
            failed, retried = True, False
        if attempt[1]:
            retried = True
        last = attempt[0]
    window, retry = interval, False
    if failed and not retried and not outdated:
        window, retry = min(window, RETRY_SEC), True
    return outdated or not run_recent(now, last, window), retry
