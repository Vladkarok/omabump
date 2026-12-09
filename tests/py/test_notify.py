"""omabump.notify: a check's notifications, sent once per row id and
version with notify-send and recorded in notified.json."""

import json
import os
import types

from omabump import notify, row
from omabump.settings import Settings
from unit_helpers import ROOT, Given, Scratch, make_app, read

CT = make_app({"pkg": "ct", "label": "CT", "source": "repo", "build": True,
               "feed": {"type": "github-release", "repo": "ex/ct"}})


def repo_row(installed="1.0-1", repo="1.1-1", vendor="1.1", **facts):
    r = row.derive(CT, ("ct", installed), row.Stored.read({}), Given(latest=vendor, repo_version=repo), Settings())
    for k, v in facts.items():
        setattr(r, k, v)
    return r


class Notifications(Scratch):
    def setUp(self):
        super().setUp()
        self.program("notify-send", f'printf "%s\\n" "$*" >> "{self.path("sent")}"\n')
        self.env = types.SimpleNamespace(notified_file=self.path("notified.json"), i18n_dir=os.path.join(ROOT, "i18n"),
                                         language_file=self.path("language"))

    def run_rows(self, *rows, build_ahead=False):
        n = notify.Notifications(self.env, self.dir, build_ahead)
        with self.bin_path():
            self.assertTrue(all(n.row(r) for r in rows))

    def sent(self):
        return read(self.path("sent")).splitlines() if os.path.exists(self.path("sent")) else []

    def notified(self):
        with open(self.path("notified.json")) as f:
            return json.load(f)

    def test_the_repos_version_once(self):
        self.run_rows(repo_row())
        self.run_rows(repo_row())
        self.assertEqual(len(self.sent()), 1)
        self.assertIn("CT 1.1", self.sent()[0])
        self.assertEqual(self.notified(), {"ct": "1.1-1"})

    def test_a_quiet_row_is_recorded_not_sent(self):
        self.run_rows(repo_row(quiet=True))
        self.assertEqual((self.sent(), self.notified()), ([], {"ct": "1.1-1"}))

    def test_a_buildable_release_ahead_only_with_build_now_on(self):
        ahead = repo_row(repo="1.0-1", vendor="1.2")
        self.assertEqual((ahead.ahead, ahead.buildable, ahead.held), (True, True, True))
        self.run_rows(ahead)
        self.assertEqual(self.sent(), [])
        self.run_rows(ahead, build_ahead=True)
        self.assertEqual(len(self.sent()), 1)
        self.assertTrue(self.sent()[0].startswith("-a Omabump -u low -- "))
        self.assertEqual(self.notified(), {"ahead:ct": "1.2"})

    def test_a_failed_notify_send_records_nothing(self):
        self.program("notify-send", "exit 1\n")
        self.run_rows(repo_row())
        self.assertFalse(os.path.exists(self.path("notified.json")))

    def test_a_notified_json_that_cannot_be_written_fails(self):
        n = notify.Notifications(self.env, self.path("no-such-dir"), False)
        with self.bin_path():
            self.assertFalse(n.row(repo_row()))
