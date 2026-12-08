"""Running the outside programs: curl, pacman, mise, git, bsdtar, 7z.

The bash checker runs a command under `timeout -k K N` through run_killable
when it may hang (mise, git, 7z, bsdtar, pacman-conf, a command feed): the
command gets a process group of its own, TERM after N seconds and KILL K
seconds later, and exit 124 (137 when KILL was needed). A TERM, INT or HUP
to the check stops that group too. run() here does the same without the
timeout and env processes: `group=True` is a command bash runs under
timeout, the rest (curl, pacman, notify-send) run as bash runs them
directly, in the check's own group.

Every child runs with LC_ALL set, as omabump-common exports it, stdin from
/dev/null unless given, and none of the check's lock files (Python opens
them close-on-exec).
"""

import os
import selectors
import signal
import subprocess
import time

spawned = 0
_running = set()


def _lc_all():
    """omabump-common's choice: C.UTF-8 when the system has it (`locale -a`,
    which counts locale-archive and glibc's built-in one too), else C."""
    import locale
    old = locale.setlocale(locale.LC_CTYPE)
    try:
        locale.setlocale(locale.LC_CTYPE, "C.UTF-8")
        return "C.UTF-8"
    except locale.Error:
        return "C"
    finally:
        locale.setlocale(locale.LC_CTYPE, old)


LC_ALL = _lc_all()
# timeout(1) quotes a command it cannot run as its locale does.
_Q = ("\u2018", "\u2019") if LC_ALL == "C.UTF-8" else ("'", "'")


def base_env(extra=None, drop=()):
    env = dict(os.environ)
    env["LC_ALL"] = LC_ALL
    for k in drop:
        env.pop(k, None)
    if extra:
        env.update(extra)
    return env


class Result:
    __slots__ = ("rc", "out", "err", "timed_out")

    def __init__(self, rc, out, err, timed_out=False):
        self.rc, self.out, self.err, self.timed_out = rc, out, err, timed_out

    @property
    def text(self):
        return self.out.decode("utf-8", "surrogateescape")

    @property
    def etext(self):
        return self.err.decode("utf-8", "surrogateescape")


def _signal(proc, group, sig):
    try:
        if group:
            os.killpg(proc.pid, sig)
        else:
            proc.send_signal(sig)
    except (ProcessLookupError, PermissionError):
        pass


def stop_all(wait=0.0):
    """TERM to every command still running (a TERM, INT or HUP to the
    check), and with wait, give them that long to end before KILL."""
    for proc, group in list(_running):
        _signal(proc, group, signal.SIGTERM)
    if wait:
        deadline = time.monotonic() + wait
        for proc, group in list(_running):
            left = deadline - time.monotonic()
            try:
                proc.wait(max(left, 0.01))
            except subprocess.TimeoutExpired:
                _signal(proc, group, signal.SIGKILL)


def run(argv, *, timeout=None, kill_after=10, group=None, env=None, cwd=None, stdin=None,
        capture_err=True, limit=None, stdout_file=None):
    """Runs argv and returns Result(rc, out, err). timeout: seconds before
    TERM (then KILL after kill_after), exit 124 (137 if KILL was needed),
    as GNU timeout. group: a process group of its own (default: with a
    timeout). limit: the most stdout bytes read; a command that writes
    more is stopped and fails, as one whose output `head -c` cut does
    under pipefail. stdout_file: an open file for stdout instead."""
    global spawned
    if group is None:
        group = timeout is not None
    if env is None:
        env = base_env()
    stdin_arg = subprocess.DEVNULL
    if stdin is not None:
        stdin_arg = subprocess.PIPE
    try:
        proc = subprocess.Popen(
            argv, stdin=stdin_arg, stdout=stdout_file if stdout_file is not None else subprocess.PIPE,
            stderr=subprocess.PIPE if capture_err else subprocess.DEVNULL, env=env, cwd=cwd,
            process_group=0 if group else None, close_fds=True)
    except FileNotFoundError:
        msg = b""
        if timeout is not None:
            msg = ("timeout: failed to run command %s%s%s: No such file or directory\n" % (_Q[0], argv[0], _Q[1])).encode()
        return Result(127, b"", msg)
    except PermissionError:
        msg = b""
        if timeout is not None:
            msg = ("timeout: failed to run command %s%s%s: Permission denied\n" % (_Q[0], argv[0], _Q[1])).encode()
        return Result(126, b"", msg)
    spawned += 1
    entry = (proc, group)
    _running.add(entry)
    try:
        return _collect(proc, group, timeout, kill_after, stdin, limit)
    except BaseException:
        _signal(proc, group, signal.SIGTERM)
        raise
    finally:
        _running.discard(entry)
        for f in (proc.stdout, proc.stderr, proc.stdin):
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass


def _collect(proc, group, timeout, kill_after, stdin, limit):
    out, err = [], []
    nout = 0
    over = False
    sel = selectors.DefaultSelector()
    if proc.stdout is not None:
        sel.register(proc.stdout, selectors.EVENT_READ, out)
    if proc.stderr is not None:
        sel.register(proc.stderr, selectors.EVENT_READ, err)
    if proc.stdin is not None:
        try:
            proc.stdin.write(stdin)
        except BrokenPipeError:
            pass
        try:
            proc.stdin.close()
        except OSError:
            pass
    deadline = time.monotonic() + timeout if timeout is not None else None
    timed_out = killed = False
    kill_at = None
    while sel.get_map():
        # On every pass, not only when the pipes are quiet: a command that
        # keeps printing is stopped on time too, as timeout(1) stops it.
        now = time.monotonic()
        if deadline is not None and not timed_out and now >= deadline:
            timed_out = True
            _signal(proc, group, signal.SIGTERM)
            kill_at = now + kill_after if kill_after is not None else None
        elif kill_at is not None and now >= kill_at:
            killed = True
            _signal(proc, group, signal.SIGKILL)
            kill_at = None
        wait = None
        if deadline is not None and not timed_out:
            wait = max(deadline - now, 0)
        elif kill_at is not None:
            wait = max(kill_at - now, 0)
        events = sel.select(wait)
        for key, _ in events:
            chunk = os.read(key.fd, 65536)
            if not chunk:
                sel.unregister(key.fileobj)
                continue
            if key.data is out and limit is not None:
                nout += len(chunk)
                if nout > limit:
                    over = True
                    out.append(chunk)
                    _signal(proc, group, signal.SIGTERM)
                    sel.unregister(key.fileobj)
                    continue
            key.data.append(chunk)
    sel.close()
    rc, t2, k2 = _wait(proc, group, deadline if not timed_out else None, kill_at, kill_after)
    timed_out = timed_out or t2
    killed = killed or k2
    if timed_out:
        rc = 137 if killed else 124
    if rc < 0:
        rc = 128 - rc
    if over and rc == 0:
        rc = 141
    return Result(rc, b"".join(out), b"".join(err), timed_out)


def _wait(proc, group, deadline, kill_at, kill_after):
    timed_out = killed = False
    while True:
        try:
            if deadline is not None:
                return proc.wait(max(deadline - time.monotonic(), 0.001)), timed_out, killed
            if kill_at is not None:
                return proc.wait(max(kill_at - time.monotonic(), 0.001)), timed_out, killed
            return proc.wait(), timed_out, killed
        except subprocess.TimeoutExpired:
            if deadline is not None:
                timed_out = True
                _signal(proc, group, signal.SIGTERM)
                kill_at = time.monotonic() + kill_after if kill_after is not None else None
                deadline = None
            else:
                killed = True
                _signal(proc, group, signal.SIGKILL)
                kill_at = None
