#!/usr/bin/env -S python3 -I
"""Unit tests of the lab's host harness (tests/e2e/harness), without the
VM: every module imports, vm.run bounds a command and all it started, and
the shot fixtures build, and a button shot that shows the row's card fails
`lab shots`; shell-check counts the guest's failed update apart from the
panel's checks, and tests/e2e/weekly, with a stand-in for the lab and for
gh, never blames the panel for it.

    python3 -I tests/e2e/test_harness.py
"""

import contextlib
import importlib
import io
import json
import os
import pkgutil
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

import harness  # noqa: E402
from harness import desk, shell_check, shots, vm  # noqa: E402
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


class ShellCheck(unittest.TestCase):
    def report(self, update_rc, opens):
        """shell-check --update's exit and report, with a guest whose update
        exits update_rc and a panel that opens or not."""
        with tempfile.TemporaryDirectory() as d, contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            for name in ("stop", "snap_apply", "start", "push", "guest", "reboot"):
                stack.enter_context(mock.patch.object(vm, name))
            stack.enter_context(mock.patch.object(vm, "ssh", return_value=(update_rc, "error: mirror is down")))
            path = os.path.join(d, "shell-check.json")
            stack.enter_context(mock.patch.multiple(
                shell_check, OUT=os.path.join(d, "out"), REPORT=path, versions=lambda: {"omarchy": "4.2"},
                shell_up=lambda: (True, ""), drive=lambda check: check(opens, "the panel opens"),
                journal=lambda check: check(True, "the journal"), plugin_commit=lambda: "c" * 40))
            stack.enter_context(mock.patch.object(desk, "down"))
            rc = shell_check.cmd(["--update"])
            with open(path) as f:
                return rc, json.load(f)

    def test_a_failed_update_is_counted_apart(self):
        for update_rc, opens, want in ((0, True, (0, 0, False)), (1, True, (1, 1, True)), (0, False, (1, 1, False)),
                                       (124, False, (1, 2, True))):
            with self.subTest(update_rc=update_rc, opens=opens):
                rc, report = self.report(update_rc, opens)
                self.assertEqual((rc, report["failed"], report["updateFailed"]), want)


# gh as weekly calls it: the open issues from $W/issues, each other call to
# $W/gh.log with its body or comment.
GH = r"""#!/bin/bash
if [[ $2 == list ]]; then cat "$W/issues"; exit; fi
printf '%s\n' "$*" >>"$W/gh.log"
while (( $# )); do [[ $1 == --body-file ]] && cp "$2" "$W/body-$(( n++ ))"; shift; done
"""
LAB = r"""#!/bin/bash
[[ $1 == shell-check ]] || exit 0
echo "not ok 1 - a check"
cp "$W/report" "$W/checkout/.tests/e2e/shell-check.json"
"""
PANEL, GUEST = "Lab: the panel fails on current Omarchy", "Lab: omarchy update fails on the lab's guest"


class Weekly(unittest.TestCase):
    """tests/e2e/weekly in a checkout of its own, as it writes under
    .tests/."""

    def weekly(self, failed, update_failed, issues=()):
        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, "checkout", "tests", "e2e", "weekly")
            os.makedirs(os.path.dirname(script))
            shutil.copy2(os.path.join(HERE, "weekly"), script)
            report = {"failed": failed, "updateFailed": update_failed, "pluginCommit": "c" * 40,
                      "versions": {"omarchy": "4.2", "quickshell": "0.3", "hyprland": "0.60"}}
            for name, text in (("gh", GH), ("lab", LAB), ("report", json.dumps(report)),
                               ("issues", json.dumps([{"number": n, "title": t} for n, t in issues]))):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
                os.chmod(os.path.join(d, name), 0o755)
            env = {"PATH": f"{d}:{os.environ['PATH']}", "HOME": d, "W": d, "OMABUMP_WEEKLY_LAB": os.path.join(d, "lab"),
                   "OMABUMP_WEEKLY_REPO": "o/r"}
            r = subprocess.run([sys.executable, "-I", script], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=60)
            calls, bodies = [], []
            if os.path.exists(os.path.join(d, "gh.log")):
                with open(os.path.join(d, "gh.log")) as f:
                    calls = [line.split(" --body-file ")[0] for line in f.read().splitlines()]
            for name in sorted(n for n in os.listdir(d) if n.startswith("body-")):
                with open(os.path.join(d, name)) as f:
                    bodies.append(f.read())
            return r.returncode, calls, bodies

    def test_only_the_update_failed_does_not_blame_the_panel(self):
        # The panel's own issue stays: it did not run on current Omarchy.
        for issues in ((), ((7, PANEL),)):
            rc, calls, bodies = self.weekly(1, True, issues)
            self.assertEqual((rc, calls), (1, [f"issue create --repo o/r --title {GUEST}"]))
            self.assertIn("Every check of the panel passed", bodies[0])
            self.assertNotIn("checks failed", bodies[0])

    def test_only_the_panel_failed(self):
        rc, calls, bodies = self.weekly(2, False, ((9, GUEST),))
        self.assertEqual(rc, 1)
        self.assertEqual(calls, ["issue close 9 --repo o/r --comment `omarchy update` works again in the lab's weekly run: "
                                 "now Omarchy 4.2, quickshell 0.3, Hyprland 0.60.",
                                 f"issue create --repo o/r --title {PANEL}"])
        self.assertIn("brought its guest to current Omarchy with `omarchy update -y`", bodies[0])
        self.assertIn("2 of the panel's checks failed.", bodies[0])

    def test_both_failed_each_in_its_own_issue(self):
        rc, calls, _ = self.weekly(3, True, ((7, PANEL), (9, GUEST)))
        self.assertEqual((rc, calls), (1, ["issue edit 9 --repo o/r", "issue edit 7 --repo o/r"]))

    def test_all_passed_closes_both(self):
        rc, calls, _ = self.weekly(0, False, ((7, PANEL), (9, GUEST), (3, "another")))
        self.assertEqual((rc, [c.split(" --repo")[0] for c in calls]), (0, ["issue close 9", "issue close 7"]))
        self.assertEqual(self.weekly(0, False)[:2], (0, []))


if __name__ == "__main__":
    unittest.main(verbosity=2)
