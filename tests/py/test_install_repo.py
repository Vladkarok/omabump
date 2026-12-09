"""The repo route's part a run cannot reach on its own: the version guard
the staging asks before sudo and again before pacman (omabump.installed_now's
InstalledNow.guard and why_not, with what pacman has installed faked).
gpg's status lines are read through package_signature, in
test_install_helpers.PackageSignature."""

import contextlib
import io
import unittest

from omabump.installed_now import InstalledNow
from omabump.output import AlreadyInstalled, Output, Stop
from omabump.row import Stored


class FakeNow(InstalledNow):
    """What is installed, answered from a dict, and the panel's row given
    (a status.json row, read as the installer reads it)."""

    def __init__(self, have, panel=None, pkg="rpapp", installed_name="rpapp", installed="1.0.0-1", switch=False):
        super().__init__(None, Output(), pkg, "repo", installed_name, installed, switch)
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


if __name__ == "__main__":
    unittest.main()
