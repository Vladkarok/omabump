"""omabump.row's derive: what is known about an app made a row, through
the readings a check makes (here given, unit_helpers.Given) and the rules
it applies (a repo row's, a self-updating copy's, Update off, Build now,
Switch), each route's answer to what it can do on this machine, and the
row as status.json holds it; the rules the installer shares
(update_blocked, switch_target_ok, vendor_ahead). tests/py/test_local.py
derives rows from what the last check stored; tests/py/test_quiet_skips.py
holds the skips."""

import glob
import json
import os
import re
import typing
import unittest

from omabump import apps, check, local, mise, pkgs, row, rules, view
from omabump.i18n import english, part
from omabump.settings import Settings
from unit_helpers import ROOT, FakeHere, Given, make_app, tz

# A vendor package and its checksum, so the vendor route can install.
R_ENTRY = {"pkg": "r-app", "label": "R <App>", "icon": "assets/r.svg", "build": True,
           "vendorPkg": "https://ex.com/r-app.pkg.tar.zst", "checksum": "feed",
           "feed": {"type": "github-release", "repo": "ex/r-app"}}
NO_STORED = row.Stored.read({})


def derived(source, name, installed, latest, app=None, here=None, **given):
    """The row a check derives (row.derive) for an app of source installed
    as name at installed, whose feed names latest, as status.json holds
    it."""
    app = make_app({**R_ENTRY, "source": source, **(app or {})})
    return row.derive(app, (name, installed), NO_STORED, Given(here, latest=latest, **given), Settings()).to_json()


def fields(row, *names):
    def text(v):
        return str(v).lower() if isinstance(v, bool) else str(v)
    return "|".join(text(row[n]) for n in names)


ROW_FIELDS = ("updateAvailable", "installable", "held", "switchable", "unchecked", "note")


class Readings(unittest.TestCase):
    """The check's readings (check.Fresh), the local refresh's
    (local.Kept) and these tests' (Given) are adapters of one interface,
    row.Readings: each has its members, and each reading returns the type
    the interface names, which derive takes on the row whole."""

    def test_each_adapter_has_the_interface(self):
        for adapter in (check.Fresh(FakeHere(), None, None, None, False, 0), local.Kept(FakeHere()), Given()):
            with self.subTest(type(adapter).__name__):
                self.assertIsInstance(adapter, row.Readings)

    def test_each_reading_returns_its_type(self):
        app = make_app({**R_ENTRY, "source": "repo"})
        r = row.Row(app.pkg, app.source, app, app.label)
        stored = row.Stored.read({"pkg": app.pkg, "latest": "2", "versionFrom": "feed", "repoVersion": "1"})
        mise_answer = {"latest": "2", "from": "mise", "note_parts": [], "route_ok": True,
                       "mise_update": True, "feed_error": "", "unchecked": False}
        for adapter in (local.Kept(FakeHere()), Given(latest="2", mise=mise_answer)):
            for name in ("mise", "newest", "repo", "recipe"):
                want = typing.get_type_hints(getattr(row.Readings, name))["return"]
                with self.subTest(f"{type(adapter).__name__}.{name}"):
                    self.assertIsInstance(getattr(adapter, name)(r, stored), typing.get_origin(want) or want)


class RowSchema(unittest.TestCase):
    """row.Stored is the one list of a status.json row's fields
    (row.ROW_FIELDS): Row.to_json writes those fields, each of its type,
    Stored.read reads back what it wrote, and docs/internals.md lists
    them."""
    FILE = {key: kind for key, kind in row.ROW_FIELDS.values()}

    def rows(self):
        mise_answer = {"latest": "2", "from": "mise", "note_parts": part("note.misePinned", "1", "2"),
                       "route_ok": False, "mise_update": False, "feed_error": "", "unchecked": False}
        for source in ("repo", "vendor-pkg", "indicator"):
            yield source, derived(source, "r-app", "1.0-1", "2.0", repo_version="1.5-1", tag="v2.0")
        yield "held, no Build now", derived("repo", "r-app", "1.5-1", "2.0", repo_version="1.5-1",
                                            recipe=pkgs.recipe_blocker_parts("build.noRecipe", "r-app"))
        yield "feed error", derived("vendor-pkg", "r-app", "1.0-1", "", feed_error="offline")
        app = make_app({"pkg": "mise:t", "label": "T", "source": "mise", "section": "cli"})
        yield "mise", row.derive(app, ("t", "1"), NO_STORED, Given(mise=mise_answer), Settings()).to_json()

    def test_row_to_json_writes_every_field_of_its_type_but_checking(self):
        for name, r in self.rows():
            with self.subTest(name):
                self.assertEqual(sorted(r), sorted(set(self.FILE) - {"checking"}))
                self.assertEqual({k: type(v).__name__ for k, v in r.items() if type(v) is not self.FILE[k]}, {})

    def test_stored_reads_back_what_row_to_json_wrote(self):
        for name, r in self.rows():
            stored = row.Stored.read(r)
            with self.subTest(name):
                self.assertEqual({key: getattr(stored, attr) for attr, (key, _) in row.ROW_FIELDS.items()},
                                 {**r, "checking": False})

    def test_each_note_in_english_is_its_parts_worded_in_english(self):
        for name, r in self.rows():
            with self.subTest(name):
                self.assertEqual((r["note"], r["buildNote"], r["holdClause"]),
                                 (english(r["noteParts"]), english(r["buildNoteParts"]),
                                  "Not in Omarchy's repo yet" if r["held"] else ""))
        held = dict(self.rows())["held, no Build now"]
        self.assertEqual((held["note"], held["buildNote"]),
                         ("Not in Omarchy's repo yet", "No r-app recipe in omarchy-pkgs"))

    def test_docs_list_the_fields_and_the_view(self):
        with open(os.path.join(ROOT, "docs", "internals.md"), encoding="utf-8") as f:
            table = f.read().split("\nA row:\n", 1)[1].split("\n\n", 1)[0]
        listed = re.findall(r"`(\w+)`", "\n".join(line.split(" | ", 1)[0] for line in table.splitlines()))
        self.assertEqual(sorted(listed), sorted([*self.FILE, "view"]))


class ContractNotes(unittest.TestCase):
    """What the contract cases expect of every note they pin in English
    and as parts (a row's note and buildNote, omarchyPkgs' note) agrees:
    the English is the parts worded by i18n/en.json, what the panel shows.
    A world's stored rows are left out: they may hold an older checker's
    notes."""

    def notes(self, o, at):
        if isinstance(o, dict):
            for text, parts in (("note", "noteParts"), ("buildNote", "buildNoteParts")):
                if isinstance(o.get(parts), list) and text in o:
                    yield at, o[text], o[parts]
            for k, v in o.items():
                yield from self.notes(v, f"{at}/{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                yield from self.notes(v, f"{at}[{i}]")

    def test_each_english_note_is_its_parts_in_english(self):
        seen = 0
        cases = os.path.join(ROOT, "tests", "contract", "cases")
        for case in sorted(glob.glob(os.path.join(cases, "*", "*", "case.json"))):
            with open(case, encoding="utf-8") as f:
                expect = json.load(f).get("expect", {})
            for at, text, parts in self.notes(expect, os.path.relpath(os.path.dirname(case), cases)):
                seen += 1
                with self.subTest(at), tz("UTC"):
                    # A date as the cases' runs word it (TZ=UTC).
                    self.assertEqual(text, english(parts))
        self.assertGreater(seen, 30)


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
    def test_feed_below_repo(self):
        below = rules.feed_below_repo
        self.assertTrue(below("2026.9.7-7", "1.0.8"))
        self.assertFalse(below("1.0.8-7", "1.0.8"))
        self.assertFalse(below("1.0.7-1", "1.0.8"))
        # An epoch is the package's own, never the vendor's.
        self.assertFalse(below("1:1.0.8-1", "1.0.8"))
        self.assertFalse(below("", "1.0.8"))
        self.assertFalse(below("1.0.8-1", ""))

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

    def test_a_derived_row_with_update_off_says_why_first(self):
        got = derived("vendor-pkg", "r-app", "1.0-1", "1.2", app={"updateBlocked": "a known problem"})
        self.assertEqual(fields(got, "updateAvailable", "installable", "blocked", "note"),
                         "true|false|true|Update off: a known problem")
        got = derived("vendor-pkg", "r-app", "1.0-1", "1.2", app={"updateBlocked": "a known problem", "checksum": None})
        self.assertEqual(got["note"], "Update off: a known problem; No published checksum for the vendor package")


class Row(unittest.TestCase):
    WHOLE = ('{"pkg":"r-app","label":"R ‹App›","source":"vendor-pkg","section":"desktop","installedName":"r-app",'
             '"installed":"1.0-1","latest":"1.2","versionFrom":"feed","updateVersion":"1.2","updateFrom":"feed",'
             '"repoVersion":"","vendorVersion":"",'
             '"buildNote":"","buildNoteFrom":"","holdClause":"","note":"","error":"","skipEnded":"",'
             '"icon":"assets/r.svg","iconLight":"","releaseNotes":"","releaseNotesVersion":"","rollbackVersion":"",'
             '"noteParts":[],"buildNoteParts":[],"switchRoute":true,"repoFailed":false,"updateAvailable":true,"installable":true,'
             '"ahead":false,"buildable":false,"held":false,"switchable":false,"stale":false,"unchecked":false,'
             '"unread":false,"skipped":false,"blocked":false,"omarchyUpdate":false,"selfUpdating":false,'
             '"releaseNotesChangelog":false}')

    def test_a_vendor_row_with_an_update_the_whole_row(self):
        got = derived("vendor-pkg", "r-app", "1.0-1", "1.2")
        want = json.loads(self.WHOLE)
        self.assertEqual(got, want)
        self.assertEqual(list(got), list(want))

    def notes(self, link, installed="1.0-1", **given):
        got = derived("vendor-pkg", "r-app", installed, "1.2", app={"releaseNotes": link}, **given)
        return got["releaseNotes"], got["releaseNotesVersion"], got["releaseNotesChangelog"]

    def test_the_release_notes_link_as_it_is_with_its_version(self):
        # Its & too: clean_text would change it.
        self.assertEqual(self.notes("https://ex.com/n?v={version}&x=1"), ("https://ex.com/n?v=1.2&x=1", "1.2", False))
        self.assertEqual(self.notes("https://ex.com/c"), ("https://ex.com/c", "1.2", True))
        # None for a version the row does not offer.
        self.assertEqual(self.notes("https://ex.com/c", installed="1.2-1"), ("", "", False))

    def test_the_release_page_of_the_tag_the_feed_read(self):
        page = "https://github.com/ex/r-app/releases/tag/v1.2"
        got = derived("vendor-pkg", "r-app", "1.0-1", "1.2", tag="v1.2")
        self.assertEqual((got["releaseNotes"], got["releaseNotesVersion"]), (page, "1.2"))
        # A feed that failed: the link the last check found for the version.
        stored = row.Stored.read({"releaseNotes": page, "releaseNotesVersion": "1.2"})
        app = make_app({**R_ENTRY, "source": "vendor-pkg"})
        got = row.derive(app, ("r-app", "1.0-1"), stored, Given(latest="1.2", feed_error="down"), Settings())
        self.assertEqual(got.release_notes, page)

    def test_no_field_nothing_reads(self):
        got = derived("vendor-pkg", "r-app", "1.0-1", "1.2")
        for key in ("muted", "request", "recipe"):
            self.assertNotIn(key, got)

    def test_the_feeds_version_is_the_installed_ones_upstream_part_no_update(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app", "2:1.2-3", "1.2"), *ROW_FIELDS),
                         "false|true|false|false|false|")

    def test_under_another_name_at_the_newest_version_switch(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app-bin", "1.2-1", "1.2"), *ROW_FIELDS),
                         "false|true|false|true|false|")

    def test_under_another_name_and_behind_update_replaces_it(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app-bin", "1.1-1", "1.2"), *ROW_FIELDS),
                         "true|true|false|false|false|")

    def test_under_another_name_past_the_newest_version_no_switch(self):
        self.assertEqual(fields(derived("vendor-pkg", "r-app-bin", "1.3-1", "1.2"), *ROW_FIELDS),
                         "false|true|false|false|false|")

    def test_no_switch_on_a_route_without_it(self):
        self.assertEqual(fields(derived("indicator", "r-app-bin", "1.2-1", "1.2", here=FakeHere(sync=["r-app-bin"])),
                                *ROW_FIELDS), "false|false|false|false|false|Updates with omarchy update")

    def test_a_feed_that_failed_the_last_known_version_stale_and_why(self):
        got = derived("vendor-pkg", "r-app", "1.0-1", "1.2", feed_error="could not fetch; twice")
        self.assertEqual(fields(got, "updateAvailable", "latest", "stale", "error"),
                         "true|1.2|true|could not fetch; twice")

    def test_a_copy_that_updates_itself_compared_as_it_is_its_note_says_how(self):
        got = derived("repo", "~/.r/app", "1.1", "1.2", {"selfUpdate": "run r update"})
        self.assertEqual(fields(got, *ROW_FIELDS), "true|false|false|false|false|Updates itself: run r update")
        self.assertEqual(got["noteParts"], [{"key": "note.updatesItself", "args": ["run r update"]}])

    def test_a_copy_at_a_pre_release_unchecked_and_why(self):
        got = derived("repo", "~/.r/app", "1.3-nightly.1", "1.2")
        self.assertEqual(fields(got, *ROW_FIELDS),
                         "false|false|false|false|true|Pre-release build, not compared with the feed's stable "
                         "releases; Updates itself: open R ‹App› to update")

    def test_a_copy_whose_version_is_not_known_or_no_release_number(self):
        def note(have, have_7z, app=None):
            got = derived("repo", "~/.r/app", have, "1.2", app, here=FakeHere(missing=() if have_7z else ("7z",)))
            return got["unchecked"], got["note"]
        self.assertEqual(note("", True), (True, "Version unknown: 7z could not read it from the AppImage; "
                                                "Updates itself: open R ‹App› to update"))
        self.assertEqual(note("", False)[1].split(";")[0],
                         "Version unknown: install 7zip to read it (sudo pacman -S --needed 7zip)")
        self.assertEqual(note("", True, {"npmPackage": "~/.r/app"})[1].split(";")[0],
                         "Version unknown: its package.json names none")
        self.assertEqual(note("nightly", True)[1].split(";")[0], "Not a release number, not compared with the feed's")

    def test_a_copy_is_never_ahead_nor_buildable_and_its_update_is_never_off(self):
        got = derived("repo", "~/.r/app", "1.1", "1.2", {"updateBlocked": "x"})
        self.assertEqual(fields(got, "ahead", "buildable", "blocked"), "false|false|false")


class CanInstall(unittest.TestCase):
    """What each route can do on this machine (apps.Route.can_install),
    on a row a check derives."""

    def can(self, source, app=None, name="r-app", **here):
        got = derived(source, name, "1.0-1", "1.0", app, here=FakeHere(**here))
        return fields(got, "installable", "omarchyUpdate", "note")

    def test_vendor(self):
        self.assertEqual(self.can("vendor-pkg"), "true|false|")
        self.assertEqual(self.can("vendor-pkg", missing=("curl",)),
                         "false|false|Missing: sudo or curl; sudo pacman -S --needed base-devel curl")
        self.assertEqual(self.can("vendor-pkg", arch="aarch64", app={"vendorPkg": {"x86_64": "https://ex.com/r"}}),
                         "false|false|No https vendor package for aarch64")
        self.assertEqual(self.can("vendor-pkg", {"checksum": None}),
                         "false|false|No published checksum for the vendor package")

    def test_indicator(self):
        self.assertEqual(self.can("indicator"), "false|false|No supported install path")
        self.assertEqual(self.can("indicator", sync=("r-app",)), "false|true|Updates with omarchy update")
        aur = {"feed": {"type": "aur-rpc", "package": "r-app"}}
        self.assertEqual(self.can("indicator", aur, aur=("r-app",)), "false|true|Updates with omarchy update (AUR)")
        self.assertEqual(self.can("indicator", aur), "false|false|No supported install path, version from AUR")

    def test_omabumps_own(self):
        own = apps.SELF_APP
        got = row.derive(own, ("omabump", "0.5.1"), NO_STORED, Given(latest="0.5.2"), Settings())
        self.assertEqual((got.installable, got.update), (True, True))
        got = row.derive(own, ("omabump", "0.5.1"), NO_STORED, Given(FakeHere(own_clone=False), latest="0.5.2"),
                         Settings())
        self.assertEqual((got.installable, english(got.note_parts)), (False, "Local checkout, update it with git"))

    def test_mise_answers_with_its_newest_version(self):
        answer = {"latest": "1.1", "from": "mise", "note_parts": [], "route_ok": True,
                  "mise_update": True, "feed_error": "", "unchecked": False}
        app = make_app({"pkg": "mise:t", "source": "mise", "tool": "t"})
        got = row.derive(app, ("t", "1.0"), NO_STORED, Given(mise=answer), Settings())
        self.assertEqual((got.update, got.installable, got.latest, got.from_), (True, True, "1.1", "mise"))


class MiseLadder(unittest.TestCase):
    """mise_row's answer, which the check shows and Update acts on."""

    def state(self, outdated, bump, have, safe=None, error="", fetch_failed=""):
        m = mise.Mise(None, None)
        m.safe = {"t": True} if safe is None else safe
        m.outdated, m.bump, m.error = outdated, bump, error
        if fetch_failed:
            m.fetch_failed = {"t": fetch_failed}
        r = m.row("t", have)
        return "|".join([r["state"], r["latest"], str(r["route_ok"]).lower(), str(r["mise_update"]).lower(),
                         r["request"], english(r["note_parts"]), r["feed_error"]])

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


def repo_derived(installed, vendor, feed_error, repo_state, repo_version, update_off=False, name="r-app",
                 build_reason=(), build=True, here=None, asked=None):
    """A check's repo row (row.derive), with the vendor's version as the
    feed gave it (none: no feed), or with a feed error the last check's,
    and Omarchy's repo as given. asked, a list, gets the rows whose recipe
    derive asked for."""
    entry = {"pkg": "r-app", "label": "R", "source": "repo", "build": build,
             "updateBlocked": "x" if update_off else None}
    if vendor:
        entry["feed"] = {"type": "github-release", "repo": "ex/r-app"}
    given = Given(here, latest=vendor, feed_error=feed_error, repo_state=repo_state, repo_version=repo_version,
                  repo_error=REPO_ERROR, recipe=build_reason)
    got = row.derive(make_app(entry), (name, installed), NO_STORED, given, Settings()).to_json()
    if asked is not None:
        asked += given.recipe_asked
    return got


class RepoRow(unittest.TestCase):
    CASES = [
        ("the repo has the vendor's newest: Update", ("1.0-1", "1.2", "", "ready", "1.2-1"),
         "true|true|false|1.2|feed|false||||1.2-1|false|false||false"),
        ("the vendor ahead of the repo: shown, held, no Update, ahead and buildable",
         ("1.0-1", "1.2", "", "ready", "1.0-1"),
         "true|false|true|1.2|feed|false||Not in Omarchy's repo yet|Not in Omarchy's repo yet|1.0-1|true|true||false"),
        ("ahead, Build now cannot run: not buildable, and why",
         ("1.0-1", "1.2", "", "ready", "1.0-1", False, "r-app", part("note.missing", "makepkg")),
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
        ("the feed failed, the repo answered: its version, no error, not stale, the note says why",
         ("1.0-1", "1.1", "could not fetch the feed", "ready", "1.2-1"),
         "true|true|false|1.2-1|repo|false||Check failed: could not fetch the feed||1.2-1|false|false||false"),
        ("the feed failed, its last version ahead of the repo: ahead, stale, no error",
         ("1.2-1", "1.3", "could not fetch the feed", "ready", "1.2-1"),
         "true|false|true|1.3|feed|true||Not in Omarchy's repo yet; Check failed: could not fetch the feed|Not in Omarchy's repo yet|1.2-1|true|true||false"),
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
        ("Update off and the vendor ahead: no hold, no Build now", ("1.0-1", "1.2", "", "ready", "1.0-1", True),
         "true|false|false|1.2|feed|false||Update off: x||1.0-1|true|false|Update off: x|false"),
        ("under another name, the repo newer: Update replaces it", ("1.0-1", "1.2", "", "ready", "2.0-1", False,
                                                                   "r-app-bin"),
         "true|true|false|2.0-1|repo|false||||2.0-1|false|false||false"),
        ("under another name at the repo's version: Switch", ("2.0-1", "2.0", "", "ready", "2.0-1", False, "r-app-bin"),
         "false|false|false|2.0|feed|false||||2.0-1|false|false||true"),
        ("under another name past the repo's full version: no Switch",
         ("2.0-2", "2.0", "", "ready", "2.0-1", False, "r-app-bin"),
         "false|false|false|2.0|feed|false||||2.0-1|false|false||false"),
        ("Switch needs the route: not with Update off", ("2.0-1", "2.0", "", "ready", "2.0-1", True, "r-app-bin"),
         "false|false|false|2.0|feed|false||Update off: x||2.0-1|false|false||false"),
        ("no feed: the repo's version alone, never ahead", ("1.0-1", "", "", "ready", "1.2-1"),
         "true|true|false|1.2-1|repo|false||||1.2-1|false|false||false"),
        ("no feed, current", ("1.2-1", "", "", "ready", "1.2-1"),
         "false|false|false|1.2-1|repo|false||||1.2-1|false|false||false"),
    ]

    def test_repo_rows(self):
        for about, args, want in self.CASES:
            self.assertEqual(fields(repo_derived(*args), *RD_ALL), want, about)

    def test_build_now_the_first_reason_in_its_way(self):
        # From the most basic on: the entry, Update off, the tools, the
        # recipe, which is read only when none before it is in the way;
        # none on a row that is not ahead.
        def why(build=True, update_off=False, tools=(), recipe=(), installed="1.0-1"):
            asked = []
            got = repo_derived(installed, "1.2", "", "ready", "1.0-1", update_off, build=build,
                               build_reason=recipe, here=FakeHere(build_tools=tools), asked=asked)
            return fields(got, "buildable", "buildNoteFrom", "buildNote") + ("|asked" if asked else "")
        tools, recipe = part("note.missing", "makepkg"), part("build.noWatch")
        self.assertEqual([why(False, True, tools, recipe), why(True, True, tools, recipe),
                          why(tools=tools, recipe=recipe), why(recipe=recipe), why(),
                          why(recipe=recipe, installed="1.2-1")],
                         ["false|entry|Not in Omarchy's repo yet", "false|off|Update off: x",
                          "false|tools|Missing: makepkg", "false|recipe|Repo recipe has no upstream watch yet|asked",
                          "true|||asked", "false||"])

    def test_a_failed_repo_keeps_the_update_it_was_known_to_have(self):
        # A feedless app (Cursor): one check that cannot read the repo, then
        # another, and a local refresh, keep the update shown as last known.
        app = make_app({"pkg": "r-app", "label": "R", "source": "repo"})

        def check(stored, state, version="", installed="1.0-1"):
            return row.derive(app, ("r-app", installed), row.Stored.read(stored),
                              Given(repo_state=state, repo_version=version, repo_error=REPO_ERROR), Settings()).to_json()
        first = check({}, "ready", "1.2-1")
        want = f"true|false|false|1.2-1|repo|true|{REPO_ERROR}||||false|false||false"
        down = check(first, "failed")
        self.assertEqual(fields(down, *RD_ALL), want)
        self.assertEqual(fields(check(down, "failed"), *RD_ALL), want)
        # Installed since: nothing pending, no error.
        self.assertEqual(fields(check(down, "failed", installed="1.2-1"), "updateAvailable", "stale"), "false|false")
        # The repo answers again, without it: gone.
        self.assertEqual(fields(check(down, "ready", "1.0-1"), "updateAvailable", "latest"), "false|1.0-1")
        # Nothing known from the repo, or from another source: nothing made up.
        self.assertFalse(check({}, "failed")["updateAvailable"])
        self.assertFalse(check(first | {"source": "vendor-pkg"}, "failed")["updateAvailable"])

    def test_a_dead_feeds_trace_outlives_a_local_refresh(self):
        app = make_app({"pkg": "r-app", "label": "R", "source": "repo", "feed": {"type": "github", "repo": "a/b"}})
        checked = row.derive(app, ("r-app", "1.0-1"), row.Stored.read({}),
                             Given(latest="1.1", feed_error="feed down", repo_version="1.2-1"), Settings()).to_json()
        self.assertEqual(fields(checked, "error", "note"), "|Check failed: feed down")
        after, why = local.refreshed(app, ("r-app", "1.2-1"), checked, local.Kept(FakeHere()), Settings())
        self.assertEqual(fields(after, "error", "note", "installed", "stale"), "|Check failed: feed down|1.2-1|false")
        self.assertEqual(why, "")

    def test_a_skip_is_held_against_what_update_installs(self):
        def skipped(skip, repo_version, vendor="2.6.7", installed="2.6.5-1", **kw):
            app = make_app({"pkg": "r-app", "label": "R", "source": "repo", "build": True,
                            "feed": {"type": "github", "repo": "a/b"}, **kw})
            r = row.derive(app, ("r-app", installed), row.Stored.read({}), Given(latest=vendor, repo_version=repo_version),
                           Settings(skipped={"r-app": skip})).to_json()
            return r["skipped"], r["skipEnded"]
        # The bad 2.6.6-1 stays skipped though the vendor has 2.6.7.
        self.assertEqual(skipped("2.6.6-1", "2.6.6-1"), (True, ""))
        # Once the repo has 2.6.7 the skip is over.
        self.assertEqual(skipped("2.6.6-1", "2.6.7-1"), (False, "2.6.6-1"))
        # Update has nothing: the vendor's release counts, as before.
        self.assertEqual(skipped("2.6.5-1", "2.6.5-1"), (False, "2.6.5-1"))
        self.assertEqual(skipped("2.6.7", "2.6.5-1"), (True, ""))
        self.assertEqual(skipped("2.6.6-1", "2.6.6-1", updateBlocked="off"), (False, "2.6.6-1"))

    def test_a_skip_is_held_against_the_newest_where_update_installs_nothing(self):
        app = make_app({"pkg": "r-app", "label": "R", "source": "repo", "feed": {"type": "github", "repo": "a/b"}})
        got = row.derive(app, ("r-app", "1.0-1"), NO_STORED, Given(latest="3.0", repo_version="2.0-1"),
                         Settings(skipped={"r-app": "2.0-1"}))
        self.assertEqual((got.skipped, got.skip_ended), (True, ""))
        # No check has read it yet: no Update, so no version of one.
        row.not_checked(got, Settings(skipped={"r-app": "2.0-1"}))
        self.assertEqual((got.update_version, got.update_from, got.skipped, got.skip_ended), ("", "", False, "2.0-1"))

    def test_repo_failed_only_for_a_repo_that_could_not_be_read(self):
        self.assertTrue(repo_derived("1.0-1", "1.2", "", "failed", "")["repoFailed"])
        for state, version in (("ready", ""), ("none", ""), ("ready", "1.0-1")):
            self.assertFalse(repo_derived("1.0-1", "1.2", "", state, version)["repoFailed"], state)


class UpdateVersion(unittest.TestCase):
    """updateVersion and updateFrom: the version Update installs and where
    it is from, both empty while it installs none."""
    NO_TOOLS = part("note.missing", "bsdtar")

    # (what, installed, vendor, Given and make_app's extras, updateVersion, updateFrom, latest)
    REPO = [
        ("the repo has the vendor's newest, by its full version", "1.0-1", "1.2", {"repo_version": "1.2-1"},
         "1.2-1", "repo", "1.2"),
        ("the vendor ahead of a repo with a newer one", "1.0-1", "1.3", {"repo_version": "1.2-1"},
         "1.2-1", "repo", "1.3"),
        ("a pkgrel alone", "1.2-1", "1.2", {"repo_version": "1.2-2"}, "1.2-2", "repo", "1.2-2"),
        ("the repo's epoch, which the feed does not name", "1:1.0-1", "1.2", {"repo_version": "1:1.2-1"},
         "1:1.2-1", "repo", "1.2"),
        ("no feed", "1.0-1", "", {"repo_version": "1.2-1"}, "1.2-1", "repo", "1.2-1"),
        ("the vendor ahead, the repo at the installed one", "1.0-1", "1.2", {"repo_version": "1.0-1"}, "", "", "1.2"),
        ("a repo without the package", "1.0-1", "1.2", {}, "", "", "1.2"),
        ("a repo that could not be read", "1.0-1", "1.2", {"repo_state": "failed"}, "", "", "1.2"),
        ("current", "1.2-1", "1.2", {"repo_version": "1.2-1"}, "", "", "1.2"),
        ("Update off", "1.0-1", "1.3", {"repo_version": "1.2-1", "app": {"updateBlocked": "x"}}, "", "", "1.3"),
        ("a tool missing", "1.0-1", "1.3", {"repo_version": "1.2-1", "here": FakeHere(repo_tools=NO_TOOLS)},
         "", "", "1.3"),
        ("a feed that failed, the repo answering for it", "1.0-1", "1.1",
         {"repo_version": "1.2-1", "feed_error": "down"}, "1.2-1", "repo", "1.2-1"),
        ("a copy that updates itself", "1.0", "1.2", {"repo_version": "1.2-1", "name": "~/.r/app"}, "", "", "1.2"),
        ("under another name, behind", "1.0-1", "1.3", {"repo_version": "1.2-1", "name": "r-app-bin"},
         "1.2-1", "repo", "1.3"),
        ("under another name, at the repo's: Switch's, not Update's", "1.2-1", "1.2",
         {"repo_version": "1.2-1", "name": "r-app-bin"}, "", "", "1.2"),
    ]

    def test_a_repo_row(self):
        for what, installed, vendor, extra, version, frm, latest in self.REPO:
            extra = dict(extra)
            name = extra.pop("name", "r-app")
            app = {"feed": None if not vendor else R_ENTRY["feed"], **extra.pop("app", {})}
            with self.subTest(what):
                got = derived("repo", name, installed, vendor, app, **extra)
                self.assertEqual((got["updateVersion"], got["updateFrom"], got["latest"]), (version, frm, latest))

    def test_the_other_routes_install_the_newest_version(self):
        def of(*args, **kw):
            got = derived(*args, **kw)
            return got["updateVersion"], got["updateFrom"]
        self.assertEqual(of("vendor-pkg", "r-app", "1.0-1", "1.2"), ("1.2", "feed"))
        self.assertEqual(of("vendor-pkg", "r-app", "1.2-1", "1.2"), ("", ""))
        self.assertEqual(of("vendor-pkg", "r-app", "1.0-1", "1.2", {"checksum": None}), ("", ""))
        self.assertEqual(of("indicator", "r-app", "1.0-1", "1.2"), ("", ""))
        own = row.derive(apps.SELF_APP, ("omabump", "0.5.1"), NO_STORED, Given(latest="0.5.2"), Settings())
        self.assertEqual((own.update_version, own.update_from), ("0.5.2", "feed"))
        for offered, want in ((True, ("1.1", "mise")), (False, ("", ""))):
            answer = {"latest": "1.1", "from": "mise", "note_parts": [], "route_ok": True, "mise_update": offered,
                      "feed_error": "", "unchecked": False}
            got = row.derive(make_app({"pkg": "mise:t", "source": "mise", "tool": "t"}), ("t", "1.0"), NO_STORED,
                             Given(mise=answer), Settings())
            self.assertEqual((got.update_version, got.update_from), want)

    def test_a_row_from_before_the_field_reads_as_the_check_would_write_it(self):
        # 0.8.2 wrote schema 2 without the two: every reader gets them.
        def without(r):
            return {k: v for k, v in r.items() if k not in ("updateVersion", "updateFrom")}
        rows = [derived("vendor-pkg", "r-app", "1.0-1", "1.2"), derived("indicator", "r-app", "1.0-1", "1.2")]
        for _, installed, vendor, extra, *_ in self.REPO:
            extra = dict(extra)
            rows.append(derived("repo", extra.pop("name", "r-app"), installed, vendor, extra.pop("app", {}), **extra))
        for r in rows:
            with self.subTest(r["installed"] + " " + r["latest"] + " " + r["note"]):
                self.assertEqual(row.Stored.read(without(r)), row.Stored.read(r))
                self.assertEqual(view.row_view(without(r)), view.row_view(r))
        # A field that is there is the checker's answer, empty too.
        self.assertEqual(row.Stored.read({**rows[0], "updateVersion": ""}).update_version, "")

    def test_a_row_kept_stale_has_none(self):
        kept = row.Stored.read(row.kept_stale(derived("vendor-pkg", "r-app", "1.0-1", "1.2"), "busy"))
        self.assertEqual((kept.latest, kept.update_version, kept.update_from), ("1.2", "", ""))


if __name__ == "__main__":
    unittest.main()
