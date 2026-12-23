"""Unit tests for v0.8.0 features: Update all (--all), Rollback (--rollback),
and cursor-bin in apps.json."""

import contextlib
import io
import json
import os
import shutil
import signal
import tarfile
import types
import unittest
from unittest import mock

from omabump import (apps, env, install, local, pkgcache, privileged, procs, repo_fetch, rollback, route_repo, row,
                     settings, staging, view)
from omabump.installed_now import QueryError
from omabump.output import AlreadyInstalled, Declined, Stop
from omabump.settings import Pins, Settings
from unit_helpers import ROOT, FakeHere, Given, Scratch, make_app, signals_armed

# Foreground commands a Ctrl-C reached that end on their own with 130, as
# pacman does: the terminal's, sent to the run too, and one only they got.
CAUGHT = "trap 'exit 130' INT; kill -INT $PPID; kill -INT $$; exit 0"
CAUGHT_ALONE = "exit 130"
# One that finishes in spite of it.
FINISHED = "trap '' INT; kill -INT $PPID; exit 0"


class ParsePkgFilename(unittest.TestCase):
    def test_parses_hyphenated_epoch_and_any(self):
        self.assertEqual(
            rollback.parse_pkg_filename("opencode-desktop-2.5.1-1-x86_64.pkg.tar.zst"),
            ("opencode-desktop", "2.5.1-1", "x86_64"),
        )
        self.assertEqual(
            rollback.parse_pkg_filename("cursor-cli-1:2026.12.10-1-any.pkg.tar.xz"),
            ("cursor-cli", "1:2026.12.10-1", "any"),
        )
        self.assertEqual(
            rollback.parse_pkg_filename("claude-code-2.1.345-1-aarch64.pkg.tar"),
            ("claude-code", "2.1.345-1", "aarch64"),
        )

    def test_rejects_sig_paths_and_malformed(self):
        for bad in (
            "claude-code-2.1.345-1-x86_64.pkg.tar.zst.sig",
            "/var/cache/pacman/pkg/claude-code-2.1.345-1-x86_64.pkg.tar.zst",
            "not-a-package.tar.zst",
            "short-1-x86_64.pkg.tar.zst",
            "../evil-1.0-1-x86_64.pkg.tar.zst",
        ):
            self.assertIsNone(rollback.parse_pkg_filename(bad), bad)


class CacheScanAndSelection(Scratch):
    def _add_pkg(self, fname, *, with_sig=True, symlink=False):
        p = self.put(f"cache/{fname}", b"pkg")
        if symlink:
            real = self.put(f"other/{fname}", b"pkg")
            os.unlink(p)
            os.symlink(real, p)
        if with_sig:
            self.put(f"cache/{fname}.sig", b"sig")
        return p

    def test_picks_newest_older_signed_and_ignores_unsigned_or_symlinks(self):
        self._add_pkg("claude-code-2.1.90-1-x86_64.pkg.tar.zst")
        self._add_pkg("claude-code-2.1.345-1-x86_64.pkg.tar.zst")
        self._add_pkg("claude-code-2.1.346-1-x86_64.pkg.tar.zst")  # installed
        self._add_pkg("claude-code-2.1.347-1-x86_64.pkg.tar.zst")  # newer than installed
        self._add_pkg("claude-code-2.1.345.9-1-x86_64.pkg.tar.zst", with_sig=False)  # unsigned -> ignored
        self._add_pkg("claude-code-2.1.345.8-1-x86_64.pkg.tar.zst", symlink=True)  # symlink -> ignored
        self._add_pkg("claude-code-2.1.345.7-1-aarch64.pkg.tar.zst")  # wrong arch -> ignored

        idx = rollback.scan_cache_dirs((self.path("cache"),), "x86_64")
        found = rollback.find_rollback_set("claude-code", "2.1.346-1", (), idx)
        self.assertIsNotNone(found)
        ver, group = found
        self.assertEqual(ver, "2.1.345-1")
        self.assertEqual(len(group), 1)
        self.assertEqual(group[0][0], "claude-code")

    def test_companion_must_match_rollback_version(self):
        # opencode has 2.5.0-1 and 2.4.0-1, but opencode-desktop only has 2.4.0-1 cached
        self._add_pkg("opencode-2.5.0-1-x86_64.pkg.tar.zst")
        self._add_pkg("opencode-2.4.0-1-x86_64.pkg.tar.zst")
        self._add_pkg("opencode-desktop-2.4.0-1-x86_64.pkg.tar.zst")

        idx = rollback.scan_cache_dirs((self.path("cache"),), "x86_64")
        found = rollback.find_rollback_set("opencode", "2.5.1-1", [("opencode-desktop", "2.5.1-1")], idx)
        self.assertIsNotNone(found)
        ver, group = found
        self.assertEqual(ver, "2.4.0-1")
        self.assertEqual([g[0] for g in group], ["opencode", "opencode-desktop"])

        # If companion has no matching cached archive at all, returns None
        idx_no_comp = {k: v for k, v in idx.items() if k != "opencode-desktop"}
        self.assertIsNone(rollback.find_rollback_set("opencode", "2.5.1-1", [("opencode-desktop", "2.5.1-1")], idx_no_comp))

        # If companion is already older (2.3.0-1) than candidate (2.4.0-1), reject 2.4.0-1
        self.assertIsNone(rollback.find_rollback_set("opencode", "2.5.1-1", [("opencode-desktop", "2.3.0-1")], idx))


class RowAndViewRollback(unittest.TestCase):
    def test_row_and_view_expose_rollback_and_local_refreshes_it(self):
        app = make_app({"pkg": "antigravity", "label": "Antigravity", "source": "repo", "icon": "assets/antigravity.svg"})
        here = FakeHere(rollback={"antigravity": "2.38.0-1"})
        r = row.derive(app, ("antigravity", "2.40.0-1"), row.Stored.read({}),
                       Given(here, latest="2.40.0", repo_version="2.40.0-1"), Settings()).to_json()
        self.assertEqual(r["rollbackVersion"], "2.38.0-1")
        v = view.row_view(r)
        self.assertEqual(v["rollback"], "2.38.0-1")
        self.assertEqual(v["tips"]["rollback"]["key"], "row.rollbackTip")
        self.assertTrue(any(ln["key"] == "u" for ln in v["card"]["lines"]))

        # When cache is later cleared, local.refreshed updates rollbackVersion without triggering full check
        cleared_here = FakeHere(rollback={})
        updated, why = local.refreshed(app, ("antigravity", "2.40.0-1"), r, local.Kept(cleared_here), Settings())
        self.assertEqual(why, "")
        self.assertIsNotNone(updated)
        self.assertEqual(updated["rollbackVersion"], "")

    def test_self_updating_copy_never_exposes_rollback(self):
        app = make_app({"pkg": "antigravity", "label": "Antigravity", "source": "repo",
                        "appImage": "~/Apps/Antigravity.AppImage"})
        here = FakeHere(rollback={"~/Apps/Antigravity.AppImage": "1.0-1"})
        r = row.derive(app, ("~/Apps/Antigravity.AppImage", "2.0.0"), row.Stored.read({}),
                       Given(here, latest="2.0.0"), Settings()).to_json()
        self.assertEqual(r["rollbackVersion"], "")
        self.assertEqual(view.row_view(r)["rollback"], "")

    def test_update_blocked_app_never_exposes_rollback(self):
        app = make_app({"pkg": "openclaw", "label": "OpenClaw", "source": "repo",
                        "updateBlocked": "managed separately"})
        here = FakeHere(rollback={"openclaw": "1.0-1"})
        r = row.derive(app, ("openclaw", "2.0-1"), row.Stored.read({}),
                       Given(here, latest="2.0", repo_version="2.0-1"), Settings()).to_json()
        self.assertEqual(r["rollbackVersion"], "")
        updated, why = local.refreshed(app, ("openclaw", "2.0-1"), r, local.Kept(here), Settings())
        self.assertIsNone(updated)
        self.assertEqual(why, "")


class InstallArgs(unittest.TestCase):
    def test_parse_args_all_and_rollback(self):
        out = install.Output()
        r1 = install.parse_args(["--rollback", "antigravity"], out)
        self.assertTrue(r1.rollback)
        self.assertEqual(r1.pkg, "antigravity")

        r2 = install.parse_args(["--prepare", "--all", "claude-code", "openai-codex"], out)
        self.assertTrue(r2.all)
        self.assertTrue(r2.prepare)
        self.assertEqual(r2.pkgs, ["claude-code", "openai-codex"])

        with self.assertRaises(Stop) as ctx:
            install.parse_args(["claude-code", "openai-codex"], out)
        self.assertEqual(ctx.exception.code, 2)


SERVER = "https://pkgs.example/x"


class World:
    """A machine a rollback runs on, for one test: real package archives
    (tar, a .PKGINFO, files root owns), pacman's cache, Omabump's, a staging
    directory, and what pacman has installed. Only what needs root, pacman's
    database, gpg or the network answers from here: privileged's commands
    copy, remove and "install" for real in the scratch directory, and a
    signature is a file holding its package's sha256. As it is made, the
    rollback of foo from 2.0-1 to 1.0-1 goes through; each test then breaks
    one thing."""

    def __init__(self, test, *, prepare=False, companion=False):
        self.test = test
        self.installed = {"foo": "2.0-1"}
        self.app = make_app({"pkg": "foo", "label": "Foo", "source": "repo", "companions": ["foo-cli"]})
        e = self.env = env.Env(plugin_dir=ROOT)
        e.staging_dir, e.staging_owner = test.path("staging"), str(os.getuid())
        e.cache_dir, e.state_dir = test.path("omabump"), test.path("state")
        e.pacman_lock, e.paths_lock_given = test.path("db.lck"), True
        e.pacman_local_dir, e.paths_local_given = test.path("local"), True
        e.pacman_cache_dir, e.paths_cache_given = test.path("pacman"), True
        for d in (e.cache_dir + "/packages", e.state_dir, e.pacman_cache_dir):
            os.makedirs(d, exist_ok=True)
        os.makedirs(e.staging_dir, mode=0o755)
        self.commands = []
        self.err, self.out = [], []
        run = self.run = install.Run(e, Pins())
        run.req = install.Request(pkg="foo", pkgs=["foo"], prepare=prepare, rollback=True)
        run.io.prepare = prepare
        run.io.out = lambda *lines: self.out.extend(lines)
        run.io.err = self.err.append
        run.app, run.pkg, run.label, run.source = self.app, "foo", "Foo", "repo"
        run.table, run.route = [self.app], install.REPO
        run.installed_name, run.installed = "foo", "2.0-1"
        run.staged_left = e.cache_dir + "/staged-left/foo"
        run.now = mock.Mock(package=self.package)
        run.net = mock.Mock(arch="x86_64", fetch=self.head)
        run.repo = mock.Mock(servers=[SERVER], server=SERVER, error="")
        run.repo.server_find.return_value = 0
        # What the server has: {file name: bytes}, and what a probe answers.
        self.served, self.status = {}, {}
        # The hooks a test breaks one step with.
        self.on_copy = lambda staged: None
        self.line_of = lambda path, line: line
        self.owners_of = lambda path, owners: owners
        self.signed = lambda sig, path, ok: ok
        self.pacman = "yes"
        self.items = [self.cached("foo", "1.0-1")]
        if companion:
            self.installed["foo-cli"] = "2.0-1"
            self.items.append(self.cached("foo-cli", "1.0-1"))

    # --- the machine

    def package(self, name):
        return f"{name} {self.installed[name]}" if name in self.installed else None

    def archive(self, path, name, version, uid=0):
        with tarfile.open(path, "w") as t:
            for member, text in ((".PKGINFO", f"pkgname = {name}\npkgver = {version}\n"), ("usr/bin/" + name, "x")):
                info = tarfile.TarInfo(member)
                info.size, info.uid, info.gid = len(text), uid, 0
                t.addfile(info, io.BytesIO(text.encode()))
        return path

    def cached(self, name, version, *, holds=None, uid=0):
        """The signed package in pacman's cache, as rollback.find_rollback_set
        finds it."""
        path = self.archive(f"{self.env.pacman_cache_dir}/{name}-{version}-x86_64.pkg.tar.zst", name, holds or version,
                            uid)
        self.sign(path)
        return rollback.Item(name, "2.0-1", version, path, path + ".sig")

    def sign(self, path):
        with open(path + ".sig", "w", encoding="utf-8") as f:
            f.write(pkgcache.file_digest("sha256", path))

    def recorded(self, name, version):
        """The same package, only on the server and in the record."""
        it = self.cached(name, version)
        file = os.path.basename(it.path)
        sha = pkgcache.file_digest("sha256", it.path)
        for path in (it.path, it.sig):
            with open(path, "rb") as f:
                self.served[os.path.basename(path)] = f.read()
            os.unlink(path)
        return rollback.Item(name, "2.0-1", version, file=file, sha256=sha)

    def head(self, args, **_):
        name = args[-1].rsplit("/", 1)[-1]
        self.commands.append("head " + args[-1])
        code = self.status.get(name, "200" if name in self.served else "404")
        return mock.Mock(rc=0 if code else 7, line=code)

    def curl(self, url, dest, **_):
        self.commands.append("get " + url)
        data = self.served.get(url.rsplit("/", 1)[-1])
        if data is not None:
            with open(dest, "wb") as f:
                f.write(data)
        return data is not None

    def package_line(self, _env, path):
        try:
            with tarfile.open(path) as t:
                info = t.extractfile(".PKGINFO").read().decode()
        except (OSError, tarfile.TarError):
            return None
        fields = dict(ln.split(" = ", 1) for ln in info.splitlines())
        return self.line_of(path, f"{fields['pkgname']} {fields['pkgver']}")

    def procs_run(self, argv, **kw):
        """pacman -Qp on the staged copy, and bsdtar for real."""
        if argv[0].endswith("/pacman"):
            line = self.package_line(None, argv[-1])
            return mock.Mock(rc=1 if line is None else 0, line=line)
        return self.real_run(argv, **kw)

    def signature(self, sig, path, _env):
        try:
            with open(sig, encoding="utf-8") as f:
                ok = f.read() == pkgcache.digest_or_empty("sha256", path)
        except OSError:
            ok = False
        ok = self.signed(sig, path, ok)
        return mock.Mock(ok=ok, signer="Omarchy", error="" if ok else "gpg says no")

    def make_run_dir(self, d):
        self.commands.append("mkdir")
        os.mkdir(d, 0o755)
        return 0

    def copy_to_stage(self, fd, staged):
        self.commands.append("copy")
        with open(fd, "rb", closefd=False) as src, open(staged, "wb") as dst:
            dst.write(src.read())
        self.on_copy(staged)
        return 0

    def pacman_install(self, staged):
        self.commands.append("pacman -U " + " ".join(os.path.basename(p) for p in staged))
        if self.pacman == "yes":
            for p in staged:
                name, version = self.package_line(None, p).split(" ")
                self.installed[name] = version
        return 0 if self.pacman != "no" else 1

    def unstage(self, staged, run_dir):
        self.commands.append("rm")
        pkgcache.rm_f(*staged)
        os.rmdir(run_dir)
        return 0

    def forget(self):
        self.commands.append("sudo -k")
        return 0

    # --- the run

    def go(self, items=None, version="1.0-1", call=None):
        """install_rollback's version (or what call, run in its place,
        returns), or the exit code its Stop had."""
        self.real_run = staging.procs.run
        patches = [mock.patch.object(privileged, n, getattr(self, n))
                   for n in ("make_run_dir", "copy_to_stage", "pacman_install", "unstage", "forget")]
        patches += [mock.patch.object(privileged, "unstage_unattended", self.unstage),
                    mock.patch.object(pkgcache, "package_line", self.package_line),
                    mock.patch.object(pkgcache, "download", self.curl),
                    mock.patch.object(staging, "package_signature", self.signature),
                    mock.patch.object(repo_fetch, "package_signature", self.signature),
                    mock.patch.object(route_repo, "repo_missing", return_value=[]),
                    mock.patch.object(staging, "foreign_owners", self.foreign_owners(staging.foreign_owners)),
                    mock.patch.object(staging.procs, "run", self.procs_run),
                    mock.patch.dict(os.environ, {"PKGDEST": self.env.cache_dir + "/packages"})]
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            try:
                if call is not None:
                    return call()
                return route_repo.install_rollback(self.run, version, self.items if items is None else items)
            except Stop as e:
                return e.code

    def foreign_owners(self, real):
        return lambda e, path: self.owners_of(path, real(e, path))

    def staged(self, path):
        return path.startswith(self.env.staging_dir + "/")

    def refused(self, why, *, sudo, items=None, version="1.0-1", call=None):
        """The run ends with 1 saying why, foo stays, pacman never runs, and
        pacman's cached files stay; sudo: whether the run got as far as
        asking root for anything."""
        before = sorted(os.listdir(self.env.pacman_cache_dir))
        t = self.test
        t.assertEqual(self.go(items, version, call), 1, self.err)
        t.assertIn(why, "\n".join(self.err))
        t.assertFalse([c for c in self.commands if c.startswith("pacman")], self.commands)
        t.assertEqual("mkdir" in self.commands, sudo, self.commands)
        t.assertEqual("sudo -k" in self.commands, sudo, self.commands)
        t.assertEqual(sorted(os.listdir(self.env.pacman_cache_dir)), before)


class RollbackGuards(Scratch):
    """Each guard of a rollback, on a World where everything before and
    after it holds: with the guard gone, the run would go on past where the
    test says it stops, or stop for another reason."""

    def test_the_world_as_it_is_rolls_back(self):
        w = World(self)
        self.assertEqual(w.go(), "1.0-1", w.err)
        self.assertEqual(w.installed, {"foo": "1.0-1"})
        self.assertEqual(w.commands, ["mkdir", "copy", "pacman -U foo-1.0-1-x86_64.pkg.tar.zst", "rm", "sudo -k"])
        self.assertEqual(os.listdir(w.env.staging_dir), [])
        self.assertTrue(os.path.isfile(w.items[0].path) and os.path.isfile(w.items[0].sig))
        self.assertFalse([ln for ln in w.out if "Removed" in ln])
        self.assertEqual(w.err, [])

    def test_prepare_asks_root_for_nothing(self):
        w = World(self, prepare=True)
        self.assertEqual(w.go(), 0, w.err)
        self.assertEqual((w.commands, w.installed), ([], {"foo": "2.0-1"}))
        self.assertEqual(w.out[-1], "Prepared: stopping before sudo.")

    def test_signature_of_the_cached_file(self):
        w = World(self)
        w.signed = lambda sig, path, ok: ok and w.staged(path)
        w.refused("the signature of " + w.items[0].path + " did not verify", sudo=False)

    def test_cached_file_unreadable(self):
        w = World(self)
        w.items[0] = w.items[0]._replace(path=self.path("pacman/gone.pkg.tar.zst"))
        w.refused("cannot read " + self.path("pacman/gone.pkg.tar.zst") + "; not installing", sudo=False)
        # A FIFO in its place: refused before gpg would wait on it.
        os.mkfifo(self.path("pacman/gone.pkg.tar.zst"))
        w.err[:] = []
        w.signed = lambda sig, path, ok: self.fail("gpg asked about a FIFO")
        w.refused("cannot read " + self.path("pacman/gone.pkg.tar.zst") + "; not installing", sudo=False)

    def test_file_name_root_would_not_stage(self):
        w = World(self)
        odd = self.path("pacman/foo 1.0-1.pkg.tar.zst")
        w.archive(odd, "foo", "1.0-1")
        w.sign(odd)
        w.refused("holds characters Omabump does not stage", sudo=False,
                  items=[w.items[0]._replace(path=odd, sig=odd + ".sig")])

    def test_package_holds_another_version(self):
        w = World(self)
        w.items = [w.cached("foo", "1.0-1", holds="0.9-1")]
        w.refused("the package is 'foo 0.9-1', expected 'foo 1.0-1'", sudo=False)

    def test_companion_holds_another_version(self):
        w = World(self, companion=True)
        w.items[1] = w.cached("foo-cli", "1.0-1", holds="0.9-1")
        w.refused("the package is 'foo-cli 0.9-1', expected 'foo-cli 1.0-1'", sudo=False)

    def test_companion_files_another_account_would_own(self):
        w = World(self, companion=True)
        w.items[1] = w.cached("foo-cli", "1.0-1", uid=1001)
        w.refused("foo-cli 1.0-1 has files that pacman would install with an owner other than root", sudo=False)

    def test_pacman_running(self):
        w = World(self)
        self.put("db.lck", b"")
        w.refused("pacman's lock file", sudo=False)

    def test_installed_version_changed_before_sudo(self):
        for now in ({"foo": "2.1-1"}, {}, {"foo": "1.5-1"}):
            with self.subTest(now=now):
                w = World(self) if not os.path.isdir(self.path("staging")) else w
                w.commands, w.err[:] = [], []
                w.installed = now
                w.refused("foo 2.0-1 changed to " + (f"foo {now['foo']}" if now else "nothing"), sudo=False)

    def test_not_older_than_installed(self):
        for version in ("2.0-1", "2.0-2", "1:0.1-1"):
            with self.subTest(version=version):
                w = World(self) if not os.path.isdir(self.path("staging")) else w
                w.commands, w.err[:] = [], []
                # 2.0-1 itself is there already: nothing to do, not a refusal.
                w.installed = {"foo": "2.0-1"}
                item = w.cached("foo", version)
                if version == "2.0-1":
                    with self.assertRaises(AlreadyInstalled):
                        w.go([item], version)
                    self.assertEqual(w.commands, [])
                else:
                    w.refused(f"{version} is not older than the installed foo 2.0-1", sudo=False, items=[item],
                              version=version)

    def test_files_another_account_would_own(self):
        w = World(self)
        w.items = [w.cached("foo", "1.0-1", uid=1001)]
        w.refused("has files that pacman would install with an owner other than root", sudo=False)

    def test_one_package_twice(self):
        w = World(self, companion=True)
        other = self.path("pacman/foo-1.0-1-any.pkg.tar.zst")
        w.archive(other, "foo", "1.0-1")
        w.sign(other)
        w.refused("duplicate package foo in one install", sudo=False,
                  items=[w.items[0], w.items[0]._replace(path=other, sig=other + ".sig")])

    def test_staging_directory_others_can_write(self):
        w = World(self)
        os.chmod(w.env.staging_dir, 0o777)
        w.refused("can be written by accounts other than root", sudo=False)

    def test_staged_copy_of_other_bytes(self):
        w = World(self)

        def tamper(staged):
            with open(staged, "ab") as f:
                f.write(b"\0" * 512)
        w.on_copy = tamper
        w.signed = lambda sig, path, ok: True
        w.refused("sha256 of the staged copy is", sudo=True)

    def test_staged_copy_signature(self):
        w = World(self)
        w.signed = lambda sig, path, ok: ok and not w.staged(path)
        w.refused("the staged copy's signature did not verify", sudo=True)
        self.assertEqual(os.listdir(w.env.staging_dir), [])

    def test_staged_copy_of_another_package(self):
        w = World(self)
        w.line_of = lambda path, line: "foo 0.9-1" if w.staged(path) else line
        w.refused("the staged copy is 'foo 0.9-1', expected 'foo 1.0-1'", sudo=True)

    def test_staged_copy_owners(self):
        w = World(self)
        w.owners_of = lambda path, owners: ["1001:0 usr/bin/foo"] if w.staged(path) else owners
        w.refused("has files that pacman would install with an owner other than root", sudo=True)

    def test_installed_version_changed_while_sudo_asked(self):
        w = World(self)
        w.on_copy = lambda staged: w.installed.update(foo="2.1-1")
        w.refused("foo 2.0-1 changed to foo 2.1-1 while this run worked; removed", sudo=True)
        self.assertEqual(os.listdir(w.env.staging_dir), [])

    def test_companion_changed_meanwhile(self):
        # One that goes back too, one at the target already and one not
        # installed: the last two pacman is never asked about.
        for had, now, why in (("2.0-1", "2.1-1", "foo-cli 2.0-1 changed to foo-cli 2.1-1"),
                              ("1.0-1", "2.0-1", "foo-cli 1.0-1 changed to foo-cli 2.0-1"),
                              (None, "2.0-1", "foo-cli 2.0-1 was installed")):
            for sudo in (False, True):
                with self.subTest(had=had, sudo=sudo):
                    shutil.rmtree(self.path("staging"), ignore_errors=True)
                    w = World(self, companion=True)
                    del w.installed["foo-cli"]
                    if had:
                        w.installed["foo-cli"] = had

                    def change():
                        w.installed["foo-cli"] = now
                    if sudo:
                        w.on_copy = lambda staged: change()
                    else:
                        w.signed = lambda sig, path, ok: change() or ok
                    after = "removed" if sudo else "not installing"
                    w.refused(f"companion {why} while this run worked; {after}", sudo=sudo,
                              call=w.run.install_rollback)
                    self.assertEqual(os.listdir(w.env.staging_dir), [])

    def test_companion_pacman_cannot_say_is_absent(self):
        # Not installed as the run starts; no answer once the copy is there.
        w = World(self, companion=True)
        del w.installed["foo-cli"]
        real, copied = w.package, []

        def package(name):
            if name == "foo-cli" and copied:
                raise QueryError("cannot tell whether foo-cli is installed")
            return real(name)
        w.run.now.package = package
        w.on_copy = copied.append
        w.refused("cannot tell whether foo-cli is installed; removed ", sudo=True, call=w.run.install_rollback)
        self.assertEqual(os.listdir(w.env.staging_dir), [])

    def test_pacman_cannot_say_what_it_installed(self):
        w = World(self)
        real = w.package

        def package(name):
            if any(c.startswith("pacman -U") for c in w.commands):
                raise QueryError("cannot tell whether foo is installed")
            return real(name)
        w.run.now.package = package
        self.assertEqual(w.go(), 1)
        self.assertIn("cannot tell whether foo is installed; pacman -U ended with 0", w.err[-1])
        self.assertEqual((w.commands[-2:], os.listdir(w.env.staging_dir)), (["rm", "sudo -k"], []))

    def test_a_ctrl_c_sudo_finished_in_spite_of_ends_the_run_before_the_next_step(self):
        for step, done in (("make_run_dir", ["mkdir"]), ("copy_to_stage", ["mkdir", "copy"])):
            with self.subTest(step):
                shutil.rmtree(self.path("staging"), ignore_errors=True)
                w = World(self, companion=True)
                real = getattr(w, step)
                setattr(w, step, lambda *a, real=real: real(*a) or procs.fg(["sh", "-c", FINISHED]))
                with signals_armed(), self.assertRaises(procs.Signalled) as got:
                    w.go()
                self.assertEqual(got.exception.signum, signal.SIGINT)
                self.assertEqual(w.commands, [*done, "rm", "sudo -k"])
                self.assertEqual((w.err, os.listdir(w.env.staging_dir)), ([], []))

    def test_companion_checked_before_sudo(self):
        w = World(self, companion=True)
        w.installed["foo-cli"] = "2.1-1"
        w.refused("companion foo-cli 2.0-1 changed to foo-cli 2.1-1", sudo=False)

    def staged_install(self, w, unstage, unattended=None):
        """stage_and_install of w's package with a step after pacman (then,
        as the vendor route's orphan link), each removal of the staged copy
        as given; what w.commands has from the first removal on."""
        it = w.items[0]
        pkg = staging.Package(it.path, "foo", "1.0-1", installed="2.0-1", change=staging.DOWNGRADE)

        def install_it():
            with mock.patch.object(privileged, "unstage", unstage), \
                 mock.patch.object(privileged, "unstage_unattended", unattended or w.unstage):
                return staging.stage_and_install(w.run, [pkg], then=lambda: w.commands.append(
                    f"then, sudo cached: {w.run.sudo.cached}"))
        try:
            return w.go(call=install_it)
        finally:
            del w.commands[:3]  # mkdir, copy, pacman -U

    def test_staged_copy_removed_on_the_second_try(self):
        w = World(self)
        with signals_armed():
            self.assertEqual(self.staged_install(w, lambda *_: w.commands.append("rm fails") or 1), "1.0-1")
        self.assertEqual(w.commands, ["rm fails", "rm", "then, sudo cached: True", "sudo -k"])
        self.assertEqual((w.err, os.listdir(w.env.staging_dir)), ([], []))

    def test_staged_copy_that_stays_is_named_once(self):
        w = World(self)
        with signals_armed():
            self.assertEqual(self.staged_install(w, lambda *_: 1, lambda *_: 1), "1.0-1")
        self.assertEqual(w.commands, ["then, sudo cached: True", "sudo -k"])
        self.assertEqual(len(w.err), 1, w.err)
        self.assertIn("the staged copy stays in " + w.env.staging_dir, w.err[0])
        with open(w.run.staged_left, encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_a_removal_cut_short_ends_the_run_before_the_next_step(self):
        def term(w, *args):
            os.kill(os.getpid(), signal.SIGTERM)
            return w.unstage(*args)
        for sig, unstage, unattended in (
                (signal.SIGINT, lambda *_: procs.fg(["sh", "-c", CAUGHT]), None),
                (signal.SIGINT, lambda *_: procs.fg(["sh", "-c", CAUGHT_ALONE]), None),
                (signal.SIGTERM, lambda *_: 1, term)):
            with self.subTest(sig=sig):
                shutil.rmtree(self.path("staging"), ignore_errors=True)
                w = World(self)
                with signals_armed(), self.assertRaises(procs.Signalled) as got:
                    self.staged_install(w, unstage, unattended and (lambda *a, w=w: unattended(w, *a)))
                self.assertEqual(got.exception.signum, sig)
                self.assertEqual(w.commands, ["rm", "sudo -k"])
                self.assertFalse(w.run.sudo.cached)
                self.assertEqual((w.err, os.listdir(w.env.staging_dir)), ([], []))

    def test_interrupted_install_skips_then_and_keeps_confirmed_version(self):
        # R2-F2: pacman installs and exits 130, or rm survives SIGINT and
        # exits 0: stage_and_install skips then() (no extra sudo), forgets
        # sudo, returns the installed version, and keeps the flag for Update all.
        w = World(self)
        it = w.items[0]
        pkg = staging.Package(it.path, "foo", "1.0-1", installed="2.0-1", change=staging.DOWNGRADE)

        def pacman_130(staged):
            w.pacman_install(staged)
            return procs.fg(["sh", "-c", CAUGHT_ALONE])

        def run_it():
            with mock.patch.object(privileged, "pacman_install", pacman_130):
                return staging.stage_and_install(
                    w.run, [pkg], then=lambda: w.commands.append("then"))

        with signals_armed():
            got = w.go(call=run_it)
            self.assertEqual(got, "1.0-1")
            self.assertNotIn("then", w.commands)
            self.assertEqual(w.commands[-2:], ["rm", "sudo -k"])
            self.assertTrue(procs.interrupted())

    def test_kept_companion_drift_beats_primary_already_installed_and_unremoved_wording(self):
        # R2-F6 & R2-F7: primary reaches target while omitted companion
        # drifted; refusal beats AlreadyInstalled and does not lie "removed"
        # when both removals fail.
        w = World(self, companion=True)
        w.installed["foo-cli"] = "1.0-1"

        def drift(_staged):
            w.installed["foo"] = "1.0-1"
            w.installed["foo-cli"] = "2.0-1"

        def run_it():
            with mock.patch.object(privileged, "unstage", lambda *_: 1), \
                 mock.patch.object(privileged, "unstage_unattended", lambda *_: 1):
                return w.run.install_rollback()

        w.on_copy = drift
        w.refused("companion foo-cli 1.0-1 changed to foo-cli 2.0-1 while this run worked; not installing",
                  sudo=True, call=run_it)
        self.assertFalse(any("removed " in line for line in w.err), w.err)
        self.assertTrue(any("the staged copy stays in " in line for line in w.err), w.err)

    def test_recorded_cleanup_ctrl_c_stops_before_install(self):
        # R2-F1: Ctrl-C during clear_staged_left preserves remaining entries
        # and raises Signalled instead of proceeding to install.
        w = World(self)
        r1 = os.path.join(w.env.staging_dir, "run.AAAAAAAAAA")
        r2 = os.path.join(w.env.staging_dir, "run.BBBBBBBBBB")
        os.makedirs(r1)
        os.makedirs(r2)
        p1, p2 = f"{r1}/foo-1.0-1.pkg.tar.zst", f"{r2}/foo-2.0-1.pkg.tar.zst"
        os.makedirs(os.path.dirname(w.run.staged_left), exist_ok=True)
        with open(w.run.staged_left, "w", encoding="utf-8") as f:
            f.write(f"{p1}\n{p2}\n")
        with signals_armed(), \
             mock.patch.object(staging, "staged_copy_unsafe", return_value=None), \
             mock.patch.object(privileged, "unstage_recorded", lambda *_: procs.fg(["sh", "-c", CAUGHT_ALONE])), \
             self.assertRaises(procs.Signalled) as got:
            staging.clear_staged_left(w.run)
        self.assertEqual(got.exception.signum, signal.SIGINT)
        with open(w.run.staged_left, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), [p1, p2])

    def test_switch_show_refuses_when_bsdtar_times_out_or_fails(self):
        # R2-F3: bsdtar listing timeout or extraction error must refuse, not
        # claim there is no install script or continue with partial output.
        from omabump import switch
        w = World(self)
        w.run.now.replaces_other = True
        with mock.patch.object(switch, "require_conflict"), \
             mock.patch.object(switch.procs, "run", return_value=procs.Result(124, b"", b"")):
            with self.assertRaises(Stop) as got:
                switch.show(w.run, w.items[0].path)
            self.assertEqual(got.exception.code, 1)
            self.assertIn("cannot read", w.err[-1])
        with mock.patch.object(switch, "require_conflict"), \
             mock.patch.object(switch.procs, "run", side_effect=[
                 procs.Result(0, b".PKGINFO\n.INSTALL\n", b""),
                 procs.Result(124, b"partial", b""),
             ]):
            with self.assertRaises(Stop) as got:
                switch.show(w.run, w.items[0].path)
            self.assertEqual(got.exception.code, 1)
            self.assertIn("install script", w.err[-1])

    def test_all_done_still_prints_tally_when_go_on_raises(self):
        # R2-F5: a signal held during ending() raises from go_on() inside
        # _all_done, but the tally and restart reminder still print.
        w = World(self)
        app = make_app({"pkg": "aa", "label": "AA", "source": "repo"})
        tally = install.Tally([app])
        tally.settle(app, "updated", "1.2-1", restart=True)
        with signals_armed():
            procs.ending()
            os.kill(os.getpid(), signal.SIGINT)
            with self.assertRaises(procs.Signalled):
                w.run._all_done(tally, refresh=True)
        self.assertTrue(any("Updated: AA 1.2-1" in line for line in w.out), w.out)
        self.assertTrue(any("Restart AA" in line for line in w.out), w.out)

    def test_pacman_says_no(self):
        w = World(self)
        w.pacman = "no"
        self.assertEqual(w.go(), 1)
        self.assertIn("pacman did not install foo 1.0-1 (you answered no", w.err[-1])
        self.assertEqual(w.commands[-2:], ["rm", "sudo -k"])
        self.assertTrue(os.path.isfile(w.items[0].path))

    def test_pacman_done_and_another_version_in(self):
        w = World(self)
        w.pacman = "nothing"
        self.assertEqual(w.go(), 1)
        self.assertIn("pacman -Q says 'foo 2.0-1' after the install, expected 'foo 1.0-1'", w.err[-1])

    def test_only_a_downgrade_goes_down_and_only_down(self):
        run = types.SimpleNamespace(io=mock.Mock(), now=mock.Mock(package=lambda n: "foo 2.0-1"))
        run.io.refuse.side_effect = lambda msg: self.fail(msg)
        def P(version, **kw):
            return staging.Package("f", "foo", version, installed="2.0-1", **kw)
        down = {"change": staging.DOWNGRADE}
        staging.guard(run, [P("1.0-1", **down)], "no")
        staging.guard(run, [P("3.0-1")], "no")
        run.io.refuse.side_effect = Stop(1)
        other = staging.Package("g", "bar", "1.0-1", installed="2.0-1", **down)
        for plan in ([P("1.0-1")], [P("3.0-1", **down)], [P("2.0-1", **down), other]):
            with self.subTest(plan=plan), self.assertRaises(Stop):
                staging.guard(run, plan, "no")
        # At the version to go back to, and nothing else to do.
        with self.assertRaises(AlreadyInstalled):
            staging.guard(run, [P("2.0-1", **down)], "no")

    # --- a version to download

    def test_downloads_what_the_record_names(self):
        w = World(self)
        it = w.recorded("foo", "1.0-1")
        self.assertEqual(w.go([it]), "1.0-1", w.err)
        self.assertEqual(w.commands[:3], [f"head {SERVER}/{it.file}", f"get {SERVER}/{it.file}",
                                          f"get {SERVER}/{it.file}.sig"])
        self.assertEqual(w.installed, {"foo": "1.0-1"})
        self.assertEqual(os.listdir(w.env.cache_dir + "/packages"), [])
        self.assertIn(f"Removed the installed package file from {w.env.cache_dir}/packages.", w.out)

    def test_download_of_another_sha256(self):
        w = World(self)
        it = w.recorded("foo", "1.0-1")
        w.signed = lambda sig, path, ok: True
        w.refused("Omabump's rollback record lists " + "0" * 64, sudo=False, items=[it._replace(sha256="0" * 64)])
        self.assertEqual(os.listdir(w.env.cache_dir + "/packages"), [])

    def test_download_without_a_trusted_signature(self):
        w = World(self)
        it = w.recorded("foo", "1.0-1")
        w.signed = lambda sig, path, ok: False
        w.refused(f"the signature of {it.file} did not verify", sudo=False, items=[it])

    def test_gone_from_every_server_and_a_mirror_that_has_it(self):
        w = World(self)
        it = w.recorded("foo", "1.0-1")
        w.run.repo.servers = ["https://one.example", "https://two.example"]
        w.status[it.file] = "404"
        w.refused("foo 1.0-1 is no longer available on the server (https://one.example, https://two.example)",
                  sudo=False, items=[it])
        self.assertFalse([c for c in w.commands if c.startswith("get")])
        # One mirror could not be asked: it may have it.
        answers = iter(["404", ""])
        w.commands, w.err[:] = [], []
        w.run.net.fetch = lambda args: (lambda c: mock.Mock(rc=0 if c else 7, line=c))(next(answers))
        w.refused("could not reach https://two.example", sudo=False, items=[it])
        self.assertNotIn("no longer available", "\n".join(w.err))
        # The second has it.
        answers = iter(["404", "200"])
        w.commands = []
        self.assertEqual(w.go([it]), "1.0-1", w.err)
        self.assertIn(f"get https://two.example/{it.file}", w.commands)


class RollbackRecord(Scratch):
    SHA = "a" * 64

    def entry(self, version, name="foo"):
        return rollback.Entry(version, f"{name}-{version}-x86_64.pkg.tar.zst", self.SHA)

    def write(self, doc, name="foo"):
        self.put(f"rollback/{name}.json", doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        return rollback.record_read(self.path(""), name, "x86_64")

    def test_keeps_the_last_three_the_newest_install_first(self):
        kept = []
        for v in ("1.0-1", "1.1-1", "1.2-1", "1.1-1", "1.3-1"):
            kept = [rollback.Entry(**e) for e in rollback.record_with(kept, self.entry(v))]
        self.assertEqual([e.version for e in kept], ["1.3-1", "1.1-1", "1.2-1"])
        self.assertEqual(self.write([e._asdict() for e in kept]), kept)

    def test_holds_no_url(self):
        doc = rollback.record_with([], self.entry("1.0-1"))
        self.assertEqual(sorted(doc[0]), ["file", "sha256", "version"])
        self.assertNotIn("://", json.dumps(doc))

    def test_only_what_a_repo_database_could_say(self):
        good = self.entry("1.0-1")._asdict()
        for bad in ({"file": "../foo-1.0-1-x86_64.pkg.tar.zst"}, {"file": "bar-1.0-1-x86_64.pkg.tar.zst"},
                    {"file": "foo-1.1-1-x86_64.pkg.tar.zst"}, {"file": "foo-1.0-1-aarch64.pkg.tar.zst"},
                    {"file": "https://evil.example/foo-1.0-1-x86_64.pkg.tar.zst"}, {"sha256": "A" * 64},
                    {"sha256": ""}, {"version": "1.0"}, {"version": 1}, {"file": None}):
            with self.subTest(bad=bad):
                self.assertEqual(self.write([good | bad]), [])
        self.assertEqual(self.write([None, 3, [], good]), [self.entry("1.0-1")])
        for doc in ({}, "x", b"not json", b"[" + b" " * rollback.RECORD_MAX + b"]"):
            self.assertEqual(self.write(doc), [])
        self.assertEqual(rollback.record_read(self.path(""), "../foo", "x86_64"), [])
        self.assertEqual(rollback.record_read(self.path(""), "never", "x86_64"), [])

    def test_chooses_across_the_cache_and_the_record(self):
        cache = {"foo": [("1.0-1", "/c/foo-1.0-1", "/c/foo-1.0-1.sig")]}
        find = rollback.find_rollback_set
        # The record's is newer.
        ver, group = find("foo", "2.0-1", (), cache, {"foo": [self.entry("2.0-1"), self.entry("1.5-1")]})
        self.assertEqual((ver, group[0].path, group[0].file), ("1.5-1", "", "foo-1.5-1-x86_64.pkg.tar.zst"))
        # Both have it: the cache's, offline.
        ver, group = find("foo", "2.0-1", (), cache, {"foo": [self.entry("1.0-1")]})
        self.assertEqual((ver, group[0].path), ("1.0-1", "/c/foo-1.0-1"))
        # The companion at exactly that version, from the record.
        ver, group = find("foo", "2.0-1", [("foo-cli", "2.0-1")], cache,
                          {"foo": [self.entry("1.5-1")], "foo-cli": [self.entry("1.0-1", "foo-cli")]})
        self.assertEqual((ver, [g.name for g in group]), ("1.0-1", ["foo", "foo-cli"]))
        self.assertIsNone(find("foo", "1.0-1", (), cache, {"foo": [self.entry("2.0-1"), self.entry("1.0-1")]}))

    def test_the_row_offers_a_recorded_version(self):
        e = env.Env(plugin_dir=ROOT)
        e.state_dir, e.pacman_cache_dir, e.paths_cache_given = self.path(""), self.path("none"), True
        self.write([self.entry("2.0-1")._asdict(), self.entry("1.0-1")._asdict()])
        here = row.Here(e, "x86_64")
        self.assertEqual(here.rollback_version("foo", "2.0-1"), "1.0-1")
        self.assertEqual(here.rollback_version("foo", "1.0-1"), "")
        self.assertEqual(here.rollback_version("bar", "2.0-1"), "")

    def test_a_record_that_cannot_be_written_only_warns(self):
        w = World(self)
        self.put("state/rollback", b"a file where the directory goes")
        e = self.entry("1.0-1")
        route_repo._remember(w.run, [staging.Package("/c/" + e.file, "foo", e.version, "sha256", e.sha256)])
        self.assertIn("could not record foo 1.0-1", w.err[0])


class Download(Scratch):
    """pkgcache.download, by a curl of the test's own: $part is the file it
    was told to write."""

    def curl(self, script):
        self.program("curl", f'while [ "$1" != -o ]; do shift; done; part=$2\n{script}\n')
        with self.bin_path():
            return pkgcache.download("https://example.com/p", self.path("p"))

    def test_only_a_whole_download_stays(self):
        self.assertFalse(self.curl('echo half >"$part"; exit 18'))
        self.assertNotIn("p.part", os.listdir(self.dir))
        self.assertTrue(self.curl('echo whole >"$part"'))
        self.assertEqual(sorted(os.listdir(self.dir)), ["bin", "p"])

    def test_a_stop_ends_curl_and_removes_what_it_wrote(self):
        for sig in ("TERM", "HUP"):
            with self.subTest(sig), signals_armed(), self.assertRaises(procs.Signalled):
                self.curl(f'echo $$ >{self.path("pid")}; echo half >"$part"; kill -{sig} $PPID; exec sleep 30')
            self.assertNotIn("p.part", os.listdir(self.dir))
            with open(self.path("pid"), encoding="utf-8") as f, self.assertRaises(ProcessLookupError):
                os.kill(int(f.read()), 0)


class CleanAfterInstall(Scratch):
    def test_never_touches_nor_claims_pacmans_cache(self):
        ours, theirs = self.put("packages/a.pkg.tar.zst", b"x"), self.put("pacman/b.pkg.tar.zst", b"x")
        said = []
        out = mock.Mock(out=lambda *lines: said.extend(lines))
        with mock.patch.dict(os.environ, {"PKGDEST": self.path("packages")}):
            pkgcache.clean_after_install(out, theirs)
            self.assertEqual(said, [])
            pkgcache.clean_after_install(out, ours, theirs)
        self.assertEqual(said, [f"Removed the installed package file from {self.path('packages')}."])
        self.assertTrue(os.path.isfile(theirs))
        self.assertFalse(os.path.exists(ours))


class SkipAfterRollback(Scratch):
    def skips(self, entry, left, where="plugins"):
        doc = {where: [entry]} if where == "plugins" else {"bar": {"layout": {"right": [entry]}}}
        return settings.skips_with(self.put("shell.json", json.dumps(doc).encode()), left)

    def test_merges_into_the_setting_as_it_is(self):
        me = {"id": env.PLUGIN_ID}
        self.assertEqual(self.skips(me, {"foo": "2.0-1"}), ({"foo": "2.0-1"}, ""))
        self.assertEqual(self.skips(me, {"foo": "2.0-1"}, "bar"), ({"foo": "2.0-1"}, ""))
        # What load_quiet would ignore stays for you to see; an older skip goes.
        have = me | {"skippedVersions": {"odd id!": 3, "foo": "1.9", "bar": "1"}}
        self.assertEqual(self.skips(have, {"foo": "2.0-1"}), ({"odd id!": 3, "foo": "2.0-1", "bar": "1"}, ""))
        # A newer version you skipped yourself stays skipped.
        self.assertEqual(self.skips(me | {"skippedVersions": {"foo": "2.1"}}, {"foo": "2.0-1"})[0], {"foo": "2.1"})
        self.assertEqual(self.skips(me | {"skippedVersions": "x"}, {"foo": "2.0-1"})[0], {"foo": "2.0-1"})

    def test_says_why_it_cannot(self):
        self.assertIn("has no Omabump widget", self.skips({"id": "other"}, {"foo": "2.0-1"})[1])
        self.assertIn("is not JSON", settings.skips_with(self.put("bad.json", b"{"), {})[1])
        self.assertIn("cannot read", settings.skips_with(self.path("none.json"), {})[1])
        many = {"id": env.PLUGIN_ID, "skippedVersions": {f"a{i}": "1" for i in range(settings.QUIET_MAX)}}
        big = {"id": env.PLUGIN_ID, "skippedVersions": {"odd": "x" * 200000}}
        self.assertIn("is too large", self.skips(big, {"foo": "2.0-1"})[1])
        self.assertIn("more than 200", self.skips(many, {"foo": "2.0-1"})[1])

    def test_a_vendor_row_says_nothing_of_omarchy_update(self):
        w = World(self)
        w.run.route = install.VENDOR
        with mock.patch.object(w.run, "_save_skips", return_value=""):
            w.run.skip_left(w.items)
        self.assertEqual(len(w.out), 1)
        self.assertIn("Skipped Foo 2.0-1", w.out[0])


class BatchRepoInstall(Scratch):
    def test_install_batch_combines_packages_and_deduplicates_companions(self):
        e = env.Env(plugin_dir=ROOT)
        e.cache_dir = self.path("cache")
        os.makedirs(self.path("cache/packages"), exist_ok=True)
        run = install.Run(e, Pins())
        run.req = install.Request(pkg="opencode", pkgs=["opencode", "opencode-desktop", "claude-code"], all=True)
        run.now = mock.MagicMock()
        run.now.package.side_effect = lambda p: {"opencode": "opencode 2.5.0-1", "opencode-desktop": "opencode-desktop 2.5.0-1"}.get(p)
        run.repo = mock.MagicMock()
        run.repo.server = "https://pkgs.omarchy.org/x86_64"
        run.repo.load.return_value = True
        db = {
            "opencode": ("2.5.1-1", "opencode-2.5.1-1-x86_64.pkg.tar.zst", "a" * 64),
            "opencode-desktop": ("2.5.1-1", "opencode-desktop-2.5.1-1-x86_64.pkg.tar.zst", "b" * 64),
            "claude-code": ("2.1.346-1", "claude-code-2.1.346-1-x86_64.pkg.tar.zst", "c" * 64),
        }
        run.repo.lookup.side_effect = lambda p: db.get(p)

        a1 = make_app({"pkg": "opencode", "label": "OpenCode", "source": "repo", "companions": ["opencode-desktop"]})
        a2 = make_app({"pkg": "opencode-desktop", "label": "OpenCode Desktop", "source": "repo", "companions": ["opencode"]})
        a3 = make_app({"pkg": "claude-code", "label": "Claude Code", "source": "repo"})

        with mock.patch("omabump.route_repo.repo_missing", return_value=[]), \
             mock.patch("omabump.repo_fetch.fetch") as mock_dl, \
             mock.patch("omabump.route_repo.staging.check_package"), \
             mock.patch("omabump.route_repo._remember"), \
             mock.patch("omabump.route_repo.staging.stage_and_install") as mock_stage:
            done = route_repo.install_batch(run, [(a1, "2.5.0-1"), (a2, "2.5.0-1"), (a3, "2.1.345-1")])

        self.assertEqual(done, [("opencode", "2.5.1-1"), ("opencode-desktop", "2.5.1-1"), ("claude-code", "2.1.346-1")])
        self.assertEqual(mock_dl.call_count, 3)
        mock_stage.assert_called_once()
        plan = mock_stage.call_args.args[1]
        self.assertEqual([p.name for p in plan], ["opencode", "opencode-desktop", "claude-code"])
        self.assertEqual({p.change for p in plan}, {staging.UPGRADE})
        # Each is a row's own here, none installed as another's companion.
        self.assertFalse(any(p.companion or p.row for p in plan))

    def test_ready_multi_package_batch_refuses_instead_of_already_installed(self):
        e = env.Env(plugin_dir=ROOT)
        e.pacman_lock = self.path("db.lck")
        e.paths_lock_given = True
        run = install.Run(e, Pins())
        run.req = install.Request(pkg="opencode", pkgs=["opencode", "claude-code"], all=True)
        run.now = mock.MagicMock()
        # The first already reached 2.5.1-1 while downloading; must refuse, not raise AlreadyInstalled
        run.now.package.side_effect = lambda n: {"opencode": "opencode 2.5.1-1", "claude-code": "claude-code 1-1"}[n]
        run.io.err = mock.Mock()
        plan = [staging.Package(self.put(f"{n}-{new}-x86_64.pkg.tar.zst", b"x"), n, new, "sha256", "0" * 64, "",
                                installed=old)
                for n, old, new in (("opencode", "2.5.0-1", "2.5.1-1"), ("claude-code", "1-1", "2-1"))]
        lines = {p.file: p.line for p in plan}
        with mock.patch("omabump.staging.pkgcache.package_line", lambda _env, path: lines[path]), \
             mock.patch.object(privileged, "make_run_dir", side_effect=AssertionError("root asked")):
            with self.assertRaises(Stop) as ctx:
                staging.stage_and_install(run, plan)
            self.assertEqual(ctx.exception.code, 1)
        self.assertIn("opencode 2.5.0-1 changed to opencode 2.5.1-1 while this run worked; not installing",
                      run.io.err.call_args.args[0])

    def _run_all_with(self, table, installed_map, *, mise_ls=None, forget_rc=0,
                      repo_install_fn=None, vendor_install_fn=None, mise_install_fn=None):
        e = env.Env(plugin_dir=ROOT)
        e.cache_dir = self.path("cache")
        e.state_dir = self.path("state")
        os.makedirs(e.cache_dir, mode=0o700, exist_ok=True)
        os.makedirs(e.state_dir, mode=0o700, exist_ok=True)
        run = install.Run(e, Pins())
        run.req = install.Request(pkg=table[0].pkg, pkgs=[a.pkg for a in table], all=True)
        run.io = install.Output()
        errs = []
        outs = []
        run.io.err = lambda *lines: errs.extend(lines)
        run.io.out = lambda *lines: outs.extend(lines)

        fake_asked = mock.MagicMock()
        fake_asked.of.side_effect = lambda app: installed_map.get(app.pkg)

        installers = dict(install.INSTALLERS)
        if vendor_install_fn is not None:
            installers[install.VENDOR] = vendor_install_fn
        if mise_install_fn is not None:
            installers[install.MISE] = mise_install_fn

        with mock.patch("omabump.install.apps_table", return_value=table), \
             mock.patch.object(run, "cache_ok"), \
             mock.patch("omabump.install.AskedNow", return_value=fake_asked), \
             mock.patch("omabump.install.Mise") as mock_mise_cls, \
             mock.patch("omabump.install.staging.clear_staged_left"), \
             mock.patch("omabump.install.route_repo.install_batch", side_effect=repo_install_fn) as mock_batch, \
             mock.patch.dict("omabump.install.INSTALLERS", installers, clear=True), \
             mock.patch("omabump.install.privileged.forget", return_value=forget_rc) as mock_forget, \
             mock.patch("omabump.install.procs.fg") as mock_fg:
            mock_mise_cls.return_value.ls = mise_ls or {}
            mock_mise_cls.return_value.inventory_error = ""
            exc = None
            try:
                run.run_all(["--all", *[a.pkg for a in table]])
            except Stop as stop:
                exc = stop
        return run, exc, outs, errs, mock_batch, mock_forget, mock_fg

    def test_run_all_stops_before_mise_when_sudo_forget_fails_after_repo_batch(self):
        repo_app = make_app({"pkg": "claude-code", "label": "Claude Code", "source": "repo"})
        mise_app = make_app({"pkg": "hermes", "label": "Hermes", "source": "mise", "tool": "npm:hermes"})
        mise_called = mock.MagicMock(return_value="2.0.0")

        def real_stage_repo_batch(run, batch, outcome):
            pkg = staging.Package(self.put("claude-code-2.1.347-1-x86_64.pkg.tar.zst", b"x"),
                                  "claude-code", "2.1.347-1", "sha256", "0" * 64, "", installed="2.1.346-1")

            def fake_priv_install(r, plan, hint):
                r.sudo.cached = True

            with mock.patch("omabump.staging._ready", return_value=[pkg]), \
                 mock.patch("omabump.staging._stage_and_install", side_effect=fake_priv_install), \
                 mock.patch("omabump.staging.pkgcache.clean_after_install"):
                ver = staging.stage_and_install(run, [pkg])
            outcome["claude-code"] = "updated"
            return [("claude-code", ver)]

        run, exc, outs, errs, _, mock_forget, mock_fg = self._run_all_with(
            [repo_app, mise_app],
            {"claude-code": ("claude-code", "2.1.346-1"), "hermes": ("npm:hermes", "1.0.0")},
            mise_ls={"npm:hermes": "1.0.0"},
            forget_rc=1,
            repo_install_fn=real_stage_repo_batch,
            mise_install_fn=mise_called,
        )

        self.assertIsNotNone(exc)
        self.assertEqual(exc.code, 1)
        self.assertTrue(run.sudo.cached)
        mise_called.assert_not_called()
        mock_fg.assert_not_called()
        self.assertGreaterEqual(mock_forget.call_count, 1)
        self.assertTrue(any("stopping before the next route" in line for line in errs), errs)
        self.assertTrue(any("skipping post-install check" in line for line in errs), errs)

    def test_run_all_stops_before_mise_when_sudo_forget_fails_after_vendor_route(self):
        vendor_app = make_app({"pkg": "zcode", "label": "ZCode", "source": "vendor-pkg"})
        mise_app = make_app({"pkg": "hermes", "label": "Hermes", "source": "mise", "tool": "npm:hermes"})
        mise_called = mock.MagicMock(return_value="2.0.0")

        def vendor_leaves_cached(run):
            run.sudo.cached = True
            run.sudo.forget()
            return "4.3.0-1"

        run, exc, _, errs, _, _, mock_fg = self._run_all_with(
            [vendor_app, mise_app],
            {"zcode": ("zcode", "4.2.0-1"), "hermes": ("npm:hermes", "1.0.0")},
            mise_ls={"npm:hermes": "1.0.0"},
            forget_rc=1,
            vendor_install_fn=vendor_leaves_cached,
            mise_install_fn=mise_called,
        )

        self.assertIsNotNone(exc)
        self.assertEqual(exc.code, 1)
        self.assertTrue(run.sudo.cached)
        mise_called.assert_not_called()
        mock_fg.assert_not_called()
        self.assertTrue(any("stopping before the next route" in line for line in errs), errs)

    def test_run_all_continues_to_mise_when_sudo_forget_succeeds(self):
        repo_app = make_app({"pkg": "claude-code", "label": "Claude Code", "source": "repo"})
        mise_app = make_app({"pkg": "hermes", "label": "Hermes", "source": "mise", "tool": "npm:hermes"})
        mise_called = mock.MagicMock(return_value="2.0.0")

        def repo_clears_cached(run, batch, outcome):
            run.sudo.cached = True
            run.sudo.forget()
            outcome["claude-code"] = "updated"
            return [("claude-code", "2.1.347-1")]

        run, exc, _, errs, _, mock_forget, mock_fg = self._run_all_with(
            [repo_app, mise_app],
            {"claude-code": ("claude-code", "2.1.346-1"), "hermes": ("npm:hermes", "1.0.0")},
            mise_ls={"npm:hermes": "1.0.0"},
            forget_rc=0,
            repo_install_fn=repo_clears_cached,
            mise_install_fn=mise_called,
        )

        self.assertIsNone(exc)
        self.assertFalse(run.sudo.cached)
        mise_called.assert_called_once()
        mock_forget.assert_called_once()
        mock_fg.assert_called_once()
        self.assertEqual(errs, [])


class UpdateAllResilience(Scratch):
    """What Update all goes on past, what stops it, and what it says."""

    _run_all_with = BatchRepoInstall._run_all_with

    TABLE = [make_app({"pkg": "aa", "label": "AA", "source": "repo"}),
             make_app({"pkg": "zcode", "label": "ZCode", "source": "vendor-pkg"}),
             make_app({"pkg": "hermes", "label": "Hermes", "source": "mise", "tool": "npm:hermes"})]
    HAVE = {"aa": ("aa", "1.0-1"), "zcode": ("zcode", "4.2.0-1"), "hermes": ("npm:hermes", "1.0.0")}

    def go(self, *, repo=None, vendor=None, mise=None):
        def updated(run, batch, outcome):
            outcome["aa"] = "updated"
            return [("aa", "1.2-1")]
        got = self._run_all_with(self.TABLE, self.HAVE, repo_install_fn=repo or updated,
                                 vendor_install_fn=vendor or (lambda run: "4.3.0-1"),
                                 mise_install_fn=mise or (lambda run: "2.0.0"))[:4]
        # A test may run it again: its locks go, as with the process.
        for fd in got[0].lock_fds:
            os.close(fd)
        return got

    @staticmethod
    def dies(run, *_):
        run.io.die("no luck")

    def test_goes_on_past_each_failed_route_and_exits_1(self):
        for kw, updated, failed in (({"repo": self.dies}, "ZCode 4.3.0-1, Hermes 2.0.0", "AA"),
                                    ({"vendor": self.dies}, "AA 1.2-1, Hermes 2.0.0", "ZCode"),
                                    ({"mise": self.dies}, "AA 1.2-1, ZCode 4.3.0-1", "Hermes")):
            with self.subTest(failed=failed):
                _, end, outs, errs = self.go(**kw)
                self.assertEqual(end.code, 1)
                self.assertIn(f"Updated: {updated}", outs)
                self.assertIn(f"Failed: {failed}", outs)
                self.assertFalse([ln for ln in outs if ln.startswith("Not tried")])
                self.assertIn("omabump: no luck", errs)

    def test_a_no_or_a_stopped_command_ends_it(self):
        def declined(run, *_):
            run.io.declined("you answered no")

        def stopped(run, *_):
            run.io.exit(130)
        for step, code in ((declined, 1), (stopped, 130)):
            with self.subTest(code=code):
                never = mock.Mock(side_effect=AssertionError("a later route ran"))
                _, end, outs, _ = self.go(repo=step, vendor=never, mise=never)
                self.assertEqual(end.code, code)
                self.assertIn("Failed: AA", outs)
                self.assertIn("Not tried: ZCode, Hermes", outs)

    def test_ctrl_c_at_a_later_prompt_still_says_what_was_updated(self):
        fg = procs.fg  # _run_all_with puts a mock in its place

        def cut_short(run):
            self.assertEqual(fg(["sh", "-c", CAUGHT]), 130)
            run.io.declined("pacman did not install it")
        with signals_armed():
            _, end, outs, _ = self.go(vendor=cut_short)
        self.assertEqual(end.code, 1)
        self.assertIn("Updated: AA 1.2-1", outs)
        self.assertIn("Not tried: Hermes", outs)
        self.assertIn("Restart AA to use the new versions.", outs)

    def test_signals_are_armed_again_after_each_end_it_goes_on_past(self):
        def already(run, *_):
            raise AlreadyInstalled("1.2-1")
        for first in (already, self.dies):
            with self.subTest(first=first.__name__), mock.patch.object(install.procs, "go_on") as go_on:
                calls = []
                self.go(repo=first, vendor=lambda run: calls.append(go_on.call_count) or "4.3.0-1")
                self.assertEqual(calls, [1])

    def test_go_on_arms_only_what_was_armed(self):
        procs = install.procs
        old = [signal.getsignal(s) for s in procs._SIGNALS]
        try:
            with mock.patch.object(procs, "_armed", False):
                procs.go_on()
                self.assertEqual([signal.getsignal(s) for s in procs._SIGNALS], old)
            with mock.patch.object(procs, "_armed", True):
                procs.ending()
                self.assertEqual({signal.getsignal(s) for s in procs._SIGNALS}, {procs._on_ending_signal})
                procs.go_on()
                self.assertEqual({signal.getsignal(s) for s in procs._SIGNALS}, {procs._on_signal})
                # A signal arriving while ending() holds cleanup must raise on go_on(), not be discarded.
                procs.ending()
                os.kill(os.getpid(), signal.SIGTERM)
                with self.assertRaises(procs.Signalled) as cm:
                    procs.go_on()
                self.assertEqual(cm.exception.signum, signal.SIGTERM)
                procs.stop_on_signals()
        finally:
            for sig, handler in zip(procs._SIGNALS, old):
                signal.signal(sig, handler)

    def test_a_package_pacman_cannot_say_fails_its_app_not_the_rest(self):
        def cannot(*_):
            raise QueryError("cannot tell")
        _, end, outs, errs = self.go(repo=cannot)
        self.assertEqual(end.code, 1)
        self.assertIn("omabump: cannot tell", errs)
        self.assertIn("Failed: AA", outs)
        self.assertIn("Updated: ZCode 4.3.0-1, Hermes 2.0.0", outs)
        # As the run sorts out what to update.
        run = install.Run(env.Env(plugin_dir=ROOT), Pins())
        run.io, table = mock.Mock(), self.TABLE[:2]
        tally = install.Tally(table)
        with mock.patch.object(install, "AskedNow") as asked, mock.patch.object(staging, "clear_staged_left"):
            asked.return_value.of.side_effect = [QueryError("cannot tell"), ("zcode", "4.2.0-1")]
            self.assertEqual(run._sort_out(table, tally), ([], [(table[1], "zcode", "4.2.0-1")]))
        run.io.err.assert_called_once_with("omabump: cannot tell; not updating AA")
        self.assertEqual(tally.lines()[0], "Failed: AA")

    def test_mise_unreadable_fails_its_rows_not_the_rest(self):
        with mock.patch.object(install.Run, "_attempt", autospec=True) as attempt:
            table = self.TABLE[2:]
            run = install.Run(env.Env(plugin_dir=ROOT), Pins())
            run.io = mock.Mock()
            tally = install.Tally(table)
            with mock.patch("omabump.install.Mise") as mise:
                mise.return_value.ls, mise.return_value.inventory_error = {}, "mise ls failed"
                self.assertEqual(run._sort_out(table, tally), ([], []))
            self.assertEqual(tally.lines(), ["Failed: Hermes"])
            attempt.assert_not_called()


class BatchIsolation(Scratch):
    """install_batch, each package's download and checks given (bad: {name:
    what it raises})."""

    def go(self, bad, *, meanwhile=(), late=None):
        w = World(self) if not os.path.isdir(self.path("staging")) else self.w
        self.w, run = w, w.run
        names = ("aa", "bb", "desk", "cli")
        w.installed = {n: "1.0-1" for n in names}
        apps_ = [make_app({"pkg": n, "label": n.upper(), "source": "repo", "companions": c})
                 for n, c in (("aa", []), ("bb", []), ("desk", ["cli"]))]
        run.repo.load.return_value = True
        run.repo.lookup = lambda n: ("1.2-1", f"{n}-1.2-1-x86_64.pkg.tar.zst", "a" * 64)

        def fetch(_run, w):
            n = w.package.name
            if n in bad:
                raise bad[n]

        def check(_run, pkg, **_kw):
            if pkg.name in meanwhile:
                raise AlreadyInstalled(pkg.version)
        outcome = {}
        with mock.patch.object(route_repo, "repo_missing", return_value=[]), \
             mock.patch.object(repo_fetch, "fetch", fetch), mock.patch.object(staging, "check_package", check), \
             mock.patch.object(staging, "stage_and_install", side_effect=late) as stage:
            done = route_repo.install_batch(run, [(a, "1.0-1") for a in apps_], outcome)
        self.assertEqual(stage.call_count, 1 if done or late else 0)
        if done:
            got = stage.call_args.args[1]
            self.assertEqual([p.name for p in got], [n for n, _ in done])
        return [n for n, _ in done], outcome

    def test_a_failed_package_leaves_out_only_what_needs_it(self):
        ok = "updated"
        self.assertEqual(self.go({}), (["aa", "bb", "desk", "cli"], {"aa": ok, "bb": ok, "desk": ok}))
        self.assertEqual(self.go({"aa": Stop(1)}), (["bb", "desk", "cli"], {"aa": "failed", "bb": ok, "desk": ok}))
        for half in ("desk", "cli"):
            self.assertEqual(self.go({half: Stop(1)}), (["aa", "bb"], {"aa": ok, "bb": ok, "desk": "failed"}), half)
        every = {n: Stop(1) for n in ("aa", "bb", "desk")}
        self.assertEqual(self.go(every), ([], {"aa": "failed", "bb": "failed", "desk": "failed"}))

    def test_one_installed_meanwhile_is_current(self):
        self.assertEqual(self.go({}, meanwhile=("aa",)),
                         (["bb", "desk", "cli"], {"aa": "current", "bb": "updated", "desk": "updated"}))

    def test_the_last_one_left_installed_while_sudo_asked(self):
        got = self.go({"aa": Stop(1), "desk": Stop(1)}, late=AlreadyInstalled("1.2-1"))
        self.assertEqual(got, ([], {"aa": "failed", "desk": "failed", "bb": "current"}))
        self.assertIn("BB 1.2-1 is already installed; skipping.", self.w.out)
        self.assertFalse(os.path.exists(self.path("state/rollback")))

    def test_a_stop_is_no_failure_to_go_on_past(self):
        for end in (Declined(1), Stop(130), Stop(143)):
            with self.subTest(end=end), self.assertRaises(Stop) as got:
                self.go({"aa": end})
            self.assertIs(got.exception, end)

    def test_what_was_installed_is_recorded(self):
        self.go({"aa": Stop(1)})
        self.assertEqual(sorted(os.listdir(self.path("state/rollback"))), ["bb.json", "cli.json", "desk.json"])

    def test_survived_ctrl_c_stops_update_all_and_skips_check_again(self):
        for script in (CAUGHT, CAUGHT_ALONE):
            with self.subTest(script=script):
                shutil.rmtree(self.path("staging"), ignore_errors=True)
                self.ctrl_c_in_the_batch(script)

    def ctrl_c_in_the_batch(self, script):
        w = World(self)
        w.installed = {"aa": "1.0-1", "zcode": "4.2.0-1"}
        table = [make_app({"pkg": "aa", "label": "AA", "source": "repo"}),
                 make_app({"pkg": "zcode", "label": "ZCode", "source": "vendor-pkg"})]
        vendor_called = []

        def fake_batch(run, specs, outcome):
            outcome["aa"] = "updated"
            self.assertEqual(procs.fg(["sh", "-c", script]), 130)
            return [("aa", "1.2-1")]

        w.run.req = install.Request(pkg="aa", pkgs=["aa", "zcode"], all=True)
        w.run.io = install.Output()
        outs = []
        w.run.io.out = lambda *lines: outs.extend(lines)
        w.run.io.err = lambda *lines: None
        asked = mock.MagicMock()
        asked.of.side_effect = lambda a: (a.pkg, w.installed[a.pkg])
        with mock.patch("omabump.install.apps_table", return_value=table), \
             mock.patch.object(w.run, "cache_ok"), \
             mock.patch("omabump.install.AskedNow", return_value=asked), \
             mock.patch("omabump.install.staging.clear_staged_left"), \
             mock.patch("omabump.install.route_repo.install_batch", side_effect=fake_batch), \
             mock.patch.dict("omabump.install.INSTALLERS", {install.VENDOR: lambda r: vendor_called.append(1)}), \
             mock.patch.object(w.run, "check_again") as check_again:
            with signals_armed(), self.assertRaises(Stop) as cm:
                w.run.run_all(["--all", "aa", "zcode"])
        for fd in w.run.lock_fds:
            os.close(fd)
        self.assertEqual(cm.exception.code, 130)
        self.assertTrue(cm.exception.cancelled)
        self.assertEqual(vendor_called, [])
        check_again.assert_not_called()
        self.assertTrue(any("Not tried: ZCode" in line for line in outs), outs)

    def test_a_download_ctrl_c_ended_starts_no_other(self):
        for script in (CAUGHT_ALONE, f'while [ "$1" != -o ]; do shift; done; echo x >"$2"; {FINISHED}'):
            with self.subTest(script=script):
                shutil.rmtree(self.path("staging"), ignore_errors=True)
                self.download_ctrl_c(script)
                os.unlink(self.path("curls"))

    def download_ctrl_c(self, script):
        w = World(self)
        w.installed = {"aa": "1.0-1", "bb": "1.0-1"}
        w.run.repo.load.return_value = True
        w.run.repo.lookup = lambda n: ("1.2-1", f"{n}-1.2-1-x86_64.pkg.tar.zst", "a" * 64)
        specs = [(make_app({"pkg": n, "label": n, "source": "repo"}), "1.0-1") for n in w.installed]
        self.program("curl", f"echo curl >>{self.path('curls')}\n{script}\n")
        with self.bin_path(), mock.patch.object(route_repo, "repo_missing", return_value=[]), \
             signals_armed(), self.assertRaises(procs.Signalled) as got:
            route_repo.install_batch(w.run, specs)
        self.assertEqual(got.exception.signum, signal.SIGINT)
        with open(self.path("curls"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "curl\n")

    def test_signature_file_rejects_symlink_and_fifo(self):
        from omabump import signature
        real = self.put("real.sig", b"sig")
        link = self.path("link.sig")
        os.symlink(real, link)
        self.assertIn("cannot read signature file", signature._check_sig_file(link))
        fifo = self.path("pipe.sig")
        os.mkfifo(fifo)
        self.assertIn("not a regular file", signature._check_sig_file(fifo))

    def test_rollback_server_falls_back_from_503_to_second_mirror(self):
        w = World(self)
        w.run.repo = mock.MagicMock()
        w.run.repo.server_find.return_value = 0
        w.run.repo.servers = ["https://m1.example/x86_64", "https://m2.example/x86_64"]
        w.run.net = mock.MagicMock()
        r503 = mock.MagicMock(rc=0, line="503")
        r200 = mock.MagicMock(rc=0, line="200")
        w.run.net.fetch.side_effect = [r503, r200]
        it = rollback.Item(name="aa", version="1.0-1", file="aa-1.0-1-x86_64.pkg.tar.zst",
                           sha256="a" * 64, installed="1.2-1")
        self.assertEqual(route_repo._rollback_server(w.run, [it]), "https://m2.example/x86_64")

    def test_unreadable_companion_fails_only_its_app_in_batch_select(self):
        w = World(self)
        w.installed = {"aa": "1.0-1", "bb": "1.0-1", "desk": "1.0-1", "cli": "1.0-1"}
        apps_ = [make_app({"pkg": n, "label": n.upper(), "source": "repo", "companions": c})
                 for n, c in (("desk", ["cli"]), ("bb", []))]
        w.run.repo.load.return_value = True
        w.run.repo.lookup = lambda n: ("1.2-1", f"{n}-1.2-1-x86_64.pkg.tar.zst", "a" * 64)
        real_pkg = w.run.now.package

        def flaky(name):
            if name == "cli":
                raise QueryError("cannot tell whether cli is installed")
            return real_pkg(name)

        w.run.now.package = flaky
        outcome = {}
        with mock.patch.object(route_repo, "repo_missing", return_value=[]), \
             mock.patch.object(repo_fetch, "fetch"), mock.patch.object(staging, "check_package"), \
             mock.patch.object(staging, "stage_and_install") as stage:
            done = route_repo.install_batch(w.run, [(a, "1.0-1") for a in apps_], outcome)
        self.assertEqual(done, [("bb", "1.2-1")])
        self.assertEqual(outcome, {"desk": "failed", "bb": "updated"})
        self.assertEqual(stage.call_count, 1)

    def test_unreadable_post_install_query_after_nonzero_pacman_declines(self):
        w = World(self)
        w.pacman = "no"
        real_pkg = w.package
        after_pacman = [False]
        orig_install = w.pacman_install

        def fake_install(staged):
            after_pacman[0] = True
            return orig_install(staged)

        def flaky(name):
            if after_pacman[0]:
                raise QueryError("cannot tell whether foo is installed")
            return real_pkg(name)

        w.pacman_install = fake_install
        w.run.now.package = flaky
        got = []

        def run_it():
            try:
                route_repo.install_rollback(w.run, "1.0-1", w.items)
            except Stop as e:
                got.append(e)
                raise

        w.go(call=run_it)
        self.assertEqual(len(got), 1)
        self.assertIsInstance(got[0], Declined)

    def test_failed_make_run_dir_disowns_inside_sudo_block(self):
        w = World(self)
        seen_ours = []
        orig_root = staging.StagedCopy.root

        @contextlib.contextmanager
        def spy_root(self_copy, who):
            with orig_root(self_copy, who):
                yield
            seen_ours.append((who, self_copy.ours))

        w.make_run_dir = lambda _rdir: 1
        with mock.patch.object(staging.StagedCopy, "root", spy_root):
            self.assertEqual(w.go(), 1)
        self.assertEqual(seen_ours, [("sudo", False)])

    def test_fg_stop_on_signal_kills_child_when_signal_arrives_during_mask_restore(self):
        marker = self.path("child.alive")
        script = f'sleep 0.2; echo alive >"{marker}"'
        real_mask = signal.pthread_sigmask
        parent = os.getpid()
        fired = [False]

        def unmask_and_signal(how, mask):
            res = real_mask(how, mask)
            if os.getpid() == parent and how == signal.SIG_SETMASK and not fired[0]:
                fired[0] = True
                raise procs.Signalled(signal.SIGTERM)
            return res

        with signals_armed(), mock.patch.object(procs.signal, "pthread_sigmask", side_effect=unmask_and_signal), \
             self.assertRaises(procs.Signalled):
            procs.fg(["sh", "-c", script], stop_on_signal=True)
        import time
        time.sleep(0.3)
        self.assertFalse(os.path.exists(marker))

    def test_view_skip_version_uses_repo_when_update_and_build_both_apply(self):
        r = {
            "pkg": "opencode", "label": "OpenCode", "source": "repo", "section": "cli",
            "installedName": "opencode", "installed": "2.6.5-1", "latest": "2.6.7",
            "repoVersion": "2.6.6-1", "vendorVersion": "2.6.7", "versionFrom": "feed",
            "updateAvailable": True, "installable": True, "ahead": True, "buildable": True,
        }
        v = view.row_view(r)
        self.assertEqual(v["offered"], "2.6.6")
        self.assertEqual(v["skip"], "2.6.6-1")
        self.assertEqual(v["latest"], "2.6.7")

    def test_what_k_skips_stays_skipped_when_the_repo_has_an_epoch(self):
        # The feed names the repo's release without its epoch: a skip of
        # that would sort below the version the row's quiet is held against.
        app = make_app({"pkg": "opencode", "label": "OpenCode", "source": "repo",
                        "feed": {"type": "npm", "package": "opencode-ai"}})

        def made(skipped):
            return row.derive(app, ("opencode", "1:2.6.5-1"), row.Stored.read({}),
                              Given(latest="2.6.6", repo_version="1:2.6.6-1"), Settings(skipped=skipped))
        r = made({})
        skip = view.row_view(r.to_json())["skip"]
        self.assertEqual((r.latest, r.quiet, skip), ("2.6.6", False, "1:2.6.6-1"))
        r = made({"opencode": skip})
        self.assertEqual((r.skipped, r.quiet, r.skip_ended), (True, True, ""))


class ShippedCatalogCursor(unittest.TestCase):
    def test_cursor_bin_in_shipped_apps_with_existing_icons(self):
        table = apps.apps_table(os.path.join(ROOT, "apps.json"), "/nonexistent/apps.json", lambda _: None)
        cursor = next((a for a in table if a.pkg == "cursor-bin"), None)
        self.assertIsNotNone(cursor)
        self.assertEqual(cursor.source, "repo")
        self.assertEqual(cursor.section, "desktop")
        self.assertTrue(os.path.isfile(os.path.join(ROOT, cursor.icon)))
        self.assertTrue(os.path.isfile(os.path.join(ROOT, cursor.icon_light)))


if __name__ == "__main__":
    unittest.main()
