"""The repo route's parts a run cannot reach on its own: the version guard
the staging asks right before it stages (omabump.installed_now's
InstalledNow.why_not and check, with what pacman has installed faked), and
gpg's status lines read per signature (omabump.signature.status_verdict)."""

import contextlib
import io
import unittest

from omabump.installed_now import InstalledNow
from omabump.output import AlreadyInstalled, Output, Stop
from omabump.row import Stored
from omabump.signature import status_verdict


class FakeNow(InstalledNow):
    """What is installed, answered from a dict, and the panel's row given
    (a status.json row, read as the installer reads it)."""

    def __init__(self, have, panel=None, pkg="rpapp", installed_name="rpapp", installed="1.0.0-1", switch=False):
        super().__init__(None, Output(), pkg, "repo", installed_name, installed, switch)
        self.have = have
        self.row = Stored.read(panel or {})

    def package(self, *names):
        for name in names:
            if name in self.have:
                return f"{name} {self.have[name]}"
        return None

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
    def test_switch_canonical_installed_meanwhile_at_the_target(self):
        # Asked before the staging: refused, and nothing is staged.
        now = FakeNow({"rpapp-bin": "1.0.0-1", "rpapp": "2.0.0-1"}, installed_name="rpapp-bin", switch=True)
        self.assertEqual(ends(now.check, "2.0.0-1", "not installing"),
                         (("exit", 1), "", "omabump: rpapp is installed now, at 2.0.0-1, which 2.0.0-1 is not newer "
                                           "than; not installing\n"))

    def test_target_installed_meanwhile_as_the_panel_showed(self):
        # Something else installed it, at what the panel showed: done.
        now = FakeNow({"rpapp": "2.0.0-1"}, {"latest": "2.0.0", "installed": "1.0.0-1", "updateAvailable": True})
        self.assertEqual(ends(now.check, "2.0.0-1", "not installing"), (("already", "2.0.0-1"), "", ""))

    def test_target_installed_meanwhile_short_of_the_panel(self):
        now = FakeNow({"rpapp": "2.0.0-1"}, {"latest": "2.1.0", "installed": "1.0.0-1", "updateAvailable": True})
        self.assertEqual(ends(now.check, "2.0.0-1", "not installing"),
                         (("exit", 1), "", "omabump: 2.0.0-1 is not newer than the installed rpapp 2.0.0-1; not "
                                           "installing\n"))

    def test_canonical_older_than_the_target_says_nothing_against_it(self):
        now = FakeNow({"rpapp-bin": "1.0.0-1", "rpapp": "1.5.0-1"}, installed_name="rpapp-bin")
        self.assertIsNone(now.why_not("2.0.0-1"))
        self.assertEqual(ends(now.check, "2.0.0-1", "not installing"), (None, "", ""))

    def test_switch_never_older(self):
        now = FakeNow({"rpapp-bin": "2.0.0-2"}, installed_name="rpapp-bin", installed="2.0.0-2", switch=True)
        self.assertEqual(now.why_not("2.0.0-1"), "2.0.0-1 is older than the installed rpapp-bin 2.0.0-2")
        self.assertIsNone(now.why_not("2.0.0-2"))


FPR = "40DFB630FF42BCFFB047046CF0134EE680CAC571"


def sig(cls="00", trust="TRUST_FULLY 0 pgp", good=True, extra=()):
    lines = ["[GNUPG:] NEWSIG"]
    if good:
        lines.append("[GNUPG:] GOODSIG F0134EE680CAC571 Omarchy <pkgs@omarchy.org>")
        valid = f"[GNUPG:] VALIDSIG {FPR} 2026-09-07 1788804152 0 4 0 22 10"
        lines.append(valid + (f" {cls} {FPR}" if cls is not None else ""))
    lines += list(extra)
    if trust:
        lines.append("[GNUPG:] " + trust)
    return lines


class StatusLines(unittest.TestCase):
    def verdict(self, *sigs):
        return status_verdict("\n".join(line for s in sigs for line in s) + "\n")

    def test_good(self):
        self.assertEqual(self.verdict(sig()), ("good", FPR, "Omarchy <pkgs@omarchy.org>"))
        self.assertEqual(self.verdict(sig(trust="TRUST_ULTIMATE")), ("good", FPR, "Omarchy <pkgs@omarchy.org>"))

    def test_text_signature_class_01(self):
        self.assertEqual(self.verdict(sig("01")), "class 01")

    def test_standalone_class_02(self):
        self.assertEqual(self.verdict(sig("02")), "class 02")

    def test_untrusted(self):
        self.assertEqual(self.verdict(sig(trust="TRUST_UNDEFINED 0 pgp")), "untrusted")
        self.assertEqual(self.verdict(sig(trust="TRUST_MARGINAL 0 pgp")), "untrusted")
        self.assertEqual(self.verdict(sig(trust="")), "untrusted")

    def test_no_class(self):
        self.assertEqual(self.verdict(sig(None)), "noclass")

    def test_none(self):
        self.assertEqual(status_verdict(""), "none")
        self.assertEqual(self.verdict(sig(good=False, trust="")), "none")
        self.assertEqual(status_verdict("gpg: Good signature from x\n[GNUPG:]x GOODSIG\n"), "none")

    def test_bad_anywhere_wins(self):
        for word in ("BADSIG F0134EE680CAC571 x", "ERRSIG F0134EE680CAC571 1 10 00 1788804152 9 -",
                     "EXPSIG F0134EE680CAC571 x", "EXPKEYSIG F0134EE680CAC571 x", "REVKEYSIG F0134EE680CAC571 x"):
            with self.subTest(word=word):
                self.assertEqual(self.verdict(sig(), ["[GNUPG:] NEWSIG", "[GNUPG:] " + word]), "bad")

    def test_each_signature_on_its_own(self):
        # A trust line belongs to its own signature: an untrusted good one
        # before a trusted one of class 01 makes neither good.
        self.assertEqual(self.verdict(sig(trust="TRUST_UNDEFINED 0 pgp"), sig("01")), "untrusted")
        self.assertEqual(self.verdict(sig("01"), sig()), ("good", FPR, "Omarchy <pkgs@omarchy.org>"))
        self.assertEqual(self.verdict(sig("01"), sig(trust="TRUST_UNDEFINED 0 pgp")), "untrusted")

    def test_fingerprint_falls_back_to_the_key_used(self):
        text = "\n".join(["[GNUPG:] NEWSIG", "[GNUPG:] GOODSIG F0134EE680CAC571 Omarchy",
                          f"[GNUPG:] VALIDSIG {FPR} 2026-09-07 1788804152 0 4 0 22 10 00",
                          "[GNUPG:] TRUST_FULLY 0 pgp"])
        self.assertEqual(status_verdict(text), ("good", FPR, "Omarchy"))

    def test_goodsig_without_a_user_id(self):
        text = "\n".join(["[GNUPG:] GOODSIG F0134EE680CAC571", f"[GNUPG:] VALIDSIG {FPR} d t 0 4 0 22 10 00 {FPR}",
                          "[GNUPG:] TRUST_FULLY"])
        self.assertEqual(status_verdict(text), ("good", FPR, ""))


if __name__ == "__main__":
    unittest.main()
