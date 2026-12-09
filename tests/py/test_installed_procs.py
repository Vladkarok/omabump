"""omabump.installed and omabump.procs: what is installed of an app, and
commands run under a deadline."""

import inspect
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from omabump import installed, procs


class Desktop(unittest.TestCase):
    def test_version(self):
        text = "[Desktop Entry]\r\nX-AppImage-Version = 1.2 \r\n[Desktop Action x]\nX-AppImage-Version=9\n"
        self.assertEqual(installed.desktop_version(text), "1.2")

    def test_two_entries_or_versions(self):
        self.assertIsNone(installed.desktop_version("[Desktop Entry]\n[Desktop Entry]\nX-AppImage-Version=1\n"))
        self.assertIsNone(installed.desktop_version("[Desktop Entry]\nX-AppImage-Version=1\nX-AppImage-Version=2\n"))


class HomeFile(unittest.TestCase):
    def test_rules(self):
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "a"))
            with open(os.path.join(home, "a", "f"), "w") as f:
                f.write("12345")
            open(os.path.join(home, "a", "empty"), "w").close()
            os.symlink("f", os.path.join(home, "a", "link"))
            self.assertEqual(installed.home_file(home, "~/a/f", 10), f"{home}/a/f")
            self.assertIsNone(installed.home_file(home, "~/a/f", 4))
            self.assertIsNone(installed.home_file(home, "~/a/empty", 10))
            self.assertIsNone(installed.home_file(home, "~/a/link", 10))
            self.assertIsNone(installed.home_file(home, "~/a", 10))

    def test_npm_version(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write('{"version": "2026.1.2"}')
        try:
            self.assertEqual(installed.npm_package_version(f.name), "2026.1.2")
        finally:
            os.unlink(f.name)


def proc_state(pid):
    """The one-letter state /proc/<pid>/stat gives (S, T, Z...)."""
    with open(f"/proc/{pid}/stat", "rb") as f:
        stat = f.read()
    return stat[stat.rfind(b")") + 2:].split()[0].decode()


def fake_proc(root, pid, children=None, task=True):
    """A /proc of one process under root: task/<pid>/children holding
    children, a children that cannot be read as a file (None), or no task
    directory."""
    os.makedirs(f"{root}/{pid}", exist_ok=True)
    if task:
        os.makedirs(f"{root}/{pid}/task/{pid}", exist_ok=True)
        path = f"{root}/{pid}/task/{pid}/children"
        if children is None:
            os.mkdir(path)
        else:
            with open(path, "w") as f:
                f.write("".join(f"{c} " for c in children))


class Procs(unittest.TestCase):
    def kill_tree(self, proc):
        for pid in procs._children(proc.pid) or []:
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass
        proc.kill()
        proc.wait()

    def test_a_sudo_still_asking_is_stopped_one_running_its_command_is_not(self):
        # A run that a TERM ends while sudo is in the foreground: a sudo
        # with no child has not run its command (it asks for the password),
        # and once answered would cache a credential after the run's last
        # sudo -k; one whose command runs is left to it, running.
        asking = subprocess.Popen(["sleep", "30"])
        procs._end_asking_sudo(asking)
        self.assertEqual(asking.wait(5), -15)
        running = subprocess.Popen(["sh", "-c", "sleep 30 & wait"])
        try:
            for _ in range(100):
                if procs._children(running.pid):
                    break
                time.sleep(0.02)
            procs._end_asking_sudo(running)
            self.assertIsNone(running.poll())
            self.assertNotEqual(proc_state(running.pid), "T")
        finally:
            self.kill_tree(running)

    def test_children_are_read_from_the_tasks_of_the_process(self):
        with tempfile.TemporaryDirectory() as root:
            fake_proc(root, 42, [43, 44])
            self.assertEqual(procs._children(42, root), [43, 44])
            fake_proc(root, 50, [])
            self.assertEqual(procs._children(50, root), [])

    def test_children_that_cannot_be_read_are_unknown(self):
        # hidepid=1 or 2 hides root's processes, sudo among them; a kernel
        # without CONFIG_PROC_CHILDREN has no children file.
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(procs._children(42, root))
            fake_proc(root, 43, task=False)
            self.assertIsNone(procs._children(43, root))
            fake_proc(root, 44, children=None)
            self.assertIsNone(procs._children(44, root))

    def test_a_sudo_whose_children_cannot_be_read_is_left_running(self):
        # With /proc hidepid, a sudo running pacman looks like one with no
        # child: never ended when that cannot be told, and not left
        # stopped either.
        with tempfile.TemporaryDirectory() as root:
            for children in ("hidden", "unreadable"):
                with self.subTest(children=children):
                    asking = subprocess.Popen(["sleep", "30"])
                    try:
                        if children == "unreadable":
                            fake_proc(root, asking.pid, children=None)
                        procs._end_asking_sudo(asking, root)
                        time.sleep(0.1)
                        self.assertIsNone(asking.poll())
                        self.assertNotEqual(proc_state(asking.pid), "T")
                    finally:
                        self.kill_tree(asking)

    def test_a_sudo_that_starts_its_command_while_it_is_looked_at_is_not_ended(self):
        # sudo is stopped before its children are read: a command it
        # started just before shows, and it cannot start one after.
        calls = []
        real = procs._children

        def children(pid, proc_dir="/proc"):
            calls.append(proc_state(pid))
            return real(pid, proc_dir)
        running = subprocess.Popen(["sh", "-c", "sleep 30 & wait"])
        try:
            for _ in range(100):
                if real(running.pid):
                    break
                time.sleep(0.02)
            with mock.patch.object(procs, "_children", children):
                procs._end_asking_sudo(running)
            self.assertEqual(calls, ["T"])
            self.assertIsNone(running.poll())
            self.assertNotEqual(proc_state(running.pid), "T")
        finally:
            self.kill_tree(running)

    def test_output_and_status(self):
        r = procs.run(["sh", "-c", "echo out; echo err >&2; exit 3"])
        self.assertEqual((r.rc, r.out, r.err), (3, b"out\n", b"err\n"))

    def test_timeout_as_gnu_timeout(self):
        start = time.monotonic()
        r = procs.run(["sh", "-c", "sleep 30"], timeout=0.3)
        self.assertEqual((r.rc, r.timed_out), (124, True))
        self.assertLess(time.monotonic() - start, 5)

    def test_kill_after(self):
        r = procs.run(["sh", "-c", "trap '' TERM; sleep 30"], timeout=0.2, kill_after=0.3)
        self.assertEqual(r.rc, 137)

    def test_timeout_while_printing(self):
        # The deadline holds when the pipe is never quiet.
        start = time.monotonic()
        r = procs.run(["sh", "-c", "while :; do echo 0123456789; done"], timeout=0.3, kill_after=0.3)
        self.assertIn(r.rc, (124, 137))
        self.assertLess(time.monotonic() - start, 5)

    def test_limit(self):
        r = procs.run(["sh", "-c", "head -c 100000 /dev/zero"], limit=1000)
        self.assertNotEqual(r.rc, 0)

    def test_limit_closes_the_pipe_on_a_command_that_ignores_term(self):
        # Past its limit the command's stdout is closed, not just left
        # unread: one that ignores TERM and goes on printing gets EPIPE
        # (yes dies of SIGPIPE) at once, instead of blocking on a full
        # pipe until the deadline kills it.
        start = time.monotonic()
        r = procs.run(["sh", "-c", "trap '' TERM; exec yes"], limit=1000, timeout=10, kill_after=1)
        self.assertEqual((r.rc, r.timed_out), (141, False))
        self.assertLess(time.monotonic() - start, 5)
        self.assertGreater(len(r.out), 1000)

    def _with_sigpipe(self, body):
        # As the mains run: SIGPIPE at its default, which kills on EPIPE.
        lib = os.path.dirname(os.path.dirname(os.path.abspath(procs.__file__)))
        code = ("import signal, sys\n"
                f"sys.path.insert(0, {lib!r})\n"
                "signal.signal(signal.SIGPIPE, signal.SIG_DFL)\n"
                "from omabump import procs\n" + body +
                "print(r.rc, signal.getsignal(signal.SIGPIPE) == signal.SIG_DFL)\n")
        p = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.decode().split()

    def test_input_unread_by_a_command_that_exits(self):
        rc, out = self._with_sigpipe('r = procs.run(["sh", "-c", "head -c 1 >/dev/null; exit 3"], stdin=b"x" * 4000000)\n')
        self.assertEqual((rc, out), (0, ["3", "True"]))

    def test_input_unread_by_a_command_stopped_at_its_limit(self):
        rc, out = self._with_sigpipe(
            'r = procs.run(["sh", "-c", "head -c 1 >/dev/null; head -c 100000 /dev/zero; sleep 5"],'
            ' stdin=b"x" * 4000000, limit=1000, timeout=20)\n')
        self.assertEqual(rc, 0)
        self.assertNotEqual(out[0], "0")
        self.assertEqual(out[1], "True")

    def test_missing_command(self):
        r = procs.run(["omabump-no-such-command"], timeout=5)
        self.assertEqual(r.rc, 127)
        self.assertIn(b"failed to run command", r.err)


# Whether a process group has ended: the TERM
# reached every member, but one the group's leader left behind (sleep 30 &)
# is reaped by whoever adopted it, in its own time; until then kill(2)
# still finds it, a zombie. Waited for up to 5 s, zombies counted as gone;
# GROUP_GONE is its source, for a child python's code.
def group_gone(pgid):
    end = time.monotonic() + 5
    while True:
        live = []
        for p in os.listdir("/proc"):
            try:
                with open(f"/proc/{p}/stat") as f:
                    fields = f.read().rsplit(")", 1)[1].split()
            except (OSError, IndexError):
                continue
            if int(fields[2]) == pgid and fields[0] != "Z":
                live.append(p)
        if not live:
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.05)


GROUP_GONE = inspect.getsource(group_gone)


class Collect(unittest.TestCase):
    """procs.start and procs.collect: several commands side by side under
    one selector, each with run()'s own deadline, group and limit."""

    def _child(self, body, timeout=60):
        """body run in a python of its own with SIGPIPE at its default, as
        the mains run; its stdout, split."""
        lib = os.path.dirname(os.path.dirname(os.path.abspath(procs.__file__)))
        code = ("import os, signal, sys, time\n"
                f"sys.path.insert(0, {lib!r})\n"
                "signal.signal(signal.SIGPIPE, signal.SIG_DFL)\n"
                "from omabump import procs\n" + body)
        p = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.decode().split(), p.stderr.decode()

    def test_side_by_side_in_order(self):
        start = time.monotonic()
        started = [procs.start(["sh", "-c", f"sleep 0.5; echo {i}; echo e{i} >&2; exit {i}"]) for i in range(5)]
        got = procs.collect(started)
        self.assertLess(time.monotonic() - start, 2)
        self.assertEqual([(r.rc, r.out, r.err) for r in got], [(i, f"{i}\n".encode(), f"e{i}\n".encode())
                                                                 for i in range(5)])
        self.assertFalse(any(s.entry in procs._running for s in started))

    def test_each_its_own_deadline_and_kill(self):
        start = time.monotonic()
        got = procs.collect([
            procs.start(["sh", "-c", "sleep 30"], timeout=0.3),
            procs.start(["sh", "-c", "trap '' TERM; sleep 30"], timeout=0.2, kill_after=0.3),
            procs.start(["sh", "-c", "sleep 1; echo late"]),
        ])
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual([(r.rc, r.timed_out) for r in got], [(124, True), (137, True), (0, False)])
        self.assertEqual(got[2].out, b"late\n")

    def test_each_its_own_limit(self):
        got = procs.collect([
            procs.start(["sh", "-c", "trap '' TERM; exec yes"], limit=1000, timeout=10, kill_after=1),
            procs.start(["sh", "-c", "head -c 5000 /dev/zero"], limit=10000),
        ])
        self.assertEqual((got[0].rc, got[0].timed_out), (141, False))
        self.assertEqual((got[1].rc, len(got[1].out)), (0, 5000))

    def test_input_beside_output(self):
        got = procs.collect([
            procs.start(["cat"], stdin=b"x" * 300000),
            procs.start(["sh", "-c", "echo plain"]),
        ])
        self.assertEqual((got[0].rc, len(got[0].out)), (0, 300000))
        self.assertEqual(got[1].out, b"plain\n")

    def test_missing_command_among_others(self):
        got = procs.collect([procs.start(["omabump-no-such-command"], timeout=5), procs.start(["sh", "-c", "echo ok"])])
        self.assertEqual(got[0].rc, 127)
        self.assertIn(b"failed to run command", got[0].err)
        self.assertEqual((got[1].rc, got[1].out), (0, b"ok\n"))

    def test_no_pipes_awaits_the_exit(self):
        # stdout to a file and stderr dropped: nothing to read, only the
        # exit to wait for.
        with tempfile.TemporaryFile() as f:
            got = procs.collect([procs.start(["sh", "-c", "sleep 0.2; echo x; exit 4"], stdout_file=f,
                                             capture_err=False)])
            f.seek(0)
            self.assertEqual((got[0].rc, f.read()), (4, b"x\n"))

    def test_without_a_pidfd_the_exit_is_polled(self):
        # Both pipes closed and no deadline: nothing but the polling can
        # see the exit, so without it the wait never ends (and the child
        # python's timeout fails the test).
        rc, out, err = self._child(
            "def no_pidfd(pid):\n"
            "    raise OSError(38, 'Function not implemented')\n"
            "procs.os.pidfd_open = no_pidfd\n"
            "got = procs.collect([procs.start(['sh', '-c', 'exec >&- 2>&-; sleep 0.3; exit 5'])])\n"
            "print(got[0].rc)\n"
            "got = procs.collect([procs.start(['sh', '-c', 'exec >&- 2>&-; sleep 30'], timeout=0.2)])\n"
            "print(got[0].rc)\n", timeout=10)
        self.assertEqual((rc, out), (0, ["5", "124"]), err)

    def test_a_selector_that_cannot_be_made_stops_what_started(self):
        started = [procs.start(["sh", "-c", "sleep 30"])]
        with mock.patch.object(procs.selectors, "DefaultSelector", side_effect=OSError(24, "Too many open files")):
            with self.assertRaises(OSError):
                procs.collect(started)
        self.assertEqual(started[0].proc.wait(5), -signal.SIGTERM)
        self.assertTrue(started[0].proc.stdout.closed and started[0].proc.stderr.closed)

    def test_stop_ends_what_collect_will_not_wait_for(self):
        started = [procs.start(["sh", "-c", "sleep 30"]), procs.start(["sh", "-c", "sleep 30 & wait"], timeout=60),
                   procs.start(["omabump-no-such-command"])]
        procs.stop(started)
        for s in started[:2]:
            self.assertEqual(s.proc.wait(5), -signal.SIGTERM)
            self.assertNotIn(s.entry, procs._running)
            self.assertTrue(s.proc.stdout.closed and s.proc.stderr.closed)
        self.assertTrue(group_gone(started[1].proc.pid))
        self.assertEqual(started[2].result.rc, 127)

    def test_many_quick_commands_never_leave_it_waiting(self):
        # The last command reaped while its deadline is looked at must end
        # the wait: a select with nothing left to wake it never returns.
        rc, out, err = self._child(
            "for i in range(150):\n"
            "    got = procs.collect([procs.start(['true'], group=False, capture_err=False) for _ in range(16)])\n"
            "    assert [r.rc for r in got] == [0] * 16, got\n"
            "print('done')\n")
        self.assertEqual((rc, out), (0, ["done"]), err)

    def test_a_signal_stops_every_command_and_goes_on(self):
        # TERM to this process while it waits (from one of the commands it
        # waits for): Signalled, every command still running stopped, its
        # own group with it, and nothing left in _running.
        rc, out, err = self._child(
            "procs.stop_on_signals()\n"
            "started = [procs.start(['sh', '-c', 'sleep 30']),\n"
            "           procs.start(['sh', '-c', 'sleep 30 & wait'], timeout=60),\n"
            "           procs.start(['sh', '-c', 'sleep 0.3; kill -TERM $PPID; sleep 30'])]\n"
            "t = time.monotonic()\n"
            "try:\n"
            "    procs.collect(started)\n"
            "    print('no-signal')\n"
            "except procs.Signalled as e:\n"
            "    print('signalled', e.signum)\n"
            "time.sleep(0.3)\n"
            "print([s.proc.poll() for s in started], len(procs._running), time.monotonic() - t < 5)\n"
            + GROUP_GONE +
            "print('group-gone' if group_gone(started[1].proc.pid) else 'group-alive')\n")
        self.assertEqual(out, ["signalled", str(int(signal.SIGTERM)), "[-15,", "-15,", "-15]", "0", "True",
                               "group-gone"], err)


def child_py(body, path_dir=None, timeout=60):
    """body run in a python of its own, as the installer's main runs it
    (SIGPIPE at its default), with path_dir first on PATH; (rc, stdout
    split, stderr)."""
    lib = os.path.dirname(os.path.dirname(os.path.abspath(procs.__file__)))
    code = ("import os, signal, subprocess, sys, time\n"
            f"sys.path.insert(0, {lib!r})\n"
            "signal.signal(signal.SIGPIPE, signal.SIG_DFL)\n"
            "from omabump import procs\n" + body)
    env = dict(os.environ)
    if path_dir:
        env["PATH"] = path_dir + ":" + env["PATH"]
    p = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, timeout=timeout,
                       stdin=subprocess.DEVNULL, env=env)
    return p.returncode, p.stdout.decode().split(), p.stderr.decode()


class ForegroundSignals(unittest.TestCase):
    """procs.fg once the installer's signals are armed: a TERM that comes
    while the command starts is handled with the command known, the command
    starts with none of them blocked, and a sudo -k is never ended."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.bin = self._dir.name
        # A sudo that asks: no child, waits for an answer.
        with open(os.path.join(self.bin, "sudo"), "w") as f:
            f.write(f"#!/bin/sh\necho $$ >{self.bin}/sudo.pid\nexec sleep 30\n")
        os.chmod(os.path.join(self.bin, "sudo"), 0o755)

    def sudo_after(self):
        """The fake sudo's pid, and whether it is still running, once the
        child python has ended."""
        with open(os.path.join(self.bin, "sudo.pid")) as f:
            pid = int(f.read())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return pid, False
        os.kill(pid, signal.SIGKILL)
        return pid, True

    def test_a_term_while_sudo_starts_ends_the_asking_sudo(self):
        # The TERM comes as Popen returns, before fg is waiting on the
        # command: blocked until then, it ends the run with the asking sudo
        # known and ended, not left to cache a credential after the run.
        rc, out, err = child_py(
            "real = subprocess.Popen\n"
            "def popen(*a, **k):\n"
            "    p = real(*a, **k)\n"
            "    for _ in range(200):\n"
            f"        if os.path.exists({self.bin + '/sudo.pid'!r}):\n"
            "            break\n"
            "        time.sleep(0.01)\n"
            "    os.kill(os.getpid(), signal.SIGTERM)\n"
            "    return p\n"
            "procs.subprocess.Popen = popen\n"
            "procs.stop_on_signals()\n"
            "try:\n"
            "    procs.fg(['sudo', 'mkdir', '-m', '0755', '--', '/nowhere'])\n"
            "    print('no-signal')\n"
            "except procs.Signalled as e:\n"
            "    print('signalled', e.signum)\n", self.bin)
        self.assertEqual(out, ["signalled", str(int(signal.SIGTERM))], err)
        self.assertFalse(self.sudo_after()[1])

    def test_a_signal_before_the_command_starts_ends_the_run_with_none_started(self):
        # The TERM comes once fg has blocked the signals, before the fork:
        # nothing is started, as before fg blocked anything.
        rc, out, err = child_py(
            "real = signal.pthread_sigmask\n"
            "def mask(how, sigs):\n"
            "    old = real(how, sigs)\n"
            "    if how == signal.SIG_BLOCK and signal.SIGTERM in sigs:\n"
            "        os.kill(os.getpid(), signal.SIGTERM)\n"
            "    return old\n"
            "signal.pthread_sigmask = mask\n"
            "procs.stop_on_signals()\n"
            "try:\n"
            "    procs.fg(['sudo', 'mkdir', '-m', '0755', '--', '/nowhere'])\n"
            "    print('no-signal')\n"
            "except procs.Signalled as e:\n"
            "    print('signalled', e.signum)\n", self.bin)
        self.assertEqual(out, ["signalled", str(int(signal.SIGTERM))], err)
        self.assertFalse(os.path.exists(os.path.join(self.bin, "sudo.pid")))

    def test_sudo_k_is_never_ended(self):
        # sudo -k drops the credential: a TERM meanwhile leaves it to do so.
        with open(os.path.join(self.bin, "sudo"), "w") as f:
            f.write(f"#!/bin/sh\necho $$ >{self.bin}/sudo.pid\nkill -TERM $PPID\nexec sleep 10\n")
        rc, out, err = child_py(
            "procs.stop_on_signals()\n"
            "try:\n"
            "    procs.fg(['sudo', '-k'], stdin=procs.DEVNULL)\n"
            "except procs.Signalled as e:\n"
            "    print('signalled', e.signum)\n", self.bin)
        self.assertEqual(out, ["signalled", str(int(signal.SIGTERM))], err)
        self.assertTrue(self.sudo_after()[1])

    def test_the_command_starts_with_no_signal_blocked_and_handled_at_default(self):
        rc, out, err = child_py(
            "procs.stop_on_signals()\n"
            "signal.signal(signal.SIGQUIT, signal.SIG_IGN)\n"
            "procs.fg(['grep', '-E', '^Sig(Blk|Cgt)', '/proc/self/status'])\n"
            "print(signal.pthread_sigmask(signal.SIG_BLOCK, []) == set())\n")
        self.assertEqual((out[0], out[1], out[2], out[4]), ("SigBlk:", "0" * 16, "SigCgt:", "True"), err)
        caught = int(out[3], 16)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            self.assertFalse(caught & (1 << (sig - 1)), (sig, out))

    def test_an_ignored_signal_stays_ignored_in_the_command(self):
        # The run's end ignores them (ending): a cleanup's command keeps
        # them ignored, as exec leaves them.
        rc, out, err = child_py(
            "procs.stop_on_signals()\n"
            "procs.ending()\n"
            "procs.fg(['grep', '-E', '^SigIgn', '/proc/self/status'])\n")
        ign = int(out[1], 16)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            self.assertTrue(ign & (1 << (sig - 1)), (sig, out))
