"""The rules the panel (Model.js, Scheduler.js) applies as well as the
checker, on the cases in tests/shared-rules.json, which
tests/model.test.mjs and tests/scheduler.test.mjs read too:
the skips a settings write may hold, what each keeps of the widget's
settings entry, whether a failure of the check counts, whether a run is
recent enough that another is not due, and whether the panel may open a
release notes link."""

import json
import os
import unittest

from omabump import due, settings, state, text
from unit_helpers import ROOT, Scratch

ID = "io.github.vladkarok.omabump"

with open(os.path.join(ROOT, "tests", "shared-rules.json"), encoding="utf-8") as f:
    CASES = json.load(f)


class SharedRules(Scratch):
    def test_skip_version_ok(self):
        for version, ok in CASES["skipVersion"]:
            with self.subTest(version=version):
                self.assertIs(text.skip_version_ok(version), ok)

    def test_load_quiet(self):
        for case in CASES["quiet"]:
            with self.subTest(case["name"]):
                self.put("shell.json", {"plugins": [{"id": ID, **case["entry"]}]})
                s = settings.load_quiet(self.path("shell.json"), lambda line: None)
                self.assertEqual((sorted(s.muted), s.skipped), (case["muted"], case["skipped"]))

    def test_failure_counts(self):
        for case in CASES["failures"]:
            with self.subTest(case["name"]):
                self.assertIs(state.failure_counts(case["failure"], set(case["shown"]), case["muted"],
                                                   case["showCli"]), case["counts"])

    def test_run_recent(self):
        for case in CASES["recent"]:
            with self.subTest(last=case["lastSec"]):
                self.assertIs(due.run_recent(case["nowSec"], case["lastSec"], case["intervalSec"]),
                              case["recent"])

    def test_notes_url_ok(self):
        for url, ok in CASES["notesUrl"]:
            with self.subTest(url=url):
                self.assertIs(text.notes_url_ok(url), ok)


if __name__ == "__main__":
    unittest.main()
