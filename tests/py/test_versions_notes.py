"""omabump.text and omabump.feeds on versions and links: version_ok and its
kin, apt_newest, release_notes_url and the link rule, clean_text and
term_safe (tests/run.sh's version_ok, apt_newest, release notes and
clean_text groups)."""

import unittest

from omabump import feeds, text
from unit_helpers import make_app


class Versions(unittest.TestCase):
    def test_version_ok(self):
        for ok in ("1.2.3", "1.0+git~r1_x", "1" * 64):
            self.assertTrue(text.version_ok(ok), ok)
        for bad in ("2:1.0", ".1", "-1", "..", "1..2", "1" * 65, "1.2 3", "1.2/3", "$(id)", "", None, 1):
            self.assertFalse(text.version_ok(bad), bad)

    def test_full_version_ok(self):
        for ok in ("2:1.0+git~r1_x-1", "1.2.3-1.1"):
            self.assertTrue(text.full_version_ok(ok), ok)
        for bad in ("1.2.3", "a:1.2.3-1", "1:..-1", "1.2 3-1", "1.2-1.1.1", "1.2-x"):
            self.assertFalse(text.full_version_ok(bad), bad)

    def test_upstream_part(self):
        self.assertEqual(text.upstream_part("2:1.2.3-4"), "1.2.3")
        self.assertEqual(text.upstream_part("1.2.3-1"), "1.2.3")
        self.assertEqual(text.upstream_part("1.2.3"), "1.2.3")

    def test_skip_version_ok(self):
        self.assertTrue(text.skip_version_ok("1:2.0-1"))
        self.assertTrue(text.skip_version_ok("1.2-2"))
        self.assertFalse(text.skip_version_ok("1:2.0"))

    def test_deb_version_ok(self):
        for ok in ("1.0", "1:0.5-1", "2.0-3ubuntu1"):
            self.assertTrue(text.deb_version_ok(ok), ok)
        for bad in ("x:1.0", "1.0/x-1", "3.0-a/b"):
            self.assertFalse(text.deb_version_ok(bad), bad)


class AptNewest(unittest.TestCase):
    def test_vercmp_order_exact_name_crlf_stanzas(self):
        index = ("Package: claude-desktop\nVersion: 1.9.0\n\nPackage: claude-desktop-beta\nVersion: 9.9.9\n\n"
                 "Package: claude-desktop\r\nVersion: 1.10.0\r\n\r\nPackage: claude-desktop\nVersion: 1.2.0")
        self.assertEqual(feeds.apt_newest(index, "claude-desktop"), "1.10.0")
        self.assertIsNone(feeds.apt_newest(index, "claude"))

    def test_versions_version_ok_refuses_are_skipped(self):
        index = "Package: app\nVersion: 9.9.9/../x\n\nPackage: app\nVersion: 1.0\n\nPackage: app\nVersion: $(id)"
        self.assertEqual(feeds.apt_newest(index, "app"), "1.0")

    def test_only_the_last_500_matching_stanzas_count(self):
        index = "".join(f"Package: app\nVersion: {i}.0\n\n" for i in range(1, 601))
        self.assertEqual(feeds.apt_newest(index, "app"), "600.0")
        index = "".join(f"Package: app\nVersion: {i}.0\n\n" for i in range(600, 0, -1))
        self.assertEqual(feeds.apt_newest(index, "app"), "500.0")

    def test_a_debian_revision_is_compared_and_cut_a_bad_one_skipped(self):
        index = "Package: app\nVersion: 1.9\n\nPackage: app\nVersion: 2.0-3ubuntu1\n\nPackage: app\nVersion: 3.0-a/b"
        self.assertEqual(feeds.apt_newest(index, "app"), "2.0")

    def test_a_debian_epoch_wins_and_is_cut(self):
        self.assertEqual(feeds.apt_newest("Package: app\nVersion: 2.0-1\n\nPackage: app\nVersion: 1:0.5-1", "app"),
                         "0.5")

    def test_an_upstream_pre_release_is_not_a_revision(self):
        self.assertEqual(feeds.apt_newest("Package: app\nVersion: 1.9\n\nPackage: app\nVersion: 2.0.0-beta1", "app"),
                         "1.9")


GH_APP = {"pkg": "x", "feed": {"type": "github-release", "repo": "o/r.s"}}
BASE = "https://github.com/o/r.s/releases/tag/"


def notes_app(notes):
    return {"pkg": "x", "releaseNotes": notes, "feed": {"type": "github-release", "repo": "o/r"}}


class ReleaseNotes(unittest.TestCase):
    def test_url_encode(self):
        self.assertEqual(text.url_encode("1.0+b~x-y_z@/ %"), "1.0%2Bb~x-y_z%40%2F%20%25")
        self.assertEqual(text.url_encode("é"), "%C3%A9")

    def test_a_github_release_feeds_page_by_its_exact_tag(self):
        self.assertEqual(feeds.release_notes_url(make_app(GH_APP), "1.2", "v1.2"), ("notes", BASE + "v1.2"))
        self.assertEqual(feeds.release_notes_url(make_app(GH_APP), "1.2", "1.2"), ("notes", BASE + "1.2"))
        self.assertEqual(feeds.release_notes_url(make_app(GH_APP), "1.2+3", "v1.2+3"), ("notes", BASE + "v1.2%2B3"))

    def test_no_link_for_a_tag_of_another_version_or_an_odd_one(self):
        for version, tag in (("1.2", "v1.3"), ("1.2", ""), ("1.2", "rust-v1.2"), ("1..2", "v1..2"),
                             ("1.2", "v1.2/../x")):
            self.assertIsNone(feeds.release_notes_url(make_app(GH_APP), version, tag), (version, tag))

    def test_no_link_for_a_repo_that_is_not_one(self):
        for repo in ("o", "../r", "o/r/x", "o/r?x", ".o/r", "o/.r", "o/r#", 5):
            app = {"feed": {"type": "github-release", "repo": repo}}
            self.assertIsNone(feeds.release_notes_url(make_app(app), "1.2", "v1.2"), repo)

    def test_none_for_another_feed_without_release_notes(self):
        self.assertIsNone(feeds.release_notes_url(make_app({"feed": {"type": "json", "url": "https://x.com/v"}}), "1.2", ""))
        self.assertIsNone(feeds.release_notes_url(make_app({"pkg": "x"}), "1.2", ""))

    def test_no_tag_the_last_link_when_it_is_the_versions_release_page(self):
        self.assertEqual(feeds.release_notes_url(make_app(GH_APP), "1.2", "", BASE + "v1.2"), ("notes", BASE + "v1.2"))
        self.assertEqual(feeds.release_notes_url(make_app(GH_APP), "1.2+3", "", BASE + "1.2%2B3"), ("notes", BASE + "1.2%2B3"))

    def test_no_tag_and_not_the_last_link(self):
        for prev in (BASE + "v1.1", "https://github.com/o/other/releases/tag/v1.2", "https://ex.com/r/1.2",
                     BASE + "v1.2/x", BASE + "rust-v1.2", ""):
            self.assertIsNone(feeds.release_notes_url(make_app(GH_APP), "1.2", "", prev), prev)

    def test_a_tag_of_another_version_takes_no_last_link_either(self):
        self.assertIsNone(feeds.release_notes_url(make_app(GH_APP), "1.2", "v1.3", BASE + "v1.2"))

    def test_release_notes_wins_version_filled_in_and_encoded_else_a_changelog(self):
        self.assertEqual(feeds.release_notes_url(make_app(notes_app("https://ex.com/r/{version}?v={version}&x=1")), "1.2+3",
                                                 "v1.2+3"),
                         ("notes", "https://ex.com/r/1.2%2B3?v=1.2%2B3&x=1"))
        self.assertEqual(feeds.release_notes_url(make_app(notes_app("https://ex.com/changelog")), "1.2", ""),
                         ("changelog", "https://ex.com/changelog"))

    def test_release_notes_refused(self):
        self.assertIsNone(feeds.release_notes_url(make_app(notes_app("https://ex.com/a\nhttps://ex.com/{version}")), "1.2", ""))
        self.assertIsNone(feeds.release_notes_url(make_app(notes_app("https://ex.com/changelog")), "", ""))
        self.assertIsNone(feeds.release_notes_url(make_app(notes_app("http://ex.com/{version}")), "1.2", ""))

    def test_release_notes_empty_turns_a_github_release_feeds_link_off(self):
        self.assertIsNone(feeds.release_notes_url(make_app(notes_app("")), "1.2", "v1.2"))

    def test_release_notes_null_is_none(self):
        app = notes_app(None)
        self.assertEqual(feeds.release_notes_url(make_app(app), "1.2", "v1.2"),
                         ("notes", "https://github.com/o/r/releases/tag/v1.2"))
        self.assertEqual(feeds.release_notes_url(make_app(app), "1.2", "", "https://github.com/o/r/releases/tag/v1.2"),
                         ("notes", "https://github.com/o/r/releases/tag/v1.2"))

    def test_notes_url_ok(self):
        for u in ("https://ex.com", "https://ex.com:8443/a?b=1&c=2#d", "https://github.com/o/r/releases/tag/@s/p@1.0",
                  "https://ex.com/%2e", "https://ex.com:1/", "https://ex.com:65535"):
            self.assertTrue(text.notes_url_ok(u), u)
        for u in ("http://ex.com/", "https://localhost/", "https://1.2.3.4/", "https://ex.0x7f/", "https://u@ex.com/",
                  "https://ex.com/a b", "https://ex.com/'", 'https://ex.com/"', "https://ex.com/<x>",
                  "https://ex.com/\\x", "https://ex.com/\n", "https://ex.com/%", "https://ex.com/%25",
                  "https://ex.com/%0a", "https://ex.com/é", "https://ex.com/" + "a" * 500, "", "https://ex.com:0/",
                  "https://ex.com:00", "https://ex.com:65536/", "https://ex.com:99999", None):
            self.assertFalse(text.notes_url_ok(u), u)

    def test_notes_ok_takes_a_template(self):
        self.assertTrue(text.notes_ok("https://ex.com/{version}"))
        self.assertFalse(text.notes_ok("https://ex.com/{ver}"))
        self.assertFalse(text.notes_ok(5))


class CleanText(unittest.TestCase):
    def test_control_characters_dropped_angle_brackets_replaced(self):
        self.assertEqual(text.clean_text("a<b>\x01\nc\x7fd\té"), "a‹b›cdé")

    def test_ampersand_replaced_for_notify_send_markup(self):
        self.assertEqual(text.clean_text("a &amp; b"), "a ＆amp; b")

    def test_term_safe_esc_shown_c0_and_c1_neutralised_utf8_kept(self):
        self.assertEqual(text.term_safe_bytes("a\x1b[31m\x07r\r\tb é ".encode() + b"\xc2\x9b2J\nz"),
                         "a^[[31mr\tb é ?2J\nz".encode())
        self.assertEqual(text.term_safe("a\x1b[2Jb\x9bc"), "a^[[2Jb?c")


if __name__ == "__main__":
    unittest.main()
