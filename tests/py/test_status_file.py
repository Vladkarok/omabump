"""omabump.state: status.json written, read and checked in one place
(status_load, status_row, row_unread, the two writers), and the field the
installer reads of it (status_field, install.Run.panel_row). tests/run.sh's
status.json group; tests/py/test_rules_state.py holds row_order,
check_failed and run_recent."""

import json
import os
import types
import unittest

from omabump import install, state
from unit_helpers import Scratch

ST_OK = {"schemaVersion": 1, "apps": [{"pkg": "a", "latest": "1"}, {"pkg": "b"}]}


class Load(Scratch):
    def load(self, text, finished=False):
        path = self.put("status.json", text)
        doc = state.status_load(path, finished)
        return None if doc is None else doc["apps"]

    def test_a_file_of_schema_version_1(self):
        self.assertEqual(self.load(json.dumps(ST_OK)), ST_OK["apps"])

    def test_no_status_json(self):
        for text in ('{"schemaVersion": 2, "apps": []}', '{"apps": []}', '{"schemaVersion": 1, "apps": [{"pkg": 1}]}',
                     '{"schemaVersion": 1, "apps": {}}', '{"schemaVersion": true, "apps": []}', "not json", ""):
            self.assertIsNone(self.load(text), text)
        self.assertIsNone(state.status_load(self.path("none.json")))

    def test_a_running_checks_file_reads_but_is_no_finished_check(self):
        text = '{"schemaVersion": 1, "checking": true, "apps": []}'
        self.assertEqual(self.load(text), [])
        self.assertIsNone(self.load(text, finished=True))
        self.assertEqual(self.load('{"schemaVersion": 1, "checking": false, "apps": []}', finished=True), [])

    def test_status_row(self):
        self.assertEqual(state.status_row(ST_OK, "a"), {"pkg": "a", "latest": "1"})
        self.assertEqual(state.status_row(ST_OK, "c"), {})
        self.assertEqual(state.status_row(ST_OK, "a").get("latest"), "1")
        self.assertEqual(state.status_row(ST_OK, "b").get("latest") or "", "")
        self.assertEqual(state.status_row(None, "a"), {})

    def test_row_unread_from_its_field(self):
        self.assertTrue(state.row_unread({"unread": True, "note": "y"}))
        self.assertFalse(state.row_unread({"unread": False, "unchecked": True, "note": "Not checked yet"}))
        self.assertFalse(state.row_unread({"unread": False}))


class Field(Scratch):
    """status_field, as the installer reads a field of its row."""

    def field(self, doc, pkg, name):
        path = self.put("status.json", doc)
        run = install.Run(types.SimpleNamespace(plugin_dir="/nonexistent", status_file=path),
                          types.SimpleNamespace(base=""))
        run.pkg = pkg
        return run.panel_row(name)

    def test_a_string_field_a_flag_as_text(self):
        doc = {"schemaVersion": 1, "apps": [{"pkg": "a", "latest": "1", "updateAvailable": True, "held": False}]}
        self.assertEqual((self.field(doc, "a", "latest"), self.field(doc, "a", "updateAvailable"),
                          self.field(doc, "a", "held")), ("1", "true", "false"))

    def test_nothing_from_another_schema_version_a_missing_row_or_a_number(self):
        self.assertEqual(self.field({"schemaVersion": 2, "apps": [{"pkg": "a", "latest": "1"}]}, "a", "latest"), "")
        self.assertEqual(self.field(ST_OK, "c", "latest"), "")
        self.assertEqual(self.field({"schemaVersion": 1, "apps": [{"pkg": "a", "n": 5}]}, "a", "n"), "")

    def test_one_line_terminal_safe(self):
        doc = {"schemaVersion": 1, "apps": [{"pkg": "a", "note": "x\x1b[2J\nsecond"}]}
        self.assertEqual(self.field(doc, "a", "note"), "x^[[2J")


class Write(Scratch):
    PREV = {"schemaVersion": 1, "inventoryAt": "then",
            "apps": [{"pkg": "mise:m", "source": "mise"}, {"pkg": "x", "source": "repo"}]}

    def write(self, final):
        path = self.path("status.json")
        ok = state.write_check(path, self.dir, [{"pkg": "self:omabump", "source": "self"}, {"pkg": "y", "source": "repo"}],
                               final=final, at="at", started="started", retry=1, run_error="", commit="commit",
                               pkgs_error="", pkgs_note="", mise_error="", previous=self.PREV,
                               order=["x", "y", "mise:m"], pkgs_note_parts=[], following=False)
        self.assertTrue(ok)
        with open(path) as f:
            d = json.load(f)
        return [d["schemaVersion"], d["checking"], d["inventoryAt"], d["retry"], d["omarchyPkgs"]["commit"],
                [a["pkg"] + ("*" if a.get("checking") else "") for a in d["apps"]]]

    def test_while_checking_the_last_rows_not_read_yet_stay_marked(self):
        self.assertEqual(self.write(0), [1, True, "then", True, "commit", ["x*", "y", "mise:m*", "self:omabump"]])

    def test_the_final_write_has_the_runs_rows_alone_read_now(self):
        self.assertEqual(self.write(1), [1, False, "started", True, "commit", ["y", "self:omabump"]])
        self.assertIsNotNone(state.status_load(self.path("status.json"), finished=True))
        self.assertEqual(sorted(os.listdir(self.dir)), ["status.json"])

    def test_a_run_that_stopped_early_keeps_the_last_rows_unmarked(self):
        got = self.write(2)
        self.assertEqual((got[1], got[2], got[5]), (False, "then", ["x", "y", "mise:m", "self:omabump"]))

    def test_the_local_refresh_rows_changed_dropped_and_added_icons_from_the_table(self):
        path = self.path("status.json")
        prev = {"schemaVersion": 1, "checkedAt": "c", "inventoryAt": "then",
                "apps": [{"pkg": "x", "v": 1, "icon": "old"}, {"pkg": "z", "v": 1}]}
        table = [{"pkg": "x", "icon": "new"}, {"pkg": "w"}, {"pkg": "z"}]
        self.assertTrue(state.write_local(path, self.dir, prev, table, [{"pkg": "w", "v": 3}, {"pkg": "z", "_drop": True}],
                                          "now"))
        with open(path) as f:
            d = json.load(f)
        self.assertEqual([d["checkedAt"], d["inventoryAt"], d["apps"]],
                         ["c", "now", [{"pkg": "x", "v": 1, "icon": "new", "iconLight": ""},
                                       {"pkg": "w", "v": 3, "icon": "", "iconLight": ""}]])

    def test_a_write_that_cannot_rename_fails_and_leaves_nothing(self):
        os.mkdir(self.path("status.json"))
        self.assertFalse(state.write_local(self.path("status.json"), self.dir, {"apps": []}, [], [], "now"))
        self.assertEqual(sorted(os.listdir(self.dir)), ["status.json"])


if __name__ == "__main__":
    unittest.main()
