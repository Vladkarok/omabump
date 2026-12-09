"""Running the outside programs: curl, pacman, mise, git, bsdtar, 7z.

run() bounds a command that may hang (mise, git, 7z, bsdtar, pacman-conf, a
command feed) as `timeout -k K N` would: with `group=True` the command gets
a process group of its own, TERM after N seconds and KILL K seconds later,
and exit 124 (137 when KILL was needed), and a TERM, INT or HUP to the run
stops that group too. The rest (curl, pacman, notify-send) run in the
run's own group.

Every child runs with LC_ALL set (base_env), stdin from
/dev/null unless given, and none of the check's lock files (Python opens
them close-on-exec).

fg() runs a command in the terminal's foreground instead, with the
installer's stdin, stdout and stderr: pacman's prompt, sudo's password,
makepkg's and curl's output. become() replaces this process with a
command, as a shell's exec.

No other module of lib/omabump starts a process: tests/sudo-surface.py
fails on one that imports a module it has not vouched for (subprocess,
pty, asyncio...), reads os's exec, spawn, fork, system or popen, or reaches
this module's own subprocess, so that every command lib/omabump runs is a
call of run, fg or become, whose argv it reads. It catches mistakes, not
intent: tests/verify-review has this module read whole. stop_on_signals() is how the installer ends
on TERM, INT and HUP: the one handler raises Signalled, so that the run's
with blocks unwind and clean up as they do for any other end, and lets a
Ctrl-C that a foreground command survived pass as bash does (see
stop_on_signals). Once a run's end is set (ending()), a second signal is
ignored: it cannot cut that cleanup short or change how the run ends.
"""

import contextlib
import locale
import os
import selectors
import signal
import subprocess
import sys
import time

spawned = 0
_running = set()
# For a stream a command does without (fg's stdin, stdout, stderr).
DEVNULL = subprocess.DEVNULL


def _lc_all():
    """The locale children run in: C.UTF-8 when the system has it (`locale -a`,
    which counts locale-archive and glibc's built-in one too), else C."""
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


def tool_env():
    """The environment of pacman, pacman-conf, gpg and bsdtar while a sudo
    credential may be cached: the locale, and PATH /usr/bin for what they
    run in turn, nothing else of yours (no LD_PRELOAD, GNUPGHOME or
    PACMAN). Their own path is written at each call (env.tool_dir)."""
    return {"PATH": "/usr/bin", "LC_ALL": LC_ALL}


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

    @property
    def line(self):
        """stdout without its trailing newlines, as $(...) reads it."""
        return self.text.rstrip("\n")

    @property
    def eline(self):
        """stderr without its trailing newlines."""
        return self.etext.rstrip("\n")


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
        capture_err=True, limit=None, stdout_file=None, inherit=False, pass_err=False):
    """Runs argv and returns Result(rc, out, err). timeout: seconds before
    TERM (then KILL after kill_after), exit 124 (137 if KILL was needed),
    as GNU timeout. group: a process group of its own (default: with a
    timeout). limit: the most stdout bytes read; a command that writes
    more is stopped and fails, as one whose output `head -c` cut does
    under pipefail. stdout_file: an open file for stdout instead.
    inherit: stdout and stderr are this process's own, not read; pass_err:
    stderr alone is."""
    global spawned
    if group is None:
        group = timeout is not None
    if env is None:
        env = base_env()
    stdin_arg = subprocess.DEVNULL
    if stdin is not None:
        stdin_arg = subprocess.PIPE
    if inherit:
        flush()
        out_arg = err_arg = None
    else:
        out_arg = stdout_file if stdout_file is not None else subprocess.PIPE
        err_arg = subprocess.PIPE if capture_err else subprocess.DEVNULL
        if pass_err:
            flush()
            err_arg = None
    try:
        proc = subprocess.Popen(
            argv, stdin=stdin_arg, stdout=out_arg, stderr=err_arg, env=env, cwd=cwd,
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
    # Both mains run with SIGPIPE at its default, so that a closed stdout
    # ends them as it ends a shell command. A command that exits (or is
    # stopped) before it has read all of its input would then kill this
    # process on the next write, with no message and no cleanup; while the
    # input goes in, the write gets EPIPE instead.
    old_pipe = None
    if proc.stdin is not None:
        old_pipe = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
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
        if old_pipe is not None:
            signal.signal(signal.SIGPIPE, old_pipe)


def _collect(proc, group, timeout, kill_after, stdin, limit):
    out, err = [], []
    nout = 0
    over = False
    sel = selectors.DefaultSelector()
    if proc.stdout is not None:
        sel.register(proc.stdout, selectors.EVENT_READ, out)
    if proc.stderr is not None:
        sel.register(proc.stderr, selectors.EVENT_READ, err)
    # The input goes in as the command takes it, beside reading its
    # output: a command that writes before it has read all of its input
    # (bsdtar listing a database) would otherwise block us both.
    pending = memoryview(stdin) if proc.stdin is not None else None
    if pending is not None:
        if len(pending):
            os.set_blocking(proc.stdin.fileno(), False)
            sel.register(proc.stdin, selectors.EVENT_WRITE, None)
        else:
            proc.stdin.close()
    deadline = time.monotonic() + timeout if timeout is not None else None
    timed_out = killed = False
    kill_at = None

    def drop_input():
        # The command was stopped: what it has not read stays unread.
        nonlocal pending
        if pending is not None and len(pending):
            pending = pending[len(pending):]
            sel.unregister(proc.stdin)
            try:
                proc.stdin.close()
            except OSError:
                pass

    while sel.get_map():
        # On every pass, not only when the pipes are quiet: a command that
        # keeps printing is stopped on time too, as timeout(1) stops it.
        now = time.monotonic()
        if deadline is not None and not timed_out and now >= deadline:
            timed_out = True
            _signal(proc, group, signal.SIGTERM)
            drop_input()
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
            if key.data is None:
                if not len(pending):
                    continue  # dropped by drop_input in this same pass
                try:
                    n = os.write(key.fd, pending[:65536])
                except BlockingIOError:
                    continue
                except (BrokenPipeError, OSError):
                    n = len(pending)
                pending = pending[n:]
                if not len(pending):
                    sel.unregister(key.fileobj)
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
                continue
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
                    drop_input()
                    sel.unregister(key.fileobj)
                    # Closed, not just left unread: a command that goes on
                    # printing gets EPIPE, as under `head -c`, instead of
                    # blocking on a full pipe.
                    try:
                        key.fileobj.close()
                    except OSError:
                        pass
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


# --- the installer: the terminal's foreground, and its signals -------------------


class Signalled(BaseException):
    """TERM, INT or HUP ended the run: signum is which."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


_foreground = None
_int_pending = False
_armed = False


def flush():
    """stdout and stderr written out, before a command or raw bytes write
    to the same terminal."""
    for f in (sys.stdout, sys.stderr):
        try:
            f.flush()
        except (OSError, ValueError):
            pass


def fg(argv, *, stdin=None, stdout=None, stderr=None, env=None, cwd=None):
    """Runs argv in the terminal's foreground, in this process group, with
    this process's stdin, stdout and stderr unless given (a file
    descriptor or DEVNULL), and returns its exit status as a
    shell has it: 128 + n for a command a signal ended, 127 for one that
    is not there. A Ctrl-C meanwhile ends the run only when the command
    itself died of it (stop_on_signals)."""
    global spawned, _foreground, _int_pending
    flush()
    try:
        proc = subprocess.Popen(argv, stdin=stdin, stdout=stdout, stderr=stderr,
                                env=env if env is not None else base_env(), cwd=cwd, close_fds=True)
    except FileNotFoundError:
        _say(f"omabump: {argv[0]}: command not found")
        return 127
    except PermissionError:
        _say(f"omabump: {argv[0]}: Permission denied")
        return 126
    try:
        spawned += 1
        _foreground = proc
        _int_pending = False
        rc = proc.wait()
    except Signalled:
        if argv[0] == "sudo":
            _end_asking_sudo(proc)
        raise
    finally:
        _foreground = None
    if _int_pending:
        _int_pending = False
        if rc == -signal.SIGINT:
            _stop(signal.SIGINT)
    return 128 - rc if rc < 0 else rc


def _children(pid):
    """The pids whose parent is pid, from /proc; None when /proc cannot be
    read."""
    try:
        names = os.listdir("/proc")
    except OSError:
        return None
    out = []
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as f:
                stat = f.read()
        except OSError:
            continue
        fields = stat[stat.rfind(b")") + 2:].split()
        if len(fields) > 1 and fields[1] == str(pid).encode():
            out.append(int(name))
    return out


def _end_asking_sudo(proc):
    """A TERM or HUP that ends the run while sudo runs in the foreground:
    a sudo with no child of its own has not run its command yet, so it is
    still asking for the password (or about to), and once answered it
    would cache a credential after the run's last sudo -k. It is stopped
    (TERM, which sudo's prompt dies of) and given a second to end. A sudo
    whose command runs (pacman at its prompt or installing) is left alone:
    sudo would hand the TERM on to it, and the credential it cached goes
    with the run's last sudo -k."""
    if proc.poll() is not None:
        return
    kids = _children(proc.pid)
    if kids is None or kids:
        return
    try:
        proc.send_signal(signal.SIGTERM)
        proc.wait(1)
    except (OSError, subprocess.TimeoutExpired):
        pass


def become(argv, *, env):
    """Replaces this process with argv, found on PATH, in env as given
    (no base_env: the command is this process, under its own name). A
    descriptor set inheritable stays open in it. Raises OSError when
    argv cannot run; returns never otherwise."""
    flush()
    os.execvpe(argv[0], argv, env)


def _say(line):
    """A line on stderr, lost when the terminal can no longer take it."""
    try:
        sys.stderr.write(line + "\n")
    except OSError:
        pass


_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


def _stop(signum):
    ending()
    raise Signalled(signum)


def _on_signal(signum, frame):
    global _int_pending
    if signum == signal.SIGINT and _foreground is not None:
        _int_pending = True
        return
    _stop(signum)


def stop_on_signals():
    """TERM and HUP raise Signalled at once, as they end a bash script
    that traps only EXIT: a command running in the foreground is not
    waited for and goes on (pacman at its prompt, sudo asking). INT does
    too, but while a command runs in the foreground (fg) it waits for it,
    as bash does: the terminal sent the command the same Ctrl-C, and the
    run ends only when the command died of it, not when it handled it and
    ended on its own. Raising sets the run's end (ending)."""
    global _armed
    _armed = True
    for sig in _SIGNALS:
        signal.signal(sig, _on_signal)


def ignore_signals():
    for sig in _SIGNALS:
        signal.signal(sig, signal.SIG_IGN)


def ending():
    """The run's end is set (a signal, or an exit): from here TERM, INT
    and HUP are ignored, so that the cleanup on its way out runs whole.
    Only after stop_on_signals: a process that never armed them keeps its
    own."""
    if _armed:
        ignore_signals()


@contextlib.contextmanager
def signals_held():
    """For a step that must not be cut short (Omabump's own merge and its
    validation): TERM, INT and HUP are noted, not raised, in the list the
    block gets. When the block completes they raise again; when it ends
    early, the run's end is set already and they stay as they are."""
    held = []
    for sig in _SIGNALS:
        signal.signal(sig, lambda signum, frame: held.append(signum))
    yield held
    stop_on_signals()


def die_of(signum):
    """Ends this process by the signal, as bash does once its EXIT trap
    has run: the caller sees the command killed by it."""
    flush()
    signal.signal(signum, signal.SIG_DFL)
    signal.pthread_sigmask(signal.SIG_UNBLOCK, [signum])
    os.kill(os.getpid(), signum)
    # A signal that does not end the process (none of these): 128 + n.
    os._exit(128 + signum)
