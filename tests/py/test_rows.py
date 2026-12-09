"""omabump.rules: what is known about an app made a row (row_derive,
repo_derive, self_row, row_json), the Update and Switch rules
(update_blocked, switch_target_ok, vendor_ahead) and build_why
(tests/run.sh's rows group and the repo rows of its Omarchy's repo
group). tests/py/test_rules_state.py holds a few repo rows and the skips;
tests/py/test_quiet_skips.py the rest of the skips."""

import json
import unittest

from omabump import apps, mise, rules
from unit_helpers import make_app
from omabump.settings import Settings
from omabump.text import clean_text

R_APP = make_app({"pkg": "r-app", "label": "R <App>", "icon": "assets/r.svg"})


def derived(source, name, installed, latest, frm, app=None, **facts):
    """A row as a check's route would leave it (installable, the route's
    note), through row_derive and row_json."""
    app = make_app(app) if app else R_APP
    r = rules.Row("r-app", source, app, app.label)
    r.installed_name, r.installed, r.latest, r.from_ = name, installed, latest, frm
    r.installable, r.note, r.note_parts = True, "A note of the route", None
    # A copy that updates itself has no route: nothing installable, no note.
    if name.startswith("~/"):
        r.self_updating, r.installable, r.note = True, False, ""
    for k, v in facts.items():
        setattr(r, k, v)
    rules.row_derive(r, Settings(), lambda: True, "")
    return rules.row_json(r)


def fields(row, *names):
    def text(v):
        return str(v).lower() if isinstance(v, bool) else str(v)
    return "|".join(text(row[n]) for n in names)


ROW_FIELDS = ("updateAvailable", "installable", "held", "switchable", "unchecked", "note")


class Versions(unittest.TestCase):
    def test_row_newer(self):
        # A feed knows only upstream's version: the installed one is compared
        # less epoch and pkgrel. A version from mise (or none) as it is.
        self.assertTrue(rules.row_newer("1.2", "1:1.0-1", "feed"))
        self.assertFalse(rules.row_newer("1.2", "1:1.0-1", "mise"))
        self.assertFalse(rules.row_newer("1.2", "1.2-5", "feed"))

    def test_row_past(self):
        self.assertTrue(rules.row_past("1.3-1", "1.2", "feed"))
        self.assertFalse(rules.row_past("2:1.2-7", "1.2", "feed"))
        self.assertTrue(rules.row_past("2:1.2-7", "1.2", "mise"))


class SwitchTarget(unittest.TestCase):
    """switch_target_ok: the one rule the check and the installer share for
    whether Switch may install a version over what is installed."""

    def test_switch_target_ok(self):
        self.assertTrue(rules.switch_target_ok("1.2-3", "1.2"))
        self.assertTrue(rules.switch_target_ok("1:1.2-1", "1:1.2-1"))
        self.assertTrue(rules.switch_target_ok("1.0-1", "1.2-1"))
        self.assertFalse(rules.switch_target_ok("1.2-2", "1.2-1"))
        self.assertFalse(rules.switch_target_ok("1:1.0-1", "2.0-1"))
        self.assertFalse(rules.switch_target_ok("1.2-1", ""))


class VendorAhead(unittest.TestCase):
    def test_vendor_ahead(self):
        va = rules.vendor_ahead
        self.assertTrue(va("1.0-1", "1.1-1", "1.2"))
        self.assertFalse(va("1.0-1", "1.2-1", "1.2"))
        self.assertFalse(va("1.2-1", "1.0-1", "1.2"))
        self.assertTrue(va("1.0-1", "", "1.2"))
        self.assertFalse(va("1.0-1", "", ""))
        # Upstream parts compared, as a feed has no epoch.
        self.assertTrue(va("1:1.0-1", "1:1.0-1", "1.2"))
        # A repo whose database could not be read may have the release.
        self.assertFalse(va("1.0-1", "", "1.2", True))
        self.assertTrue(va("1.0-1", "", "1.2", False))


class UpdateBlocked(unittest.TestCase):
    def test_the_reason_apps_json_gives(self):
        self.assertEqual(rules.update_blocked(make_app({"pkg": "a", "source": "repo", "updateBlocked": "a known problem"}), False),
                         "a known problem")

    def test_none_for_an_app_that_updates_itself(self):
        self.assertEqual(rules.update_blocked(make_app({"pkg": "a", "source": "repo", "updateBlocked": "x"}), True), "")

    def test_none_for_omabumps_own_row(self):
        self.assertEqual(rules.update_blocked(apps.SELF_APP, False), "")

    def test_none_without_one(self):
        for v in ("", None, False):
            self.assertEqual(rules.update_blocked(make_app({"pkg": "a", "source": "repo", "updateBlocked": v}), False), "", v)
        self.assertEqual(rules.update_blocked(make_app({"pkg": "a", "source": "repo"}), False), "")

    def test_trailing_newlines_dropped(self):
        self.assertEqual(rules.update_blocked(make_app({"pkg": "a", "updateBlocked": "broken\n\n"}), False), "broken")

    def test_apply_blocked_turns_update_off_and_says_why_first(self):
        r = rules.Row("a", "repo", make_app({}), "A")
        r.installable, r.note, r.note_parts, r.blocked = True, "a note", [], "a known problem"
        rules.apply_blocked(r)
        self.assertEqual((r.installable, r.note), (False, "Update off: a known problem; a note"))
        self.assertEqual(r.note_parts, [{"key": "note.updateOff", "args": ["a known problem"]}])
        r = rules.Row("a", "repo", make_app({}), "A")
        r.installable = True
        rules.apply_blocked(r)
        self.assertEqual((r.installable, r.note), (True, ""))


class Row(unittest.TestCase):
    WHOLE = ('{"pkg":"r-app","label":"R ‹App›","source":"vendor-pkg","installedName":"r-app","installed":"1.0-1",'
             '"latest":"1.2","versionFrom":"feed","updateAvailable":true,"installable":true,"error":"",'
             '"note":"A note of the route","stale":false,"switchable":false,"skipped":false,"skipEnded":"",'
             '"unchecked":false,"held":false,"omarchyUpdate":false,"blocked":false,"selfUpdating":false,'
             '"icon":"assets/r.svg","iconLight":"","holdClause":"","unread":false,"section":"desktop",'
             '"switchRoute":true,"repoVersion":"","vendorVersion":"","ahead":false,"buildable":false,"buildNote":"",'
             '"buildNoteFrom":"","noteParts":null,"buildNoteParts":[],"repoFailed":false,"releaseNotes":"",'
             '"releaseNotesVersion":"","releaseNotesChangelog":false}')

    def test_a_vendor_row_with_an_update_the_whole_row(self):
        row = derived("vendor-pkg", "r-app", "1.0-1", "1.2", "feed")
        want = json.loads(self.WHOLE)
        self.assertEqual(row, want)
        self.assertEqual(list(row), list(want))

    def notes(self, link, version, changelog=False):
        row = derived("vendor-pkg", "r-app", "1.0-1", "1.2", "feed", release_notes=link,
                      release_notes_version=version, release_notes_changelog=changelog)
        return row["releaseNotes"], row["releaseNotesVersion"], row["releaseNotesChangelog"]

    def test_the_release_notes_link_as_it_is_with_its_version(self):
        # Its & too: clean_text would change it.
        self.assertEqual(self.notes("https://ex.com/n?v=1.2&x=1", "1.2"), ("https://ex.com/n?v=1.2&x=1", "1.2", False))
        self.assertEqual(self.notes("https://ex.com/c", "1.2", True), ("https://ex.com/c", "1.2", True))
        self.assertEqual(self.notes("https://ex.com/n", "", True), ("", "", False))

    def test_no_field_nothing_reads(self):
        row = derived("vendor-pkg", "r-app", "1.0-1", "1.2", "feed")
        for key in ("muted", "request", "recipe"):
            self.assertNotIn(key, row)

    def test_the_feeds_version_is_the_installed_ones_upstream_part_no_update(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app", "2:1.2-3", "1.2", "feed"), *ROW_FIELDS),
                         "false|true|false|false|false|A note of the route")

    def test_under_another_name_at_the_newest_version_switch(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app-bin", "1.2-1", "1.2", "feed"), *ROW_FIELDS),
                         "false|true|false|true|false|A note of the route")

    def test_under_another_name_and_behind_update_replaces_it(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app-bin", "1.1-1", "1.2", "feed"), *ROW_FIELDS),
                         "true|true|false|false|false|A note of the route")

    def test_under_another_name_past_the_newest_version_no_switch(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app-bin", "1.3-1", "1.2", "feed"), *ROW_FIELDS),
                         "false|true|false|false|false|A note of the route")

    def test_no_switch_on_a_route_without_it(self):
        self.assertEqual(fields(derived("indicator", "r-app-bin", "1.2-1", "1.2", "feed"), *ROW_FIELDS),
                         "false|true|false|false|false|A note of the route")

    def test_a_copy_that_updates_itself_compared_as_it_is_its_note_says_how(self):
        row = derived("repo", "~/.r/app", "1.1", "1.2", "feed", {"pkg": "r-app", "selfUpdate": "run r update"})
        self.assertEqual(fields(row, *ROW_FIELDS), "true|false|false|false|false|Updates itself: run r update")
        self.assertEqual(row["noteParts"], [{"key": "note.updatesItself", "args": ["run r update"]}])

    def test_a_copy_at_a_pre_release_unchecked_and_why(self):
        row = derived("repo", "~/.r/app", "1.3-nightly.1", "1.2", "feed", {"pkg": "r-app"})
        self.assertEqual(fields(row, *ROW_FIELDS),
                         "false|false|false|false|true|Pre-release build, not compared with the feed's stable "
                         "releases; Updates itself: open r-app to update")

    def test_a_copy_whose_version_is_not_known_or_no_release_number(self):
        def note(have, have_7z, app=None):
            r = rules.Row("r-app", "repo", make_app(app or {"pkg": "r-app"}), "R")
            r.self_updating = True
            rules.self_row(r, lambda: have_7z, "~/.r/app", have, "1.2")
            return r.unchecked, r.note
        self.assertEqual(note("", True), (True, "Version unknown: 7z could not read it from the AppImage; "
                                                "Updates itself: open R to update"))
        self.assertEqual(note("", False)[1].split(";")[0],
                         "Version unknown: install 7zip to read it (sudo pacman -S --needed 7zip)")
        self.assertEqual(note("", True, {"pkg": "r-app", "npmPackage": "~/.r/app"})[1].split(";")[0],
                         "Version unknown: its package.json names none")
        self.assertEqual(note("nightly", True)[1].split(";")[0], "Not a release number, not compared with the feed's")

    def test_a_copy_is_never_ahead_nor_buildable(self):
        self.assertEqual(fields(derived("repo", "~/.r/app", "1.1", "1.2", "feed", {"pkg": "r-app"}), "ahead",
                                "buildable"), "false|false")


class BuildWhy(unittest.TestCase):
    def why(self, may_build, blocked, missing, recipe):
        r = rules.Row("r-app", "repo", make_app({}), "R")
        rules.build_why(r, may_build, blocked, missing, recipe, [], [])
        return r.build_reason, r.build_from

    def test_in_order_no_build_update_off_tools_the_recipe(self):
        got = [self.why(False, "x", "m", "held"), self.why(True, "x", "m", "held"), self.why(True, "", "m", "held"),
               self.why(True, "", "", "held"), self.why(True, "", "", "")]
        self.assertEqual(got, [("Not in Omarchy's repo yet", "entry"), ("Update off: x", "off"), ("m", "tools"),
                               ("held", "recipe"), ("", "")])


class MiseLadder(unittest.TestCase):
    """mise_row's answer, which the check shows and Update acts on."""

    def state(self, outdated, bump, have, safe=None, error="", fetch_failed=""):
        m = mise.Mise(None, None)
        m.safe = {"t": True} if safe is None else safe
        m.outdated, m.bump, m.error = outdated, bump, error
        if fetch_failed:
            m.fetch_failed = {"t": fetch_failed}
        r = m.row("t", have)
        return "|".join([r["state"], r["latest"], str(r["installable"]).lower(), str(r["mise_update"]).lower(),
                         r["request"], r["note"], r["feed_error"]])

    def test_the_ladder(self):
        self.assertEqual(self.state({}, {}, "1.0", safe={}),
                         "unchecked||false|false||Update check skipped: not on a backend Omabump queries|")
        self.assertEqual(self.state({}, {}, "1.0", error="mise outdated failed: x"),
                         "error||true|false|||mise outdated failed: x")
        self.assertEqual(self.state({}, {}, "1.0", fetch_failed="rate limited"),
                         "error||true|false|||mise could not fetch the versions of t: rate limited")
        self.assertEqual(self.state({"t": {"latest": "1.1"}}, {}, "1.0"), "update|1.1|true|true|||")
        self.assertEqual(self.state({}, {"t": {"bump": "0.97", "latest": "0.97.1", "requested": "0.96"}}, "0.96.0"),
                         "pinned|0.97.1|false|false|0.96|Pinned to 0.96, 0.97.1 exists|")
        self.assertEqual(self.state({}, {"t": {"latest": "2.0", "requested": "latest"}}, "1.0"),
                         "pinned|2.0|false|false|latest|Held back by your mise settings, 2.0 exists|")
        self.assertEqual(self.state({}, {}, "1.0"), "current|1.0|true|false|||")


REPO_ERROR = "could not fetch Omarchy's repo database from https://pkgs.example (curl exit 6)"
RD_ALL = ("updateAvailable", "installable", "held", "latest", "versionFrom", "stale", "error", "note", "holdClause",
          "repoVersion", "ahead", "buildable", "buildNote", "switchable")


def repo_derived(installed, vendor, feed_error, repo_state, repo_version, installable=True, name="r-app",
                 build_reason=""):
    """A check's repo row: the route's installable as given, the vendor's
    version as the feed gave it (or, with a feed error, the last check's),
    through row_derive and row_json, with the error as the check joins it."""
    r = rules.Row("r-app", "repo", make_app({"pkg": "r-app", "label": "R"}), "R")
    r.installed_name, r.installed, r.vendor_version, r.feed_error = name, installed, vendor, feed_error
    r.installable = installable
    r.repo_version = repo_version if repo_state == "ready" else ""
    if repo_state == "none":
        r.repo_why = "No [omarchy] repo in pacman.conf"
    elif repo_state == "failed":
        r.repo_failed = True
    elif not r.repo_version:
        r.repo_why = "Omarchy's repo has no r-app"
    r.build_reason, r.build_from = build_reason, "recipe" if build_reason else ""
    # A feed that failed leaves the last check's version, as the check does.
    r.stale = feed_error != ""
    rules.row_derive(r, Settings(), lambda: True, REPO_ERROR if repo_state == "failed" else "")
    lines = [x for x in (r.route_error + "\n" + r.feed_error).split("\n") if x]
    r.error = clean_text(";".join(lines).replace(";", "; "))[:240]
    return rules.row_json(r)


class RepoRow(unittest.TestCase):
    CASES = [
        ("the repo has the vendor's newest: Update", ("1.0-1", "1.2", "", "ready", "1.2-1"),
         "true|true|false|1.2|feed|false||||1.2-1|false|false||false"),
        ("the vendor ahead of the repo: shown, held, no Update, ahead and buildable",
         ("1.0-1", "1.2", "", "ready", "1.0-1"),
         "true|false|true|1.2|feed|false||Not in Omarchy's repo yet|Not in Omarchy's repo yet|1.0-1|true|true||false"),
        ("ahead, Build now cannot run: not buildable, and why",
         ("1.0-1", "1.2", "", "ready", "1.0-1", True, "r-app", "Missing: makepkg"),
         "true|false|true|1.2|feed|false||Not in Omarchy's repo yet|Not in Omarchy's repo yet|1.0-1|true|false|"
         "Missing: makepkg|false"),
        ("a pkgrel the repo has: Update to the repo's full version", ("1.2-1", "1.2", "", "ready", "1.2-2"),
         "true|true|false|1.2-2|repo|false||||1.2-2|false|false||false"),
        ("the repo ahead of the feed", ("1.2-1", "1.2", "", "ready", "1.3-1"),
         "true|true|false|1.3-1|repo|false||||1.3-1|false|false||false"),
        ("the repo ahead of installed, the vendor ahead of the repo", ("1.0-1", "1.3", "", "ready", "1.2-1"),
         "true|true|false|1.3|feed|false||||1.2-1|true|true||false"),
        ("current in both", ("1.2-1", "1.2", "", "ready", "1.2-1"),
         "false|false|false|1.2|feed|false||||1.2-1|false|false||false"),
        ("the feed failed, the repo answered: its version, no error, not stale",
         ("1.0-1", "1.1", "could not fetch the feed", "ready", "1.2-1"),
         "true|true|false|1.2-1|repo|false||||1.2-1|false|false||false"),
        ("the feed failed, its last version ahead of the repo: ahead, stale, no error",
         ("1.2-1", "1.3", "could not fetch the feed", "ready", "1.2-1"),
         "true|false|true|1.3|feed|true||Not in Omarchy's repo yet|Not in Omarchy's repo yet|1.2-1|true|true||false"),
        ("the repo unreadable with a newer release: an error, no Update, not ahead nor buildable",
         ("1.0-1", "1.2", "", "failed", ""), f"true|false|false|1.2|feed|false|{REPO_ERROR}||||false|false||false"),
        ("the repo unreadable, no update: no error", ("1.2-1", "1.2", "", "failed", ""),
         "false|false|false|1.2|feed|false|||||false|false||false"),
        ("both unreadable: both errors, the last known version", ("1.2-1", "1.0", "feed down", "failed", ""),
         f"false|false|false|1.0|feed|true|{REPO_ERROR}; feed down||||false|false||false"),
        ("no such repo here: no Update, the note says so, ahead", ("1.0-1", "1.2", "", "none", ""),
         "true|false|false|1.2|feed|false||No [omarchy] repo in pacman.conf|||true|true||false"),
        ("a repo without the package: no Update, the note says so", ("1.0-1", "1.2", "", "ready", ""),
         "true|false|false|1.2|feed|false||Omarchy's repo has no r-app|||true|true||false"),
        ("Update off and the vendor ahead: no hold", ("1.0-1", "1.2", "", "ready", "1.0-1", False),
         "true|false|false|1.2|feed|false||||1.0-1|true|true||false"),
        ("under another name, the repo newer: Update replaces it", ("1.0-1", "1.2", "", "ready", "2.0-1", True,
                                                                   "r-app-bin"),
         "true|true|false|2.0-1|repo|false||||2.0-1|false|false||false"),
        ("under another name at the repo's version: Switch", ("2.0-1", "2.0", "", "ready", "2.0-1", True, "r-app-bin"),
         "false|false|false|2.0|feed|false||||2.0-1|false|false||true"),
        ("under another name past the repo's full version: no Switch",
         ("2.0-2", "2.0", "", "ready", "2.0-1", True, "r-app-bin"),
         "false|false|false|2.0|feed|false||||2.0-1|false|false||false"),
        ("Switch needs the route: not with Update off", ("2.0-1", "2.0", "", "ready", "2.0-1", False, "r-app-bin"),
         "false|false|false|2.0|feed|false||||2.0-1|false|false||false"),
        ("no feed: the repo's version alone, never ahead", ("1.0-1", "", "", "ready", "1.2-1"),
         "true|true|false|1.2-1|repo|false||||1.2-1|false|false||false"),
        ("no feed, current", ("1.2-1", "", "", "ready", "1.2-1"),
         "false|false|false|1.2-1|repo|false||||1.2-1|false|false||false"),
    ]

    def test_repo_rows(self):
        for about, args, want in self.CASES:
            self.assertEqual(fields(repo_derived(*args), *RD_ALL), want, about)

    def test_repo_failed_only_for_a_repo_that_could_not_be_read(self):
        self.assertTrue(repo_derived("1.0-1", "1.2", "", "failed", "")["repoFailed"])
        for state, version in (("ready", ""), ("none", ""), ("ready", "1.0-1")):
            self.assertFalse(repo_derived("1.0-1", "1.2", "", state, version)["repoFailed"], state)


if __name__ == "__main__":
    unittest.main()
