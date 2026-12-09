"""omabump.feeds and omabump.repo: version feeds, release notes links and
the repo database, without the network (a fake Net)."""

import unittest

from omabump import feeds, repo
from unit_helpers import ServedNet, make_app


class FakeNet:
    def __init__(self, pages, arch="x86_64"):
        self.pages = pages
        self.arch = arch

    def get(self, url):
        if url in self.pages:
            return 0, self.pages[url]
        return 22, ""


class Feeds(unittest.TestCase):
    def test_json_feed(self):
        net = FakeNet({"https://v.example/x.json": '{"version": "1.2.3"}'})
        app = {"pkg": "x", "feed": {"type": "json", "url": "https://v.example/x.json"}}
        self.assertEqual(feeds.feed_version(make_app(app), net), "1.2.3")

    def test_per_arch_url(self):
        net = FakeNet({"https://v.example/arm.json": '{"v": "2.0"}'}, arch="aarch64")
        app = {"pkg": "x", "feed": {"type": "json", "path": ".v",
                                    "url": {"x86_64": "https://v.example/x.json", "aarch64": "https://v.example/arm.json"}}}
        self.assertEqual(feeds.feed_version(make_app(app), net), "2.0")

    def test_failed_fetch(self):
        app = {"pkg": "x", "feed": {"type": "json", "url": "https://v.example/x.json"}}
        with self.assertRaisesRegex(feeds.FeedError, r"could not fetch https://v.example/x.json \(curl exit 22\)"):
            feeds.feed_version(make_app(app), FakeNet({}))

    def test_http_is_refused(self):
        app = {"pkg": "x", "feed": {"type": "json", "url": "http://v.example/x.json"}}
        with self.assertRaisesRegex(feeds.FeedError, "no https feed url for x86_64"):
            feeds.feed_version(make_app(app), FakeNet({}))

    def test_odd_version(self):
        net = FakeNet({"https://v.example/x.json": '{"version": "1.2 beta"}'})
        app = {"pkg": "x", "feed": {"type": "json", "url": "https://v.example/x.json"}}
        with self.assertRaises(feeds.FeedError):
            feeds.feed_version(make_app(app), net)

    def test_latest_yml(self):
        net = FakeNet({"https://v.example/latest.yml": "files:\r\nversion: 0.9.1\r\n"})
        app = {"pkg": "x", "feed": {"type": "latest-yml", "url": "https://v.example/latest.yml"}}
        self.assertEqual(feeds.feed_version(make_app(app), net), "0.9.1")

    def test_aur_name_is_encoded_in_the_query(self):
        # AUR names may hold + (libsigc++), which a query string reads as
        # a blank.
        net = ServedNet({"https://aur.archlinux.org/rpc/v5/info?arg%5B%5D=libsigc%2B%2B":
                         '{"resultcount": 1, "results": [{"Name": "libsigc++", "Version": "3.6.0-2"}]}'})
        app = {"pkg": "libsigc++", "feed": {"type": "aur-rpc"}}
        self.assertEqual(feeds.feed_version(make_app(app), net), "3.6.0")

    def test_github_release_repo_must_be_owner_slash_name(self):
        # As the release notes link takes it: nothing else reaches a URL.
        for given in ("../evil", "o/r/../../x", "o/r?x=1", "o", ".o/r", "o/r\nx"):
            net = ServedNet(api_left="60 60")
            app = {"pkg": "x", "feed": {"type": "github-release", "repo": given}}
            with self.assertRaisesRegex(feeds.FeedError, "is not a GitHub owner/name"):
                feeds.feed_version(make_app(app), net)
            self.assertEqual(net.calls, [], given)
        net = ServedNet({"https://github.com/o/r.js/releases/latest": "302 https://github.com/o/r.js/releases/tag/v1.2"})
        app = {"pkg": "x", "feed": {"type": "github-release", "repo": "o/r.js"}}
        self.assertEqual(feeds.feed_version(make_app(app), net), "1.2")

    def test_apt_index(self):
        index = "Package: x\nVersion: 1.0-1\n\nPackage: x\nVersion: 1:1.2~rc1-3\n\nPackage: y\nVersion: 9\n"
        self.assertEqual(feeds.apt_newest(index, "x"), "1.2~rc1")
        self.assertIsNone(feeds.apt_newest(index, "z"))

    def test_regex_first(self):
        self.assertEqual(feeds.regex_first(r"v([0-9.]+)", "a v1.2 b"), "1.2")
        self.assertEqual(feeds.regex_first(r"v([0-9.]+)", "none"), "")
        self.assertIsNone(feeds.regex_first(r"(", "x"))
        self.assertIsNone(feeds.regex_first(r"v1", "v1"))


class Notes(unittest.TestCase):
    def test_template(self):
        app = {"releaseNotes": "https://x.example/notes/{version}"}
        self.assertEqual(feeds.release_notes_url(make_app(app), "1.2+b"), ("notes", "https://x.example/notes/1.2%2Bb"))

    def test_changelog(self):
        app = {"releaseNotes": "https://x.example/changelog"}
        self.assertEqual(feeds.release_notes_url(make_app(app), "1.2"), ("changelog", "https://x.example/changelog"))

    def test_github_tag(self):
        app = {"feed": {"type": "github-release", "repo": "o/r"}}
        self.assertEqual(feeds.release_notes_url(make_app(app), "1.2", "v1.2"),
                         ("notes", "https://github.com/o/r/releases/tag/v1.2"))

    def test_not_https(self):
        self.assertIsNone(feeds.release_notes_url(make_app({"releaseNotes": "http://x.example/{version}"}), "1.2"))


SUM = "0" * 64


def desc(name, version, file=None, extra=""):
    file = file or f"{name}-{version}-x86_64.pkg.tar.zst"
    return (f"%FILENAME%\n{file}\n\n%NAME%\n{name}\n\n{extra}%VERSION%\n{version}\n\n%SHA256SUM%\n{SUM}\n\n"
            "%CSIZE%\n100\n\n")


class Database(unittest.TestCase):
    def test_entries(self):
        text = desc("a", "1.0-1") + desc("b", "2:1.0-1") + desc("c", "1.0-1", "../c.pkg.tar.zst") \
            + desc("d", "1.0-1", extra="%NAME%\nd-other\n\n") + desc("e", "1.0-1", "e-1.0-1-aarch64.pkg.tar.zst")
        got = [e[:2] for e in repo.db_entries(text, "x86_64")]
        self.assertEqual(got, [("a", "1.0-1"), ("b", "2:1.0-1")])
