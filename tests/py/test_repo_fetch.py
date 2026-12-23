"""omabump.repo_fetch, how Update, Update all and Rollback get a signed
package, and what route_repo selects for it: on test_batch_and_rollback's
World, with real archives and a server that has what a test put there."""

import dataclasses
import os
import unittest
from unittest import mock

from omabump import install, repo_fetch, route_repo, staging
from test_batch_and_rollback import SERVER, World
from unit_helpers import Scratch, make_app


def would(lines):
    return [ln for ln in lines if ln.startswith("Would ")]


class Fetch(Scratch):
    def world(self, **kw):
        """A World and foo 2.1-1 on its server, wanted over 2.0-1."""
        w = World(self, **kw)
        w.run.req.rollback = False
        return w, self.on_server(w, "foo", "2.1-1")

    def on_server(self, w, name, version, **kw):
        it = w.recorded(name, version)
        return repo_fetch.on_server(w.run, staging.Package("", name, version, installed="2.0-1", **kw), SERVER, it.file,
                                    it.sha256)

    def fetch(self, w, wanted):
        """What fetch returned or its exit code, and how often it said a bad
        download went."""
        removed = []
        return w.go(call=lambda: repo_fetch.fetch(w.run, wanted, lambda: removed.append(1))), len(removed)

    def cache(self, w):
        return sorted(os.listdir(w.env.cache_dir + "/packages"))

    def test_a_good_package(self):
        w, wanted = self.world()
        self.assertEqual(self.fetch(w, wanted), (None, 0), w.err)
        self.assertEqual(w.commands, [f"get {wanted.url}", f"get {wanted.url}.sig"])
        self.assertEqual(w.out, ["sha256 matches.", "Signature: good, by Omarchy"])
        self.assertEqual(self.cache(w), sorted(os.path.basename(f) for f in wanted.files))

    def test_an_earlier_runs_download_is_used_and_its_signature_fetched_anew(self):
        w, wanted = self.world()
        self.fetch(w, wanted)
        w.commands.clear()
        self.assertEqual(self.fetch(w, wanted), (None, 0), w.err)
        self.assertEqual(w.commands, [f"get {wanted.url}.sig"])

    def test_a_bad_digest(self):
        w, wanted = self.world()
        got = wanted.package.digest
        wanted = dataclasses.replace(wanted, package=dataclasses.replace(wanted.package, digest="0" * 64))
        w.signed = lambda *_: self.fail("the signature asked of a file of another digest")
        self.assertEqual(self.fetch(w, wanted), (1, 1))
        self.assertEqual(w.err, [f"omabump: sha256 of the download is {got}, Omarchy's repo database lists {'0' * 64}; "
                                 "removed the file, not installing"])
        self.assertEqual(self.cache(w), [])

    def test_a_bad_signature(self):
        w, wanted = self.world()
        w.signed = lambda *_: False
        self.assertEqual(self.fetch(w, wanted), (1, 1))
        self.assertEqual(w.err, [f"omabump: the signature of {wanted.package.file_name} did not verify (gpg says no). "
                                 "Removed the download, not installing"])
        self.assertEqual(self.cache(w), [])

    def test_a_file_or_signature_the_server_does_not_have(self):
        for ext, left in (("", 0), (".sig", 1)):
            with self.subTest(ext=ext):
                w, wanted = self.world() if not os.path.isdir(self.path("staging")) else (w, wanted)
                w.err.clear()
                gone = {k: v for k, v in w.served.items() if k != wanted.package.file_name + ext}
                with mock.patch.object(w, "served", gone):
                    self.assertEqual(self.fetch(w, wanted), (1, 0))
                self.assertEqual(w.err, [f"omabump: could not download {wanted.url}{ext}"])
                # A package whose signature did not come stays for a retry.
                self.assertEqual(len(self.cache(w)), left)

    # --- pacman's cache

    def test_a_cached_package_is_verified_as_it_is_announced(self):
        for prepare in (False, True):
            with self.subTest(prepare=prepare):
                w = World(self, prepare=prepare) if not os.path.isdir(self.path("staging")) else w
                w.run.req.prepare = prepare
                w.out.clear()
                it = w.items[0]
                wanted = repo_fetch.Wanted(staging.Package(it.path, "foo", "1.0-1", sig=it.sig, installed="2.0-1",
                                                           change=staging.DOWNGRADE))
                [got] = w.go(call=lambda: repo_fetch.announce(w.run, [wanted]))
                with open(it.sig, encoding="utf-8") as f:
                    self.assertEqual((got.package.algo, got.package.digest), ("sha256", f.read()))
                self.assertEqual(w.out, [f"Package: {it.path} (pacman's cache)", "Signature: good, by Omarchy"])
        w.signed = lambda *_: False
        self.assertEqual(w.go(call=lambda: repo_fetch.announce(w.run, [wanted])), 1)
        # Pacman's file: never removed.
        self.assertTrue(os.path.isfile(it.path) and os.path.isfile(it.sig))
        self.assertEqual(w.commands, [])

    def test_a_bad_cached_package_ends_a_rollback_before_any_download(self):
        w = World(self, companion=True)
        w.items[0] = w.recorded("foo", "1.0-1")
        w.signed = lambda *_: False
        w.refused(f"the signature of {w.items[1].path} did not verify", sudo=False)
        self.assertFalse([c for c in w.commands if c.startswith("get")])

    # --- --prepare

    def test_prepare_says_the_steps_a_real_run_takes(self):
        w, wanted = self.world()
        real, does = [], repo_fetch._does
        with mock.patch.object(repo_fetch, "_does", lambda run, line: real.append(line) or does(run, line)):
            self.fetch(w, wanted)
        w.commands.clear()
        w.out.clear()
        w.run.req.prepare = True
        w.signed = lambda *_: self.fail("gpg asked under --prepare")
        self.assertEqual(self.fetch(w, wanted), (None, 0))
        self.assertEqual(w.out, real)
        self.assertEqual(w.commands, [])
        (file, sig), sha = wanted.files, wanted.package.digest
        self.assertEqual(real, [
            f"Would download: {wanted.url} to {file}, and its signature {wanted.url}.sig to {sig}",
            f"Would check: sha256sum of {file} is {sha}",
            f"Would check: gpg --verify {sig} {file} (pacman's keyring) finds a good signature by a key pacman trusts"])

    def test_prepare_of_a_plan_names_how_each_version_must_stand(self):
        w, _ = self.world(prepare=True)
        for change, than in ((staging.UPGRADE, "newer than"), (staging.SWITCH, "not older than"),
                             (staging.DOWNGRADE, "older than")):
            with self.subTest(change=change):
                w.out.clear()
                wanted = self.on_server(w, "foo", "2.1-1", change=change, replaces="foo-bin")
                self.assertIsNone(w.go(call=lambda: repo_fetch.would_install(w.run, [wanted])))
                self.assertIn(f"Would check: pacman -Qp {wanted.package.file} is foo 2.1-1, {than} the installed 2.0-1",
                              w.out)
                self.assertIn("Would check: foo or foo-bin declares a conflict with the other, and show their install "
                              "scripts", w.out)
        self.assertEqual(w.commands, [])


class Selection(Scratch):
    """What Update and Update all select, the same for the same app."""

    def world(self, *, foo="2.1-1", cli="2.1-1", prepare=False):
        w = World(self, prepare=prepare, companion=True)
        w.run.req = install.Request(pkg="foo", pkgs=["foo"], prepare=prepare)
        w.run.now.replaces_other = False
        db = {}
        for name, version in (("foo", foo), ("foo-cli", cli)):
            if version:
                it = w.recorded(name, version)
                db[name] = (version, it.file, it.sha256)
        w.run.repo.load.return_value = True
        w.run.repo.lookup = db.get
        return w

    def test_update_of_a_companion_alone(self):
        w = self.world(foo="2.0-1")
        self.assertEqual(w.go(call=lambda: route_repo.install(w.run)), "2.0-1", w.err)
        self.assertEqual(w.installed, {"foo": "2.0-1", "foo-cli": "2.1-1"})
        self.assertIn("foo 2.0-1 is already current; updating pending companion(s).", w.out)
        self.assertEqual(os.listdir(w.env.state_dir + "/rollback"), ["foo-cli.json"])

    def test_update_of_both_in_one_transaction(self):
        w = self.world()
        self.assertEqual(w.go(call=lambda: route_repo.install(w.run)), "2.1-1", w.err)
        self.assertEqual([c for c in w.commands if c.startswith("pacman")],
                         ["pacman -U foo-2.1-1-x86_64.pkg.tar.zst foo-cli-2.1-1-x86_64.pkg.tar.zst"])

    def test_a_companion_the_repo_lacks(self):
        why = "Omarchy's repo has no foo-cli package, which updates with foo"
        w = self.world(cli=None)
        self.assertEqual(w.go(call=lambda: route_repo.install(w.run)), 1)
        self.assertEqual(w.err, [f"omabump: {why}"])
        w.err.clear()
        outcome = {}
        self.assertEqual(w.go(call=lambda: route_repo.install_batch(w.run, [(w.app, "2.0-1")], outcome)), [])
        self.assertEqual((w.err, outcome), ([f"omabump: {why}; not updating Foo"], {"foo": "failed"}))
        self.assertEqual(w.commands, [])

    def test_prepare_says_the_same_for_update_and_update_all(self):
        w = self.world(prepare=True)
        self.assertEqual(w.go(call=lambda: route_repo.install(w.run)), 0, w.err)
        update = would(w.out)
        self.assertEqual(w.out[-1], "Prepared: stopping before the download.")
        w.out.clear()
        outcome = {}
        self.assertEqual(w.go(call=lambda: route_repo.install_batch(w.run, [(w.app, "2.0-1")], outcome)),
                         [("foo", "2.1-1"), ("foo-cli", "2.1-1")])
        self.assertEqual(would(w.out), update)
        self.assertEqual((outcome, w.commands), ({"foo": "current"}, []))

    def test_a_companion_with_a_row_in_the_run_is_that_rows_own(self):
        w = self.world(prepare=True)
        cli = make_app({"pkg": "foo-cli", "label": "Foo CLI", "source": "repo", "companions": ["foo"]})
        for specs in ([w.app], [w.app, cli], [cli, w.app]):
            with self.subTest(specs=[a.pkg for a in specs]), \
                 mock.patch.object(repo_fetch, "would_install") as said:
                w.go(call=lambda: route_repo.install_batch(w.run, [(a, "2.0-1") for a in specs]))
                plan = [w.package for w in said.call_args.args[1]]
                self.assertEqual([p.name for p in plan if p.companion], ["foo-cli"] if specs == [w.app] else [])
                self.assertEqual(len(plan), 2)


if __name__ == "__main__":
    unittest.main()
