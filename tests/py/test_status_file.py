"""omabump.state: status.json written, read and checked in one place
(status_load, Status, the two writers), and the field the
installer reads of it (InstalledNow.panel); tests/py/test_rules_state.py holds row_order and
check_failed."""

import json
import os
import types
import unittest

from omabump import state
from omabump.installed_now import InstalledNow
from omabump.row import Stored
from unit_helpers import Scratch, make_app

ST_OK = {"schemaVersion": 2, "apps": [{"pkg": "a", "latest": "1"}, {"pkg": "b"}]}


class Load(Scratch):
    def load(self, text, finished=False):
        path = self.put("status.json", text)
        doc = state.status_load(path, finished)
        return None if doc is None else doc.apps

    def test_a_file_of_schema_version_2(self):
        self.assertEqual(self.load(json.dumps(ST_OK)), ST_OK["apps"])

    def test_a_file_of_schema_version_1_holds_facts_but_is_no_current_check(self):
        """0.5.1 and before: a check starts from its facts and the installer
        reads them; --if-due and --local, as the panel, find no check of
        this release in it."""
        path = self.put("status.json", '{"schemaVersion": 1, "apps": [{"pkg": "a", "latest": "1"}]}')
        doc = state.status_load(path)
        self.assertEqual((doc.schema, doc.apps), (1, [{"pkg": "a", "latest": "1"}]))
        self.assertIsNone(state.status_load(path, current=True))
        self.assertEqual(doc.to_json()["schemaVersion"], state.STATUS_SCHEMA)
        self.assertEqual(state.status_load(self.put("status.json", json.dumps(ST_OK)), current=True).schema, 2)

    def test_no_status_json(self):
        for text in ('{"schemaVersion": 0, "apps": []}', '{"schemaVersion": 3, "apps": []}', '{"apps": []}',
                     '{"schemaVersion": 2, "apps": [{"pkg": 1}]}',
                     '{"schemaVersion": 2, "apps": {}}', '{"schemaVersion": true, "apps": []}', "not json", ""):
            self.assertIsNone(self.load(text), text)
        self.assertIsNone(state.status_load(self.path("none.json")))

    def test_a_running_checks_file_reads_but_is_no_finished_check(self):
        text = '{"schemaVersion": 2, "checking": true, "apps": []}'
        self.assertEqual(self.load(text), [])
        self.assertIsNone(self.load(text, finished=True))
        self.assertEqual(self.load('{"schemaVersion": 2, "checking": false, "apps": []}', finished=True), [])

    def test_a_row_by_its_pkg(self):
        status = state.Status.from_json(ST_OK)
        self.assertEqual(status.row("a"), {"pkg": "a", "latest": "1"})
        self.assertEqual(status.row("c"), {})
        self.assertEqual(Stored.read(status.row("b")).latest, "")

    def test_the_fields_read_back_as_written(self):
        # omarchyPkgs' note is written as its parts in English.
        busy = "The omarchy-pkgs clone is busy with an update; Build now reads its recipe when asked"
        doc = {"schemaVersion": 2, "checkedAt": "c", "checking": False, "startedAt": "s", "inventoryAt": "i",
               "runError": "", "retry": True, "omarchyPkgs": {"commit": "abc", "following": True, "error": "",
                                                              "note": busy,
                                                              "noteParts": [{"key": "note.pkgsBusy", "args": []}]},
               "miseError": "m", "apps": [{"pkg": "a"}]}
        written = state.Status.from_json(doc).to_json()
        # With what the panel reads beside the facts (tests/py/test_view.py).
        self.assertEqual(written.pop("failures"), [{"text": "m", "rows": [], "cli": True}])
        self.assertEqual(written["apps"][0].pop("view")["label"], "a")
        self.assertEqual(written, doc)

    def test_a_field_of_another_type_reads_as_not_set(self):
        status = state.Status.from_json({"schemaVersion": 2, "checkedAt": 5, "retry": "yes", "runError": None,
                                         "omarchyPkgs": [], "apps": []})
        self.assertEqual((status.checked_at, status.retry, status.run_error, status.omarchy_pkgs),
                         ("", False, "", state.OmarchyPkgs()))


class Field(Scratch):
    """The app's row as the installer reads it (InstalledNow.panel, a
    Stored), and the version the panel showed, which it prints
    (InstalledNow.shown)."""

    def now(self, doc, pkg):
        path = self.put("status.json", doc)
        return InstalledNow(types.SimpleNamespace(status_file=path), None, pkg, "repo", pkg, "1")

    def test_its_fields_read_once(self):
        doc = {"schemaVersion": 2, "apps": [{"pkg": "a", "latest": "1", "updateAvailable": True, "installed": 5}]}
        self.assertEqual(self.now(doc, "a").panel(), Stored(pkg="a", latest="1", update=True))

    def test_nothing_from_another_schema_version_or_a_missing_row(self):
        self.assertEqual(self.now({"schemaVersion": 3, "apps": [{"pkg": "a", "latest": "1"}]}, "a").panel(), Stored())
        # 0.5.1's file holds the same facts.
        self.assertEqual(self.now({"schemaVersion": 1, "apps": [{"pkg": "a", "latest": "1"}]}, "a").panel().latest, "1")
        self.assertEqual(self.now(ST_OK, "c").panel(), Stored())

    def test_the_version_shown_on_one_line_terminal_safe(self):
        now = self.now({"schemaVersion": 2, "apps": [{"pkg": "a", "latest": "2\x1b[2J\nsecond"}]}, "a")
        now.panel_reached("1")
        self.assertEqual(now.shown, "2^[[2J")


class Write(Scratch):
    PREV = state.Status(inventory_at="then",
                        apps=[{"pkg": "mise:m", "source": "mise"}, {"pkg": "x", "source": "repo"}])

    def write(self, phase):
        path = self.path("status.json")
        ok = state.write_check(path, self.dir, [{"pkg": "self:omabump", "source": "self"}, {"pkg": "y", "source": "repo"}],
                               phase=phase, at="at", started="started", retry=True, run_error="",
                               pkgs=state.OmarchyPkgs(commit="commit"), mise_error="", previous=self.PREV,
                               order=["x", "y", "mise:m"])
        self.assertTrue(ok)
        with open(path) as f:
            d = json.load(f)
        return [d["schemaVersion"], d["checking"], d["inventoryAt"], d["retry"], d["omarchyPkgs"]["commit"],
                [a["pkg"] + ("*" if a.get("checking") else "") for a in d["apps"]]]

    def test_while_checking_the_last_rows_not_read_yet_stay_marked(self):
        self.assertEqual(self.write(state.RUNNING), [2, True, "then", True, "commit", ["x*", "y", "mise:m*", "self:omabump"]])

    def test_the_final_write_has_the_runs_rows_alone_read_now(self):
        self.assertEqual(self.write(state.DONE), [2, False, "started", True, "commit", ["y", "self:omabump"]])
        self.assertIsNotNone(state.status_load(self.path("status.json"), finished=True))
        self.assertEqual(sorted(os.listdir(self.dir)), ["status.json"])

    def test_a_run_that_stopped_early_keeps_the_last_rows_unmarked(self):
        got = self.write(state.STOPPED)
        self.assertEqual((got[1], got[2], got[5]), (False, "then", ["x", "y", "mise:m", "self:omabump"]))

    def test_the_local_refresh_rows_changed_dropped_and_added_icons_from_the_table(self):
        path = self.path("status.json")
        prev = state.Status(checked_at="c", inventory_at="then",
                            apps=[{"pkg": "x", "v": 1, "icon": "old"}, {"pkg": "z", "v": 1}])
        table = [make_app(e) for e in ({"pkg": "x", "icon": "new"}, {"pkg": "w"}, {"pkg": "z"})]
        self.assertTrue(state.write_local(path, self.dir, prev, table, {"w": {"pkg": "w", "v": 3}, "z": None}, "now"))
        with open(path) as f:
            d = json.load(f)
        # Each row's view is made again, its icons the table's.
        self.assertEqual([a.pop("view")["icon"] for a in d["apps"]], ["new", ""])
        self.assertEqual([d["checkedAt"], d["inventoryAt"], d["apps"]],
                         ["c", "now", [{"pkg": "x", "v": 1, "icon": "new", "iconLight": ""},
                                       {"pkg": "w", "v": 3, "icon": "", "iconLight": ""}]])

    def test_a_write_that_cannot_rename_fails_and_leaves_nothing(self):
        os.mkdir(self.path("status.json"))
        self.assertFalse(state.write_local(self.path("status.json"), self.dir, state.Status(), [], {}, "now"))
        self.assertEqual(sorted(os.listdir(self.dir)), ["status.json"])


if __name__ == "__main__":
    unittest.main()
