"""tests/e2e/lab's commands, and the VM's lock around those that use it."""

import contextlib
import fcntl
import os
import signal
import sys
import time

from . import scenarios, shell_check, shots, suite, vm
from .vm import BASE_SNAP, WORLD_SNAP, LabError, note


def _flag(args, name=None):
    """Whether args is [name] rather than []; anything else is a usage error."""
    if args and args != [name]:
        raise LabError(f"unexpected arguments: {' '.join(args)} (tests/e2e/lab --help)")
    return bool(args)


def up(args):
    """The fake world in the guest: from lab-world, or made again from the
    base snapshot (and kept as lab-world) when it is missing or --rebuild."""
    rebuild = _flag(args, "--rebuild")
    t0 = time.monotonic()
    vm.stop()
    if not rebuild and vm.snap_has(WORLD_SNAP):
        vm.snap_apply(WORLD_SNAP)
        vm.start()
        vm.push()
    else:
        vm.snap_apply(BASE_SNAP)
        vm.start()
        vm.push()
        vm.guest(vm.world_cmd("init"), "world init", timeout=900, show=True)
        vm.stop()
        vm.snap_save_world()
        vm.start()
    vm.server_up()
    note(f"up in {int(time.monotonic() - t0)} s")


def reset(args):
    if _flag(args, "--snapshot"):
        vm.stop()
        vm.snap_apply(WORLD_SNAP)
        vm.start()
        vm.push()
        vm.server_up()
    else:
        if not vm.world_present():
            raise LabError("no lab world in the guest; run: tests/e2e/lab up")
        vm.guest(vm.world_cmd("reset"), "world reset")


def down(args):
    """The guest reverted and off: the next user of the shared VM reverts to a
    snapshot of their own before booting anyway."""
    _flag(args)
    vm.stop()
    vm.snap_apply(BASE_SNAP)


def run(args):
    return suite.run(scenarios.SCENARIOS, args)


COMMANDS = {"up": up, "reset": reset, "run": run, "down": down, "shots": shots.cmd, "shell-check": shell_check.cmd}


@contextlib.contextmanager
def vm_lock():
    """The lab VM is shared with other projects' sessions, one at a time:
    every command that boots, reverts or runs in the guest holds the host's
    lock (flock(2), as flock(1) takes it) for as long as it runs. The lock's
    descriptor is close-on-exec, so a lingering ssh master does not hold it
    after the run. Whoever already holds the lock for a longer session sets
    OMABUMP_LAB_LOCK_HELD=1."""
    if os.environ.get("OMABUMP_LAB_LOCK_HELD"):
        yield
        return
    path = os.environ.get("OMABUMP_LAB_LOCK") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                                                               "omarchy-vm.lock")
    try:
        wait = float(os.environ.get("OMABUMP_LAB_LOCK_WAIT") or 600)
    except ValueError:
        raise LabError("OMABUMP_LAB_LOCK_WAIT is not a number of seconds") from None
    try:
        # As flock(1) opens it: read-only will do.
        fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o644)
    except OSError as e:
        raise LabError(f"cannot open the lab VM's lock {path}: {e.strerror}") from None
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise LabError(f"the lab VM is in use: {path} was still held after {wait:g} s") from None
                time.sleep(1)
        yield
    finally:
        os.close(fd)


_stopping = False


def _stop(signum, frame):
    """TERM or HUP (timeout(1), a closed terminal) ends the command as an
    error does, so that it still leaves the guest as it should. A second one
    cannot cut that short. (A handler, not SIG_IGN: the commands the cleanup
    runs get the default back at exec, so a stop can still end them.)"""
    global _stopping
    if _stopping:
        return
    _stopping = True
    raise SystemExit(128 + signum)


def main(argv, usage):
    sys.stdout.reconfigure(line_buffering=True)
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGHUP, _stop)
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    if cmd in ("-h", "--help", "help"):
        print(usage)
        return 0
    if cmd == "list":
        print("\n".join(scenarios.SCENARIOS))
        return 0
    if cmd not in COMMANDS:
        print(usage, file=sys.stderr)
        return 2
    try:
        with vm_lock():
            return COMMANDS[cmd](args) or 0
    except LabError as e:
        print(f"lab: {e}", file=sys.stderr)
        return 1
