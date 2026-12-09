"""Recipes read from a blob-less omarchy-pkgs clone (pkgs.Clone): a tree
needs no blob, a blob the clone lacks is a failed read (the clone's git
allows https only, so its lazy fetch from a file:// origin fails, as it
does offline), never a missing file, and once the blob is fetched the
same reads succeed."""

import fcntl
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from omabump import env as envmod
from omabump import pkgs, settings
from omabump.i18n import english

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def tgit(*args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main",
                        "-c", "protocol.file.allow=always"] + list(args),
                       capture_output=True, text=True, stdin=subprocess.DEVNULL, check=True)
    return r.stdout.strip()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class BloblessClone(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        d = self._dir.name
        self.addCleanup(self._dir.cleanup)
        e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        e.update({"HOME": d, "XDG_CONFIG_HOME": os.path.join(d, "config"), "GIT_CONFIG_GLOBAL": "/dev/null",
                  "GIT_CONFIG_NOSYSTEM": "1"})
        patcher = mock.patch.dict(os.environ, e, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        src = os.path.join(d, "src")
        tgit("init", "-q", src)
        write(os.path.join(src, "pkgbuilds/foo/PKGBUILD"), "pkgname=foo\npkgver=1.2.3\npkgrel=1\n")
        write(os.path.join(src, "pkgbuilds/foo/.omarchy/package.json"),
              '{"upstream": {"type": "github"}, "min_release_age": "24h"}\n')
        write(os.path.join(src, "pkgbuilds/bar/PKGBUILD"), "pkgname=bar\npkgver=1\npkgrel=1\n")
        tgit("-C", src, "add", "-A")
        tgit("-C", src, "commit", "-q", "-m", "one")
        bare = os.path.join(d, "pkgs.git")
        tgit("clone", "-q", "--bare", src, bare)
        tgit("-C", bare, "config", "uploadpack.allowFilter", "true")
        self.pkgs_dir = os.path.join(d, "clone")
        tgit("init", "-q", self.pkgs_dir)
        tgit("-C", self.pkgs_dir, "remote", "add", "origin", "file://" + bare)
        tgit("-C", self.pkgs_dir, "fetch", "-q", "--filter=blob:none", "origin", "main")
        self.rev = tgit("-C", self.pkgs_dir, "rev-parse", "FETCH_HEAD")
        e = envmod.Env(plugin_dir=ROOT)
        e.pkgs_dir = self.pkgs_dir
        self.clone = pkgs.Clone(e, settings.Pins())

    def fetch_blobs(self):
        """The blobs fetched as the real clone would, from its (here
        local) origin."""
        for path in ("pkgbuilds/foo/.omarchy/package.json", "pkgbuilds/foo/PKGBUILD"):
            tgit("-C", self.pkgs_dir, "cat-file", "-e", f"{self.rev}:{path}")

    def as_the_real_clone(self):
        """The clone with the blobs the reads need, its origin the real
        one's, which a check's fetch keeps (nothing reaches it: the pinned
        commit is here)."""
        self.fetch_blobs()
        tgit("-C", self.pkgs_dir, "remote", "set-url", "origin", pkgs.PKGS_URL)

    def test_the_tree_needs_no_blob(self):
        self.assertEqual(self.clone.has(self.rev, "foo", "PKGBUILD"), (0, ""))
        self.assertEqual(self.clone.has(self.rev, "foo", ".omarchy/upstream.sh"), (1, ""))
        self.assertEqual(self.clone.has(self.rev, "baz", "PKGBUILD"), (1, ""))

    def test_a_commit_the_clone_cannot_read(self):
        rc, why = self.clone.has("0123456789abcdef0123456789abcdef01234567", "foo", "PKGBUILD")
        self.assertEqual((rc, why), (2, "could not read the omarchy-pkgs tree at 0123456789ab"))

    def test_a_blob_that_cannot_be_fetched_is_a_failed_read(self):
        rc, text, why = self.clone.file(self.rev, "foo", ".omarchy/package.json")
        self.assertEqual((rc, text), (2, ""))
        self.assertTrue(why.startswith(f"could not read pkgbuilds/foo/.omarchy/package.json at {self.rev[:12]}"), why)

    def test_then_the_blocker_fails_the_read_not_no_watch(self):
        key, why = self.clone.blocker(self.rev, "foo")
        self.assertIsNone(key)
        self.assertTrue(why.startswith(f"could not read pkgbuilds/foo/.omarchy/package.json at {self.rev[:12]}"), why)
        age, why = self.clone.release_age(self.rev, "foo")
        self.assertIsNone(age)
        self.assertTrue(why.startswith("could not read pkgbuilds/foo/.omarchy/package.json"), why)

    def test_what_needs_no_blob_still_answers(self):
        self.assertEqual(self.clone.blocker(self.rev, "baz"), ("build.noRecipe", ""))
        self.assertEqual(english(pkgs.recipe_blocker_parts("build.noRecipe", "baz")), "No baz recipe in omarchy-pkgs")
        self.assertEqual(self.clone.blocker(self.rev, "bar"), ("build.noWatch", ""))
        self.assertEqual(english(pkgs.recipe_blocker_parts("build.noWatch", "bar")), "Repo recipe has no upstream watch yet")

    def test_once_the_blob_is_here_it_reads(self):
        self.fetch_blobs()
        self.assertEqual(self.clone.blocker(self.rev, "foo"), ("", ""))
        self.assertEqual(self.clone.release_age(self.rev, "foo"), (86400, ""))
        rc, text, why = self.clone.file(self.rev, "foo", "PKGBUILD")
        self.assertEqual((rc, text.split("\n", 1)[0], why), (0, "pkgname=foo", ""))

    def test_a_check_reads_the_recipes_under_the_clones_lock(self):
        # Build now may fetch into the clone or make it anew once it holds
        # the lock: every git command a check runs on it, the fetch and
        # each recipe read after it, holds the lock, which is free between
        # rows and after them.
        self.as_the_real_clone()
        recipes = pkgs.Recipes(self.clone.env, settings.Pins(base=self.rev), "", self._dir.name)
        lock = self.clone.env.pkgs_lock
        seen = []

        def held():
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return False
            except BlockingIOError:
                return True
            finally:
                os.close(fd)
        real_git = recipes.clone.git

        def git(*args, **kw):
            seen.append((args[0], held()))
            return real_git(*args, **kw)
        recipes.clone.git = git
        now = 1_800_000_000
        self.assertEqual(english(recipes.why_not("foo", "1.2.3", now)), english(pkgs.build_hold(
            self.clone.env, "foo", "1.2.3", 86400, now, self._dir.name)))
        self.assertFalse(held())
        self.assertEqual(english(recipes.why_not("bar", "1", now)), "Repo recipe has no upstream watch yet")
        self.assertFalse(held())
        self.assertEqual(recipes.commit, self.rev)
        self.assertIn("show", [a for a, _ in seen])
        self.assertEqual([a for a, locked in seen if not locked], [])

    def test_a_clone_another_run_locks_between_rows_is_busy(self):
        self.as_the_real_clone()
        recipes = pkgs.Recipes(self.clone.env, settings.Pins(base=self.rev), "", self._dir.name)
        self.assertEqual(english(recipes.why_not("bar", "1", 1_800_000_000)), "Repo recipe has no upstream watch yet")
        other = pkgs.Clone(self.clone.env, settings.Pins(base=self.rev))
        self.assertTrue(other.take_lock())
        self.addCleanup(other.drop_lock)
        self.assertEqual(recipes.why_not("foo", "1.2.3", 1_800_000_000), [])
        self.assertEqual(english(recipes.note_parts), english(pkgs.part("note.pkgsBusy")))
        other.drop_lock()
        # Busy for the rest of the check: Build now reads the recipe itself.
        self.assertEqual(recipes.why_not("bar", "1", 1_800_000_000), [])


if __name__ == "__main__":
    unittest.main()
