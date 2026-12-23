"""omabump.install's rule refusals, asked directly at each phase of a run
(copy, entry, route) as tests/install.sh's rule() asks bash's rule_refusal,
and the staging run directory's name (what bash's mktemp guard checks). A
run reaching these is covered by tests/contract (install/refuse-*,
install/selfupdate-*, install/blocked-prepare)."""

import contextlib
import io
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from omabump import install, privileged, procs, staging
from omabump.env import Env
from omabump.output import Stop
from omabump.rules import update_blocked
from omabump.settings import load_pins

APPS = [
    {"pkg": "testapp", "label": "Test App", "source": "vendor-pkg", "installed": ["testapp", "testapp-bin"],
     "feed": {"type": "latest-yml", "url": "https://example.invalid/latest.yml"},
     "vendorPkg": "https://example.invalid/testapp-{version}-1-x86_64.pkg.tar", "checksum": "feed"},
    {"pkg": "testpkg", "label": "Test Pkg", "source": "repo", "build": True, "installed": ["testpkg", "testpkg-bin"]},
    {"pkg": "mise:testtool", "label": "Test Tool", "source": "mise", "tool": "testtool"},
    {"pkg": "blockedapp", "label": "Blocked App", "source": "repo", "build": True,
     "updateBlocked": "a known problem in its install script, see x#1"},
    {"pkg": "selfapp", "label": "Self App", "source": "repo", "build": True,
     "appImage": "~/.local/share/selfapp/Self.AppImage"},
    {"pkg": "npmapp", "label": "Npm App", "source": "repo", "build": True,
     "npmPackage": "~/.npmapp/lib/node_modules/npmapp", "selfUpdate": "run npmapp update",
     "updateBlocked": "its package is the seed"},
    {"pkg": "indapp", "label": "Ind App", "source": "indicator"},
    {"pkg": "rpapp", "label": "Rp App", "source": "repo", "installed": ["rpapp", "rpapp-bin"]},
]


class FakeMise:
    """No mise tool installed, and nothing run."""

    def __init__(self, env, net):
        self.ls = {}

    def load(self, *args):
        pass


class Refusals(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.home = os.path.join(t, "home")
        self.plugin = os.path.join(t, "plugin")
        os.makedirs(os.path.join(self.home, ".config", "omarchy", "omabump"))
        os.makedirs(self.plugin)
        with open(os.path.join(self.plugin, "apps.json"), "w") as f:
            f.write("[]\n")
        with open(os.path.join(self.plugin, "manifest.json"), "w") as f:
            f.write('{"version": "0.4.0"}\n')
        with open(os.path.join(self.home, ".config", "omarchy", "omabump", "apps.json"), "w") as f:
            json.dump(APPS, f)
        env = {"HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, ".config"),
               "XDG_STATE_HOME": os.path.join(t, "state"), "XDG_CACHE_HOME": os.path.join(t, "cache")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        self.installed = {}
        self.calls = []
        patches = [mock.patch.object(procs, "run", self.fake_run), mock.patch.object(install, "Mise", FakeMise)]
        # Nothing here may run as root: every privileged call fails the test.
        for name in ("make_staging_dir", "make_run_dir", "copy_to_stage", "pacman_install", "unstage",
                     "unstage_unattended", "unstage_recorded", "remove_orphan_link", "forget", "install_build_deps"):
            patches.append(mock.patch.object(privileged, name, side_effect=AssertionError(f"privileged.{name}")))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, argv, **kw):
        """pacman -Q -- <name> from self.installed, and 7z reading an
        AppImage's version (never running it) failing; anything else fails
        the test."""
        self.calls.append(argv)
        if argv[0] == "7z":
            return procs.Result(2, b"", b"")
        if [argv[0].rsplit("/", 1)[-1]] + argv[1:3] != ["pacman", "-Q", "--"]:
            raise AssertionError(f"ran {argv}")
        v = self.installed.get(argv[3])
        if v is None:
            return procs.Result(1, b"", f"error: package '{argv[3]}' was not found\n".encode())
        return procs.Result(0, f"{argv[3]} {v}\n".encode(), b"")

    def put(self, rel, text):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def ask(self, *argv):
        """The first phase that refuses, as "<phase>|<reason>", or "none",
        with the facts a run with argv gathers before each phase."""
        env = Env(plugin_dir=self.plugin)
        run = install.Run(env, load_pins(env.shipped_pins, env.user_pins, lambda line: None))
        run.req = install.parse_args(list(argv), run.io)
        run.find_app()
        run.settings = install.load_quiet(env.shell_json, lambda line: None)
        why = run.refusal_copy()
        if why:
            return f"copy|{why}"
        blocked = update_blocked(run.app, False)
        if blocked:
            return f"entry|{blocked}"
        run.installed_facts()
        why = run.refusal_route()
        if why:
            return f"route|{why}"
        return "none"

    def selfapp_files(self):
        self.put(".local/share/selfapp/Self.AppImage", "#!/bin/sh\n: >\"$HOME/ran\"\n")
        os.chmod(os.path.join(self.home, ".local/share/selfapp/Self.AppImage"), 0o755)
        self.put(".npmapp/lib/node_modules/npmapp/package.json", '{"name": "npmapp", "version": "2.0.0"}')

    def found(self, name):
        """The pkg of the entry find_app finds for name, or its refusal."""
        env = Env(plugin_dir=self.plugin)
        run = install.Run(env, load_pins(env.shipped_pins, env.user_pins, lambda line: None))
        run.req = install.parse_args([name], run.io)
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                run.find_app()
        except Stop:
            return err.getvalue().strip()
        return run.pkg

    def test_found_by_a_tool_name_only_on_a_mise_entry(self):
        # A tool name is how mise names a tool; an entry under a source
        # that runs sudo is never found by one (it could be a name a
        # shipped repo entry installs).
        apps = [{**APPS[2], "tool": ["testtool", "rpapp-bin"]}] + APPS[:2] + APPS[3:] + [
            {**APPS[0], "pkg": "vend", "installed": ["vend"], "tool": "vtool"}]
        self.put(".config/omarchy/omabump/apps.json", json.dumps(apps))
        self.assertEqual(self.found("testtool"), "mise:testtool")
        self.assertEqual(self.found("testapp-bin"), "testapp")
        self.assertEqual(self.found("vtool"), "omabump: vtool is not in the app table")
        # An installed name wins over an earlier mise entry's tool.
        self.assertEqual(self.found("rpapp-bin"), "rpapp")

    def test_update_blocked(self):
        self.installed = {"blockedapp": "1.0-1"}
        self.assertEqual(self.ask("blockedapp"), "entry|a known problem in its install script, see x#1")

    def test_self_updating_appimage(self):
        self.selfapp_files()
        self.assertEqual(self.ask("selfapp"), "copy|Self App updates itself: open Self App to update (it is installed "
                         "as ~/.local/share/selfapp/Self.AppImage, which Omabump does not replace)")
        self.assertFalse(os.path.exists(os.path.join(self.home, "ran")))

    def test_self_updating_npm_over_its_update_blocked(self):
        self.selfapp_files()
        self.installed = {"npmapp": "1.0-1"}
        self.assertEqual(self.ask("npmapp"), "copy|Npm App updates itself: run npmapp update (it is installed as "
                         "~/.npmapp/lib/node_modules/npmapp, which Omabump does not replace)")

    def test_appimage_whose_package_is_installed(self):
        self.selfapp_files()
        self.installed = {"selfapp": "1.0-1"}
        self.assertEqual(self.ask("selfapp"), "none")
        self.assertFalse(os.path.exists(os.path.join(self.home, "ran")))

    def test_switch_with_nothing_to_switch(self):
        self.installed = {"testapp": "1.0.0-1"}
        self.assertEqual(self.ask("--switch", "testapp"),
                         "route|Test App is not installed under another name; nothing to switch")

    def test_update_of_a_vendor_row(self):
        self.installed = {"testapp": "1.0.0-1"}
        self.assertEqual(self.ask("testapp"), "none")

    def test_switch_from_another_name(self):
        self.installed = {"testapp-bin": "1.0.0-1"}
        self.assertEqual(self.ask("--switch", "testapp"), "none")

    def test_switch_on_a_mise_row(self):
        self.assertEqual(self.ask("--switch", "mise:testtool"),
                         "route|--switch works for rows from Omarchy's repo and vendor rows only")

    def test_indicator_row(self):
        self.assertEqual(self.ask("indapp"), "route|Ind App has no Update here: omarchy update updates it when pacman "
                         "or the AUR has its package, else update it the way you installed it")

    def test_switch_on_a_repo_row_with_nothing_to_switch(self):
        self.assertEqual(self.ask("--switch", "rpapp"),
                         "route|Rp App is not installed under another name; nothing to switch")

    def test_build_on_a_vendor_row(self):
        self.assertEqual(self.ask("--build", "testapp"),
                         "route|Build now is not available for Test App: Omabump does not build its recipe (its "
                         "apps.json entry has no \"build\": true). Update installs it once Omarchy's repo has it")

    def test_build_while_build_ahead_is_off(self):
        self.assertEqual(self.ask("--build", "testpkg"),
                         "route|Build now is off. It builds Test Pkg on this machine from Omarchy's own recipe, before "
                         "Omarchy's repo has the release: it takes minutes, runs Omarchy's build recipe as you, and "
                         "the package is not signed by Omarchy. Turn it on with: omarchy bar set "
                         "io.github.vladkarok.omabump buildAhead true --json (or in the Omabump panel's settings)")

    def test_build_with_build_ahead_on(self):
        self.put(".config/omarchy/shell.json",
                 json.dumps({"plugins": [{"id": "io.github.vladkarok.omabump", "buildAhead": True}]}))
        self.assertEqual(self.ask("--build", "testpkg"), "none")

    def test_omabump_from_a_local_checkout(self):
        self.assertEqual(self.ask("self:omabump"),
                         f"route|Omabump runs from a local checkout ({self.plugin}); update it with git")

    def test_asked_directly_reads_only_pacman_and_7z(self):
        self.selfapp_files()
        self.installed = {"testapp": "1.0.0-1"}
        for argv in (("selfapp",), ("--switch", "testapp"), ("--build", "testapp"), ("indapp",)):
            self.ask(*argv)
        self.assertTrue(all(c[:3] in (["pacman", "-Q", "--"], ["/usr/bin/pacman", "-Q", "--"]) or c[0] == "7z"
                            for c in self.calls), self.calls)


class RunDirName(unittest.TestCase):
    """bash picks the run directory's name with the mktemp PATH finds and
    checks the form before sudo sees it; Python picks it in process."""

    def test_form(self):
        names = {staging.run_dir_name("/var/cache/omabump") for _ in range(50)}
        for n in names:
            self.assertRegex(n, r"\A/var/cache/omabump/run\.[A-Za-z0-9]{10}\Z")
        self.assertGreater(len(names), 1)


if __name__ == "__main__":
    unittest.main()


class SudoForget(unittest.TestCase):
    """install.Sudo: the credential counts as dropped only once sudo -k
    succeeded, so a sudo -k a signal cut short, or one that failed, runs
    again as the run leaves."""

    def test_cached_until_sudo_k_succeeds(self):
        sudo = install.Sudo()
        sudo.cached = True
        with mock.patch.object(privileged, "forget", side_effect=[1, 0]) as forget:
            sudo.forget()
            self.assertTrue(sudo.cached)
            sudo.forget()
            self.assertFalse(sudo.cached)
            sudo.forget()
        self.assertEqual(forget.call_count, 2)

    def test_a_signal_during_sudo_k_leaves_it_to_the_way_out(self):
        sudo = install.Sudo()
        sudo.cached = True
        calls = []

        def forget():
            calls.append("sudo -k")
            if len(calls) == 1:
                raise procs.Signalled(15)
            return 0
        with mock.patch.object(privileged, "forget", forget), mock.patch.object(procs, "ending"):
            with self.assertRaises(procs.Signalled):
                with sudo:
                    sudo.forget()
        self.assertEqual(calls, ["sudo -k", "sudo -k"])
        self.assertFalse(sudo.cached)

    def test_a_signal_during_the_installs_sudo_k_runs_it_again_before_leaving(self):
        # Once pacman installed, stage_and_install drops the credential;
        # a TERM or HUP that cuts that sudo -k short makes it run again
        # there, with the signals ignored, before the blocks around the
        # install (Build now's keyring and clone) clean up.
        run = types.SimpleNamespace(req=types.SimpleNamespace(prepare=False), sudo=install.Sudo())
        run.sudo.cached = True
        calls = []

        def forget():
            calls.append("sudo -k")
            if calls.count("sudo -k") == 1:
                raise procs.Signalled(1)
            return 0
        plan = [staging.Package("f", "app", "1.0-1")]
        with mock.patch.object(staging, "_ready", return_value=plan), \
                mock.patch.object(staging, "_stage_and_install"), mock.patch.object(privileged, "forget", forget), \
                mock.patch.object(procs, "ending", lambda: calls.append("ending")):
            with self.assertRaises(procs.Signalled):
                staging.stage_and_install(run, plan, then=lambda: calls.append("then"))
        self.assertEqual(calls, ["then", "sudo -k", "ending", "sudo -k"])
        self.assertFalse(run.sudo.cached)
