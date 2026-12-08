"""omabump.settings.load_quiet and the mute, skip and notification rules
of omabump.rules (tests/run.sh's mute and skip settings, read from
shell.json, and notifications and skips groups)."""

import os
import re
import unittest

from omabump import rules, settings
from omabump.settings import Settings
from unit_helpers import ROOT, Scratch, make_app

ID = "io.github.vladkarok.omabump"


class LoadQuiet(Scratch):
    def quiet(self, doc=None):
        path = self.path("shell.json")
        if doc is not None:
            self.put("shell.json", doc)
        self.lines = []
        return settings.load_quiet(path, self.lines.append)

    def test_the_widgets_entry_in_a_bar_layout_section_bad_entries_dropped(self):
        s = self.quiet({"bar": {"layout": {
            "left": [{"id": "omarchy.menu", "mutedApps": ["nope"]}],
            "right": [{"id": ID, "mutedApps": ["mise:grok-cli", "claude-desktop", "../x", 7, "-y"],
                       "skippedVersions": {"grok-bot": "0.66.0", "mise:grok-cli": "1.0.0-beta.1", "bad": "$(id)",
                                           "../x": "1", "n": 3}}]}}})
        self.assertEqual(s.muted, ["claude-desktop", "mise:grok-cli"])
        self.assertEqual(s.skipped, {"grok-bot": "0.66.0", "mise:grok-cli": "1.0.0-beta.1"})
        # Each dropped string entry is named.
        self.assertEqual(len([x for x in self.lines if x.startswith("ignoring")]), 4)

    def test_the_entry_in_the_top_level_plugins_list(self):
        s = self.quiet({"bar": {"layout": {"center": []}}, "plugins": [
            {"id": "x"}, {"id": ID, "mutedApps": ["kimi-bin"], "skippedVersions": {"trae-bin": "1.2"}}]})
        self.assertEqual((s.muted, s.skipped), (["kimi-bin"], {"trae-bin": "1.2"}))

    def test_settings_of_the_wrong_type_are_ignored(self):
        s = self.quiet({"bar": {"layout": {"right": [{"id": ID, "mutedApps": "a,b", "skippedVersions": ["x"]}]}}})
        self.assertEqual((s.muted, s.skipped), ([], {}))

    def test_a_file_that_is_not_an_object_or_not_json(self):
        for doc in ("[1, 2]", "not json"):
            s = self.quiet(doc)
            self.assertEqual((s.muted, s.skipped), ([], {}), doc)

    def test_a_file_over_1_mib_is_ignored_and_named(self):
        doc = ('{"bar": {"layout": {"right": [{"id": "%s", "mutedApps": ["a"]}]}}, "pad": "' % ID
               + "x" * 1048576 + '"}')
        s = self.quiet(doc)
        self.assertEqual((s.muted, s.skipped), ([], {}))
        self.assertEqual(len([x for x in self.lines if "larger than 1 MiB" in x]), 1)

    def test_at_most_200_muted_and_200_skipped_entries(self):
        s = self.quiet({"bar": {"layout": {"right": [{
            "id": ID, "mutedApps": [f"app{i}" for i in range(300)],
            "skippedVersions": {f"app{i}": f"1.{i}" for i in range(300)}}]}}})
        self.assertEqual((len(s.muted), len(s.skipped)), (200, 200))

    def test_no_shell_json_nothing_muted_or_skipped(self):
        s = self.quiet()
        self.assertEqual((s.muted, s.skipped, self.lines), ([], {}, []))

    def test_a_check_without_arguments_keeps_a_skip_across_a_feed_rollback(self):
        # The installer's refresh runs omabump-check with no settings
        # arguments: the skips still apply, read from shell.json.
        s = self.quiet({"bar": {"layout": {"right": [{"id": ID, "skippedVersions": {"grok-bot": "0.67.0"}}]}}})
        self.assertTrue(rules.row_skipped("vendor-pkg", True, "0.66.0", s.skipped["grok-bot"]))

    def test_omabump_check_takes_no_settings_arguments(self):
        for rel in ("bin/omabump-check", "lib/omabump/check.py", "Main.qml"):
            with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                self.assertIsNone(re.search(r"--skipped|--muted", f.read()), rel)


class Announce(unittest.TestCase):
    def test_announce_action(self):
        a = rules.announce_action
        self.assertEqual(a("vendor-pkg", True, "", False, "1.1", "1.0"), "send")
        self.assertEqual(a("vendor-pkg", True, "", False, "1.1", "1.1"), "")
        self.assertEqual(a("vendor-pkg", True, "", True, "1.1", ""), "record")
        self.assertEqual(a("vendor-pkg", True, "feed failed", False, "1.1", ""), "")
        self.assertEqual(a("vendor-pkg", False, "", False, "1.1", ""), "")

    def test_a_skip_records_then_a_newer_release_is_sent_once(self):
        a = rules.announce_action
        self.assertEqual(a("vendor-pkg", True, "", True, "0.66.0", ""), "record")
        self.assertEqual(a("vendor-pkg", True, "", False, "0.67.0", "0.66.0"), "send")
        self.assertEqual(a("vendor-pkg", True, "", False, "0.67.0", "0.67.0"), "")
        # A pacman rollback below the announced version announces nothing.
        self.assertEqual(a("vendor-pkg", True, "", False, "0.66.0", "0.67.0"), "")

    def test_mise_compares_strings(self):
        # vercmp calls 1.0.0 and 1.0.0-beta.1 equal; mise rows compare strings.
        self.assertFalse(rules.row_skipped("mise", True, "1.0.0", "1.0.0-beta.1"))
        self.assertEqual(rules.announce_action("mise", True, "", False, "1.0.0", "1.0.0-beta.1"), "send")
        self.assertEqual(rules.announce_action("mise", True, "", False, "1.0.0", "1.0.0"), "")


class Skips(unittest.TestCase):
    def test_row_skipped(self):
        cases = [("mise", True, "1.0.99", "1.0.99", True), ("mise", True, "1.0.99", "1.0.98", False),
                 ("self", True, "0.2.0", "0.2.0", True), ("self", True, "0.1.9", "0.2.0", False),
                 ("vendor-pkg", True, "0.66.0", "0.66.0", True),
                 # A rollback below the skipped version stays skipped (vercmp).
                 ("vendor-pkg", True, "0.66.0", "0.67.0", True),
                 ("vendor-pkg", True, "0.68.0", "0.67.0", False),
                 ("vendor-pkg", False, "0.66.0", "0.66.0", False), ("vendor-pkg", True, "0.66.0", "", False),
                 ("repo", True, "1.2-2", "1.2-2", True),
                 # A skipped epoch does not outrank a later release the vendor names...
                 ("repo", True, "3.0", "1:2.0-2", False),
                 # ...and the vendor's name for the skipped release stays skipped.
                 ("repo", True, "2.0", "1:2.0-2", True)]
        for source, update, latest, skip, want in cases:
            self.assertEqual(rules.row_skipped(source, update, latest, skip), want, (source, latest, skip))

    def test_skip_over(self):
        cases = [("vendor-pkg", True, "0.68.0", "0.67.0", "0.65.0-1", True),
                 ("vendor-pkg", False, "0.67.0", "0.67.0", "1:0.67.0-2", True),
                 ("vendor-pkg", True, "0.66", "0.66.0", "0.65-1", False),
                 ("vendor-pkg", True, "0.66.0", "0.67.0", "0.65.0-1", False),
                 ("vendor-pkg", False, "1.9", "2.0", "1.9-1", False),
                 ("mise", True, "1.0.99", "1.0.98", "1.0.0", True),
                 ("mise", False, "1.0.99", "1.0.99", "1.0.99", True),
                 ("mise", True, "1.0.99", "1.0.99", "1.0.0", False),
                 ("vendor-pkg", False, "", "0.67.0", "0.68.0-1", False),
                 ("repo", True, "3.0", "1:2.0-2", "1:1.0-1", True),
                 ("repo", True, "1.2-2", "1.2-2", "1.2-1", False),
                 ("repo", False, "1.2-2", "1.2-2", "1.2-2", True),
                 ("repo", True, "1:2.0-1", "1:2.0-1", "1:1.9-1", False),
                 ("repo", True, "1:2.0-2", "1:2.0-1", "1:1.9-1", True)]
        for source, update, latest, skip, installed, want in cases:
            self.assertEqual(rules.skip_over(source, update, latest, skip, installed), want,
                             (source, update, latest, skip, installed))

    def test_skip_ended_the_skips_version_once_it_is_over(self):
        s = Settings()
        s.skipped = {"grok-bot": "0.66.0"}
        row = {"pkg": "grok-bot", "source": "repo", "updateAvailable": True, "installed": "0.65-1"}
        self.assertEqual(rules.skip_ended(s, {**row, "latest": "0.67"}), "0.66.0")
        self.assertEqual(rules.skip_ended(s, {**row, "latest": "0.66"}), "")
        self.assertEqual(rules.skip_ended(Settings(), {**row, "latest": "0.67"}), "")

    def test_row_quiet(self):
        def quiet_of(muted, skipped):
            s = Settings()
            s.muted, s.skipped = muted, skipped
            r = rules.Row("r-app", "repo", make_app({}), "")
            rules.row_quiet(r, s, True, "1.2", "1.0-1")
            return r.muted, r.skipped, r.skip_end, r.quiet
        self.assertEqual(quiet_of(["r-app"], {"r-app": "1.2"}), (True, True, "", True))
        self.assertEqual(quiet_of([], {"r-app": "1.1"}), (False, False, "1.1", False))
        self.assertEqual(quiet_of(["r-app"], {}), (True, False, "", True))


if __name__ == "__main__":
    unittest.main()
