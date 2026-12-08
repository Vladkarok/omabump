"""The recipe release-age hold: a recipe's min_release_age read from the
omarchy-pkgs clone (pkgs.Clone.release_age, with real git), the first
sighting of a version (pkgs.seen_since) and the window Build now waits
for (pkgs.build_hold). tests/run.sh's recipe release-age hold group and
build_hold_clause, and tests/check.sh's release age in a blob-less
clone."""

import json
import os
import shutil
import types
import unittest
from unittest import mock

from omabump import env as envmod, pkgs, settings
from unit_helpers import Scratch, git_env, tgit, tz

NOW = 1767225600  # 2026-01-01 00:00 UTC


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class ReleaseAge(Scratch):
    """A clone holding one recipe per value of min_release_age."""

    AGES = {"hours": '{"min_release_age": "24h"}', "minutes": '{"min_release_age": "090m"}',
            "days": '{"min_release_age": "2d"}', "secs": '{"min_release_age": 3600}', "suffix-s": '{"min_release_age": "45s"}',
            "none": '{"upstream": {}}', "refused": '{"min_release_age": "24hh"}', "negative": '{"min_release_age": -5}',
            "float": '{"min_release_age": 1.5}', "not-json": "{", "zero": '{"min_release_age": "0"}'}

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, git_env(self.dir), clear=True)
        p.start()
        self.addCleanup(p.stop)
        d = self.path("pkgs")
        tgit("init", "-q", d)
        for pkg, meta in self.AGES.items():
            self.put(f"pkgs/pkgbuilds/{pkg}/.omarchy/package.json", meta)
            self.put(f"pkgs/pkgbuilds/{pkg}/PKGBUILD", f"pkgname={pkg}\n")
        self.put("pkgs/pkgbuilds/bare/PKGBUILD", "pkgname=bare\n")
        tgit("-C", d, "add", "-A")
        tgit("-C", d, "commit", "-q", "-m", "one")
        self.rev = tgit("-C", d, "rev-parse", "HEAD")
        e = envmod.Env(plugin_dir="/nonexistent")
        e.pkgs_dir = d
        self.clone = pkgs.Clone(e, settings.Pins())

    def age(self, pkg, rev=None):
        return self.clone.release_age(rev or self.rev, pkg)

    def test_the_windows_units(self):
        self.assertEqual(self.age("hours"), (86400, ""))
        self.assertEqual(self.age("minutes"), (5400, ""))
        self.assertEqual(self.age("days"), (172800, ""))
        self.assertEqual(self.age("secs"), (3600, ""))
        self.assertEqual(self.age("suffix-s"), (45, ""))
        self.assertEqual(self.age("zero"), (0, ""))

    def test_none(self):
        self.assertEqual(self.age("none"), (0, ""))

    def test_no_package_json(self):
        self.assertEqual(self.age("bare"), (0, ""))

    def test_a_value_sync_upstream_refuses_is_none(self):
        for pkg in ("refused", "negative", "float", "not-json"):
            self.assertEqual(self.age(pkg), (0, ""), pkg)

    def test_a_commit_the_clone_cannot_read_fails(self):
        age, why = self.age("hours", "0123456789abcdef0123456789abcdef01234567")
        self.assertIsNone(age)
        self.assertEqual(why, "could not read the omarchy-pkgs tree at 0123456789ab")


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class BlobLess(Scratch):
    """A blob-less clone of a local repository, as the check keeps
    omarchy-pkgs: the clone's git allows https only, so a blob it lacks is
    a fetch that fails, as it does offline."""

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, git_env(self.dir), clear=True)
        p.start()
        self.addCleanup(p.stop)
        src, bare, d = self.path("src"), self.path("pkgs.git"), self.path("pkgs")
        tgit("init", "-q", src)
        self.put("src/pkgbuilds/foo/.omarchy/package.json", '{"upstream": {"type": "github"}, "min_release_age": "24h"}')
        self.put("src/pkgbuilds/foo/PKGBUILD", "pkgname=foo\n")
        tgit("-C", src, "add", "-A")
        tgit("-C", src, "commit", "-q", "-m", "one")
        tgit("clone", "-q", "--bare", src, bare)
        tgit("-C", bare, "config", "uploadpack.allowFilter", "true")
        tgit("init", "-q", d)
        tgit("-C", d, "remote", "add", "origin", f"file://{bare}")
        tgit("-C", d, "fetch", "-q", "--filter=blob:none", "origin", "main")
        self.rev = tgit("-C", d, "rev-parse", "FETCH_HEAD")
        self.pkgs_dir = d
        e = envmod.Env(plugin_dir="/nonexistent")
        e.pkgs_dir = d
        self.clone = pkgs.Clone(e, settings.Pins())

    def test_a_blob_that_cannot_be_fetched_is_a_failed_read_not_no_window(self):
        age, why = self.clone.release_age(self.rev, "foo")
        self.assertIsNone(age)
        self.assertTrue(why.startswith(f"could not read pkgbuilds/foo/.omarchy/package.json at {self.rev[:12]}"), why)

    def test_once_the_blob_is_here_its_window(self):
        tgit("-C", self.pkgs_dir, "cat-file", "-e", f"{self.rev}:pkgbuilds/foo/.omarchy/package.json")
        self.assertEqual(self.clone.release_age(self.rev, "foo"), (86400, ""))


class Hold(Scratch):
    def setUp(self):
        super().setUp()
        self.env = types.SimpleNamespace(seen_file=self.path("state", "seen.json"), state_dir=self.path("state"))
        os.makedirs(self.env.state_dir)

    def test_seen_since(self):
        self.assertEqual(pkgs.seen_since(self.env, "app", "1.1", 1000, None), 1000, "a new version is seen now")
        self.assertEqual(pkgs.seen_since(self.env, "app", "1.1", 5000, None), 1000, "the same keeps its first sighting")
        self.assertEqual(pkgs.seen_since(self.env, "other", "1.1", 5000, None), 5000, "another row is separate")
        self.assertEqual(pkgs.seen_since(self.env, "app", "1.2", 6000, None), 6000, "a newer version starts over")
        with open(self.env.seen_file) as f:
            self.assertEqual(json.load(f), {"app": {"version": "1.2", "at": 6000},
                                            "other": {"version": "1.1", "at": 5000}})

    def test_seen_since_on_a_file_it_cannot_take(self):
        for text in ("not json", "[1]", '{"app": {"version": "1.1", "at": "x"}}'):
            with open(self.env.seen_file, "w") as f:
                f.write(text)
            self.assertEqual(pkgs.seen_since(self.env, "app", "1.1", 7000, None), 7000, text)

    def hold(self, age, seen_ago):
        with open(self.env.seen_file, "w") as f:
            json.dump({"r-app": {"version": "1.2", "at": NOW - seen_ago}}, f)
        with tz("UTC"):
            return pkgs.build_hold(self.env, "r-app", "1.2", age, NOW, None)

    def test_the_recipe_holds_the_release_until_when_build_now_waits(self):
        self.assertEqual(self.hold(86400, 0), ("omarchy-pkgs holds new releases for 24 h, Build now from Jan 2 00:00",
                                               [{"key": "build.hold", "args": ["24", {"date": NOW + 86400}]}]))

    def test_counted_from_when_a_check_first_saw_it(self):
        self.assertEqual(self.hold(5400, 1800)[0], "omarchy-pkgs holds new releases for 2 h, Build now from Jan 1 01:00")

    def test_a_window_that_has_passed_nothing(self):
        self.assertEqual(self.hold(86400, 86400), ("", []))

    def test_no_window_nothing(self):
        self.assertEqual(self.hold(0, 0), ("", []))
        os.unlink(self.env.seen_file)
        self.assertEqual(pkgs.build_hold(self.env, "r-app", "1.2", 0, NOW, None), ("", []))
        self.assertFalse(os.path.exists(self.env.seen_file), "no window records no sighting")


if __name__ == "__main__":
    unittest.main()
