"""omabump.installed and omabump.procs: what is installed of an app, and
commands run under a deadline."""

import os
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

    def test_missing_command(self):
        r = procs.run(["omabump-no-such-command"], timeout=5)
        self.assertEqual(r.rc, 127)
        self.assertIn(b"failed to run command", r.err)
