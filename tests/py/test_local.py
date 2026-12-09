"""omabump.local: the local refresh's rows (refreshed), derived again
through row.derive from what the last check stored (Kept), and when it
asks for a full check (its why, exit 80). tests/contract/cases/check/local-*
run the whole refresh."""

import unittest

from omabump import local
from omabump.settings import Settings
from unit_helpers import FakeHere, make_app

NOT_CHECKED = [{"key": "note.notChecked", "args": []}]
FEED = {"type": "github-release", "repo": "ex/r-app"}
REPO_APP = make_app({"pkg": "r-app", "label": "R", "source": "repo", "build": True, "feed": FEED})
VENDOR_APP = make_app({"pkg": "r-app", "label": "R", "source": "vendor-pkg", "feed": FEED,
                       "vendorPkg": "https://ex.com/r-app.pkg.tar.zst", "checksum": "feed"})
MISE_APP = make_app({"pkg": "mise:t", "label": "T", "source": "mise", "tool": "t"})


def stored_repo(**fields):
    """A repo row as a check left it: 1.0-1 installed, the repo's 1.2-1
    newer, the vendor's 1.2."""
    return {"pkg": "r-app", "label": "R", "source": "repo", "installedName": "r-app", "installed": "1.0-1",
            "latest": "1.2", "versionFrom": "feed", "repoVersion": "1.2-1", "vendorVersion": "1.2",
            "updateAvailable": True, "installable": True, "note": "", "noteParts": [], **fields}


def stored_vendor(**fields):
    return {"pkg": "r-app", "label": "R", "source": "vendor-pkg", "installedName": "r-app", "installed": "1.0-1",
            "latest": "1.2", "versionFrom": "feed", "updateAvailable": True, "installable": True, "note": "",
            "noteParts": [], **fields}


def refreshed(app, got, stored, settings=None, **here):
    return local.refreshed(app, got, stored, local.Kept(FakeHere(**here)), settings or Settings())


def fields(row, *names):
    return {n: row[n] for n in names}


class Unchanged(unittest.TestCase):
    def test_the_same_version_keeps_the_stored_row(self):
        self.assertEqual(refreshed(REPO_APP, ("r-app", "1.0-1"), stored_repo()), (None, ""))

    def test_another_source_asks_for_a_check(self):
        self.assertEqual(refreshed(VENDOR_APP, ("r-app", "1.2-1"), stored_repo()),
                         (None, "r-app has another source in the app table"))


class Derived(unittest.TestCase):
    """A row whose version changed, derived again as a check would derive
    it from the same answers."""

    def test_the_repos_version_installed_clears_the_row(self):
        row, why = refreshed(REPO_APP, ("r-app", "1.2-1"), stored_repo())
        self.assertEqual(why, "")
        self.assertEqual(fields(row, "installed", "updateAvailable", "installable", "latest", "unchecked", "unread"),
                         {"installed": "1.2-1", "updateAvailable": False, "installable": False, "latest": "1.2",
                          "unchecked": False, "unread": False})

    def test_the_vendors_version_installed_clears_the_row(self):
        row, why = refreshed(VENDOR_APP, ("r-app", "1.2-1"), stored_vendor())
        self.assertEqual((why, row["updateAvailable"], row["installable"]), ("", False, True))

    def test_what_the_last_check_could_not_read_stays_so(self):
        row, why = refreshed(VENDOR_APP, ("r-app", "1.1-1"), stored_vendor(stale=True, error="feed down; twice"))
        self.assertEqual((why, row["updateAvailable"], row["stale"], row["error"]),
                         ("", True, True, "feed down; twice"))

    def test_the_repos_reason_for_no_version_stays(self):
        stored = stored_repo(repoVersion="", latest="1.2", note="Omarchy's repo has no r-app",
                             noteParts=[{"key": "note.repoHasNo", "args": ["r-app"]}], installable=False, ahead=True)
        row, why = refreshed(REPO_APP, ("r-app", "1.1-1"), stored)
        self.assertEqual((why, row["note"], row["noteParts"], row["ahead"]),
                         ("", "Omarchy's repo has no r-app", [{"key": "note.repoHasNo", "args": ["r-app"]}], True))

    def test_a_recipe_blocker_the_last_check_read_stays(self):
        blocker = [{"key": "build.noWatch", "args": []}]
        stored = stored_repo(installed="1.1-1", repoVersion="1.1-1", latest="1.3", vendorVersion="1.3", ahead=True,
                             buildNote="Repo recipe has no upstream watch yet", buildNoteFrom="recipe",
                             buildNoteParts=blocker)
        row, why = refreshed(REPO_APP, ("r-app", "1.0-1"), stored)
        self.assertEqual((why, row["ahead"], row["buildable"], row["buildNoteParts"]), ("", True, False, blocker))

    def test_a_skip_ends_once_the_skipped_version_is_installed(self):
        s = Settings()
        s.skipped = {"r-app": "1.2"}
        row, _ = refreshed(VENDOR_APP, ("r-app", "1.2-1"), stored_vendor(skipped=True), s)
        self.assertEqual((row["skipped"], row["skipEnded"]), (False, "1.2"))


class FullCheck(unittest.TestCase):
    """When only a check can say what the row is now: the refresh says why
    and exits FULL_CHECK_EXIT."""

    def test_a_new_app_reads_not_checked(self):
        row, why = refreshed(REPO_APP, ("r-app", "1.0-1"), {})
        self.assertEqual(why, "r-app 1.0-1 is installed since the last check")
        self.assertEqual(fields(row, "installed", "latest", "unchecked", "unread", "note", "noteParts", "installable"),
                         {"installed": "1.0-1", "latest": "", "unchecked": True, "unread": True,
                          "note": "Not checked yet", "noteParts": NOT_CHECKED, "installable": False})

    def test_past_the_newest_version_the_last_check_knew(self):
        row, why = refreshed(REPO_APP, ("r-app", "1.3-1"), stored_repo())
        self.assertEqual(why, "r-app 1.3-1 is past the last known 1.2")
        self.assertEqual(fields(row, "updateAvailable", "unchecked", "unread", "note", "ahead", "buildable"),
                         {"updateAvailable": False, "unchecked": True, "unread": True, "note": "Not checked yet",
                          "ahead": False, "buildable": False})

    def test_past_the_newest_version_on_a_vendor_row(self):
        row, why = refreshed(VENDOR_APP, ("r-app", "1.3-1"), stored_vendor())
        self.assertEqual((why, row["unchecked"], row["installable"]),
                         ("r-app 1.3-1 is past the last known 1.2", True, False))

    def test_behind_the_vendor_again(self):
        # Current with the vendor, the repo behind; then an older package.
        stored = stored_repo(installed="1.2-1", repoVersion="1.0-1", latest="1.2", updateAvailable=False,
                             installable=False)
        row, why = refreshed(REPO_APP, ("r-app", "1.1-1"), stored)
        self.assertEqual(why, "r-app 1.1-1 is behind the vendor's 1.2 again")
        self.assertEqual(fields(row, "ahead", "held", "updateAvailable", "unchecked"),
                         {"ahead": True, "held": True, "updateAvailable": True, "unchecked": False})

    def test_still_ahead_asks_nothing(self):
        stored = stored_repo(installed="1.0-1", repoVersion="1.0-1", latest="1.3", vendorVersion="1.3",
                             ahead=True, held=True)
        row, why = refreshed(REPO_APP, ("r-app", "1.1-1"), stored)
        self.assertEqual((why, row["ahead"]), ("", True))

    def test_installed_under_another_name(self):
        row, why = refreshed(VENDOR_APP, ("r-app-bin", "1.1-1"), stored_vendor())
        self.assertEqual((why, row["installedName"], row["unchecked"]), ("r-app is installed as r-app-bin now", "r-app-bin", False))

    def test_a_row_the_last_check_did_not_check(self):
        row, why = refreshed(VENDOR_APP, ("r-app", "1.1-1"), stored_vendor(unchecked=True))
        self.assertEqual(why, "r-app 1.1-1 is not checked yet")

    def test_a_row_no_check_has_read_stays_not_checked(self):
        row, why = refreshed(VENDOR_APP, ("r-app", "1.1-1"), stored_vendor(unchecked=True, unread=True))
        self.assertEqual((why, row["note"], row["updateAvailable"]), ("r-app 1.1-1 is not checked yet",
                                                                      "Not checked yet", False))

    def test_a_package_in_place_of_a_self_updating_copy(self):
        app = make_app({"pkg": "r-app", "source": "repo", "appImage": "~/.r/R.AppImage", "updateBlocked": "x",
                        "feed": FEED})
        stored = stored_repo(installedName="~/.r/R.AppImage", installed="1.0", selfUpdating=True)
        row, why = refreshed(app, ("r-app", "1.1-1"), stored)
        self.assertEqual(why, "r-app is installed as r-app now")
        self.assertEqual(fields(row, "selfUpdating", "blocked", "installable", "unchecked", "note"),
                         {"selfUpdating": False, "blocked": True, "installable": False, "unchecked": True,
                          "note": "Not checked yet"})


class Mise(unittest.TestCase):
    STORED = {"pkg": "mise:t", "label": "T", "source": "mise", "installedName": "t", "installed": "1.0.0",
              "latest": "1.1.0", "versionFrom": "mise", "updateAvailable": True, "installable": True,
              "note": "", "noteParts": [], "section": "cli"}

    def test_at_the_version_the_last_check_offered_current(self):
        row, why = refreshed(MISE_APP, ("t", "1.1.0"), self.STORED)
        self.assertEqual(why, "mise:t reached 1.1.0")
        self.assertEqual(fields(row, "installed", "latest", "updateAvailable", "unchecked"),
                         {"installed": "1.1.0", "latest": "1.1.0", "updateAvailable": False, "unchecked": False})

    def test_another_version_not_checked(self):
        row, why = refreshed(MISE_APP, ("t", "1.0.5"), self.STORED)
        self.assertEqual(why, "mise:t is t 1.0.5 now")
        self.assertEqual(fields(row, "latest", "versionFrom", "unchecked", "note"),
                         {"latest": "1.1.0", "versionFrom": "mise", "unchecked": True, "note": "Not checked yet"})

    def test_another_tool_drops_the_newest_version(self):
        row, why = refreshed(MISE_APP, ("aqua:t", "1.1.0"), self.STORED)
        self.assertEqual(why, "mise:t is aqua:t 1.1.0 now")
        self.assertEqual((row["latest"], row["versionFrom"]), ("", ""))


if __name__ == "__main__":
    unittest.main()
