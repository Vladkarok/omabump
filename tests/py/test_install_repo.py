"""The repo route's parts a run cannot reach on its own: the version guard
the staging asks right before it stages (omabump.install.Run.guard_version
and guard_again, with what pacman has installed faked), and gpg's status
lines read per signature (omabump.signature.status_verdict)."""

import contextlib
import io
import types
import unittest

from omabump import install
from omabump.signature import status_verdict


class FakeRun(install.Run):
    """A run whose pacman answers from a dict and whose panel shows the
    row given, with no refresh, sudo or lock of its own."""

    def __init__(self, have, panel=None, **facts):
        super().__init__(types.SimpleNamespace(plugin_dir="/nonexistent"), types.SimpleNamespace(base=""))
        self.have = have
        self.panel = panel or {}
        self.refreshed = False
        self.label, self.source = "Rp App", "repo"
        for k, v in facts.items():
            setattr(self, k, v)

    def installed_package(self, *names):
        for name in names:
            if name in self.have:
                return f"{name} {self.have[name]}"
        return None

    def panel_row(self, field):
        return self.panel.get(field, "")

    def refresh_panel(self):
        self.refreshed = True


def ends(run, fn, *args):
    """(exit code, stdout, stderr) of fn(*args) ending the run; None as the
    code when it returns."""
    out, err = io.StringIO(), io.StringIO()
    code = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            fn(*args)
        except install.Stop as e:
            code = e.code
    return code, out.getvalue(), err.getvalue()


class Guard(unittest.TestCase):
    def test_switch_canonical_installed_meanwhile_at_the_target(self):
        # Asked before the staging: refused, and nothing is staged.
        run = FakeRun({"rpapp-bin": "1.0.0-1", "rpapp": "2.0.0-1"}, pkg="rpapp", installed_name="rpapp-bin",
                      installed="1.0.0-1", switch=True)
        code, out, err = ends(run, run.guard_again, "2.0.0-1", "not installing")
        self.assertEqual(code, 1)
        self.assertEqual(err, "omabump: rpapp is installed now, at 2.0.0-1, which 2.0.0-1 is not newer than; "
                              "not installing\n")
        self.assertFalse(run.refreshed)

    def test_target_installed_meanwhile_as_the_panel_showed(self):
        # Something else installed it, at what the panel showed: done.
        run = FakeRun({"rpapp": "2.0.0-1"}, {"latest": "2.0.0", "installed": "1.0.0-1", "updateAvailable": "true"},
                      pkg="rpapp", installed_name="rpapp", installed="1.0.0-1")
        code, out, err = ends(run, run.guard_again, "2.0.0-1", "not installing")
        self.assertEqual((code, out, err), (0, "Rp App 2.0.0-1 is already installed; nothing to do.\n", ""))
        self.assertTrue(run.refreshed)

    def test_target_installed_meanwhile_short_of_the_panel(self):
        run = FakeRun({"rpapp": "2.0.0-1"}, {"latest": "2.1.0", "installed": "1.0.0-1", "updateAvailable": "true"},
                      pkg="rpapp", installed_name="rpapp", installed="1.0.0-1")
        code, out, err = ends(run, run.guard_again, "2.0.0-1", "not installing")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "omabump: 2.0.0-1 is not newer than the installed rpapp 2.0.0-1; not installing\n")
        self.assertFalse(run.refreshed)

    def test_canonical_older_than_the_target_says_nothing_against_it(self):
        run = FakeRun({"rpapp-bin": "1.0.0-1", "rpapp": "1.5.0-1"}, pkg="rpapp", installed_name="rpapp-bin",
                      installed="1.0.0-1")
        self.assertIsNone(run.guard_version("2.0.0-1"))
        self.assertEqual(ends(run, run.guard_again, "2.0.0-1", "not installing"), (None, "", ""))

    def test_switch_never_older(self):
        run = FakeRun({"rpapp-bin": "2.0.0-2"}, pkg="rpapp", installed_name="rpapp-bin", installed="2.0.0-2",
                      switch=True)
        self.assertEqual(run.guard_version("2.0.0-1"), "2.0.0-1 is older than the installed rpapp-bin 2.0.0-2")
        self.assertIsNone(run.guard_version("2.0.0-2"))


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
