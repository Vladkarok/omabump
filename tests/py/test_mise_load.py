"""omabump.mise as a check loads it: the inventory, the keys on the backends
Omabump asks about, mise outdated, and the environment every mise call
runs in. mise answers from a stub, as mise answers here; tests/py/test_mise.py holds
the readers and a row's ladder."""

import os
import types
import unittest
from unittest import mock

from omabump import install, mise, procs, route_mise
from omabump.env import Env
from omabump.i18n import english
from omabump.output import Stop
from omabump.settings import Pins
from unit_helpers import ROOT, Scratch, ServedNet, make_app

TABLE = [make_app(e) for e in [{"pkg": "mise:a", "source": "mise", "tool": ["a", "npm:a"]},
         {"pkg": "mise:b", "source": "mise", "tool": "b"},
         {"pkg": "mise:c", "source": "mise", "tool": "asdf:c"},
         {"pkg": "mise:d", "source": "mise", "tool": "d"},
         {"pkg": "mise:e", "source": "mise", "tool": "e"}]]
ALL = "ls --json " + " ".join(f"--backend {b}" for b in mise.SAFE_BACKENDS)
NO_UBI = "ls --json " + " ".join(f"--backend {b}" for b in mise.SAFE_BACKENDS if b != "ubi")
INVENTORY = ('{"a":[{"version":"1.0","installed":true,"active":true}],'
             '"npm:a":[{"version":"0.9","installed":true,"active":true}],'
             '"b":[{"version":"2.0","installed":true,"active":false}],'
             '"asdf:c":[{"version":"3.0","installed":true,"active":true}],'
             '"d":[{"version":"4.0","installed":false,"active":true}],'
             '"e":[{"version":"5.0","installed":true,"active":true}]}')


# What mise 2026.12.14 prints on stderr, with {} on stdout and exit 0, when
# npm's registry does not answer (captured with npm_config_registry at a
# dead port; gemini 0.20.0 is npm's, crush 0.50.0 aqua's), and when nothing
# is reachable, asked with --bump.
NPM_DEAD = ("mise WARN  Error getting latest version for npm:@google/gemini-cli@0.20.0: timed out after 20.00s\n"
            "mise WARN  Could not check 1 tool for updates: npm:@google/gemini-cli@0.20.0\n")
ALL_DEAD = ("mise WARN  Remote versions cannot be fetched for charmbracelet/crush: error sending request: client error "
            "(Connect): tunnel error: failed to create underlying connection: tcp connect error: Connection refused "
            "(os error 111)\n"
            "mise WARN  Error getting latest version for aqua:charmbracelet/crush@0.50.0: no latest version found\n"
            "mise WARN  Error getting latest version for npm:cowsay@1.5.0: timed out after 20.00s\n"
            "mise WARN  Error getting latest version for npm:@google/gemini-cli@0.20.0: timed out after 20.00s\n"
            "mise WARN  Could not check 3 tools for updates: npm:@google/gemini-cli@0.20.0, "
            "aqua:charmbracelet/crush@0.50.0, npm:cowsay@1.5.0\n")


class StubMise(mise.Mise):
    """mise answering as a stub: a and b on aqua (b only
    inactive), c through asdf, d not installed, e on http. Knobs: fail_ls,
    fail_backend, no_ubi, bad_backend, fail_outdated, fail_bump,
    fail_silent, fail_fetch."""

    def __init__(self, env, net, **knobs):
        super().__init__(env, net)
        self.calls = []
        self.k = knobs

    def run(self, *args, offline=None, inherit=False):
        a = " ".join(args)
        self.calls.append(a)
        k = self.k

        def ok(out):
            return procs.Result(0, out.encode(), b"")

        def fail(rc, err=""):
            return procs.Result(rc, b"", err.encode())
        if k.get("no_ubi") and a.startswith("ls --json --backend") and " ubi" in a:
            return fail(2, "error: invalid value 'ubi' for '--backend': Matching variant not found\n")
        if k.get("bad_backend") and a.startswith("ls --json --backend"):
            return fail(2, f"error: invalid value '{k['bad_backend']}' for '--backend': Matching variant not found\n")
        if a == "ls --json":
            return fail(1, "mise ERROR invalid config\n") if k.get("fail_ls") else ok(INVENTORY)
        if a == ALL:
            return fail(1) if k.get("fail_backend") else ok('{"a":[],"npm:a":[],"b":[],"e":[]}')
        if a == NO_UBI:
            return ok('{"a":[],"npm:a":[],"b":[],"e":[]}')
        if a in ("ls --json --backend aqua --backend github --backend ubi", "ls --json --backend aqua --backend github"):
            return ok('{"a":[],"b":[]}')
        if a.startswith("outdated --json -- "):
            if k.get("fail_outdated"):
                return fail(1, "boom\n")
            if k.get("fail_silent"):
                return fail(124)
            if k.get("fail_fetch"):
                return procs.Result(0, b"{}", b"mise WARN  Error getting latest version for http:e@5.0: unable to "
                                               b"fetch versions for e: offline\n"
                                               b"mise WARN  Could not check 1 tool for updates: http:e@5.0\n")
            return ok('{"e":{"latest":"5.1","requested":"latest"}}')
        if a.startswith("outdated --bump --json -- "):
            if k.get("fail_bump"):
                return fail(1, "bump boom\n")
            if k.get("fail_silent"):
                return fail(124)
            if k.get("fail_fetch"):
                return ok("{}")
            return ok('{"a":{"bump":"1.2","latest":"1.2","requested":"1.0"},'
                      '"e":{"bump":"5.1","latest":"5.1","requested":"latest"}}')
        return fail(1)


class Load(Scratch):
    def setUp(self):
        super().setUp()
        self.env = types.SimpleNamespace(home=self.dir, mise_data_dir=self.path("mise-data"),
                                         gh_config_dir=self.path("no-gh"))
        # No GitHub token of yours: the GitHub-backed keys count against the
        # calls left, and the reserve listing is asked.
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("MISE_GITHUB_TOKEN", "GITHUB_API_TOKEN", "GITHUB_TOKEN")}
        for p in (mock.patch.dict(os.environ, clean, clear=True),
                  mock.patch("omabump.mise.shutil.which", return_value="/usr/bin/mise")):
            p.start()
            self.addCleanup(p.stop)

    def load(self, table=TABLE, **knobs):
        self.net = ServedNet(api_left="60 60")
        m = StubMise(self.env, self.net, **knobs)
        m.load(True, table)
        return m

    def row(self, m, key, have):
        r = m.row(key, have)
        return "|".join([r["latest"], str(r["route_ok"]).lower(), str(r["mise_update"]).lower(),
                         english(r["note_parts"]),
                         r["feed_error"]])

    def test_update_all_asks_afresh_for_each_tool(self):
        # The first tool's failed mise outdated is not the second's.
        class FirstFails(StubMise):
            def run(self, *args, **kw):
                self.k = {"fail_outdated": args[-1] == "a"}
                return super().run(*args, **kw)
        e = Env(plugin_dir=ROOT)
        e.cache_dir, e.state_dir, e.home = self.path("cache"), self.path("state"), self.dir
        os.makedirs(e.cache_dir, mode=0o700)
        run = install.Run(e, Pins())
        out, err = [], []
        run.io.out, run.io.err = lambda *lines: out.extend(lines), err.append
        with mock.patch.object(install, "apps_table", return_value=TABLE), mock.patch.object(run, "cache_ok"), \
             mock.patch.object(install, "Mise", FirstFails), mock.patch.dict(os.environ), \
             self.assertRaises(Stop) as end:
            run.run_all(["--prepare", "--all", "mise:a", "mise:e"])
        for fd in run.lock_fds:
            os.close(fd)
        self.assertEqual(end.exception.code, 1)
        self.assertEqual(len([ln for ln in err if "mise outdated failed: boom" in ln]), 1, err)
        self.assertIn(f"Would run: mise install -- e@5.1 (in {self.dir})", out)
        self.assertEqual([ln for ln in out if ln.startswith("Failed")], ["Failed: mise:a"])

    def test_outdated_and_bump_name_only_the_selected_keys_on_safe_backends(self):
        m = self.load()
        self.assertEqual([c for c in m.calls if c.startswith("outdated")],
                         ["outdated --json -- a e", "outdated --bump --json -- a e"])

    def test_one_ls_for_the_allowed_backends_one_for_githubs_plus_the_inventory(self):
        self.assertEqual(len([c for c in self.load().calls if c.startswith("ls")]), 3)

    def test_a_check_counts_its_github_backed_keys_against_the_calls_left(self):
        self.load()
        self.assertEqual(self.net._api_left, "59 60")

    def test_rows(self):
        m = self.load()
        self.assertFalse(m.row("e", "5.0")["unchecked"])
        self.assertTrue(m.row("asdf:c", "3.0")["unchecked"])
        self.assertEqual(self.row(m, "e", "5.0"), "5.1|true|true||")
        self.assertEqual(self.row(m, "a", "1.0"), "1.2|false|false|Pinned to 1.0, 1.2 exists|")
        self.assertEqual(self.row(m, "asdf:c", "3.0"), "|false|false|Update check skipped: asdf backend|")

    def test_a_bump_failure_is_a_check_failure_and_leaves_outdateds_answer(self):
        m = self.load(fail_bump=True)
        self.assertEqual(self.row(m, "a", "1.0"), "|true|false||mise outdated --bump failed: bump boom")
        self.assertEqual(self.row(m, "e", "5.0"), "5.1|true|true||")

    def test_an_outdated_failure(self):
        self.assertEqual(self.row(self.load(fail_outdated=True), "e", "5.0"), "|true|false||mise outdated failed: boom")

    def test_an_outdated_failure_asks_no_bump(self):
        # Every row then says outdated's error: --bump's answer would be
        # read by none, and would spend GitHub's calls again.
        m = self.load(fail_outdated=True)
        self.assertEqual([c for c in m.calls if c.startswith("outdated")], ["outdated --json -- a e"])
        self.assertEqual([self.row(m, k, have) for k, have in (("a", "1.0"), ("e", "5.0"))],
                         ["|true|false||mise outdated failed: boom"] * 2)
        m = self.load(fail_silent=True)
        self.assertEqual([c for c in m.calls if c.startswith("outdated")], ["outdated --json -- a e"])

    def test_a_silent_outdated_failure_is_a_mise_error(self):
        self.assertEqual(self.load(fail_silent=True).error, "mise outdated failed: no error message")

    def record(self, key, full):
        """The tool's backend as mise records it at install."""
        os.makedirs(self.path("mise-data", "installs", key), exist_ok=True)
        self.put(f"mise-data/installs/{key}/.mise.backend.toml",
                 f'short = "{key}"\nfull = "{full}"\nexplicit_backend = false')

    def test_versions_mise_could_not_fetch_are_a_check_failure(self):
        self.record("e", "http:e")
        m = self.load(fail_fetch=True)
        self.assertEqual(self.row(m, "e", "5.0"),
                         "|true|false||mise could not fetch the versions of e: unable to fetch versions for e: offline")
        self.assertEqual(self.row(m, "a", "1.0"), "1.0|true|false||")

    def test_a_failed_inventory_is_an_error_not_an_empty_list(self):
        m = self.load(fail_ls=True)
        self.assertEqual((m.inventory_error, m.ls), ("mise ls failed: mise ERROR invalid config", {}))
        self.assertEqual(self.load().inventory_error, "")

    def test_a_failing_backend_listing_checks_nothing_and_every_row_says_why(self):
        m = self.load(fail_backend=True)
        self.assertEqual((m.backend_error, m.query), ("mise ls --backend failed", []))
        self.assertEqual(self.row(m, "e", "5.0"), "|false|false|Update check skipped: mise ls --backend failed|")

    def test_without_ubi_the_other_backends_are_still_listed(self):
        m = self.load(no_ubi=True)
        self.assertEqual((m.backend_error, m.query), ("", ["a", "e"]))
        self.assertEqual([c for c in m.calls if c.startswith("ls --json --backend")],
                         [ALL, NO_UBI, "ls --json --backend aqua --backend github --backend ubi",
                          "ls --json --backend aqua --backend github"])
        self.assertEqual(self.row(m, "e", "5.0"), "5.1|true|true||")

    def test_backend_ls_failures(self):
        m = StubMise(self.env, None, bad_backend="zzz")
        self.assertIsNone(m.backend_ls("aqua", "github"))
        self.assertEqual(len([c for c in m.calls if c.startswith("ls")]), 1)
        self.assertIsNone(StubMise(self.env, None, no_ubi=True).backend_ls("ubi"))

    def test_no_safe_selected_key_no_outdated_call(self):
        m = self.load([TABLE[2], TABLE[3]])
        self.assertEqual([c for c in m.calls if c.startswith("outdated")], [])

    def test_select_on_a_large_inventory(self):
        m = StubMise(self.env, None)
        m.ls = {f"npm:@pad/tool-{i}": [{"version": f"1.0.{i}", "installed": True, "active": True}] for i in range(3000)}
        m.ls["e"] = [{"version": "5.0", "installed": True, "active": True}]
        m.safe = {"e": True}
        m.select([TABLE[4]])
        self.assertEqual(m.query, ["e"])
        self.assertEqual(mise.active(make_app({"tool": ["x", "e"]}), m.ls), ("e", "5.0"))

    def test_note_fetch_failures_on_a_large_stderr(self):
        m = StubMise(self.env, None)
        m.query = ["e"]
        m.note_fetch_failures("mise WARN  Error getting latest version for e@5.0: offline\n" + 3000 * (
            "mise WARN  HTTP GET https://example.invalid/x attempt 1 failed (transient): error sending request; "
            "retrying\n"))
        self.assertEqual(m.fetch_failed, {"e": "offline"})

    def test_note_fetch_failures_by_the_install_record_and_by_a_backend_key(self):
        os.makedirs(self.path("mise-data", "installs", "e"))
        self.put("mise-data/installs/e/.mise.backend.toml", 'version = 1\nfull = "aqua:org/e-cli"\n')
        m = StubMise(self.env, None)
        m.query = ["e", "aqua:org/f", "other"]
        m.note_fetch_failures("mise WARN  Remote versions cannot be fetched for org/e-cli: HTTP status server error "
                              "(504 Gateway Timeout)\n"
                              "mise WARN  Remote versions cannot be fetched for org/f: 403 rate limit exceeded\n")
        self.assertEqual(m.fetch_failed, {"e": "HTTP status server error (504 Gateway Timeout)",
                                          "aqua:org/f": "403 rate limit exceeded"})

    def failed(self, errtext, *query, table=None):
        m = StubMise(self.env, None)
        m.query = list(query)
        m.note_fetch_failures(errtext, table)
        return m.fetch_failed

    def test_a_bare_key_with_npm_unreachable(self):
        # The row was read as current: mise names gemini by its package.
        self.record("gemini", "npm:@google/gemini-cli")
        self.record("crush", "aqua:charmbracelet/crush")
        self.assertEqual(self.failed(NPM_DEAD, "crush", "gemini", table={"crush": {"latest": "1.1.0"}}),
                         {"gemini": "timed out after 20.00s"})

    def test_each_key_with_nothing_reachable(self):
        self.record("gemini", "npm:@google/gemini-cli")
        self.record("crush", "aqua:charmbracelet/crush")
        self.assertEqual(self.failed(ALL_DEAD, "crush", "gemini", "npm:cowsay", table={}),
                         {"crush": "no latest version found", "gemini": "timed out after 20.00s",
                          "npm:cowsay": "timed out after 20.00s"})

    def test_a_key_mises_warning_does_not_tell(self):
        # No install record, so nothing says that gemini is npm's: every
        # tool the answer leaves out is unknown, and none reads as current.
        why = "Could not check 1 tool for updates: npm:@google/gemini-cli@0.20.0"
        self.assertEqual(self.failed(NPM_DEAD, "crush", "gemini", "npm:cowsay", table={"crush": {"latest": "1.1.0"}}),
                         {"gemini": why, "npm:cowsay": why})
        self.assertEqual(self.failed("mise WARN  Could not check 2 tools\n", "gemini", table={}),
                         {"gemini": "Could not check 2 tools"})

    def test_the_summary_alone_is_a_failure_of_the_tool_it_names(self):
        self.record("gemini", "npm:@google/gemini-cli")
        self.assertEqual(self.failed(NPM_DEAD.split("\n")[1], "crush", "gemini", table={}),
                         {"gemini": "mise could not check it for updates"})

    def test_a_name_that_only_starts_or_ends_as_the_key_is_another_tool(self):
        self.record("e", "aqua:org/e")
        for name in ("e-cli@1.0", "npm:e2@1.0", "org/e/x@1.0", "aqua:other/org/e@1.0"):
            self.assertEqual(self.failed(f"mise WARN  Error getting latest version for {name}: offline\n", "e"), {}, name)

    def test_a_failed_bump_takes_no_update_away(self):
        m = StubMise(self.env, ServedNet(api_left="60 60"))
        run, dead = m.run, "mise WARN  Could not check 1 tool for updates: http:e@5.0\n"
        m.run = lambda *a, **k: procs.Result(0, b"{}", dead.encode()) if a[:2] == ("outdated", "--bump") else run(*a, **k)
        m.load(True, TABLE)
        self.assertEqual(m.row("e", "5.0")["state"], "update")
        # a, which mise outdated said nothing of, is not known to be current.
        self.assertEqual(m.row("a", "1.0")["state"], "error")

    def test_an_update_with_the_registry_unreachable_never_says_nothing_newer(self):
        self.record("e", "http:e")
        m = StubMise(self.env, ServedNet(api_left="60 60"), fail_fetch=True)
        run = mock.Mock(mise=m, installed_name="e", installed="5.0", label="E", app=TABLE[4])
        run.io.die.side_effect = Stop(1)
        with self.assertRaises(Stop):
            route_mise.install(run)
        run.io.die.assert_called_once_with("mise could not fetch the versions of e: unable to fetch versions for e: "
                                           "offline")
        run.now.nothing_newer.assert_not_called()

    def test_backend_name_none_without_a_record_nor_for_a_key_with_a_path(self):
        os.makedirs(self.path("mise-data", "installs", "e"))
        self.put("mise-data/installs/e/.mise.backend.toml", 'full = "aqua:org/e-cli"\n')
        m = StubMise(self.env, None)
        self.assertEqual(m.backend_name("e"), "aqua:org/e-cli")
        self.assertEqual(m.names("e"), ["e", "aqua:org/e-cli", "org/e-cli"])
        self.assertEqual(m.names("npm:@s/x"), ["npm:@s/x", "@s/x"])
        self.assertIsNone(m.backend_name("other"))
        self.assertIsNone(m.backend_name("../e"))

    def test_unused_tools_what_the_config_names_less_the_inventory(self):
        m = StubMise(self.env, None)
        m.ls = {"a": [], "npm:@s/b": []}
        m.run = lambda *a, **k: procs.Result(
            0, b'[{"tools": ["a", "c", "npm:@s/b"]}, {"tools": ["d", "c", 5]}, "x"]', b"") \
            if a == ("config", "ls", "--json") else procs.Result(1, b"", b"")
        m.unused_load()
        self.assertEqual(m.unused_tools, "c,d")
        m.run = lambda *a, **k: procs.Result(1, b"", b"")
        m.unused_load()
        self.assertEqual(m.unused_tools, "")

    def test_the_allowed_backends(self):
        self.assertEqual(" ".join(mise.SAFE_BACKENDS), "aqua github gitlab forgejo npm http ubi pipx cargo")


class Environment(Scratch):
    """Mise.run with a fake mise on PATH that prints what it was told."""

    def setUp(self):
        super().setUp()
        self.env = types.SimpleNamespace(home=self.dir, mise_data_dir=self.path("no-mise-data"))
        clean = {k: v for k, v in os.environ.items() if not k.startswith("MISE_")}
        p = mock.patch.dict(os.environ, clean, clear=True)
        p.start()
        self.addCleanup(p.stop)

    def mise(self, script, *args, **attrs):
        self.program("mise", script)
        m = mise.Mise(self.env, None)
        for k, v in attrs.items():
            setattr(m, k, v)
        with self.bin_path():
            return m.run(*args).line

    def test_asdf_and_vfox_disabled_in_home(self):
        self.assertEqual(self.mise('echo "$MISE_DISABLE_BACKENDS|$PWD|$*"\n', "ls", "--json"),
                         f"asdf,vfox|{self.dir}|ls --json")

    def test_installed_plugins_disabled_by_name(self):
        for d in ("foo", "vfox-bar", "x y", ".hidden"):
            os.makedirs(self.path("no-mise-data", "plugins", d))
        self.assertEqual(self.mise('echo "$MISE_DISABLE_BACKENDS"\n', "ls"), "asdf,vfox,foo,vfox-bar")

    def test_no_release_age_cooldown(self):
        with mock.patch.dict(os.environ, {"MISE_MINIMUM_RELEASE_AGE": "7d"}):
            self.assertEqual(self.mise('echo "${MISE_MINIMUM_RELEASE_AGE-unset}"\n', "ls"), "0")

    def test_your_quiet_never_hides_a_failed_lookup(self):
        # mise exits 0 and says it in a warning alone.
        script = 'echo "$MISE_QUIET $MISE_SILENT $MISE_LOG_LEVEL"\n'
        with mock.patch.dict(os.environ, {"MISE_QUIET": "1", "MISE_SILENT": "1", "MISE_LOG_LEVEL": "error"}):
            self.assertEqual(self.mise(script, "outdated", "--json"), "0 0 warn")
            self.assertEqual(self.mise(script, "install", "--", "x@1"), "1 1 error")

    HOST = 'echo "${MISE_USE_VERSIONS_HOST-unset} ${MISE_USE_VERSIONS_HOST_TRACK-unset} ${MISE_DISABLE_TOOLS-unset}"\n'

    def test_finding_versions_skips_the_versions_host(self):
        with mock.patch.dict(os.environ, {"MISE_USE_VERSIONS_HOST": "true"}):
            self.assertEqual(self.mise(self.HOST, "outdated"), "false false ")

    def test_an_install_goes_through_the_host_unless_you_turned_it_off(self):
        self.assertEqual(self.mise(self.HOST, "install", "--", "x@1", versions_host=True), "true false ")
        self.assertEqual(self.mise(self.HOST, "install", "--", "x@1", versions_host=True, user_host=False),
                         "false false ")

    def test_mise_settings_get_as_it_is(self):
        self.assertEqual(self.mise(self.HOST, "settings", "get", "x"), "unset false unset")

    def test_disabled_tools_yours_mises_and_the_unused_once_each(self):
        m = mise.Mise(self.env, None)
        m.user_tools = "c,a"
        with mock.patch.dict(os.environ, {"MISE_DISABLE_TOOLS": "a, npm:@s/b,../x"}):
            self.assertEqual(m.disabled_tools("d,c,x y"), "a,npm:@s/b,c,d")

    def test_every_other_call_is_told_them_install_and_up_only_yours(self):
        attrs = {"user_tools": "mine", "unused_tools": "u"}
        self.assertEqual(self.mise(self.HOST, "ls", **attrs), "false false mine,u")
        self.assertEqual(self.mise(self.HOST, "install", "--", "x@1", versions_host=True, **attrs), "true false mine")
        self.assertEqual(self.mise(self.HOST, "up", "--", "x", **attrs), "false false mine")


if __name__ == "__main__":
    unittest.main()
