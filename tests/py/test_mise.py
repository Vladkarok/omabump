"""omabump.mise: how mise's answers are read."""

import types
import unittest

from omabump import mise
from omabump.i18n import english
from unit_helpers import make_app


class Readers(unittest.TestCase):
    def test_err_line(self):
        self.assertEqual(mise.err_line("\x1b[33mmise WARN\x1b[0m slow\n  \n\x1b[31merror\x1b[0m: boom\n"), "error: boom")
        self.assertEqual(mise.err_line(""), "no error message")

    def test_outdated_table(self):
        t = mise.outdated_table('{"a": {"latest": "1.1", "n": 2.50, "x": [1], "c": "bad\\u0007"}, "b": "odd"}')
        self.assertEqual(t, {"a": {"latest": "1.1", "n": "2.5"}, "b": {"odd": True}})
        self.assertIsNone(mise.outdated_table("[]"))
        self.assertIsNone(mise.outdated_table("nope"))
        self.assertIsNone(mise.outdated_table(""))

    def test_active(self):
        ls = {"npm:x": [{"version": "1.0", "active": False}], "x": [{"version": 2, "active": True}]}
        self.assertEqual(mise.active(make_app({"tool": ["npm:x", "x"]}), ls), ("x", "2"))
        self.assertIsNone(mise.active(make_app({"tool": "y"}), ls))
        self.assertIsNone(mise.active(make_app({"tool": "x"}), {"x": [{"version": "1", "active": True, "installed": False}]}))


class Rows(unittest.TestCase):
    def mise(self, **kw):
        m = mise.Mise.__new__(mise.Mise)
        mise.Mise.__init__(m, types.SimpleNamespace(mise_data_dir="/nonexistent"), None)
        m.safe = {"x": True}
        for k, v in kw.items():
            setattr(m, k, v)
        return m

    def test_update(self):
        r = self.mise(outdated={"x": {"latest": "1.1"}}).row("x", "1.0")
        self.assertEqual((r["state"], r["latest"], r["route_ok"]), ("update", "1.1", True))

    def test_pinned(self):
        r = self.mise(bump={"x": {"latest": "2.0", "requested": "1"}}).row("x", "1.0")
        self.assertEqual((r["state"], english(r["note_parts"])), ("pinned", "Pinned to 1, 2.0 exists"))

    def test_held_by_settings(self):
        r = self.mise(bump={"x": {"bump": "2.0", "requested": "latest"}}).row("x", "1.0")
        self.assertEqual(english(r["note_parts"]), "Held back by your mise settings, 2.0 exists")

    def test_current(self):
        r = self.mise().row("x", "1.0")
        self.assertEqual((r["state"], r["latest"]), ("current", "1.0"))

    def test_unchecked(self):
        r = self.mise().row("core:y", "1.0")
        self.assertEqual((r["state"], english(r["note_parts"])), ("unchecked", "Update check skipped: core backend"))

    def test_errors_come_first(self):
        r = self.mise(error="mise outdated failed: x", outdated={"x": {"latest": "1.1"}}).row("x", "1.0")
        self.assertEqual((r["state"], r["feed_error"]), ("error", "mise outdated failed: x"))
        r = self.mise(held={"x": "held"}).row("x", "1.0")
        self.assertEqual(r["feed_error"], "held")

    def test_fetch_failures(self):
        m = self.mise(query=["x", "aqua:o/y"])
        m.note_fetch_failures("mise WARN  Error getting latest version for x@1.0: 403\n"
                              "mise WARN  Error getting latest version for aqua:o/y@2.0: 504\n"
                              "mise WARN  Could not check 2 tools for updates: x@1.0, aqua:o/y@2.0\n")
        self.assertEqual(m.fetch_failed, {"x": "403", "aqua:o/y": "504"})

    def test_fetch_failures_as_mise_worded_them_before(self):
        m = self.mise(query=["x", "aqua:o/y"])
        m.note_fetch_failures("WARN Error getting latest version for x: 403\n"
                              "WARN Remote versions cannot be fetched for o/y: 504\n")
        self.assertEqual(m.fetch_failed, {"x": "403", "aqua:o/y": "504"})
