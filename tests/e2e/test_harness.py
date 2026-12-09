#!/usr/bin/env -S python3 -I
"""Unit tests of the lab's host harness (tests/e2e/harness), without the
VM: every module imports, vm.run bounds a command and all it started, and
the shot fixtures build, and a button shot that shows the row's card fails
`lab shots`.

    python3 -I tests/e2e/test_harness.py
"""

import importlib
import os
import pkgutil
import signal
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import harness  # noqa: E402
from harness import desk, shots, vm  # noqa: E402
from omabump import state, view  # noqa: E402 (lib/, on the path harness.desk gives)

# Every field of a row's view, as the checker writes it.
VIEW_FIELDS = sorted(view.row_view({"pkg": "x"}))

# A child that starts a grandchild ($1: what the grandchild runs), writes
# its pid to $2 and waits.
SPAWNER = 'sh -c "$1" & echo $! >"$2"; wait'


def alive(pid):
    """Whether pid is a live process (a zombie is gone)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


class Imports(unittest.TestCase):
    def test_every_module_imports(self):
        names = [m.name for m in pkgutil.iter_modules(harness.__path__)]
        self.assertIn("cli", names)
        for name in names:
            importlib.import_module(f"harness.{name}")


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pidfile = os.path.join(self.tmp.name, "pid")

    def tearDown(self):
        self.tmp.cleanup()

    def grandchild(self):
        with open(self.pidfile) as f:
            return int(f.read())

    def gone(self, pid):
        deadline = time.monotonic() + 5
        while alive(pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        return not alive(pid)

    def spawn(self, grandchild, timeout):
        return vm.run(["bash", "-c", SPAWNER, "spawner", grandchild, self.pidfile], timeout)

    def test_output_and_exit(self):
        self.assertEqual(vm.run(["sh", "-c", "echo hi; exit 3"], 10), (3, "hi\n"))

    def test_data_on_stdin(self):
        self.assertEqual(vm.run(["cat"], 10, data=b"x\n"), (0, "x\n"))

    def test_missing_command_is_127(self):
        self.assertEqual(vm.run(["/nonexistent/omabump-lab-test"], 10), (127, ""))

    def test_timeout_ends_the_grandchild(self):
        t0 = time.monotonic()
        self.assertEqual(self.spawn("sleep 60", 0.5)[0], 124)
        self.assertLess(time.monotonic() - t0, 10)
        self.assertTrue(self.gone(self.grandchild()))

    def test_timeout_kills_a_grandchild_that_ignores_term(self):
        t0 = time.monotonic()
        self.assertEqual(self.spawn("trap '' TERM; sleep 60", 0.5)[0], 124)
        self.assertLess(time.monotonic() - t0, 10)
        self.assertTrue(self.gone(self.grandchild()))

    def test_interrupt_ends_the_grandchild(self):
        class Stop(Exception):
            pass

        def stop(signum, frame):
            raise Stop

        old = signal.signal(signal.SIGALRM, stop)
        try:
            signal.setitimer(signal.ITIMER_REAL, 0.5)
            with self.assertRaises(Stop):
                self.spawn("sleep 60", 30)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old)
        self.assertTrue(self.gone(self.grandchild()))


class Shots(unittest.TestCase):
    def test_every_fixture_builds(self):
        for name in desk.names():
            sc = desk.scenario(name)
            status = desk.fixture(sc)
            apps = status["apps"]
            self.assertTrue(apps, name)
            # The panel reads only this schema, and of a row only its view.
            self.assertEqual(status["schemaVersion"], state.STATUS_SCHEMA, name)
            self.assertIsInstance(status["failures"], list, name)
            for row in apps:
                self.assertEqual(sorted(row.get("view", {})), VIEW_FIELDS, f"{name}: {row['pkg']}")
            if not sc.get("only") and not sc.get("keepOrder"):
                self.assertEqual(apps[0]["pkg"], sc["target"], name)
            self.assertEqual(len(desk.select_keys(sc)), 17)

    def test_main_buttons(self):
        # The rows with nothing to install have no main button
        # (tests/e2e/README.md); the others' last shot must show its card.
        without = {"row-error", "current", "self-updating"}
        for name in desk.names():
            self.assertEqual(desk.has_main_button(desk.scenario(name)), name not in without, name)

    def test_a_button_shot_showing_the_rows_card_is_a_miss(self):
        # 4-button shot against 3-row: the pixels of the card region that
        # changed. A row without a main button is never a miss.
        changed = {"repo-update": 0, "self": desk.OWN_CARD_PIXELS + 1, "current": 0}

        def pixels_differ(a, b, region):
            self.assertEqual(region, desk.CARD_REGION)
            name = os.path.basename(a).removesuffix("-3-row.png")
            self.assertEqual(b, os.path.join("full", f"{name}-4-button.png"))
            return changed[name]
        real = desk.pixels_differ
        desk.pixels_differ = pixels_differ
        try:
            self.assertEqual(shots.missed_buttons(list(changed), "full"), ["repo-update"])
        finally:
            desk.pixels_differ = real


if __name__ == "__main__":
    unittest.main(verbosity=2)
