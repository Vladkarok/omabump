"""omabump.view: what the panel shows of each row (row_view), written
into status.json beside the row's facts. The texts are read in English through the
catalog (i18n.Catalog.say_parts), as the panel words them."""

import calendar
import os
import unittest

from omabump import i18n, row, state, view
from omabump.settings import Settings
from unit_helpers import ROOT, Given, make_app, tz

EN = i18n.Catalog(os.path.join(ROOT, "i18n"), os.path.join(ROOT, "no-language-file"))

# Each route's section and switch, as Row.to_json writes them (apps.ROUTES).
ROUTES = {"repo": ("desktop", True), "vendor-pkg": ("desktop", True), "indicator": ("desktop", False),
          "mise": ("cli", False), "self": ("plugin", False)}


def P(key, *args):
    return {"key": key, "args": list(args)}


def facts(**fields):
    """A row as a check writes it, its section and switchRoute by its
    source, unless the fields say otherwise."""
    section, switch = ROUTES.get(fields.get("source", "repo"), ("desktop", False))
    return {"pkg": "app", "label": "App", "source": "repo", "installedName": "app", "installed": "1.0.0-1",
            "latest": "1.0.0", "versionFrom": "feed", "updateAvailable": False, "installable": True, "error": "",
            "noteParts": [], "buildNoteParts": [], "stale": False, "switchable": False, "skipped": False,
            "skipEnded": "", "unchecked": False, "held": False, "omarchyUpdate": False, "blocked": False,
            "selfUpdating": False, "icon": "", "iconLight": "", "section": section, "switchRoute": switch,
            **fields}


def v(base=None, **fields):
    """The view of a row of base's facts and these, each of its fields of
    the type view.VIEW_TYPES gives it."""
    return typed(view.row_view(facts(**{**(base or {}), **fields})))


def _is_part(x):
    return isinstance(x, dict) and isinstance(x.get("key"), str) and isinstance(x.get("args"), list)


_TYPE_OK = {
    "string": lambda x: isinstance(x, str),
    "text": lambda x: isinstance(x, str) or _is_part(x),
    "bool": lambda x: isinstance(x, bool),
    "list": lambda x: isinstance(x, list),
    "object": lambda x: isinstance(x, dict),
}


def typed(row_view):
    """row_view, once every field it has is one VIEW_TYPES names, of the
    type it gives: what the panel reads it by (Model.emptyView's kinds)."""
    if sorted(row_view) != sorted(view.VIEW_TYPES):
        raise AssertionError(f"view fields {sorted(row_view)} are not VIEW_TYPES' {sorted(view.VIEW_TYPES)}")
    for key, kind in view.VIEW_TYPES.items():
        if not _TYPE_OK[kind](row_view[key]):
            raise AssertionError(f"view field {key} is {row_view[key]!r}, not of type {kind}")
    return row_view


def say(text):
    """A view's text in English: a string, a part or a list of parts."""
    if isinstance(text, str):
        return text
    return EN.say_parts([text] if isinstance(text, dict) else text)


def card(row_view):
    """The card as lines: each version "label value (tone)", * on the
    newest one, then each sentence after its key."""
    c = row_view["card"]
    out = [f"{EN.say(x['label'])} {say(x['value'])} ({x['tone']})" + (" *" if x["newest"] else "")
           for x in c["versions"]]
    return out + [f"{line['key']} {say(line['text'])}".strip() for line in c["lines"]]


UPDATE = dict(pkg="claude-desktop", label="Claude", latest="1.1.0", updateAvailable=True)
INDICATOR = dict(pkg="kimi", installedName="kimi", source="indicator", installable=False, latest="2.0",
                 updateAvailable=True)
AHEAD = dict(ahead=True, buildable=True, updateAvailable=True, installable=False, held=True, latest="2.0",
             noteParts=[P("note.notInRepo")])
APPIMAGE = dict(pkg="t3code-bin", label="T3 Code", installedName="~/.local/share/t3code/T3-Code.AppImage",
                installed="0.1.0", latest="0.1.1", updateAvailable=True, installable=False, selfUpdating=True,
                noteParts=[P("note.updatesItselfOpen", "T3 Code")])
RENAMED = dict(pkg="chatgpt", installedName="chatgpt-desktop", latest="1.1.0", updateAvailable=True,
               noteParts=[P("note.missing", "curl")])
# The vendor ahead of a repo that is itself ahead of the installed version:
# Update and Build now both.
BOTH = {**AHEAD, "installable": True, "held": False, "latest": "3.0", "vendorVersion": "3.0", "repoVersion": "2.0-1",
        "noteParts": []}
SAME_VERSION = dict(pkg="z-code", source="vendor-pkg", installedName="z-code-bin", installed="2.0-1", latest="2.0",
                    switchable=True)
PINNED = dict(pkg="mise:codex", source="mise", installed="1.0", latest="1.2", installable=False)
NOTED = dict(pkg="crush-bin", installedName="crush-bin", installed="0.104.0-1", latest="0.105.0", updateAvailable=True,
             releaseNotes="https://github.com/charmbracelet/crush/releases/tag/v0.105.0",
             releaseNotesVersion="0.105.0")
SELF = dict(pkg="self:omabump", label="Omabump", source="self")


class Fields(unittest.TestCase):
    def test_label_else_the_pkg(self):
        self.assertEqual([v()["label"], v(label="")["label"], v(label=5)["label"]], ["App", "app", "app"])

    def test_section_as_the_row_says_else_desktop(self):
        self.assertEqual([v(section=s)["section"] for s in ("desktop", "cli", "plugin", "elsewhere", 1, None)],
                         ["desktop", "cli", "plugin", "desktop", "desktop", "desktop"])

    def test_omabumps_own_row_is_listed_with_a_newer_release_or_a_failed_check(self):
        self.assertEqual([v(SELF)["listed"], v(SELF, updateAvailable=True)["listed"],
                          v(SELF, error="feed down")["listed"], v(source="mise")["listed"], v()["listed"]],
                         [False, True, True, True, True])

    def test_icons_as_written(self):
        self.assertEqual([v(icon="assets/a.svg", iconLight="assets/b.svg")[k] for k in ("icon", "iconLight")],
                         ["assets/a.svg", "assets/b.svg"])

    def test_flags_true_alone(self):
        got = v(checking="true", stale=1, unchecked=True)
        self.assertEqual([got["checking"], got["stale"], got["unchecked"]], [False, False, True])


class Newer(unittest.TestCase):
    def test_what_the_newer_version_is(self):
        self.assertEqual([v(f)["newer"] for f in (
            UPDATE, INDICATOR, AHEAD, {**AHEAD, "installable": True}, {}, {"ahead": True},
            {**AHEAD, "buildable": False})], ["update", "waiting", "ahead", "update", "", "", "ahead"])

    def test_a_self_updating_copy_has_no_update_and_is_never_ahead(self):
        self.assertEqual([v(APPIMAGE)["newer"], v(APPIMAGE, installable=True)["newer"],
                          v(AHEAD, selfUpdating=True)["newer"]], ["waiting", "waiting", "waiting"])

    def test_the_newest_versions_colour_follows_it(self):
        self.assertEqual([v(f)["latestTone"] for f in (UPDATE, AHEAD, INDICATOR, APPIMAGE, {})],
                         ["urgent", "warning", "plain", "plain", "plain"])


class Offered(unittest.TestCase):
    """The version after the row's arrow, which latestTone colours."""

    def test_the_repos_version_while_update_installs_it_and_the_vendor_is_ahead(self):
        both = v(BOTH)
        self.assertEqual([both[k] for k in ("installed", "offered", "latest", "newer", "latestTone", "actions")],
                         ["1.0.0", "2.0", "3.0", "update", "urgent", ["update", "build"]])

    def test_else_the_newest(self):
        self.assertEqual([v(f)["offered"] for f in (
            UPDATE, AHEAD, {**BOTH, "installable": False}, {**AHEAD, "installable": True}, {**BOTH, "selfUpdating": True},
            INDICATOR, SAME_VERSION, {}, {"latest": ""})],
            ["1.1.0", "2.0", "3.0", "2.0", "3.0", "2.0", "2.0", "1.0.0", ""])

    def test_pkgrels_only_when_they_are_the_only_difference(self):
        self.assertEqual([[v(BOTH, installed=i, repoVersion=r)[k] for k in ("installed", "offered")] for i, r in (
            ("2.0-1", "2.0-2"), ("1:1.0-3", "1:2.0-1"))], [["2.0-1", "2.0-2"], ["1:1.0", "1:2.0"]])

    def test_as_a_check_derives_the_row(self):
        both, ahead, level = (Installed.repo_row("1.0.0-1", vendor, repo) for vendor, repo in (
            ("3.0.0", "2.0.0-1"), ("3.0.0", "1.0.0-1"), ("2.0.0", "2.0.0-1")))
        self.assertEqual([(r["installed"], r["offered"], r["latest"], r["latestTone"]) for r in (both, ahead, level)],
                         [("1.0.0", "2.0.0", "3.0.0", "urgent"), ("1.0.0", "3.0.0", "3.0.0", "warning"),
                          ("1.0.0", "2.0.0", "2.0.0", "urgent")])


class Actions(unittest.TestCase):
    def test_the_buttons_in_order(self):
        self.assertEqual([v(f)["actions"] for f in (
            UPDATE, INDICATOR, AHEAD, {**AHEAD, "installable": True}, SAME_VERSION, {**SAME_VERSION, **UPDATE},
            {**AHEAD, "buildable": False}, {})],
            [["update"], [], ["build"], ["update", "build"], ["switch"], ["update"], [], []])

    def test_a_self_updating_copy_offers_none(self):
        self.assertEqual([v(APPIMAGE, installable=True, switchable=True)["actions"],
                          v(AHEAD, selfUpdating=True)["actions"]], [[], []])

    def test_tips_for_update_and_switch(self):
        self.assertEqual([say(v(UPDATE)["tips"]["update"]), say(v(SAME_VERSION)["tips"]["switch"]),
                          say(v(pkg="mise:claude", source="mise", installed="2.0.0", latest="2.0.1",
                                updateAvailable=True)["tips"]["update"])],
                         ["1.0.0 → 1.1.0, in a terminal", "Replace z-code-bin with z-code in a terminal; pacman asks first",
                          "2.0.0 → 2.0.1, in a terminal"])
        self.assertEqual([v(INDICATOR)["tips"], v(APPIMAGE)["tips"]], [{}, {}])

    def test_update_installs_the_repos_version_though_the_vendor_is_ahead(self):
        both = v(AHEAD, installable=True, latest="3.0", vendorVersion="3.0", repoVersion="2.0-1")
        self.assertEqual(say(both["tips"]["update"]), "1.0.0-1 → 2.0-1, in a terminal")


class Installed(unittest.TestCase):
    @staticmethod
    def repo_row(installed, vendor, repo_version):
        """The view of a repo row as a check derives it (row.derive): the
        vendor's feed names vendor, Omarchy's repo has repo_version."""
        app = make_app({"pkg": "app", "label": "App", "source": "repo",
                        "feed": {"type": "github-release", "repo": "ex/app"}})
        given = Given(latest=vendor, repo_version=repo_version)
        return typed(view.row_view(row.derive(app, ("app", installed), row.Stored.read({}), given,
                                              Settings()).to_json()))

    def test_no_pkgrel_unless_it_is_the_only_difference(self):
        rel_only, new_ver, current = (self.repo_row("1.0.0-1", "1.0.0", "1.0.0-2"),
                                      self.repo_row("1.0.0-1", "1.1.0", "1.1.0-1"),
                                      self.repo_row("1.0.0-2", "1.0.0", "1.0.0-2"))
        self.assertEqual([(r["installed"], r["latest"], r["newer"]) for r in (rel_only, new_ver, current)],
                         [("1.0.0-1", "1.0.0-2", "update"), ("1.0.0", "1.1.0", "update"), ("1.0.0", "1.0.0", "")])
        self.assertEqual(v(source="mise", installed="2.0-1")["installed"], "2.0-1")

    def test_a_self_updating_copys_as_it_is_or_unknown(self):
        self.assertEqual([say(v(APPIMAGE, installed=i)["installed"]) for i in ("0.1.0", "0.1.1-nightly.1", "", "1.0-1")],
                         ["0.1.0", "0.1.1-nightly.1", "version unknown", "1.0-1"])


class Line(unittest.TestCase):
    def line(self, **fields):
        return say(v(fields)["line"])

    def test_the_rows_exception_in_order(self):
        self.assertEqual([self.line(error="e"), self.line(error="e", noteParts=[P("note.notInRepo")]),
                          self.line(**RENAMED), self.line(**INDICATOR), self.line(stale=True), self.line()],
                         ["Check failed: e", "Check failed: e", "Installed as chatgpt-desktop", "No install route",
                          "Last known version", ""])

    def test_the_notes_first_clause(self):
        self.assertEqual(self.line(installable=False, noteParts=[P("note.updateOff", "broken; see #1"),
                                                                 P("note.missing", "sudo")]),
                         "Update off: broken; see #1")

    def test_no_route(self):
        """An update with no install path, or a mise tool held below a
        newer release; not a row that has a way, nor one not checked yet."""
        self.assertEqual([self.line(**f) for f in (
            PINNED, {**PINNED, "error": "x"}, {**PINNED, "installed": "1.1", "unchecked": True}, {**PINNED, "latest": "1.0"},
            {**SELF, "installable": False, "updateAvailable": True}, {**INDICATOR, "held": True},
            {**INDICATOR, "omarchyUpdate": True}, {**INDICATOR, "blocked": True}, {**APPIMAGE, "noteParts": []})],
            ["No install route", "Check failed: x", "", "", "", "", "", "", ""])

    def test_a_release_age_hold_says_only_until_when(self):
        with tz("UTC"):
            ends = calendar.timegm((2026, 11, 13, 14, 5, 0))
            held = v(AHEAD, buildable=False, buildNoteParts=[P("build.hold", "24", {"date": ends})])
            self.assertEqual([say(held["line"]), card(held)[1:]],
                             ["Build now from Nov 13 14:05",
                              ["Vendor 2.0 (warning) *", "Not in Omarchy's repo yet",
                               "No Build now: omarchy-pkgs holds new releases for 24 h, Build now from Nov 13 14:05"]])

    def test_the_vendor_ahead_of_what_update_installs(self):
        self.assertEqual([self.line(**BOTH), self.line(**BOTH, error="e"), self.line(**{**BOTH, "buildable": False}),
                          self.line(**{**BOTH, "noteParts": [P("note.pkgsBusy")]}) == EN.say("note.pkgsBusy")],
                         ["Vendor: 3.0", "Check failed: e",
                          "Vendor: 3.0", True])

    def test_a_switch_says_the_name_it_is_installed_as(self):
        self.assertEqual([self.line(**SAME_VERSION), self.line(**SAME_VERSION, switchRoute=False)],
                         ["Installed as z-code-bin", ""])


class Card(unittest.TestCase):
    # Rows as the host's status.json had them on 2026-12-06: Codex ahead of
    # the repo with Build now, a current repo row, the same with an Update,
    # and a vendor package whose feed failed.
    CODEX = dict(pkg="openai-codex-desktop", label="Codex", installedName="openai-codex-desktop",
                 installed="26.1123.101703-1", latest="26.1201.41126", updateAvailable=True, installable=False,
                 held=True, ahead=True, buildable=True, repoVersion="26.1123.101703-1", vendorVersion="26.1201.41126",
                 noteParts=[P("note.notInRepo")])
    CURRENT = dict(pkg="claude-desktop", label="Claude Desktop", installedName="claude-desktop",
                   installed="18.35363.2-1", latest="18.35363.2", installable=False, repoVersion="18.35363.2-1",
                   vendorVersion="18.35363.2")
    REPO_UPDATE = {**CURRENT, "installed": "18.35363.1-1", "updateAvailable": True, "installable": True}
    FEED_FAILED = dict(pkg="zcode", label="ZCode", source="vendor-pkg", installedName="zcode", installed="4.1.2-1",
                       latest="4.1.3", updateAvailable=True, error="feed answered 503", stale=True)

    def test_the_owners_rows(self):
        self.assertEqual(card(typed(view.row_view(facts(**self.CODEX), "cc0fd12b5248adb797b090d2b111c4d46d124c75"))),
                         ["Installed 26.1123.101703-1 (dim)", "Omarchy's repo 26.1123.101703-1 (plain)",
                          "Vendor 26.1201.41126 (warning) *", "Not in Omarchy's repo yet",
                          "b Build now: builds it from Omarchy's recipe (cc0fd12). Not signed by Omarchy"])
        self.assertEqual(card(v(self.CODEX))[-1], "b Build now: builds it from Omarchy's recipe. Not signed by Omarchy")
        self.assertEqual(card(v(self.CURRENT)), ["Installed 18.35363.2-1 (dim)", "Omarchy's repo 18.35363.2-1 (plain)",
                                                   "Vendor 18.35363.2 (plain) *", "Updates from Omarchy's repo"])
        self.assertEqual(card(v(self.REPO_UPDATE)),
                         ["Installed 18.35363.1-1 (dim)", "Omarchy's repo 18.35363.2-1 (urgent)",
                          "Vendor 18.35363.2 (plain) *", "Enter Update: installs 18.35363.2-1 from Omarchy's repo"])
        self.assertEqual(card(v(self.FEED_FAILED)),
                         ["Installed 4.1.2-1 (dim)", "Vendor 4.1.3 (latest) *", "Check failed: feed answered 503",
                          "Enter Update: installs the vendor's Arch package of 4.1.3"])

    def test_update_and_build_now_each_name_their_version(self):
        self.assertEqual(card(v(BOTH)), ["Installed 1.0.0-1 (dim)", "Omarchy's repo 2.0-1 (urgent)", "Vendor 3.0 (warning) *",
                                         "Enter Update: installs 2.0-1 from Omarchy's repo",
                                         "b Build now: builds it from Omarchy's recipe. Not signed by Omarchy"])

    def test_not_one_note_twice(self):
        self.assertEqual(sum("Not in Omarchy's repo yet" in line for line in card(v(self.CODEX))), 1)

    def test_a_renamed_row_switch_and_a_row_with_no_update(self):
        self.assertEqual(card(v(RENAMED)), ["Installed 1.0.0-1 (dim)", "Vendor 1.1.0 (latest) *",
                                              "Installed as chatgpt-desktop, Update switches to chatgpt; Missing: curl",
                                              "Enter Update: installs 1.1.0"])
        # Switch says what it replaces; the note does not say it again.
        self.assertEqual(card(v(SAME_VERSION)), ["Installed 2.0-1 (dim)", "Vendor 2.0 (latest) *",
                                                   "w Switch: puts z-code in place of z-code-bin; pacman asks first"])
        # Installed under another name with no route to switch: the version says it.
        self.assertEqual(card(v(source="indicator", installedName="app-bin", installable=False))[0],
                         "Installed 1.0.0-1 as app-bin (dim)")
        self.assertEqual(card(v(INDICATOR, noteParts=[P("note.noInstallPath")])),
                         ["Installed 1.0.0-1 (dim)", "Vendor 2.0 (latest) *", "No supported install path", "No Update here"])
        self.assertEqual(card(v(INDICATOR))[-1], "No Update here")
        # A held row: the note says its Update is yet to come; without one, the card does.
        held = dict(held=True, installable=False, latest="2.0", updateAvailable=True)
        self.assertEqual([card(v(held, noteParts=[P("note.notInRepo")]))[2:], card(v(held))[2:]],
                         [["Not in Omarchy's repo yet"], ["No Update yet"]])

    def test_mise_omabumps_own_row_and_the_repos_own_release(self):
        mise = dict(pkg="mise:claude", source="mise", installedName="claude", installed="2.0.0", latest="2.0.1",
                    versionFrom="mise", updateAvailable=True)
        self.assertEqual(card(v(mise)), ["Installed 2.0.0 (dim)", "mise 2.0.1 (latest) *", "Enter Update: runs mise up"])
        self.assertEqual(card(v(mise | {"latest": "2.0.0", "updateAvailable": False}))[1:],
                         ["mise 2.0.0 (latest) *", "Updates with mise up"])
        self.assertEqual(card(v(source="mise", installedName="x", latest="", installable=False, unchecked=True,
                                noteParts=[P("note.checkSkippedNoBackend")])),
                         ["Installed 1.0.0-1 (dim)", "Update check skipped: not on a backend Omabump queries"])
        self.assertEqual(card(v(SELF, installedName="omabump", installed="0.3.3", latest="0.3.4", updateAvailable=True)),
                         ["Installed 0.3.3 (dim)", "Newest 0.3.4 (latest) *",
                          "Enter Update: shows the release's log, asks, then moves to its tagged commit"])
        self.assertEqual(card(v(SELF, installable=False, latest="", noteParts=[P("note.localCheckout")])),
                         ["Installed 1.0.0-1 (dim)", "Local checkout, update it with git",
                          "omarchy update does not update plugins"])
        # Omabump's own row Update can update, with nothing newer: no word
        # that it cannot be updated.
        self.assertEqual(card(v(SELF, latest="1.0.0-1", error="e"))[1:], ["Newest 1.0.0-1 (latest) *", "Check failed: e"])
        self.assertEqual(card(v(latest="1.0.0-2", versionFrom="repo", updateAvailable=True, repoVersion="1.0.0-2",
                                vendorVersion="1.0.0")),
                         ["Installed 1.0.0-1 (dim)", "Omarchy's repo 1.0.0-2 (urgent) *", "Vendor 1.0.0 (plain)",
                          "Enter Update: installs 1.0.0-2 from Omarchy's repo"])
        # A row from before repoVersion: the newest version by where it is from.
        self.assertEqual([card(v(latest="1.0.0-2", versionFrom="repo", updateAvailable=True))[1],
                          card(v(versionFrom="x"))[1:]],
                         ["Omarchy's repo 1.0.0-2 (latest) *", ["Newest 1.0.0 (latest) *"]])

    def test_a_self_updating_copy_says_where_it_is_and_that_it_updates_itself_once(self):
        self.assertEqual(card(v(APPIMAGE)), ["Installed 0.1.0 (dim)",
                                               "Location ~/.local/share/t3code/T3-Code.AppImage (dim)",
                                               "Vendor 0.1.1 (latest) *", "Updates itself: open T3 Code to update"])
        unknown = v(APPIMAGE | {"installed": "", "updateAvailable": False, "unchecked": True, "error": "e", "stale": True,
                                  "noteParts": [P("note.versionUnknownNo7z"), P("note.updatesItselfOpen", "T3 Code")]})
        self.assertEqual(card(unknown), [
            "Installed version unknown (dim)", "Location ~/.local/share/t3code/T3-Code.AppImage (dim)",
            "Vendor 0.1.1 (latest) *", "Check failed: e",
            "Version unknown: install 7zip to read it (sudo pacman -S --needed 7zip); Updates itself: open T3 Code to update"])
        # With no note, the card says it.
        self.assertEqual(card(v(APPIMAGE | {"installedName": "", "latest": "", "noteParts": []})),
                         ["Installed 0.1.0 (dim)", "No Update here: the app updates itself"])
        self.assertEqual(say(v(APPIMAGE)["line"]), "Updates itself: open T3 Code to update")

    def test_a_build_now_reason_the_note_gives_is_said_once(self):
        twice = dict(ahead=True, buildable=False, updateAvailable=True, installable=False, latest="2.0",
                     noteParts=[P("note.updateOff", "x"), P("note.missing", "sudo")])
        self.assertEqual(card(v(twice, buildNoteParts=twice["noteParts"]))[-3:],
                         ["Update off: x; Missing: sudo", "No Build now", "No Update here"])
        self.assertEqual(card(v(twice, buildNoteParts=[P("note.updateOff", "x"), P("note.missing", "curl")]))[-2],
                         "No Build now: Update off: x; Missing: curl")

    def test_a_note_item_that_is_no_part_is_dropped(self):
        junk = dict(ahead=True, buildable=False, updateAvailable=False, latest="2.0")
        self.assertEqual(v(junk, noteParts=["x", 7, {"args": []}], buildNoteParts=["x", None, P("note.updateOff", "x")])["line"],
                         v(junk, noteParts=[], buildNoteParts=[P("note.updateOff", "x")])["line"])

    def test_the_newest_mark_only_on_a_version_line_after_the_installed_one(self):
        self.assertEqual([x["newest"] for x in v(APPIMAGE | {"latest": ""})["card"]["versions"]], [False, False])
        self.assertEqual([x["newest"] for x in v(installed="1.0.0")["card"]["versions"]], [False, True])


class Notes(unittest.TestCase):
    def test_the_link_while_the_newer_version_is_the_one_it_is_for(self):
        noted = v(NOTED)
        self.assertEqual([noted["notes"], say(noted["tips"]["notes"]), card(noted)[-2:]],
                         [NOTED["releaseNotes"], "Release notes for 0.105.0, in the browser",
                          ["Enter Update: installs 0.105.0", "n Release notes for 0.105.0, in the browser"]])
        self.assertEqual([v(NOTED | f)["notes"] for f in (
            {"updateAvailable": False}, {"latest": "0.106.0"}, {"releaseNotesVersion": ""},
            {"releaseNotes": "http://x.com/"}, {"releaseNotes": "https://x.com/<img>"}, {"releaseNotes": ""})], [""] * 6)
        self.assertEqual(["notes" in v(NOTED | {"releaseNotes": ""})["tips"],
                          any(line.startswith("n ") for line in card(v(NOTED | {"releaseNotes": ""})))], [False, False])
        # A skipped row keeps it: the version is still newer.
        self.assertEqual(v(NOTED, skipped=True)["notes"], NOTED["releaseNotes"])

    def test_a_changelog_page_is_worded_as_the_changelog(self):
        changelog = v(NOTED | {"releaseNotes": "https://claude.com/changelog", "releaseNotesChangelog": True})
        self.assertEqual([say(changelog["tips"]["notes"]), card(changelog)[-1]],
                         ["Changelog, in the browser", "n Changelog, in the browser"])
        # Only true says so.
        self.assertEqual(say(v(NOTED, releaseNotesChangelog="true")["tips"]["notes"]),
                         "Release notes for 0.105.0, in the browser")


class Skip(unittest.TestCase):
    def test_skipped_only_on_a_row_with_a_newer_version(self):
        self.assertEqual([v(UPDATE, skipped=True)["skipped"], v(skipped=True)["skipped"], v(UPDATE)["skipped"]],
                         [True, False, False])

    def test_skippable_while_the_newest_version_is_one_a_skip_may_hold(self):
        # skip_version_ok's: a feed's version, or a full pacman one.
        self.assertEqual([v(UPDATE, latest=latest)["skippable"] for latest in (
            "1.1.0", "1:2.0-1", "1.0~rc1", "1..2", "1:2", "v1 ", "-1", "")],
            [True, True, True, False, False, False, False, False])

    def test_skip_over_only_once_the_check_could_judge_it(self):
        ended = {"skipEnded": "1.1.0"}
        self.assertEqual([v(ended)["skipOver"]] + [v(ended | f)["skipOver"] for f in (
            {"error": "boom"}, {"stale": True}, {"checking": True}, {"unchecked": True}, {"latest": ""})],
            ["1.1.0", "", "", "", "", ""])


def status(apps, **fields):
    return state.Status(apps=apps, **fields)


class StatusFile(unittest.TestCase):
    def test_each_row_is_written_with_its_view_and_the_file_with_its_failures(self):
        doc = status([{"pkg": "a", "source": "repo", "ahead": True, "updateAvailable": True}],
                     omarchy_pkgs=state.OmarchyPkgs(commit="0123456789", error="p")).to_json()
        self.assertEqual([doc["schemaVersion"], doc["apps"][0]["view"]["newer"], doc["failures"][0]["rows"]],
                         [state.STATUS_SCHEMA, "ahead", ["a"]])
        self.assertEqual(view.row_view(doc["apps"][0], "0123456789"), doc["apps"][0]["view"])


if __name__ == "__main__":
    unittest.main()
