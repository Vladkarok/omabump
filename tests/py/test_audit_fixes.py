"""Regression tests for backend integrity, rollback and security fixes."""

import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from omabump import apps, install, installed, local, notify, procs, repo, route_build, route_mise, route_repo, route_self, route_vendor, row, staging, view
from omabump.apps import App
from omabump.env import Env
from omabump.output import Stop
from omabump.procs import Result

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class AuditBackendFixes(unittest.TestCase):

    def test_view_short_survives_malformed_build_hold_args(self):
        self.assertEqual(view._short({"key": "build.hold", "args": 42}), {"key": "build.hold", "args": 42})
        self.assertEqual(view._short({"key": "build.hold", "args": None}), {"key": "build.hold", "args": None})
        self.assertEqual(view._short("plain"), "plain")
        self.assertEqual(
            view._short({"key": "build.hold", "args": ["24", {"date": 100}]}),
            {"key": "build.holdShort", "args": [{"date": 100}]},
        )

    def test_vendor_feed_sha512_strips_quotes(self):
        body = (
            "files:\n"
            "  - url: 'https://example.com/app-1.0.pkg.tar.zst'\n"
            "    sha512: \"YWJjZA==\"\n"
        )
        got = route_vendor._feed_sha512(body, "https://example.com/app-1.0.pkg.tar.zst", "app-1.0.pkg.tar.zst")
        self.assertEqual(got, "YWJjZA==")

    def test_pacman_line_records_error_when_not_busy(self):
        env = Env("/tmp/plugin")
        with mock.patch.object(env, "pacman_busy", return_value=False), \
                mock.patch.object(procs, "run", return_value=Result(1, b"", b"error: config file broken\n")) as m:
            inv = installed.Installed(env, None)
            self.assertIsNone(inv.pacman_line("claude-desktop"))
            self.assertIn("pacman -Q failed (exit 1)", inv.pacman_error)
            self.assertIn("config file broken", inv.pacman_error)
            # Does not spam per-package pacman -Q calls after bulk failure.
            self.assertIsNone(inv.pacman_line("codex"))
            self.assertEqual(m.call_count, 1)

    def test_repo_load_falls_back_to_second_https_mirror(self):
        env = Env("/tmp/plugin")
        r = repo.Repo(env)
        servers_out = b"https://dead.example/omarchy\nhttps://live.example/omarchy\n"
        calls = []

        def fake_fetch(args, max_size=None):
            calls.append(args[1])
            if "dead.example" in args[1]:
                return Result(28, b"", b"")
            return Result(0, b"db-bytes", b"")

        net = mock.Mock()
        net.fetch.side_effect = fake_fetch
        with mock.patch.object(procs, "run") as prun:
            prun.side_effect = [
                Result(0, servers_out, b""),
                Result(0, b"%FILENAME%\napp-1.0-1-x86_64.pkg.tar.zst\n%NAME%\napp\n%VERSION%\n1.0-1\n%ARCH%\nx86_64\n%SHA256SUM%\n" + b"a" * 64 + b"\n", b""),
            ]
            ok = r.load(net, "x86_64")
        self.assertTrue(ok)
        self.assertEqual(r.server, "https://live.example/omarchy")
        self.assertEqual(calls, ["https://dead.example/omarchy/omarchy.db", "https://live.example/omarchy/omarchy.db"])

    def test_route_self_strips_git_dir_env_and_uses_no_overwrite_ignore(self):
        run = mock.Mock()
        run.env = Env("/tmp/plugin")
        with mock.patch.dict("os.environ", {"GIT_DIR": "/tmp/other/.git", "GIT_WORK_TREE": "/tmp/other"}):
            with mock.patch.object(procs, "run", return_value=Result(0, b"ok\n", b"")) as prun:
                route_self.self_git(run, "status")
                env_passed = prun.call_args.kwargs["env"]
                self.assertNotIn("GIT_DIR", env_passed)
                self.assertNotIn("GIT_WORK_TREE", env_passed)
            with mock.patch.object(procs, "signals_held", return_value=mock.MagicMock(__enter__=lambda s: [], __exit__=lambda *a: False)), \
                    mock.patch.object(procs, "run", return_value=Result(0, b"", b"")) as prun, \
                    mock.patch.object(route_self, "not_landed", return_value=""), \
                    mock.patch.object(procs, "fg", return_value=0):
                route_self.merge(run, "abc123", "def456", standalone=True)
                argv = prun.call_args_list[0].args[0]
                self.assertIn("--no-overwrite-ignore", argv)

    def test_route_repo_retries_pending_companion_when_primary_current(self):
        run = mock.Mock()
        run.req = install.Request(pkg="opencode")
        run.pkg = "opencode"
        run.label = "OpenCode"
        run.installed = "1.2.0-1"
        run.installed_name = "opencode"
        run.app = App(pkg="opencode", source="repo", companions=("opencode-desktop",))
        run.net = mock.Mock(arch="x86_64")
        run.repo = mock.Mock(server="https://pkgs.omarchy.org/edge/x86_64")
        run.repo.load.return_value = True
        run.repo.lookup.side_effect = lambda name: {
            "opencode": ("1.2.0-1", "opencode-1.2.0-1-x86_64.pkg.tar.zst", "a" * 64),
            "opencode-desktop": ("1.2.0-1", "opencode-desktop-1.2.0-1-x86_64.pkg.tar.zst", "b" * 64),
        }.get(name)
        run.now = mock.Mock(replaces_other=False)
        run.now.package.side_effect = lambda name: "opencode-desktop 1.1.0-1" if name == "opencode-desktop" else None

        with mock.patch.object(route_repo, "require_tools"), \
                mock.patch.object(route_repo, "_install", return_value=[]) as inst:
            got = route_repo.install(run)
        self.assertEqual(got, "1.2.0-1")
        run.now.nothing_newer.assert_not_called()
        inst.assert_called_once()
        # As the companion it is, never as the row's own.
        self.assertEqual([(w.package.name, w.package.companion, w.package.row) for w in inst.call_args.args[1]],
                         [("opencode-desktop", True, False)])

    def test_route_mise_does_not_run_mise_up_when_ls_fails(self):
        run = mock.Mock()
        run.installed_name = "codex"
        run.installed = "1.0.0"
        run.label = "Codex"
        run.app = App(pkg="mise:codex", source="mise")
        run.env = Env("/tmp/plugin")
        run.net = mock.Mock()
        run.io = install.Output()
        mise = mock.Mock()
        mise.inventory_error = ""
        mise.row.return_value = {"state": "update", "latest": "1.1.0"}
        mise.run.return_value = Result(0, b"", b"")

        def fake_load(outdated, apps, only=None):
            if not outdated:
                mise.inventory_error = "mise ls failed"

        mise.load.side_effect = fake_load
        run.mise = mise
        with mock.patch("sys.stderr", new_callable=io.StringIO), \
                mock.patch("sys.stdout", new_callable=io.StringIO):
            with self.assertRaises(Stop):
                route_mise.install(run)
        # Only `mise install` ran; `mise up` was never called.
        self.assertEqual(mise.run.call_count, 1)
        self.assertEqual(mise.run.call_args.args[0], "install")

    def test_route_build_refuses_downgrading_explicit_pkg_to_asdeps(self):
        run = mock.Mock()
        run.pkg = "demo"
        run.env = Env("/tmp/plugin")
        run.net = mock.Mock(arch="x86_64")
        run.io = install.Output()
        srcinfo = "pkgbase = demo\n\tmakedepends = libfoo.so=2-64\npkgname = demo\n"
        qei = b"Name            : libfoo\nProvides        : libfoo.so=1-64\n\n"
        with mock.patch.object(procs, "run") as prun, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            prun.side_effect = [
                Result(127, b"libfoo.so=2-64\n", b""),
                Result(0, qei, b""),
            ]
            with self.assertRaises(Stop):
                route_build.build_deps(run, srcinfo)
        self.assertIn("libfoo is explicitly installed", err.getvalue())

    def test_check_again_skipped_if_sudo_cached_remains_true(self):
        run = install.Run(Env("/tmp/plugin"), mock.Mock())
        run.sudo.cached = True
        with mock.patch.object(procs, "fg") as pfg, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            run.check_again()
        pfg.assert_not_called()
        self.assertIn("sudo -k", err.getvalue())

    def test_env_ignores_relative_xdg_and_falls_back_when_home_unset(self):
        with mock.patch.dict(os.environ, {"HOME": "", "XDG_STATE_HOME": "relative/state", "XDG_CONFIG_HOME": "rel/cfg"}, clear=False):
            env = Env("/tmp/plugin")
        self.assertTrue(env.home.startswith("/"))
        self.assertTrue(env.state_dir.startswith(env.home + "/.local/state/"))
        self.assertTrue(env.user_apps.startswith(env.home + "/.config/"))

    def test_user_apps_ok_distinguishes_invalid_json_from_non_array(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "apps.json")
            with open(p, "w") as f:
                f.write("{bad")
            msgs = []
            self.assertIsNone(apps.user_apps_ok(p, msgs.append))
            self.assertTrue(msgs and "invalid JSON" in msgs[0])
            with open(p, "w") as f:
                f.write('{"a": 1}')
            msgs.clear()
            self.assertIsNone(apps.user_apps_ok(p, msgs.append))
            self.assertTrue(msgs and "not a JSON array" in msgs[0])

    def test_notify_warns_once_when_notify_send_missing(self):
        with tempfile.TemporaryDirectory() as d:
            env = Env("/tmp/plugin")
            env.notified_file = os.path.join(d, "notified.json")
            n = notify.Notifications(env, d, False)
            row = mock.Mock(
                pkg="claude-desktop", label="Claude Desktop", source="repo", held=False,
                self_updating=False, latest="1.2.0", repo_new=True, repo_version="1.2.0-1",
                ahead=False, update=True, error="", quiet=False, buildable=False,
                installed="1.1.0", installable=True,
            )
            with mock.patch.object(procs, "run", return_value=Result(127, b"", b"")), \
                    mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertTrue(n.row(row))
                self.assertTrue(n.row(row))
            self.assertEqual(err.getvalue().count("notify-send not found"), 1)

    def test_manifest_defaults_and_bounds_match_js_and_qml(self):
        with open(os.path.join(ROOT, "manifest.json")) as f:
            manifest = json.load(f)["barWidget"]
        defaults = manifest["defaults"]
        schema = {item["key"]: item for item in manifest["schema"]}
        for key, item in schema.items():
            self.assertEqual(defaults[key], item["defaultValue"], f"manifest default mismatch for {key}")

        def read_text(name):
            with open(os.path.join(ROOT, name)) as f:
                return f.read()

        model_js = read_text("Model.js")
        sched_js = read_text("Scheduler.js")
        main_qml = read_text("Main.qml")
        panel_qml = read_text("Panel.qml")
        settings_qml = read_text("SettingsView.qml")
        check_py = read_text("lib/omabump/check.py")

        # Check refreshIntervalSec bounds & default across manifest, Model.js, Scheduler.js, SettingsView.qml
        iv = schema["refreshIntervalSec"]
        self.assertIn(f"refreshIntervalSec: {iv['defaultValue']},", model_js)
        self.assertIn(f"refreshIntervalMin: {iv['min']},", model_js)
        self.assertIn(f"refreshIntervalMax: {iv['max']},", model_js)
        self.assertIn(f"intervalSec: {iv['defaultValue']}", sched_js)
        self.assertIn("property int refreshIntervalSec: Model.defaults.refreshIntervalSec", settings_qml)

        # Check boolean defaults in Model.js defaults object and QML references
        for key in ("showCli", "barIconOnlyWithUpdates", "notify", "buildAhead"):
            self.assertIn(f"{key}: {str(defaults[key]).lower()}", model_js)
            self.assertRegex(settings_qml, rf'key: "{key}", fallback: Model\.defaults\.{key}')
        self.assertIn('boolSetting(settings, "notify", Model.defaults.notify)', main_qml)
        self.assertIn('boolSetting(root.settings, "barIconOnlyWithUpdates", Model.defaults.barIconOnlyWithUpdates)', panel_qml)

        # Check Python checker defaults match manifest.json
        self.assertIn("s.notify is not False" if defaults["notify"] else "s.notify is True", check_py)
        self.assertIn("s.show_cli is not False" if defaults["showCli"] else "s.show_cli is True", check_py)
        self.assertIn("s.build_ahead is not False" if defaults["buildAhead"] else "s.build_ahead is True", check_py)

        # Section ordering contract between Python apps.SECTIONS and Model.js panelLayout
        self.assertEqual(apps.SECTIONS, ("desktop", "cli", "plugin"))
        self.assertIn("rows: desktop.concat(cli).concat(plugin)", model_js)

    def test_repo_load_falls_back_on_corrupt_http_200_db(self):
        env = Env("/tmp/plugin")
        r = repo.Repo(env)
        servers_out = b"https://corrupt.example/omarchy\nhttps://healthy.example/omarchy\n"
        good_desc = b"%FILENAME%\napp-1.0-1-x86_64.pkg.tar.zst\n%NAME%\napp\n%VERSION%\n1.0-1\n%ARCH%\nx86_64\n%SHA256SUM%\n" + b"a" * 64 + b"\n"
        net = mock.Mock()
        net.fetch.side_effect = [Result(0, b"not-a-tar", b""), Result(0, b"good-tar", b"")]
        with mock.patch.object(procs, "run") as prun:
            prun.side_effect = [
                Result(0, servers_out, b""),
                Result(1, b"", b"bsdtar: truncated"),
                Result(0, good_desc, b""),
            ]
            ok = r.load(net, "x86_64")
        self.assertTrue(ok)
        self.assertEqual(r.server, "https://healthy.example/omarchy")

    def test_kept_stale_clears_buildable_and_switchable(self):
        old = {
            "pkg": "demo", "source": "repo", "label": "Demo",
            "installed": "1.0-1", "latest": "2.0-1", "update": True,
            "installable": True, "buildable": True, "switchable": True,
        }
        stale = row.kept_stale(old, "pacman -Q failed")
        self.assertTrue(stale["stale"])
        self.assertFalse(stale["installable"])
        self.assertFalse(stale["buildable"])
        self.assertFalse(stale["switchable"])
        self.assertEqual(stale["error"], "pacman -Q failed")

    def test_route_repo_companion_only_returns_primary_version(self):
        run = mock.Mock()
        run.req = install.Request(pkg="opencode")
        run.pkg = "opencode"
        run.label = "OpenCode"
        run.installed = "2.0-1"
        run.installed_name = "opencode"
        run.app = App(pkg="opencode", source="repo", companions=("opencode-desktop",))
        run.net = mock.Mock(arch="x86_64")
        run.repo = mock.Mock(server="https://pkgs.omarchy.org/edge/x86_64")
        run.repo.load.return_value = True
        run.repo.lookup.side_effect = lambda name: {
            "opencode": ("2.0-1", "opencode-2.0-1-x86_64.pkg.tar.zst", "a" * 64),
            "opencode-desktop": ("7.0-1", "opencode-desktop-7.0-1-x86_64.pkg.tar.zst", "b" * 64),
        }.get(name)
        run.now = mock.Mock(replaces_other=False)
        run.now.package.side_effect = lambda name: "opencode-desktop 6.0-1" if name == "opencode-desktop" else None
        with mock.patch.object(route_repo, "require_tools"), \
                mock.patch.object(route_repo, "_install", return_value=[]):
            got = route_repo.install(run)
        self.assertEqual(got, "2.0-1")

    def test_guard_raises_already_installed_for_a_companion_alone(self):
        run = mock.Mock()
        run.now.package.return_value = "comp 2.0-1"
        pkg = staging.Package(file="/tmp/comp.pkg.tar.zst", name="comp", version="2.0-1", installed="1.0-1",
                              companion=True)
        cleaned = []
        with self.assertRaises(staging.AlreadyInstalled) as cm:
            staging.guard(run, [pkg], "after", before=lambda: cleaned.append(True))
        self.assertEqual(cm.exception.have, "2.0-1")
        self.assertEqual(cleaned, [True])

    def test_local_detects_mid_transaction_pacman_busy(self):
        env = Env("/tmp/plugin")
        busy_calls = iter([False, True, False])
        with mock.patch.object(env, "pacman_busy", side_effect=lambda: next(busy_calls)), \
                mock.patch.object(procs, "run", return_value=Result(1, b"", b"")):
            inv = installed.Installed(env, None)
            self.assertIsNone(inv.pacman_line("demo"))
            self.assertTrue(inv.saw_busy)


if __name__ == "__main__":
    unittest.main()
