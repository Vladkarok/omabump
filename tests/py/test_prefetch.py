"""The check's feeds read side by side: feeds.feed_request (the first
download a feed makes), Net.prefetch (one curl each, answers kept for the
fetch that asks for them) and Fresh.prefetch (which apps it asks for)."""

import os
import types
import unittest
from unittest import mock

from omabump import apps, check, feeds, procs, repo
from unit_helpers import FakeHere, ServedNet, make_app

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def first_download(app, arch):
    """The arguments of the first fetch feed_version makes, None for none:
    every download fails, so it makes no more than it must (GitHub's API is
    left alone, with no calls to spare)."""
    net = ServedNet(arch=arch, api_left="0 60")
    try:
        feeds.feed_version(app, net)
    except feeds.FeedError:
        pass
    return net.calls[0] if net.calls else None


class FeedRequest(unittest.TestCase):
    def test_the_first_download_of_every_feed(self):
        table = apps.apps_table(os.path.join(ROOT, "apps.json"), os.path.join(ROOT, "no-such-file"), lambda line: None)
        made = [
            make_app(pkg="a", feed={"type": "json", "url": "https://v.example/a.json"}),
            make_app(pkg="b", feed={"type": "regex", "url": "http://v.example/b", "pattern": "(x)"}),
            make_app(pkg="c", feed={"type": "apt-index", "url": {"x86_64": "https://v.example/amd64",
                                                                 "aarch64": "https://v.example/arm64"}}),
            make_app(pkg="d", feed={"type": "latest-yml", "url": {"x86_64": "https://v.example/latest.yml"}}),
            make_app(pkg="e", feed={"type": "aur-rpc", "name": "lib e++"}),
            make_app(pkg="f", feed={"type": "github-release", "repo": "o/f"}),
            make_app(pkg="g", feed={"type": "github-release", "repo": "o/../f"}),
            make_app(pkg="h", feed={"type": "command", "command": "echo 1"}),
            make_app(pkg="i", feed={"type": "nope", "url": "https://v.example/i"}),
            make_app(pkg="j"),
            apps.SELF_APP,
        ]
        self.assertGreater(len(table), 5)
        for app in table + made:
            for arch in ("x86_64", "aarch64"):
                with self.subTest(pkg=app.pkg, arch=arch):
                    want = feeds.feed_request(app, arch)
                    self.assertEqual(" ".join(want) if want is not None else None, first_download(app, arch))

    def test_none_without_a_download(self):
        self.assertIsNone(feeds.feed_request(make_app(pkg="h", feed={"type": "command", "command": "echo 1"}),
                                             "x86_64"))
        self.assertEqual(feeds.feed_request(make_app(pkg="e", feed={"type": "aur-rpc"}), "x86_64"),
                         ["-fsSL", "https://aur.archlinux.org/rpc/v5/info?arg%5B%5D=e"])


class NetPrefetch(unittest.TestCase):
    def setUp(self):
        self.started, self.ran = [], []

        def start(argv, **kw):
            self.started.append((argv, kw))
            return len(self.started)

        def collect(started):
            return [procs.Result(0, f"body {n}".encode(), b"") for n in started]

        def run(argv, **kw):
            self.ran.append((argv, kw))
            return procs.Result(0, b"ran", b"")
        for name, f in (("start", start), ("collect", collect), ("run", run)):
            p = mock.patch.object(procs, name, f)
            p.start()
            self.addCleanup(p.stop)

    def test_each_answer_serves_one_fetch_of_its_arguments(self):
        net = feeds.Net("x86_64")
        net.prefetch([(["-fsSL", "https://v.example/a"], "8M"), (["-fsSL", "https://v.example/a"], "8M"),
                      (["-fsSL", "https://v.example/db"], "16M")])
        self.assertEqual(len(self.started), 3)
        self.assertEqual(net.get("https://v.example/a"), (0, "body 1"))
        self.assertEqual(net.get("https://v.example/a"), (0, "body 2"))
        self.assertEqual(self.ran, [])
        # Used up: the next one downloads again.
        self.assertEqual(net.get("https://v.example/a"), (0, "ran"))
        # Another size limit is another request.
        self.assertEqual(net.fetch(["-fsSL", "https://v.example/db"]).out, b"ran")
        self.assertEqual(net.fetch(["-fsSL", "https://v.example/db"], max_size="16M").out, b"body 3")
        self.assertEqual(len(self.ran), 2)

    def test_the_same_curl_as_fetch(self):
        net = feeds.Net("x86_64")
        net.prefetch([(["-fsSL", "https://v.example/a"], "8M")])
        net.fetch(["-fsSL", "https://v.example/b"])
        (pre, pre_kw), (got, got_kw) = self.started[0], self.ran[0]
        self.assertEqual(pre[:-1], got[:-1])
        self.assertEqual((pre[-1], got[-1]), ("https://v.example/a", "https://v.example/b"))
        self.assertEqual(pre_kw, {k: v for k, v in got_kw.items() if k != "stdout_file"})

    def test_at_most_so_many_at_once(self):
        batches = []
        real = procs.collect

        def collect(started):
            batches.append(len(started))
            return real(started)
        n = feeds.PREFETCH_AT_ONCE + 4
        with mock.patch.object(procs, "collect", collect):
            feeds.Net("x86_64").prefetch([(["-fsSL", f"https://v.example/{i}"], "8M") for i in range(n)])
        self.assertEqual(batches, [feeds.PREFETCH_AT_ONCE, 4])

    def test_a_start_that_fails_stops_the_ones_started(self):
        stopped = []

        def start(argv, **kw):
            if len(self.started) == 2:
                raise procs.Signalled(15)
            self.started.append(argv)
            return len(self.started)
        with mock.patch.object(procs, "start", start), mock.patch.object(procs, "stop", stopped.append):
            with self.assertRaises(procs.Signalled):
                feeds.Net("x86_64").prefetch([(["-fsSL", f"https://v.example/{i}"], "8M") for i in range(4)])
        self.assertEqual(stopped, [[1, 2]])

    def test_a_download_to_a_file_is_never_served(self):
        net = feeds.Net("x86_64")
        net.prefetch([(["-fsSL", "https://v.example/a"], "8M")])
        net.fetch(["-fsSL", "https://v.example/a"], stdout_file=object())
        self.assertEqual(len(self.ran), 1)


class InstalledNow(unittest.TestCase):
    def test_pacman_asked_as_the_version_is_read(self):
        # Whether pacman was mid-transaction is read with the installed
        # version, not when the row's turn comes after the downloads.
        busy = []
        me = types.SimpleNamespace(installed=types.SimpleNamespace(of=lambda app: {"a": ("a", "1")}.get(app.pkg)),
                                   env=types.SimpleNamespace(pacman_busy=lambda: busy.append(1) or True))
        a, b = make_app(pkg="a", source="repo"), make_app(pkg="b", source="repo")
        self.assertEqual(check.Checker.installed_now(me, a), (a, ("a", "1"), False))
        self.assertEqual(busy, [])
        self.assertEqual(check.Checker.installed_now(me, b), (b, None, True))
        self.assertEqual(busy, [1])


class FreshPrefetch(unittest.TestCase):
    def fresh(self, net):
        return check.Fresh(FakeHere(), net, None, None, False, 0)

    def test_installed_apps_that_read_a_feed_and_the_repo_once(self):
        net = ServedNet()
        f = self.fresh(net)
        json = {"type": "json", "url": "https://v.example/x.json"}
        found = [
            (make_app(pkg="ind", source="indicator", feed=json), ("ind", "1")),
            (make_app(pkg="gone", source="indicator", feed={"type": "json", "url": "https://v.example/gone"}), None),
            (make_app(pkg="cmd", source="indicator", feed={"type": "command", "command": "echo 1"}), ("cmd", "1")),
            (make_app(pkg="r1", source="repo", feed={"type": "aur-rpc"}), ("r1", "1")),
            (make_app(pkg="r2", source="repo"), ("r2", "1")),
        ]
        finds = []

        def server_find(db):
            finds.append(1)
            db.server = "https://pkgs.example/x86_64"
            return 0
        with mock.patch.object(repo.Repo, "server_find", server_find):
            f.prefetch(found)
            self.assertEqual(net.prefetched, [
                ("-fsSL https://v.example/x.json", "8M"),
                ("-fsSL https://aur.archlinux.org/rpc/v5/info?arg%5B%5D=r1", "8M"),
                ("-fsSL https://pkgs.example/x86_64/omarchy.db", repo.REPO_DB_MAX),
            ])
            # The row then fetches the database with pacman-conf's answer
            # as prefetch had it, not asking again.
            row = types.SimpleNamespace(latest="", feed_error="", pkg="r2", stale=False)
            f.repo(row, types.SimpleNamespace(vendor=""))
        self.assertEqual(len(finds), 1)
        self.assertEqual(net.calls, ["-fsSL https://pkgs.example/x86_64/omarchy.db"])

    def test_no_repo_row_no_pacman_conf(self):
        net = ServedNet()
        found = [(make_app(pkg="r", source="repo"), ("~/Applications/r.AppImage", "1")),
                 (make_app(pkg="v", source="vendor-pkg", feed={"type": "aur-rpc"}), None)]
        with mock.patch.object(repo.Repo, "server_find", side_effect=AssertionError("pacman-conf asked")):
            self.fresh(net).prefetch(found)
        self.assertEqual(net.prefetched, [])

    def test_no_server_no_database(self):
        net = ServedNet()
        f = self.fresh(net)
        with mock.patch.object(repo.Repo, "server_find", return_value=1):
            f.prefetch([(make_app(pkg="r", source="repo"), ("r", "1"))])
        self.assertEqual(net.prefetched, [])
        self.assertEqual(f.repo_server_rc, 1)
