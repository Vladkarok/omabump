"""The repo route's part a run cannot reach on its own: the version guard
the staging asks before sudo and again before pacman (omabump.installed_now's
InstalledNow.guard and why_not, with what pacman has installed faked).
gpg's status lines are read through package_signature, in
test_install_helpers.PackageSignature."""

import contextlib
import fcntl
import io
import os
import tempfile
import types
import unittest
from unittest import mock

from omabump import apps, install, route_repo, staging
from omabump.installed_now import InstalledNow
from omabump.output import AlreadyInstalled, Output, Stop
from omabump.row import Stored


class FakeNow(InstalledNow):
    """What is installed, answered from a dict, and the panel's row given
    (a status.json row, read as the installer reads it)."""

    def __init__(self, have, panel=None, pkg="rpapp", installed_name="rpapp", installed="1.0.0-1", switch=False,
                 action="Update"):
        super().__init__(None, Output(), pkg, "repo", installed_name, installed, switch, action)
        self.have = have
        self.row = Stored.read(panel or {})

    def package(self, name):
        return f"{name} {self.have[name]}" if name in self.have else None

    def panel(self):
        return self.row


def ends(fn, *args):
    """How fn(*args) ends the run, ("exit", code), ("already", version) or
    None when it returns, with what it printed on stdout and stderr."""
    out, err = io.StringIO(), io.StringIO()
    end = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            fn(*args)
        except Stop as e:
            end = ("exit", e.code)
        except AlreadyInstalled as e:
            end = ("already", e.have)
    return end, out.getvalue(), err.getvalue()


class Guard(unittest.TestCase):
    """The branches of InstalledNow.guard no contract case reaches: the
    target installed meanwhile short of the panel's version, a replacement
    something else completed, and the canonical package older than the
    target beside the one replaced."""

    def test_target_installed_meanwhile_whatever_the_panel_shows(self):
        now = FakeNow({"rpapp": "2.0.0-1"}, {"latest": "2.1.0", "installed": "1.0.0-1", "updateAvailable": True})
        self.assertEqual(ends(now.guard, "2.0.0-1", "not installing"), (("already", "2.0.0-1"), "", ""))

    def test_replacement_done_meanwhile(self):
        now = FakeNow({"rpapp": "2.0.0-1"}, installed_name="rpapp-bin", switch=True)
        self.assertEqual(ends(now.guard, "2.0.0-1", "not installing"), (("already", "2.0.0-1"), "", ""))

    def test_canonical_older_than_the_target_says_nothing_against_it(self):
        now = FakeNow({"rpapp-bin": "1.0.0-1", "rpapp": "1.5.0-1"}, installed_name="rpapp-bin")
        self.assertEqual(ends(now.guard, "2.0.0-1", "not installing"), (None, "", ""))

    def test_switch_never_older(self):
        now = FakeNow({"rpapp-bin": "2.0.0-2"}, installed_name="rpapp-bin", installed="2.0.0-2", switch=True)
        self.assertEqual(now.why_not("2.0.0-1"), "2.0.0-1 is older than the installed rpapp-bin 2.0.0-2")
        self.assertIsNone(now.why_not("2.0.0-2"))

    def test_companion_guard_refuses_when_removed_changed_or_not_newer(self):
        class Run:
            def __init__(self, have):
                self.now = FakeNow(have)
                self.io = self.now.io

        pkg = staging.Package("/tmp/comp.pkg.tar.zst", "comp", "2.0-1", installed="1.0-1")
        cleaned = []
        self.assertEqual(ends(staging._guard_companion, Run({"comp": "1.0-1"}), pkg, "2.0-1", "not installing"),
                         (None, "", ""))
        end, _, err = ends(staging._guard_companion, Run({}), pkg, "2.0-1", "not installing",
                           lambda: cleaned.append("removed"))
        self.assertEqual(end, ("exit", 1))
        self.assertEqual(cleaned, ["removed"])
        self.assertIn("companion comp 1.0-1 changed to nothing", err)
        end, _, err = ends(staging._guard_companion, Run({"comp": "2.0-1"}), pkg, "2.0-1", "not installing")
        self.assertEqual(end, ("exit", 1))
        self.assertIn("companion comp 1.0-1 changed to comp 2.0-1", err)
        same = staging.Package("/tmp/comp.pkg.tar.zst", "comp", "1.0-1", installed="1.0-1")
        end, _, err = ends(staging._guard_companion, Run({"comp": "1.0-1"}), same, "1.0-1", "not installing")
        self.assertEqual(end, ("exit", 1))
        self.assertIn("is not newer than the installed comp 1.0-1", err)
        uninstalled = staging.Package("/tmp/comp.pkg.tar.zst", "comp", "2.0-1", installed="")
        end, _, err = ends(staging._guard_companion, Run({}), uninstalled, "2.0-1", "not installing")
        self.assertEqual(end, ("exit", 1))
        self.assertIn("has no installed version to upgrade from", err)

    def update(self, repo_has, panel):
        """How Update of rpapp, installed at what the repo has, ends."""
        now = FakeNow({"rpapp": repo_has}, panel, installed=repo_has)
        run = mock.Mock(req=install.Request(pkg="rpapp"), io=now.io, now=now, pkg="rpapp", installed_name="rpapp",
                        installed=repo_has, app=apps.App(pkg="rpapp", source="repo", build=True))
        run.repo.lookup.return_value = (repo_has, "rpapp.pkg.tar.zst", "a" * 64)
        with mock.patch.object(route_repo, "require_tools"):
            end, _, err = ends(route_repo.install, run)
        return end, err

    def test_update_beside_build_now_is_held_to_the_repos_version(self):
        # The row offers the repo's 1.2-1 (Update) and the vendor's 1.3
        # (Build now): Update is done once 1.2-1 is in, and a repo that
        # went back is not the vendor's doing.
        both = {"installed": "1.1-1", "latest": "1.3", "versionFrom": "feed", "repoVersion": "1.2-1",
                "installable": True, "updateAvailable": True}
        self.assertEqual(self.update("1.2-1", both), (("already", "1.2-1"), ""))
        self.assertEqual(self.update("1.1-1", both), (("exit", 1), (
            "omabump: Omarchy's repo has 1.1-1, not the 1.2-1 the repo had at the last check; Update cannot install it "
            "yet.\n")))
        end, err = self.update("1.1-1", {**both, "repoVersion": "1.1-1", "installable": False})
        self.assertEqual(end, ("exit", 1))
        self.assertIn("not the 1.3 the vendor's feed shows; Update cannot install it yet. It usually follows within the "
                      "hour. Build now", err)
        # Build now on the same dual row still targets the vendor's version.
        build_now = FakeNow({"rpapp": "1.2-1"}, both, installed="1.2-1", action="Build now")
        self.assertEqual(build_now.panel_newest(), ("1.3", "feed"))
        # As a check since 0.8.2 writes the row, its Update's version named.
        named = {**both, "updateVersion": "1.2-1", "updateFrom": "repo"}
        for panel in (both, named):
            for action, want in (("Update", ("1.2-1", "repo")), ("Build now", ("1.3", "feed"))):
                now = FakeNow({"rpapp": "1.1-1"}, panel, installed="1.1-1", action=action)
                self.assertEqual(now.panel_newest(), want)

    def test_take_lock_blocks_when_a_companion_update_holds_its_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            locks = os.path.join(tmp, "locks")
            os.makedirs(locks)
            held = os.open(os.path.join(locks, "comp.lock"), os.O_WRONLY | os.O_CREAT, 0o666)
            try:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                pins = types.SimpleNamespace(base="", ref="", user=False, source="")
                run = install.Run(types.SimpleNamespace(cache_dir=tmp), pins)
                run.app = apps.App(pkg="main-pkg", label="Main", source="repo", companions=("comp",))
                run.pkg = "main-pkg"
                run.label = "Main"
                end, _, err = ends(run.take_lock)
                self.assertEqual(end, ("exit", 1))
                self.assertIn("companion comp is already running", err)
                self.assertEqual(run.lock_fds, [])
            finally:
                os.close(held)


if __name__ == "__main__":
    unittest.main()
