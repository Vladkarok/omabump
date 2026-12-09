"""omabump.settings and omabump.apps: shell.json's settings, pins.json and
the app table."""

import json
import os
import tempfile
import unittest

from omabump import apps, settings


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.lines = []

    def tearDown(self):
        self.dir.cleanup()

    def put(self, name, value):
        path = os.path.join(self.dir.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        return path


class Quiet(Scratch):
    def test_entry_from_the_bar_layout(self):
        path = self.put("shell.json", {"bar": {"layout": {"right": [
            {"id": "io.github.vladkarok.omabump", "mutedApps": ["b-app", "a-app", "Bad Id"],
             "skippedVersions": {"c-app": "1.0", "d-app": "bad version"}, "notify": " FALSE ", "showCli": True}]}}})
        s = settings.load_quiet(path, self.lines.append)
        self.assertEqual(s.muted, ["a-app", "b-app"])
        self.assertEqual(s.skipped, {"c-app": "1.0"})
        self.assertEqual((s.notify, s.show_cli, s.build_ahead), (False, True, None))
        self.assertEqual(self.lines, ['ignoring muted id "Bad Id"', 'ignoring skipped entry "d-app=bad version"'])

    def test_entry_in_every_section_of_the_bar(self):
        # The shell's bar has six sections (its BarModel.js `sections`); the
        # widget keeps its settings in whichever one it was dragged to.
        for section in ("left", "centerBegin", "center", "centerEnd", "right", "tray"):
            path = self.put("shell.json", {"bar": {"layout": {
                "left": ["omarchy.workspaces"], "right": [{"id": "omarchy.clock"}],
                section: [{"id": "io.github.vladkarok.omabump", "mutedApps": ["a-app"], "notify": False}]}}})
            s = settings.load_quiet(path, self.lines.append)
            self.assertEqual((s.muted, s.notify), (["a-app"], False), section)

    def test_the_bars_own_sections_first_in_their_order(self):
        # Two entries of the widget: the one in the first section along the
        # bar wins, whatever order the file lists them in, and a key that
        # is no section of today's bar comes after them.
        path = self.put("shell.json", {"bar": {"layout": {
            "pool": [{"id": "io.github.vladkarok.omabump", "mutedApps": ["pool-app"]}],
            "right": [{"id": "io.github.vladkarok.omabump", "mutedApps": ["right-app"]}],
            "centerEnd": [{"id": "io.github.vladkarok.omabump", "mutedApps": ["end-app"]}]}}})
        self.assertEqual(settings.load_quiet(path, self.lines.append).muted, ["end-app"])

    def test_not_json(self):
        path = self.put("shell.json", "{")
        s = settings.load_quiet(path, self.lines.append)
        self.assertEqual(s.muted, [])
        self.assertEqual(self.lines, [f"ignoring {path}: not JSON"])


class Pins(Scratch):
    def test_shipped_pin(self):
        shipped = self.put("pins.json", {"omarchyPkgs": {"commit": "a" * 40, "ref": "refs/heads/master"}})
        p = settings.load_pins(shipped, os.path.join(self.dir.name, "none.json"), self.lines.append)
        self.assertEqual((p.base, p.follow, p.error), ("a" * 40, False, ""))

    def test_user_follow(self):
        shipped = self.put("pins.json", {"omarchyPkgs": {"commit": "a" * 40}})
        user = self.put("user.json", {"omarchyPkgs": {"follow": "master"}})
        p = settings.load_pins(shipped, user, self.lines.append)
        self.assertTrue(p.follow)

    def test_user_file_not_an_object(self):
        shipped = self.put("pins.json", {"omarchyPkgs": {"commit": "a" * 40}})
        user = self.put("user.json", "[1]")
        settings.load_pins(shipped, user, self.lines.append)
        self.assertEqual(self.lines, [f"ignoring {user}: not a JSON object"])


class Table(Scratch):
    def test_user_entries_merge_by_pkg(self):
        shipped = self.put("apps.json", [{"pkg": "a-app", "label": "A", "source": "repo"},
                                         {"pkg": "b-app", "label": "B", "source": "repo"}])
        user = self.put("user.json", [{"pkg": "a-app", "label": "Mine"}, {"pkg": "b-app", "disabled": True},
                                      {"pkg": "c-app", "source": "nope"}])
        table = apps.apps_table(shipped, user, self.lines.append)
        self.assertEqual([(a.pkg, a.label) for a in table], [("a-app", "Mine")])
        self.assertEqual(len(self.lines), 1)
        self.assertIn('"c-app"', self.lines[0])

    def test_routes(self):
        self.assertEqual(apps.route("repo").newest, "repo")
        self.assertEqual(apps.route("nope").newest, "")
        self.assertEqual(apps.App("p", "repo", section_given="cli").section, "cli")
        self.assertEqual(apps.SELF_APP.section, "plugin")
