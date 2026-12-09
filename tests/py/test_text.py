"""omabump.text: the rules names, versions and text are held to."""

import unittest

from omabump import text

# The skips a settings write may hold: load_quiet reads no other, and the
# view's skippable says whether K may store the newest version.
SKIP_VERSIONS = [
    ('1.0', True),
    ('1.0.0-beta.1', True),
    ('v1', True),
    ('1.0~rc1', True),
    ('1+2_3', True),
    ("1" * 64, True),
    ("1" * 65, False),
    ('-1', False),
    ('.1', False),
    ('1..2', False),
    ('1:2', False),
    ('1 0', False),
    ('', False),
    ('é1', False),
    ('1é', False),
    ('1:2.0-1', True),
    ('1.2-2', True),
    ('1:2.0', False),
    ('a:1-1', False),
    ('v1 ', False),
]

# The release notes links a view may hold, which the panel opens.
NOTES_URLS = [
    ('https://github.com/o/r/releases/tag/v1.2%2B3', True),
    ('https://lmstudio.ai/changelog/lmstudio/lmstudio-v0.4.30', True),
    ('https://ex.com', True),
    ('https://ex.com:8443/a?b=1&c=2#d', True),
    ('https://github.com/o/r/releases/tag/@scope/pkg@1.0', True),
    ('https://ex.com/%2e', True),
    ('https://a-b.ex.co/~x/(y)!*,;=:@', True),
    ('https://ex.com:1/', True),
    ('https://ex.com:65535', True),
    ('https://ex.com/' + "a" * 497, True),
    ('http://ex.com/', False),
    ('https://localhost/', False),
    ('https://1.2.3.4/', False),
    ('https://ex.0x7f/', False),
    ('https://ex.123/', False),
    ('https://u@ex.com/', False),
    ('https://-ex.com/', False),
    ('https://ex-.com/', False),
    ('https://ex.com./', False),
    ('https://ex.com/a b', False),
    ('https://ex.com\t/', False),
    ('https://ex.com/"x', False),
    ("https://ex.com/'x", False),
    ('https://ex.com/<x>', False),
    ('https://ex.com/\\x', False),
    ('https://ex.com/\n', False),
    ('https://ex.com/%', False),
    ('https://ex.com/%zz', False),
    ('https://ex.com/%25', False),
    ('https://ex.com/%0a', False),
    ('https://ex.com/%1F', False),
    ('https://ex.com/%7f', False),
    ('https://ex.com/%5c', False),
    ('https://ex.com/é', False),
    ('javascript:alert(1)', False),
    ('file:///etc/passwd', False),
    ('https://ex.com/' + "a" * 498, False),
    ('', False),
    (None, False),
    (5, False),
    ('https://ex.com:0/', False),
    ('https://ex.com:00', False),
    ('https://ex.com:65536/', False),
    ('https://ex.com:99999', False),
]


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
        for version, ok in SKIP_VERSIONS:
            with self.subTest(version=version):
                self.assertIs(text.skip_version_ok(version), ok)

    def test_notes_url_ok(self):
        for url, ok in NOTES_URLS:
            with self.subTest(url=url):
                self.assertIs(text.notes_url_ok(url), ok)

    def test_upstream_part(self):
        self.assertEqual(text.upstream_part("1:2.3-4"), "2.3")
        self.assertEqual(text.upstream_part("2.3"), "2.3")


class Text(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(text.clean_text("a\x1b[31m<b>&\x7f\n"), "a[31m‹b›＆")

    def test_upper_first(self):
        self.assertEqual(text.upper_first("pinned to 1"), "Pinned to 1")
        self.assertEqual(text.upper_first(""), "")
