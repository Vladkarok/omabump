"""The repo route's part a run cannot reach on its own: the version guard
the staging asks before sudo and again before pacman (omabump.staging's
guard, on the plans the routes make, with what pacman has installed faked).
gpg's status lines are read through package_signature, in
test_install_helpers.PackageSignature."""

import contextlib
import dataclasses
import fcntl
import io
import os
import tempfile
import types
import unittest
from unittest import mock

from omabump import apps, install, route_repo, staging
from omabump.installed_now import InstalledNow, QueryError, asked
from omabump.output import AlreadyInstalled, Output, Stop
from omabump.row import Stored
from unit_helpers import Scratch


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


class Asked(Scratch):
    """pacman -Q of one name: there, not there, or no answer."""

    def asked(self, script):
        self.program("pacman", script + "\n")
        return asked(types.SimpleNamespace(tool_dir=self.path("bin")), "foo")

    def test_there_or_not(self):
        self.assertEqual(self.asked("echo foo 1:2.0-1"), "foo 1:2.0-1")
        self.assertIsNone(self.asked("""echo "error: package 'foo' was not found" >&2; exit 1"""))
        # A package that provides the name is not it.
        self.assertIsNone(self.asked("echo foo-bin 2.0-1"))

    def test_a_pacman_that_does_not_say_is_no_absence(self):
        for script, why in (
                ("echo 'error: failed to initialize alpm library:' >&2; echo 'could not open database' >&2; exit 255",
                 "(exit 255): error: failed to initialize alpm library: could not open database"),
                ("echo 'error: could not open file /x: Permission denied' >&2; exit 1",
                 "(exit 1): error: could not open file /x: Permission denied"),
                ("""echo "error: package 'bar' was not found" >&2; exit 1""",
                 "(exit 1): error: package 'bar' was not found"),
                ("exit 1", "(exit 1)"), ("exit 0", "(exit 0)"), ("echo foo", "(exit 0): foo"),
                ("echo foo 1-1; echo foo 2-1", "(exit 0): foo 1-1 foo 2-1")):
            with self.subTest(script), self.assertRaises(QueryError) as got:
                self.asked(script)
            self.assertEqual(str(got.exception), "cannot tell whether foo is installed: pacman -Q failed " + why)


class Guard(unittest.TestCase):
    """staging.guard on whole plans: the row's own package (what no contract
    case reaches: the target installed meanwhile short of the panel's
    version, a replacement something else completed, the canonical package
    beside the one replaced), companions, Update all's and those kept."""

    def guard(self, now, plan, before=None):
        """How the staging's guard ends for the plan over what now has."""
        return ends(staging.guard, types.SimpleNamespace(now=now, io=now.io), plan, "not installing", before)

    def row_guard(self, now, full):
        """The same for the row's own package, as its route puts it in a plan."""
        run = types.SimpleNamespace(now=now, io=now.io, pkg=now.pkg, installed_name=now.installed_name,
                                    installed=now.installed)
        return self.guard(now, [staging.row_package(run, "f", full)])

    def refused(self, have, plan, why):
        """The plan refused with why, whole, once before has run."""
        ran = []
        end = self.guard(FakeNow(have), plan, lambda: ran.append("before"))
        self.assertEqual(end, (("exit", 1), "", f"omabump: {why}; not installing\n"))
        self.assertEqual(ran, ["before"])

    def test_target_installed_meanwhile_whatever_the_panel_shows(self):
        now = FakeNow({"rpapp": "2.0.0-1"}, {"latest": "2.1.0", "installed": "1.0.0-1", "updateAvailable": True})
        self.assertEqual(self.row_guard(now, "2.0.0-1"), (("already", "2.0.0-1"), "", ""))

    def test_replacement_done_meanwhile(self):
        now = FakeNow({"rpapp": "2.0.0-1"}, installed_name="rpapp-bin", switch=True)
        self.assertEqual(self.row_guard(now, "2.0.0-1"), (("already", "2.0.0-1"), "", ""))

    def test_canonical_older_than_the_target_says_nothing_against_it(self):
        now = FakeNow({"rpapp-bin": "1.0.0-1", "rpapp": "1.5.0-1"}, installed_name="rpapp-bin")
        self.assertEqual(self.row_guard(now, "2.0.0-1"), (None, "", ""))

    def test_canonical_at_the_target_beside_the_one_replaced(self):
        now = FakeNow({"rpapp-bin": "1.0.0-1", "rpapp": "2.0.0-1"}, installed_name="rpapp-bin")
        self.assertEqual(self.row_guard(now, "2.0.0-1"), (("exit", 1), "", (
            "omabump: rpapp is installed now, at 2.0.0-1, which 2.0.0-1 is not newer than; not installing\n")))

    def test_switch_never_older(self):
        now = FakeNow({"rpapp-bin": "2.0.0-2"}, installed_name="rpapp-bin", installed="2.0.0-2", switch=True)
        self.assertEqual(self.row_guard(now, "2.0.0-1"), (("exit", 1), "", (
            "omabump: 2.0.0-1 is older than the installed rpapp-bin 2.0.0-2; not installing\n")))
        self.assertEqual(self.row_guard(now, "2.0.0-2"), (None, "", ""))

    def test_an_update_offered_as_a_replacement_needs_a_newer_one(self):
        now = FakeNow({"rpapp-bin": "2.0.0-2"}, installed_name="rpapp-bin", installed="2.0.0-2")
        self.assertEqual(self.row_guard(now, "2.0.0-2")[2], (
            "omabump: 2.0.0-2 is not newer than the installed rpapp-bin 2.0.0-2; not installing\n"))

    def test_the_rows_own_package_moved_meanwhile(self):
        # Past the target: already installed. Short of it, or gone: refused.
        self.assertEqual(self.row_guard(FakeNow({"rpapp": "2.1.0-1"}), "2.0.0-1"), (("already", "2.1.0-1"), "", ""))
        for have, now in (({"rpapp": "1.5.0-1"}, "rpapp 1.5.0-1"), ({}, "nothing")):
            self.assertEqual(self.row_guard(FakeNow(have), "2.0.0-1"), (("exit", 1), "", (
                f"omabump: rpapp 1.0.0-1 changed to {now} while this run worked; not installing\n")))
        # Newer from the start is no such thing.
        now = FakeNow({"rpapp": "2.1.0-1"}, installed="2.1.0-1")
        self.assertEqual(self.row_guard(now, "2.0.0-1")[0], ("exit", 1))

    COMP = staging.Package("/tmp/comp.pkg.tar.zst", "comp", "2.0-1", installed="1.0-1", companion=True)
    ROW = staging.Package("/tmp/rpapp.pkg.tar.zst", "rpapp", "2.0-1", installed="1.0-1", row=True)

    def test_companion_guard_refuses_when_removed_changed_or_not_newer(self):
        comp, row = self.COMP, self.ROW
        self.assertEqual(self.guard(FakeNow({"comp": "1.0-1"}), [comp]), (None, "", ""))
        self.assertEqual(self.guard(FakeNow({"rpapp": "1.0-1", "comp": "1.0-1"}), [row, comp]), (None, "", ""))
        self.refused({}, [comp], "companion comp 1.0-1 changed to nothing while this run worked")
        # At the target already, beside the row's own package.
        self.refused({"rpapp": "1.0-1", "comp": "2.0-1"}, [row, comp],
                     "companion comp 1.0-1 changed to comp 2.0-1 while this run worked")
        # Past the target, even alone: only the row's own package may be.
        self.refused({"comp": "2.1-1"}, [comp], "companion comp 1.0-1 changed to comp 2.1-1 while this run worked")
        same = dataclasses.replace(comp, version="0.9-1")
        self.refused({"comp": "1.0-1"}, [same], "companion 0.9-1 is not newer than the installed comp 1.0-1")
        self.refused({}, [dataclasses.replace(comp, installed="")],
                     "companion comp has no installed version to upgrade from")

    def test_already_installed_only_with_nothing_of_the_plan_left(self):
        comp, row = self.COMP, self.ROW
        ran = []
        self.assertEqual(self.guard(FakeNow({"comp": "2.0-1"}), [comp], lambda: ran.append(1)),
                         (("already", "2.0-1"), "", ""))
        self.assertEqual(ran, [1])
        # A package to keep does not make it a plan of several.
        self.assertEqual(self.guard(FakeNow({"comp": "2.0-1", "k": "1-1"}), [comp, staging.kept("k", "1-1")])[0],
                         ("already", "2.0-1"))
        # The row's own and its companion: once both are there, at the target or past it.
        for ver in ("2.0-1", "2.1-1"):
            self.assertEqual(self.guard(FakeNow({"rpapp": ver, "comp": ver}), [comp, row])[0], ("already", ver))
        self.refused({"rpapp": "2.0-1", "comp": "1.0-1"}, [row, comp],
                     "rpapp 1.0-1 changed to rpapp 2.0-1 while this run worked")
        # Update all: one of several there already is no reason to skip the others.
        aa, bb = (staging.Package("f", n, "2.0-1", installed="1.0-1") for n in ("aa", "bb"))
        self.refused({"aa": "2.0-1", "bb": "1.0-1"}, [aa, bb], "aa 1.0-1 changed to aa 2.0-1 while this run worked")

    def test_kept_packages_are_judged_first(self):
        # Last in the plan, and the row's own there already: still a refusal.
        for ver, have, why in (("1.0-1", "2.0-1", "comp 1.0-1 changed to comp 2.0-1"),
                               ("1.0-1", None, "comp 1.0-1 changed to nothing"),
                               ("", "2.0-1", "comp 2.0-1 was installed")):
            with self.subTest(ver=ver, have=have):
                self.refused({"rpapp": "2.0-1", **({"comp": have} if have else {})},
                             [self.ROW, staging.kept("comp", ver)], f"companion {why} while this run worked")
        for ver in ("1.0-1", ""):
            have = {"rpapp": "1.0-1", **({"comp": ver} if ver else {})}
            self.assertEqual(self.guard(FakeNow(have), [self.ROW, staging.kept("comp", ver)]), (None, "", ""))

    def test_each_name_is_asked_once(self):
        # Asked twice, one removed in between would pass the version check.
        def names(plan, **kw):
            now = FakeNow({"rpapp-bin": "1.0-1", "rpapp": "1.0-1", "comp": "1.0-1"}, **kw)
            with mock.patch.object(now, "package", side_effect=now.package) as package:
                self.assertEqual(self.guard(now, plan), (None, "", ""))
            return [c.args[0] for c in package.call_args_list]
        self.assertEqual(names([self.ROW, self.COMP]), ["rpapp", "comp"])
        self.assertEqual(names([dataclasses.replace(self.ROW, replaces="rpapp-bin")]), ["rpapp-bin", "rpapp"])

    def test_a_pacman_that_does_not_say_refuses(self):
        for plan in ([self.COMP], [self.ROW, staging.kept("comp", "")]):
            now, ran = FakeNow({"rpapp": "1.0-1"}), []

            def package(name, have=now.package):
                if name == "comp":
                    raise QueryError("cannot tell")
                return have(name)
            now.package = package
            with self.subTest(plan=plan):
                self.assertEqual(self.guard(now, plan, lambda: ran.append("before")),
                                 (("exit", 1), "", "omabump: cannot tell; not installing\n"))
                self.assertEqual(ran, ["before"])

    def test_the_refusals_end_is_asked_once_before_has_run(self):
        now, ran = FakeNow({}), []
        end = ends(staging.guard, types.SimpleNamespace(now=now, io=now.io), [self.COMP],
                   lambda: f"removed {ran}, not installing", lambda: ran.append("copy"))
        self.assertIn("; removed ['copy'], not installing", end[2])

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
