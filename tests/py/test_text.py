"""omabump.text: the names, versions and text rules of omabump-common."""

import unittest

from omabump import text


class Names(unittest.TestCase):
    def test_pkg_names(self):
        for ok in ("claude-desktop", "z-code-bin", "lib32-x", "a+b", "@x"):
            self.assertTrue(text.pkg_name_ok(ok), ok)
        for bad in ("", "Claude", "-x", ".x", "a b", "a/b", 5):
            self.assertFalse(text.pkg_name_ok(bad), bad)

    def test_home_paths(self):
        self.assertTrue(text.home_path_ok("~/.local/share/t3code/T3-Code.AppImage"))
        for bad in ("~/", "/etc/passwd", "~/../x", "~/a/../b", "~/a b"):
            self.assertFalse(text.home_path_ok(bad), bad)


class Versions(unittest.TestCase):
    def test_version_ok(self):
        self.assertTrue(text.version_ok("1.2.3"))
        for bad in ("", ".1", "1..2", "1-2", "1:2", "x" * 65):
            self.assertFalse(text.version_ok(bad), bad)

    def test_full_version_ok(self):
        for ok in ("1.0-1", "2:1.0-1.1"):
            self.assertTrue(text.full_version_ok(ok), ok)
        for bad in ("1.0", "a:1.0-1", "1.0-x", "1234567890:1-1"):
            self.assertFalse(text.full_version_ok(bad), bad)

    def test_skip_version_ok(self):
        self.assertTrue(text.skip_version_ok("1.0.0-beta.1"))
        self.assertTrue(text.skip_version_ok("1:2.0-1"))
        self.assertFalse(text.skip_version_ok("1 0"))

    def test_upstream_part(self):
        self.assertEqual(text.upstream_part("1:2.3-4"), "2.3")
        self.assertEqual(text.upstream_part("2.3"), "2.3")


class Text(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(text.clean_text("a\x1b[31m<b>&\x7f\n"), "a[31m‹b›＆")

    def test_bash_read(self):
        self.assertEqual(text.bash_read("  mise  ct-tool 1.0 extra \nnext", 3), ["mise", "ct-tool", "1.0 extra"])
        self.assertEqual(text.bash_read("one", 3), ["one", "", ""])

    def test_upper_first(self):
        self.assertEqual(text.upper_first("pinned to 1"), "Pinned to 1")
        self.assertEqual(text.upper_first(""), "")
