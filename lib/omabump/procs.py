"""Running the outside programs: curl, pacman, mise, git, bsdtar, 7z.

run() bounds a command that may hang (mise, git, 7z, bsdtar, pacman-conf, a
command feed) as `timeout -k K N` would: with `group=True` the command gets
a process group of its own, TERM after N seconds and KILL K seconds later,
and exit 124 (137 when KILL was needed), and a TERM, INT or HUP to the run
stops that group too. The rest (curl, pacman, notify-send) run in the
run's own group.

start() starts a command as run() would and returns it running; collect()
reads several such commands side by side under one selector and gives
their Results, each under its own deadline, group and limit, as run()
has them (run() is start() and collect() of one). The check reads its
feeds that way, one curl each, at once.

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
call of run, start, fg or become, whose argv it reads. It catches mistakes, not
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
    return collect([start(argv, timeout=timeout, kill_after=kill_after, group=group, env=env, cwd=cwd, stdin=stdin,
                          capture_err=capture_err, limit=limit, stdout_file=stdout_file, inherit=inherit,
                          pass_err=pass_err)])[0]


def start(argv, *, timeout=None, kill_after=10, group=None, env=None, cwd=None, stdin=None,
          capture_err=True, limit=None, stdout_file=None, inherit=False, pass_err=False):
    """Starts argv as run() does, and returns it running (a Started), for
    collect(), which reads it and gives its Result. Several started one
    after another run side by side; collect reads them all. The deadline
    counts from here. A command that could not start is a Started with its
    Result already (127 or 126, as run's)."""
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
        return Started(None, group, result=Result(127, b"", msg))
    except PermissionError:
        msg = b""
        if timeout is not None:
            msg = ("timeout: failed to run command %s%s%s: Permission denied\n" % (_Q[0], argv[0], _Q[1])).encode()
        return Started(None, group, result=Result(126, b"", msg))
    spawned += 1
    s = Started(proc, group, timeout=timeout, kill_after=kill_after, stdin=stdin, limit=limit)
    _running.add(s.entry)
    return s


def collect(started):
    """Waits for each command start() started, reading their output side
    by side under one selector, and returns their Results in the same
    order. Each keeps its own deadline, kill_after, process group and
    output limit, exactly as run() has them. When anything ends the wait
    early (a signal's Signalled), every one still running gets TERM (its
    group, with group) and the exception goes on."""
    live = [s for s in started if s.result is None]
    # Both mains run with SIGPIPE at its default, so that a closed stdout
    # ends them as it ends a shell command. A command that exits (or is
    # stopped) before it has read all of its input would then kill this
    # process on the next write, with no message and no cleanup; while the
    # input goes in, the write gets EPIPE instead.
    old_pipe = None
    if any(s.proc.stdin is not None for s in live):
        old_pipe = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    sel = None
    try:
        sel = selectors.DefaultSelector()
        for s in live:
            s.register(sel)
        _drive(sel, live)
        return [s.result for s in started]
    except BaseException:
        for s in live:
            if s.result is None:
                _signal(s.proc, s.group, signal.SIGTERM)
        raise
    finally:
        if sel is not None:
            sel.close()
        for s in live:
            s.close()
        if old_pipe is not None:
            signal.signal(signal.SIGPIPE, old_pipe)


def stop(started):
    """For commands start() started that collect() will not wait for (the
    run ends before it could): TERM to each still running, its group with
    group, and its pipes closed, as collect() leaves them when it is cut
    short."""
    for s in started:
        if s.result is None:
            _signal(s.proc, s.group, signal.SIGTERM)
            s.close()


def _drive(sel, live):
    while True:
        # On every pass, not only when the pipes are quiet: a command that
        # keeps printing is stopped on time too, as timeout(1) stops it.
        now = time.monotonic()
        for s in live:
            if s.result is None:
                s.tick(now)
        # After the ticks, which may have reaped the last one: a select
        # with nothing left to wake it would never return.
        waiting = [s for s in live if s.result is None]
        if not waiting:
            return
        wakes = [w for w in (s.wake(now) for s in waiting) if w is not None]
        wait = min(wakes) if wakes else None
        for key, _ in sel.select(wait):
            key.data[0].ready(key)


class Started:
    """A command start() started, until collect() has its Result: its
    pipes, its input still to go in, and its deadline and KILL time, as
    timeout(1) keeps them. Once its pipes are all closed, its exit is
    awaited (a pidfd in the selector; without one, polled)."""

    def __init__(self, proc, group, *, timeout=None, kill_after=10, stdin=None, limit=None, result=None):
        self.proc, self.group, self.kill_after, self.limit = proc, group, kill_after, limit
        self.result = result
        self.entry = (proc, group)
        self.out, self.err = [], []
        self.nout = 0
        self.over = self.timed_out = self.killed = False
        self.deadline = time.monotonic() + timeout if timeout is not None else None
        self.kill_at = None
        self.pipes = 0
        self.pidfd = None
        self.poll_delay = 0.0005
        self.pending = memoryview(stdin) if proc is not None and proc.stdin is not None else None

    def register(self, sel):
        self.sel = sel
        p = self.proc
        if p.stdout is not None:
            sel.register(p.stdout, selectors.EVENT_READ, (self, self.out))
            self.pipes += 1
        if p.stderr is not None:
            sel.register(p.stderr, selectors.EVENT_READ, (self, self.err))
            self.pipes += 1
        # The input goes in as the command takes it, beside reading its
        # output: a command that writes before it has read all of its input
        # (bsdtar listing a database) would otherwise block us both.
        if self.pending is not None:
            if len(self.pending):
                os.set_blocking(p.stdin.fileno(), False)
                sel.register(p.stdin, selectors.EVENT_WRITE, (self, None))
                self.pipes += 1
            else:
                p.stdin.close()
        self._exit_watch()

    def _unregister(self, fileobj):
        self.sel.unregister(fileobj)
        self.pipes -= 1
        self._exit_watch()

    def _exit_watch(self):
        """With every pipe closed, what is left is the command's exit:
        watched by its pidfd, else polled (wake)."""
        if self.pipes:
            return
        if self.pidfd is None:
            try:
                self.pidfd = os.pidfd_open(self.proc.pid)
            except (OSError, AttributeError):
                self.pidfd = -1
        if self.pidfd >= 0:
            self.sel.register(self.pidfd, selectors.EVENT_READ, (self, "exit"))
        self.reap()

    def drop_input(self):
        # The command was stopped: what it has not read stays unread.
        if self.pending is not None and len(self.pending):
            self.pending = self.pending[len(self.pending):]
            self._unregister(self.proc.stdin)
            try:
                self.proc.stdin.close()
            except OSError:
                pass

    def tick(self, now):
        if self.deadline is not None and not self.timed_out and now >= self.deadline:
            self.timed_out = True
            _signal(self.proc, self.group, signal.SIGTERM)
            self.drop_input()
            self.kill_at = now + self.kill_after if self.kill_after is not None else None
        elif self.kill_at is not None and now >= self.kill_at:
            self.killed = True
            _signal(self.proc, self.group, signal.SIGKILL)
            self.kill_at = None
        if not self.pipes and self.result is None:
            self.reap()

    def wake(self, now):
        """Seconds until this command needs a look again, None for not
        before one of its pipes (or its pidfd) says so."""
        if self.result is not None:
            return None
        waits = []
        if self.deadline is not None and not self.timed_out:
            waits.append(max(self.deadline - now, 0))
        elif self.kill_at is not None:
            waits.append(max(self.kill_at - now, 0))
        if not self.pipes and self.pidfd is not None and self.pidfd < 0:
            # No pidfd: polled, as subprocess's own wait polls.
            waits.append(self.poll_delay)
            self.poll_delay = min(self.poll_delay * 2, 0.05)
        return min(waits) if waits else None

    def ready(self, key):
        what = key.data[1]
        if what == "exit":
            self.reap()
            return
        if what is None:
            if not len(self.pending):
                return  # dropped by drop_input in this same pass
            try:
                n = os.write(key.fd, self.pending[:65536])
            except BlockingIOError:
                return
            except (BrokenPipeError, OSError):
                n = len(self.pending)
            self.pending = self.pending[n:]
            if not len(self.pending):
                self._unregister(key.fileobj)
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
            return
        chunk = os.read(key.fd, 65536)
        if not chunk:
            self._unregister(key.fileobj)
            return
        if what is self.out and self.limit is not None:
            self.nout += len(chunk)
            if self.nout > self.limit:
                self.over = True
                self.out.append(chunk)
                _signal(self.proc, self.group, signal.SIGTERM)
                self.drop_input()
                self._unregister(key.fileobj)
                # Closed, not just left unread: a command that goes on
                # printing gets EPIPE, as under `head -c`, instead of
                # blocking on a full pipe.
                try:
                    key.fileobj.close()
                except OSError:
                    pass
                return
        what.append(chunk)

    def reap(self):
        """The Result, once the command has exited."""
        if self.result is not None:
            return
        rc = self.proc.poll()
        if rc is None:
            return
        if self.pidfd is not None and self.pidfd >= 0:
            self.sel.unregister(self.pidfd)
            os.close(self.pidfd)
            self.pidfd = -2
        if self.timed_out:
            rc = 137 if self.killed else 124
        if rc < 0:
            rc = 128 - rc
        if self.over and rc == 0:
            rc = 141
        self.result = Result(rc, b"".join(self.out), b"".join(self.err), self.timed_out)

    def close(self):
        _running.discard(self.entry)
        p = self.proc
        for f in (p.stdout, p.stderr, p.stdin):
            if f is not None:
                try:
                    f.close()
                except OSError:
                    pass
        if self.pidfd is not None and self.pidfd >= 0:
            os.close(self.pidfd)
            self.pidfd = -2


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
    itself died of it (stop_on_signals).

    Once the run's signals are armed, TERM, INT and HUP are blocked from
    before the command starts until it is the one in the foreground: one
    that comes meanwhile is handled then, with the command known (a sudo
    still asking is ended, _end_asking_sudo), never between the two. The
    command itself starts with them unblocked and at their default (an
    ignored one stays ignored, as exec leaves it)."""
    global spawned, _foreground, _int_pending
    flush()
    old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS) if _armed else None
    if old_mask is not None and set(_SIGNALS) & signal.sigpending():
        # One that came before the command: it ends the run now, before
        # the command starts, as it did before fg was called.
        mask, old_mask = old_mask, None
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    try:
        try:
            proc = subprocess.Popen(argv, stdin=stdin, stdout=stdout, stderr=stderr,
                                    env=env if env is not None else base_env(), cwd=cwd, close_fds=True,
                                    preexec_fn=None if old_mask is None else _child_signals(old_mask))
        except FileNotFoundError:
            _say(f"omabump: {argv[0]}: command not found")
            return 127
        except PermissionError:
            _say(f"omabump: {argv[0]}: Permission denied")
            return 126
        spawned += 1
        try:
            # A Ctrl-C that came before the command was there to get it
            # too ends the run, as it did before the command started.
            _foreground = None if old_mask is not None and signal.SIGINT in signal.sigpending() else proc
            _int_pending = False
            if old_mask is not None:
                mask, old_mask = old_mask, None
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
            _foreground = proc
            rc = proc.wait()
        except Signalled:
            if argv[0] == "sudo" and list(argv[1:]) != ["-k"]:
                _end_asking_sudo(proc)
            raise
        finally:
            _foreground = None
    finally:
        if old_mask is not None:
            signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
    if _int_pending:
        _int_pending = False
        if rc == -signal.SIGINT:
            _stop(signal.SIGINT)
    return 128 - rc if rc < 0 else rc


def _child_signals(mask):
    """What fg's command does between fork and exec: TERM, INT and HUP at
    their default where this process handles them (an ignored one stays
    ignored), then the signal mask fg found."""
    def reset():
        for sig in _SIGNALS:
            if callable(signal.getsignal(sig)):
                signal.signal(sig, signal.SIG_DFL)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    return reset


def _children(pid, proc_dir="/proc"):
    """The pids whose parent is pid, from each of its threads'
    task/<tid>/children; None when any of that cannot be read (/proc
    mounted hidepid=1 or 2 hides a root process, a kernel without
    CONFIG_PROC_CHILDREN has no such file): then nobody can say."""
    task = f"{proc_dir}/{pid}/task"
    try:
        tids = [t for t in os.listdir(task) if t.isdigit()]
    except OSError:
        return None
    if not tids:
        return None
    out = []
    for tid in tids:
        try:
            with open(f"{task}/{tid}/children", "rb") as f:
                words = f.read().split()
        except OSError:
            return None
        try:
            out += [int(w) for w in words]
        except ValueError:
            return None
    return out


def _end_asking_sudo(proc, proc_dir="/proc"):
    """A TERM or HUP that ends the run while sudo runs in the foreground:
    a sudo with no child of its own has not run its command yet, so it is
    still asking for the password (or about to), and once answered it
    would cache a credential after the run's last sudo -k. It is ended
    only when that is certain: sudo is stopped first (SIGSTOP, which it
    cannot catch, and waited for), so that it cannot start its command
    while its children are read; with none it gets TERM (which sudo's
    prompt dies of) and goes on to die of it. A sudo whose command runs
    (pacman at its prompt or installing) is left alone, and so is one
    whose children cannot be read (hidepid) or that does not stop within a
    second: a sudo killed under a running pacman could leave a transaction
    half done, while a sudo left asking can only cache a credential, in
    your own terminal, for sudo's timeout."""
    if proc.poll() is not None:
        return
    try:
        proc.send_signal(signal.SIGSTOP)
    except OSError:
        return
    end = False
    try:
        if _stopped(proc, 1.0):
            end = _children(proc.pid, proc_dir) == []
        if end:
            proc.send_signal(signal.SIGTERM)
    except OSError:
        end = False
    finally:
        try:
            proc.send_signal(signal.SIGCONT)
        except OSError:
            pass
    if end:
        try:
            proc.wait(1)
        except subprocess.TimeoutExpired:
            pass


def _stopped(proc, wait):
    """True once proc is stopped, waited for up to wait seconds (its stop
    report left for nobody: fg's wait never asks for one); False when it
    has exited instead or is not stopped by then."""
    deadline = time.monotonic() + wait
    delay = 0.001
    while True:
        try:
            info = os.waitid(os.P_PID, proc.pid, os.WSTOPPED | os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return False
        if info is not None:
            return info.si_code == os.CLD_STOPPED
        if time.monotonic() >= deadline:
            return False
        time.sleep(delay)
        delay = min(delay * 2, 0.05)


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
