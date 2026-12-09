"""omabump.rules and omabump.state: the row rules and status.json."""

import json
import os
import tempfile
import unittest

from omabump import rules, state
from omabump.checkcore import now_iso
from unit_helpers import make_app, tz
from omabump.settings import Settings


def repo_row(installed, repo_version, vendor_version, repo_failed=False, installable=True):
    r = rules.Row("ct", "repo", make_app({"pkg": "ct"}), "CT")
    r.installed_name, r.installed = "ct", installed
    r.repo_version, r.vendor_version, r.repo_failed = repo_version, vendor_version, repo_failed
    r.installable = installable
    rules.repo_derive(r, "the repo failed")
    return r


class Repo(unittest.TestCase):
    def test_repo_newer(self):
        r = repo_row("1.0-1", "1.1-1", "1.1")
        self.assertEqual((r.update, r.installable, r.latest, r.from_), (True, True, "1.1", "feed"))

    def test_only_pkgrel_moved(self):
        r = repo_row("1.1-1", "1.1-2", "1.1")
        self.assertEqual((r.latest, r.from_), ("1.1-2", "repo"))

    def test_vendor_ahead_holds(self):
        r = repo_row("1.0-1", "1.0-1", "1.2")
        self.assertEqual((r.ahead, r.held, r.update, r.installable, r.note), (True, True, True, False,
                                                                               "Not in Omarchy's repo yet"))

    def test_repo_failed_is_never_ahead(self):
        r = repo_row("1.0-1", "", "1.2", repo_failed=True)
        self.assertEqual((r.ahead, r.update, r.route_error), (False, True, "the repo failed"))


class Skips(unittest.TestCase):
    def test_skipped_and_over(self):
        s = Settings()
        s.skipped = {"ct": "1.2"}
        r = rules.Row("ct", "repo", make_app({}), "")
        rules.row_quiet(r, s, True, "1.2", "1.0-1")
        self.assertEqual((r.skipped, r.skip_ended, r.quiet), (True, "", True))
        rules.row_quiet(r, s, True, "1.3", "1.0-1")
        self.assertEqual((r.skipped, r.skip_ended), (False, "1.2"))

    def test_announce_action(self):
        self.assertEqual(rules.announce_action("repo", True, "", False, "1.1", ""), "send")
        self.assertEqual(rules.announce_action("repo", True, "", True, "1.1", ""), "record")
        self.assertEqual(rules.announce_action("repo", True, "", False, "1.1", "1.1"), "")
        self.assertEqual(rules.announce_action("mise", True, "", False, "1.0", "1.1"), "send")
        self.assertEqual(rules.announce_action("repo", True, "oops", False, "1.1", ""), "")


class Status(unittest.TestCase):
    def test_row_order(self):
        rows = [{"pkg": "self:omabump", "section": "plugin"}, {"pkg": "m", "section": "cli"},
                {"pkg": "b", "section": "desktop"}, {"pkg": "a"}, {"pkg": "z", "section": "other"}]
        got = [r["pkg"] for r in state.row_order(rows, ["a", "m", "b"])]
        self.assertEqual(got, ["a", "b", "z", "m", "self:omabump"])

    def test_check_failed(self):
        doc = state.Status(mise_error="x", apps=[{"pkg": "m", "source": "mise", "error": ""}])
        self.assertTrue(state.check_failed(doc, [], True))
        self.assertFalse(state.check_failed(doc, ["m"], True))
        self.assertFalse(state.check_failed(doc, [], False))

    def test_run_recent(self):
        self.assertTrue(state.run_recent(1000, 990, 60))
        self.assertFalse(state.run_recent(1000, 960, 60))
        self.assertFalse(state.run_recent(1000, 1001, 60))
        self.assertFalse(state.run_recent(1000, None, 60))

    def test_date_epoch_reads_the_times_the_checker_writes(self):
        self.assertEqual([state.date_epoch(t) for t in (
            "2026-01-01T00:00:00+00:00", "2026-01-01T02:00:00+02:00", "2026-01-01T00:00:00Z",
            "2025-12-31T19:00:00-05:00", "2026-01-01T00:00:00.500+00:00")], [1767225600] * 5)
        with tz("Europe/Kyiv"):
            self.assertEqual(state.date_epoch(now_iso(1767225600)), 1767225600)

    def test_date_epoch_of_anything_else_is_unknown(self):
        self.assertEqual([state.date_epoch(t) for t in (
            "", "yesterday", "1767225600", "2026-01-01T00:00:00", "2026-01-01", "2026-13-01T00:00:00+00:00",
            "2026-01-01T00:00:00+00:00 trailing", None, 5)], [None] * 9)

    def test_write_and_load(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "status.json")
            prev = state.Status(apps=[{"pkg": "old", "source": "repo"}], inventory_at="t0")
            state.write_check(path, d, [{"pkg": "new", "source": "repo"}], phase=state.RUNNING, at="t1", started="t2",
                              retry=False, run_error="", pkgs=state.OmarchyPkgs(), mise_error="", previous=prev,
                              order=["old", "new"])
            doc = state.status_load(path)
            self.assertEqual([(a["pkg"], a.get("checking")) for a in doc.apps], [("old", True), ("new", None)])
            self.assertEqual((doc.checking, doc.inventory_at), (True, "t0"))
            self.assertIsNone(state.status_load(path, finished=True))
            self.assertEqual(sorted(os.listdir(d)), ["status.json"])
            with open(path, "w") as f:
                json.dump({"schemaVersion": 1, "apps": []}, f)
            self.assertEqual(state.status_load(path).schema, 1)
            self.assertIsNone(state.status_load(path, current=True))


class Failures(unittest.TestCase):
    """What a check does when it cannot write: fail the run, as bash's set -e."""

    def test_status_write_fails_the_run(self):
        from types import SimpleNamespace
        from unittest import mock
        from omabump import check
        me = SimpleNamespace(
            env=SimpleNamespace(status_file="/nonexistent/status.json"), tmp="/nonexistent", rows=[],
            o=SimpleNamespace(retry=False), pkgs_commit="", pkgs_error="", pkgs_note="", mise_note="",
            previous=state.Status(), order=[], pkgs_note_parts=[], pins=SimpleNamespace(follow=False),
            previous_at="", started="")
        with mock.patch.object(state, "write_check", return_value=False):
            with self.assertRaises(check.Exit) as e:
                check.Checker.write_status(me, state.RUNNING)
            self.assertEqual(e.exception.code, 1)
            self.assertFalse(check.Checker.write_status(me, state.STOPPED))

    def test_unopenable_clone_lock_is_busy(self):
        from types import SimpleNamespace
        from omabump import pkgs
        with tempfile.TemporaryDirectory() as d:
            lock = os.path.join(d, "omarchy-pkgs.lock")
            os.mkdir(lock)
            clone = pkgs.Clone(SimpleNamespace(cache_dir=d, pkgs_lock=lock), SimpleNamespace(base=""))
            self.assertFalse(clone.take_lock())
