"""The shipped apps.json and pins.json, held to the rules the checker reads
them by."""

import json
import os
import re
import stat
import unittest

from omabump import apps, feeds, mise, rules, text
from unit_helpers import ROOT, make_app

# Since Omarchy's migration 1795441383 each agent is a package of the
# [omarchy] repo (omarchy-install-ai-cli names them), Pi among them.
AGENT_PACKAGES = ("claude-code", "openai-codex", "grok-cli", "opencode", "github-copilot-cli", "crush-bin", "cursor-cli",
                  "antigravity-cli", "muse-code", "oh-my-pi", "openrouter-ori", "kimi-code", "qwen-code", "deepseek-dsh",
                  "minimax-code", "freebuff", "kilocode-cli", "devin-cli", "amp-cli", "pi-coding-agent")
# Before it, Omarchy named each agent's mise tool in
# /etc/mise/conf.d/omarchy-tools.toml; the key mise ls reports is that name.
MISE_TOOLS = ("claude", "codex", "crush", "opencode", "grok", "copilot", "cursor-agent", "pi", "amp", "antigravity-cli",
              "qwen", "muse", "github:can1357/oh-my-pi", "npm:@kilocode/cli", "http:kiro-cli", "http:devin",
              "npm:@deepseek-ai/dsh", "npm:@minimax-ai/code", "npm:command-code", "npm:freebuff",
              "npm:@moonshot-ai/kimi-code")


def load(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return json.load(f)


def feed(app):
    f = app.get("feed")
    return f if isinstance(f, dict) else {}


class AppsJson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.apps = load("apps.json")

    def pkgs(self, test):
        return sorted(a["pkg"] for a in self.apps if test(a))

    def test_a_json_array(self):
        self.assertIsInstance(self.apps, list)

    def test_every_entry_passes_the_tables_rules(self):
        lines = []
        table = apps.apps_table(os.path.join(ROOT, "apps.json"), os.path.join(ROOT, "no-such-file"), lines.append)
        self.assertEqual(lines, [])
        self.assertEqual([a.pkg for a in table], [a["pkg"] for a in self.apps])

    def test_no_command_feeds_and_no_user_feed_mark(self):
        self.assertEqual(self.pkgs(lambda a: feed(a).get("type") == "command"), [])
        self.assertEqual(self.pkgs(lambda a: "_userFeed" in a), [])

    def test_every_pkg_is_unique(self):
        pkgs = [a["pkg"] for a in self.apps]
        self.assertEqual(sorted({p for p in pkgs if pkgs.count(p) > 1}), [])

    def test_every_vendor_pkg_names_a_checksum_source(self):
        self.assertEqual(self.pkgs(lambda a: a.get("source") == "vendor-pkg" and not (make_app(a).checksum and make_app(a).checksum.declared)), [])

    def test_every_app_names_an_icon_a_regular_svg_under_assets(self):
        self.assertEqual(self.pkgs(lambda a: not a.get("icon")), [])
        bad = []
        for a in self.apps:
            for key in ("icon", "iconLight"):
                p = a.get(key)
                if not p:
                    continue
                full = os.path.join(ROOT, p)
                if not (re.fullmatch(r"assets/.*\.svg", p) and ".." not in p and os.path.lexists(full)
                        and stat.S_ISREG(os.lstat(full).st_mode)):
                    bad.append(p)
        self.assertEqual(bad, [])

    def test_every_release_notes_is_an_https_link_omabump_takes_and_gives_one(self):
        self.assertEqual(self.pkgs(lambda a: "releaseNotes" in a and not text.notes_ok(a["releaseNotes"])), [])
        self.assertEqual(self.pkgs(lambda a: "releaseNotes" in a and feeds.release_notes_url(make_app(a), "1.2.3", "v1.2.3")
                                   is None), [])

    def test_release_notes_only_on_entries_with_a_feed_never_on_a_github_release_one(self):
        self.assertEqual(self.pkgs(lambda a: "releaseNotes" in a and (a.get("feed") is None or feed(a).get("type") ==
                                                                      "github-release" or a.get("source") == "mise")),
                         [])

    def test_the_entries_with_a_link_to_their_release_notes(self):
        self.assertEqual(self.pkgs(lambda a: "releaseNotes" in a or feed(a).get("type") == "github-release"),
                         ["antigravity", "antigravity-cli", "claude-code", "claude-desktop", "crush-bin",
                          "github-copilot-cli", "kilocode-cli", "kimi-code", "lmstudio-bin",
                          "oh-my-pi", "openai-codex", "openai-codex-desktop", "openclaw", "opencode",
                          "opencode-desktop", "pi-coding-agent", "qwen-code", "t3code-bin"])

    def test_omarchys_agent_packages_in_the_cli_section_on_the_repo_route(self):
        for p in AGENT_PACKAGES:
            self.assertTrue(any(a["pkg"] == p and a.get("section") == "cli" and a.get("source") == "repo"
                                for a in self.apps), p)

    def test_a_section_only_for_the_cli_packages(self):
        self.assertEqual(self.pkgs(lambda a: "section" in a and (a["section"] != "cli" or a.get("source") == "mise")), [])

    def test_every_cli_package_on_the_repo_route_with_the_13_desktop_apps_omarchy_packages(self):
        self.assertEqual(len(self.pkgs(lambda a: a.get("section") == "cli" and a.get("source") == "repo")), 20)
        self.assertEqual(len(self.pkgs(lambda a: a.get("source") == "repo")), 33)

    def test_hermes_has_no_vendor_feed(self):
        # Its releases went from dates (2026.9.7, what Omarchy packages) to
        # 1.0.8, which sorts below: its feed could never show an update,
        # and Build now has nothing to be ahead with.
        hermes = next(a for a in self.apps if a["pkg"] == "hermes-desktop")
        self.assertEqual([k for k in ("feed", "build") if k in hermes], [])
        self.assertTrue(rules.feed_below_repo("2026.9.7-7", "1.0.8"))

    def test_the_npm_names_of_renamed_packages_new_and_old(self):
        for pkg, names in (("mise:pi", ["npm:@earendil-works/pi-coding-agent", "npm:@mariozechner/pi-coding-agent"]),
                           ("mise:opencode", ["npm:@opencode/cli", "npm:opencode-ai"]),
                           ("mise:amp", ["npm:@ampcode/cli", "npm:@sourcegraph/amp"])):
            entry = next(a for a in self.apps if a["pkg"] == pkg)
            self.assertEqual(entry["tool"][1:], names)
            for name in names:
                self.assertEqual(mise.active(make_app(entry), {name: [{"version": "1.0", "active": True}]}), (name, "1.0"))

    def test_the_entries_build_now_may_build(self):
        # Not opencode or opencode-desktop (one recipe builds both packages),
        # herdr-app (builds Rust and Zig from git and cargo in prepare()),
        # minimax-code and deepseek-dsh (npm install over the network in
        # package()), kilocode-cli (its version from git ls-remote), cursor-cli
        # and muse-code (composed versions).
        self.assertEqual(self.pkgs(lambda a: a.get("build") is True),
                         ["amp-cli", "amp-desktop-bin", "antigravity", "antigravity-cli", "claude-code",
                          "claude-desktop", "crush-bin", "devin-cli", "freebuff", "github-copilot-cli", "grok-bot",
                          "grok-cli", "kimi-code", "lmstudio-bin", "oh-my-pi", "openai-codex",
                          "openai-codex-desktop", "openclaw", "openrouter-ori", "perplexity", "pi-coding-agent",
                          "qwen-code", "t3code-bin"])
        self.assertEqual(self.pkgs(lambda a: a.get("build") is True and a.get("source") != "repo"), [])
        self.assertEqual(self.pkgs(lambda a: a.get("build") is True and not make_app(a).build_allowed), [])

    def test_no_feed_reads_omarchy_pkgs(self):
        self.assertEqual(self.pkgs(lambda a: a["pkg"] in ("cursor-cli", "muse-code", "deepseek-dsh") and "feed" in a), [])
        self.assertEqual(self.pkgs(lambda a: "omarchy-pkgs" in json.dumps(feed(a).get("url", ""))), [])

    def test_omarchys_mise_tools(self):
        for t in MISE_TOOLS:
            self.assertTrue(any(a.get("source") == "mise" and t in apps._flatten([a.get("tool")]) for a in self.apps), t)

    def test_the_grok_cli_row_finds_mises_first_party_grok(self):
        grok = next(a for a in self.apps if a["pkg"] == "mise:grok-cli")
        self.assertEqual(mise.active(make_app(grok), {"grok": [{"version": "1.0.46", "installed": True, "active": True}]}),
                         ("grok", "1.0.46"))

    def test_antigravity_feed_pattern_reads_google_download_link(self):
        entry = next(a for a in self.apps if a["pkg"] == "antigravity")
        self.assertEqual(entry.get("source"), "repo")
        body = ('href="https://storage.googleapis.com/antigravity-public/antigravity-hub/'
                '2.39.0-6460267027103744/linux-x64/Antigravity.tar.gz"')
        self.assertEqual(feeds.regex_first(entry["feed"]["pattern"], body), "2.39.0")

    def test_opencode_and_opencode_desktop_are_mutual_companions(self):
        by_pkg = {a["pkg"]: a for a in self.apps}
        self.assertEqual(by_pkg["opencode"].get("companions"), ["opencode-desktop"])
        self.assertEqual(by_pkg["opencode-desktop"].get("companions"), ["opencode"])


class PinsJson(unittest.TestCase):
    def test_pins_a_40_hex_commit(self):
        self.assertRegex(load("pins.json")["omarchyPkgs"]["commit"], r"\A[0-9a-f]{40}\Z")


if __name__ == "__main__":
    unittest.main()
