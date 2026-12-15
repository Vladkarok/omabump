"""Unit tests for v0.8.0 features: Update all (--all), Rollback (--rollback),
and cursor-bin in apps.json."""

import json
import os
import unittest
from unittest import mock

from omabump import apps, env, install, local, rollback, route_repo, row, staging, view
from omabump.output import Stop
from omabump.settings import Pins, Settings
from unit_helpers import ROOT, FakeHere, Given, Scratch, make_app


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


class InstallArgsAndStagingRollback(Scratch):
    def _make_run(self, *, prepare=False, rollback_flag=False):
        e = env.Env(plugin_dir=ROOT)
        e.staging_owner = str(os.getuid())
        e.pacman_lock = self.path("db.lck")
        e.paths_lock_given = True
        e.pacman_local_dir = self.path("local")
        e.paths_local_given = True
        e.pacman_cache_dir = self.path("cache")
        e.paths_cache_given = True
        run = install.Run(e, Pins())
        run.req = install.Request(pkg="foo", pkgs=["foo"], prepare=prepare, rollback=rollback_flag)
        run.io.prepare = prepare
        run.now = mock.MagicMock()
        return run

    def test_parse_args_all_and_rollback(self):
        io = install.Output()
        r1 = install.parse_args(["--rollback", "antigravity"], io)
        self.assertTrue(r1.rollback)
        self.assertEqual(r1.pkg, "antigravity")

        r2 = install.parse_args(["--prepare", "--all", "claude-code", "openai-codex"], io)
        self.assertTrue(r2.all)
        self.assertTrue(r2.prepare)
        self.assertEqual(r2.pkgs, ["claude-code", "openai-codex"])

        with self.assertRaises(Stop) as ctx:
            install.parse_args(["claude-code", "openai-codex"], io)
        self.assertEqual(ctx.exception.code, 2)

    def test_install_rollback_prepare_and_real_keeps_cache_files(self):
        os.makedirs(self.path("cache"), mode=0o755, exist_ok=True)
        pkg_file = self.put("cache/foo-1.0-1-x86_64.pkg.tar.zst", b"archive", 0o644)
        sig_file = self.put("cache/foo-1.0-1-x86_64.pkg.tar.zst.sig", b"sig", 0o644)
        items = [("foo", "2.0-1", "1.0-1", pkg_file, sig_file)]

        sig_ok = mock.MagicMock(ok=True, signer="Omarchy", error="")

        # --prepare stops cleanly before sudo
        run_prep = self._make_run(prepare=True, rollback_flag=True)
        run_prep.now.package.return_value = "foo 2.0-1"
        with mock.patch("omabump.staging.root_dir_why_not", return_value=""), \
             mock.patch("omabump.staging.ancestors_why_not", return_value=""), \
             mock.patch("omabump.staging.pkgcache.package_line", return_value="foo 1.0-1"), \
             mock.patch("omabump.staging.package_signature", return_value=sig_ok), \
             mock.patch("omabump.staging.require_root_owners"), \
             mock.patch("omabump.staging.privileged.pacman_install") as mock_pac:
            with self.assertRaises(Stop) as ctx:
                staging.install_rollback(run_prep, items)
            self.assertEqual(ctx.exception.code, 0)
            mock_pac.assert_not_called()

        # Real rollback installs via privileged.pacman_install, forgets sudo, and keeps cache intact
        run_real = self._make_run(prepare=False, rollback_flag=True)
        run_real.now.package.side_effect = ["foo 2.0-1", "foo 2.0-1", "foo 1.0-1"]
        with mock.patch("omabump.staging.root_dir_why_not", return_value=""), \
             mock.patch("omabump.staging.ancestors_why_not", return_value=""), \
             mock.patch("omabump.staging.pkgcache.package_line", return_value="foo 1.0-1"), \
             mock.patch("omabump.staging.package_signature", return_value=sig_ok), \
             mock.patch("omabump.staging.require_root_owners"), \
             mock.patch("omabump.staging.privileged.pacman_install", return_value=0) as mock_pac, \
             mock.patch("omabump.install.privileged.forget", return_value=0) as mock_forget:
            ver = staging.install_rollback(run_real, items)
        self.assertEqual(ver, "1.0-1")
        mock_pac.assert_called_once_with((pkg_file,))
        mock_forget.assert_called_once()
        self.assertTrue(os.path.isfile(pkg_file))
        self.assertTrue(os.path.isfile(sig_file))

    def test_install_rollback_refuses_bad_signature(self):
        os.makedirs(self.path("cache"), mode=0o755, exist_ok=True)
        pkg_file = self.put("cache/foo-1.0-1-x86_64.pkg.tar.zst", b"archive", 0o644)
        sig_file = self.put("cache/foo-1.0-1-x86_64.pkg.tar.zst.sig", b"sig", 0o644)
        items = [("foo", "2.0-1", "1.0-1", pkg_file, sig_file)]
        run = self._make_run(rollback_flag=True)
        run.now.package.return_value = "foo 2.0-1"
        sig_bad = mock.MagicMock(ok=False, signer="", error="untrusted key")
        with mock.patch("omabump.staging.root_dir_why_not", return_value=""), \
             mock.patch("omabump.staging.ancestors_why_not", return_value=""), \
             mock.patch("omabump.staging.pkgcache.package_line", return_value="foo 1.0-1"), \
             mock.patch("omabump.staging.package_signature", return_value=sig_bad), \
             mock.patch("omabump.staging.privileged.pacman_install") as mock_pac:
            with self.assertRaises(Stop) as ctx:
                staging.install_rollback(run, items)
            self.assertEqual(ctx.exception.code, 1)
            mock_pac.assert_not_called()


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
             mock.patch("omabump.route_repo._download") as mock_dl, \
             mock.patch("omabump.route_repo.staging.stage_and_install") as mock_stage:
            done = route_repo.install_batch(run, [(a1, "2.5.0-1"), (a2, "2.5.0-1"), (a3, "2.1.345-1")])

        self.assertEqual(done, [("opencode", "2.5.1-1"), ("opencode-desktop", "2.5.1-1"), ("claude-code", "2.1.346-1")])
        self.assertEqual(mock_dl.call_count, 3)
        mock_stage.assert_called_once()
        primary = mock_stage.call_args.args[1]
        extras = mock_stage.call_args.kwargs["extras"]
        self.assertEqual(primary.name, "opencode")
        self.assertEqual([x.name for x in extras], ["opencode-desktop", "claude-code"])
        self.assertTrue(primary.companion)
        self.assertTrue(all(x.companion for x in extras))

    def test_ready_multi_package_batch_refuses_instead_of_already_installed(self):
        e = env.Env(plugin_dir=ROOT)
        e.pacman_lock = self.path("db.lck")
        e.paths_lock_given = True
        run = install.Run(e, Pins())
        run.req = install.Request(pkg="opencode", pkgs=["opencode", "claude-code"], all=True)
        run.now = mock.MagicMock()
        # Primary already reached 2.5.1-1 while downloading; must refuse, not raise AlreadyInstalled
        run.now.package.return_value = "opencode 2.5.1-1"
        pkg = staging.Package(self.put("opencode-2.5.1-1-x86_64.pkg.tar.zst", b"x"),
                              "opencode", "2.5.1-1", "sha256", "0" * 64, "", installed="2.5.0-1", companion=True)
        with mock.patch("omabump.staging.pkgcache.package_line", return_value="opencode 2.5.1-1"):
            with self.assertRaises(Stop) as ctx:
                staging._ready(run, pkg, has_extras=True)
            self.assertEqual(ctx.exception.code, 1)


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
