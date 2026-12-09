"""omabump.installed and omabump.procs: what is installed of an app, and
commands run under a deadline."""

import os
import subprocess
import sys
import tempfile
import time
import unittest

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


class Procs(unittest.TestCase):
    def test_a_sudo_still_asking_is_stopped_one_running_its_command_is_not(self):
        # A run that a TERM ends while sudo is in the foreground: a sudo
        # with no child has not run its command (it asks for the password),
        # and once answered would cache a credential after the run's last
        # sudo -k; one whose command runs is left to it.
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
        finally:
            for pid in procs._children(running.pid) or []:
                os.kill(pid, 9)
            running.kill()
            running.wait()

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
