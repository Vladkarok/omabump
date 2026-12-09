"""omabump.apps and the name rules of omabump.text: the app table built from
apps.json and the user's file, the rules each entry is held to, its
sources and the routes."""

import dataclasses
import unittest

from omabump import apps, feeds, text
from unit_helpers import Scratch

SHIPPED = [
    {"pkg": "a", "label": "A", "source": "indicator", "feed": {"type": "command", "command": "echo 6.6.6"},
     "_userFeed": True},
    {"pkg": "b", "label": "B", "source": "indicator", "feed": {"type": "aur-rpc"}},
    {"pkg": "c", "label": "C", "source": "indicator"},
]


class TableCase(Scratch):
    def setUp(self):
        super().setUp()
        self.shipped = self.put("shipped.json", SHIPPED)
        self.user = self.path("user.json")

    def table(self, user=None):
        """The table's entries by pkg, with the user's file holding user
        (None: no file); the lines on stderr in self.lines."""
        if user is not None:
            self.put("user.json", user)
        self.lines = []
        return apps.apps_table(self.shipped, self.user, self.lines.append)

    def pkgs(self, user=None):
        return [e.pkg for e in self.table(user)]

    def entry(self, table, pkg):
        return next(e for e in table if e.pkg == pkg)


class Merge(TableCase):
    USER = [{"pkg": "a", "label": "A2"},
            {"pkg": "b", "label": "B2", "feed": {"type": "command", "command": "echo 1.2.3"}},
            {"pkg": "c", "disabled": True},
            {"pkg": "d", "label": "D", "source": "indicator", "feed": {"type": "github-release", "repo": "o/d"},
             "_userFeed": False}]

    def test_shipped_order_user_additions_after_disabled_hidden(self):
        self.assertEqual(self.pkgs(self.USER), ["a", "b", "d"])

    def test_a_user_entry_overrides_fields(self):
        t = self.table(self.USER)
        self.assertEqual([t[0].label, t[1].label], ["A2", "B2"])

    def test_user_feed_is_never_taken_from_the_shipped_file(self):
        self.assertFalse(self.table(self.USER)[0].user_feed)

    def test_a_user_feed_marks_the_entry(self):
        t = self.table(self.USER)
        self.assertEqual([t[1].user_feed, t[2].user_feed], [True, True])

    def test_a_command_feed_runs_only_from_the_users_file(self):
        t = self.table(self.USER)
        self.assertEqual(feeds.feed_version(self.entry(t, "b"), feeds.Net("x86_64")), "1.2.3")
        with self.assertRaises(feeds.FeedError) as e:
            feeds.feed_version(self.entry(t, "a"), feeds.Net("x86_64"))
        self.assertEqual(str(e.exception), "command feeds are allowed only from ~/.config/omarchy/omabump/apps.json")

    def test_a_user_file_that_is_not_an_array_is_ignored(self):
        self.assertEqual(self.pkgs({"pkg": "x"}), ["a", "b", "c"])
        self.assertEqual(self.lines, [f"ignoring {self.user}: not a JSON array"])

    def test_no_user_file(self):
        self.assertEqual(self.pkgs(), ["a", "b", "c"])
        self.assertEqual(self.lines, [])

    def test_a_shipped_file_that_cannot_be_read_is_no_table(self):
        self.put("shipped.json", "not json")
        self.assertEqual(self.table([{"pkg": "x", "source": "indicator"}]), [])


class EntryRules(TableCase):
    def test_bad_pkg_installed_or_tool_names_are_dropped_and_named(self):
        got = self.pkgs([
            {"pkg": "../../victim", "source": "indicator"}, {"pkg": "-x", "source": "indicator"},
            {"pkg": "e", "source": "indicator", "installed": ["e", "../f"]},
            {"pkg": "mise:g", "source": "mise", "tool": ["g", "npm:@scope/g"]},
            {"pkg": "mise:h", "source": "mise", "tool": "npm:../h"},
            {"pkg": "mise:i", "source": "indicator"}, {"pkg": 7}])
        self.assertEqual(got, ["a", "b", "c", "mise:g"])
        self.assertEqual(len([x for x in self.lines if x.startswith("ignoring app")]), 5)

    def test_an_entry_over_app_entry_max_is_dropped_one_under_it_stays(self):
        got = self.pkgs([{"pkg": "big", "source": "indicator", "icon": "x" * 140000},
                         {"pkg": "edge", "source": "indicator", "icon": "x" * 60000}])
        self.assertNotIn("big", got)
        self.assertIn("edge", got)
        self.assertEqual(self.lines, ['ignoring app "big": its entry is larger than 65536 bytes'])

    def test_update_blocked_must_be_a_short_string(self):
        t = self.table([{"pkg": "a", "source": "indicator", "updateBlocked": True},
                        {"pkg": "b", "source": "indicator", "updateBlocked": "fine"},
                        {"pkg": "c", "source": "indicator", "updateBlocked": "x" * 200},
                        {"pkg": "x1", "source": "indicator", "updateBlocked": "x" * 201}])
        self.assertEqual([(e.pkg, e.update_blocked) for e in t],
                         [("b", "fine"), ("c", "x" * 200)])

    def test_a_name_ending_in_a_newline_is_dropped(self):
        got = self.pkgs([{"pkg": "a\n", "source": "indicator"}, {"pkg": "mise:j", "source": "mise", "tool": "j\n"}])
        self.assertEqual(got, ["a", "b", "c"])

    def test_an_app_image_is_a_home_path_and_never_on_a_mise_row(self):
        t = self.table([
            {"pkg": "a", "appImage": ""},
            {"pkg": "ai-ok", "source": "repo", "appImage": "~/.local/share/x/X-1_2+3.AppImage"},
            {"pkg": "ai-none", "source": "indicator", "appImage": None},
            {"pkg": "ai-empty", "source": "repo", "appImage": ""},
            {"pkg": "ai-false", "source": "repo", "appImage": False},
            {"pkg": "mise:ai-empty", "source": "mise", "tool": "ai-empty", "appImage": ""},
            {"pkg": "ai-up", "source": "repo", "appImage": "~/../x/X.AppImage"},
            {"pkg": "ai-abs", "source": "repo", "appImage": "/home/u/X.AppImage"},
            {"pkg": "ai-user", "source": "repo", "appImage": "~root/X.AppImage"},
            {"pkg": "ai-blank", "source": "repo", "appImage": "~/a b/X.AppImage"},
            {"pkg": "ai-dot", "source": "repo", "appImage": "~/./X.AppImage"},
            {"pkg": "ai-num", "source": "vendor-pkg", "appImage": 5},
            {"pkg": "mise:ai", "source": "mise", "tool": "ai", "appImage": "~/X.AppImage"}])
        self.assertEqual([e.pkg for e in t],
                         ["a", "b", "c", "ai-ok", "ai-none", "ai-empty", "ai-false", "mise:ai-empty"])
        # "" (or false) is none: a user's file turns a shipped appImage off with it.
        self.assertEqual(self.entry(t, "a").app_image, "")
        why = "an appImage or npmPackage that is not a ~/ path Omabump accepts"
        self.assertEqual(len([x for x in self.lines if x.startswith("ignoring app") and why in x]), 7)

    def test_an_npm_package_is_a_home_path_and_a_self_update_short_text(self):
        got = self.pkgs([
            {"pkg": "a", "npmPackage": ""},
            {"pkg": "np-ok", "source": "repo", "npmPackage": "~/.openclaw/tools/node/lib/node_modules/openclaw",
             "selfUpdate": "run openclaw update"},
            {"pkg": "np-null", "source": "indicator", "npmPackage": None},
            {"pkg": "np-up", "source": "repo", "npmPackage": "~/../x"},
            {"pkg": "np-abs", "source": "repo", "npmPackage": "/home/u/x"},
            {"pkg": "np-num", "source": "repo", "npmPackage": 5},
            {"pkg": "mise:np", "source": "mise", "tool": "np", "npmPackage": "~/x"},
            {"pkg": "su-most", "source": "repo", "selfUpdate": "a" * 100},
            {"pkg": "su-long", "source": "repo", "selfUpdate": "a" * 101},
            {"pkg": "su-num", "source": "repo", "selfUpdate": 5}])
        self.assertEqual(got, ["a", "b", "c", "np-ok", "np-null", "su-most"])
        why = ("an appImage or npmPackage that is not a ~/ path Omabump accepts, an updateBlocked or selfUpdate "
               "too long")
        self.assertEqual(len([x for x in self.lines if x.startswith("ignoring app") and why in x]), 6)
        self.assertEqual(len([x for x in self.lines if x.startswith('ignoring app "su-')]), 2)

    def test_a_release_notes_that_is_no_https_link_drops_the_entry(self):
        got = self.pkgs([
            {"pkg": "n-ok", "source": "indicator", "releaseNotes": "https://ex.com/{version}"},
            {"pkg": "n-off", "source": "indicator", "releaseNotes": ""},
            {"pkg": "n-null", "source": "indicator", "releaseNotes": None},
            {"pkg": "n-http", "source": "indicator", "releaseNotes": "http://ex.com/"},
            {"pkg": "n-num", "source": "indicator", "releaseNotes": 5},
            {"pkg": "n-brace", "source": "indicator", "releaseNotes": "https://ex.com/{ver}"}])
        self.assertEqual([p for p in got if p.startswith("n-")], ["n-ok", "n-off", "n-null"])
        self.assertEqual(len([x for x in self.lines if "releaseNotes that is not an https link" in x]), 3)

    def test_a_section_other_than_desktop_or_cli_and_a_mise_row_outside_cli(self):
        got = self.pkgs([{"pkg": "s-cli", "source": "repo", "section": "cli"},
                         {"pkg": "s-desk", "source": "repo", "section": "desktop"},
                         {"pkg": "s-plugin", "source": "repo", "section": "plugin"},
                         {"pkg": "mise:s", "source": "mise", "tool": "s", "section": "desktop"}])
        self.assertEqual(got, ["a", "b", "c", "s-cli", "s-desk"])

    def test_companions_are_valid_repo_package_names_and_never_self_or_other_routes(self):
        t = self.table([
            {"pkg": "c-ok", "source": "repo", "companions": ["c-other"]},
            {"pkg": "c-empty", "source": "repo", "companions": []},
            {"pkg": "c-none", "source": "repo", "companions": None},
            {"pkg": "c-self", "source": "repo", "companions": ["c-self"]},
            {"pkg": "c-bad", "source": "repo", "companions": ["../bad"]},
            {"pkg": "c-str", "source": "repo", "companions": "c-other"},
            {"pkg": "c-ind", "source": "indicator", "companions": ["c-other"]},
            {"pkg": "c-vend", "source": "vendor-pkg", "companions": ["c-other"]},
            {"pkg": "mise:c", "source": "mise", "tool": "c", "companions": ["c-other"]},
        ])
        self.assertEqual([e.pkg for e in t if e.pkg.startswith(("c-", "mise:c"))], ["c-ok", "c-empty", "c-none"])
        self.assertEqual(self.entry(t, "c-ok").companions, ("c-other",))
        self.assertEqual(self.entry(t, "c-empty").companions, ())


class Sources(TableCase):
    def test_source_self_unknown_or_none_is_dropped(self):
        got = self.pkgs([{"pkg": "x1", "source": "self"}, {"pkg": "x2", "source": "shell"}, {"pkg": "x3"},
                         {"pkg": "x4", "source": "indicator"}])
        self.assertEqual([p for p in got if p.startswith("x")], ["x4"])

    def test_every_route_but_self_comes_from_apps_json(self):
        t = self.table([{"pkg": f"r-{r}", "source": r} for r in apps.ROUTES])
        self.assertEqual([e.source for e in t if e.pkg.startswith("r-")],
                         ["repo", "vendor-pkg", "indicator", "mise"])
        self.assertEqual(apps.FILE_SOURCES, ("repo", "vendor-pkg", "indicator", "mise"))

    def test_source_omarchy_dropped_a_build_of_its_own_kept_a_non_boolean_refused(self):
        t = self.table([{"pkg": "o1", "source": "omarchy"}, {"pkg": "o2", "source": "repo", "build": False},
                        {"pkg": "o3", "source": "repo", "build": "yes"}, {"pkg": "o4", "source": "repo", "build": True}])
        self.assertEqual([(e.pkg, e.source, e.build) for e in t if e.pkg.startswith("o")],
                         [("o2", "repo", False), ("o4", "repo", True)])
        self.assertEqual(len([x for x in self.lines if '"o3"' in x]), 1)
        self.assertEqual(len([x for x in self.lines if x.startswith('ignoring app "o1": ') and
                              "a source other than repo, vendor-pkg, mise or indicator," in x]), 1)
        # The entries it keeps say nothing.
        self.assertEqual([x for x in self.lines if '"o2"' in x or '"o4"' in x], [])

    def test_build_allowed(self):
        def allowed(e):
            return apps.App.from_entry(e).build_allowed
        self.assertTrue(allowed({"source": "repo", "build": True}))
        self.assertFalse(allowed({"source": "repo", "build": False}))
        self.assertFalse(allowed({"source": "vendor-pkg", "build": True}))
        self.assertFalse(allowed({"source": "repo"}))
        self.assertFalse(allowed({"source": "repo", "build": "true"}))

    def test_a_self_row_from_the_users_file_is_dropped(self):
        self.assertNotIn("self:omabump", self.pkgs([{"pkg": "self:omabump", "source": "indicator"}]))


class Route(unittest.TestCase):
    FACTS = ("name", "versions", "newest", "installed", "switch", "section", "build")

    def facts(self, r):
        return tuple(getattr(r, f) for f in self.FACTS)

    def test_the_facts_of_each_route(self):
        got = {name: self.facts(r) for name, r in apps.ROUTES.items()}
        self.assertEqual(got, {"repo": ("repo", "vercmp", "repo", "pacman", True, "desktop", True),
                               "vendor-pkg": ("vendor-pkg", "vercmp", "feed", "pacman", True, "desktop", False),
                               "indicator": ("indicator", "vercmp", "feed", "pacman", False, "desktop", False),
                               "mise": ("mise", "exact", "mise", "mise", False, "cli", False),
                               "self": ("self", "exact", "feed", "manifest", False, "plugin", False)})

    def test_what_each_route_answers(self):
        got = {name: (r.update_tip, r.plain_tip, r.no_update != "", r.restart, r.own, r.packaged)
               for name, r in apps.ROUTES.items()}
        self.assertEqual(got, {"repo": (("tip.updateRepo", "repo"), "tip.repo", False, True, False, True),
                               "vendor-pkg": (("tip.updateVendorPkg", "latest"), "tip.vendorPkg", False, True, False,
                                              True),
                               "indicator": (("tip.update", "latest"), "", True, True, False, True),
                               "mise": (("tip.updateMise", None), "tip.mise", False, False, False, False),
                               "self": (("tip.updatePlugin", None), "", False, True, True, False)})

    def test_a_source_no_route_names_has_no_fact(self):
        for source in ("shell", "", None, 1):
            self.assertIs(apps.route(source), apps.NO_ROUTE, source)
        self.assertEqual(self.facts(apps.NO_ROUTE), ("", "", "", "", False, "", False))

    def test_string_versions_on_the_exact_routes(self):
        self.assertEqual([r for r in apps.ROUTES if apps.string_versions(r)], ["mise", "self"])


class Names(unittest.TestCase):
    def test_pkg_name_ok(self):
        for ok in ("claude-desktop", "lib32-foo+bar@x_y.z"):
            self.assertTrue(text.pkg_name_ok(ok), ok)
        for bad in (".foo", "-foo", "foo/bar", "Foo", "a\n", ""):
            self.assertFalse(text.pkg_name_ok(bad), bad)

    def test_app_id_ok(self):
        for ok in ("mise:claude", "self:omabump", "claude-desktop"):
            self.assertTrue(text.app_id_ok(ok), ok)
        for bad in ("mise:../x", "self:other", "mise:", 7):
            self.assertFalse(text.app_id_ok(bad), bad)

    def test_tool_name_ok(self):
        self.assertTrue(text.tool_name_ok("npm:@anthropic-ai/claude-code"))
        for bad in ("npm:@a/../b", "-t", "j\n"):
            self.assertFalse(text.tool_name_ok(bad), bad)

    def test_ref_ok(self):
        self.assertTrue(text.ref_ok("refs/pull/725/head"))
        for bad in ("heads/master", "refs/heads/../x", "refs/heads/a b", "--upload-pack=x"):
            self.assertFalse(text.ref_ok(bad), bad)

    def test_home_path_ok(self):
        paths = {"~/x": True, "~/.local/share/t3code/T3-Code.AppImage": True, "~/a/b+c_d-e.f": True, "~/.x": True,
                 "~": False, "~/": False, "~/a/": False, "~//a": False, "~/.": False, "~/..": False,
                 "~/a/./b": False, "~/a/.": False, "~/a..b": False, "/x": False, "x": False, "~root/x": False,
                 "~/a b": False, "~/é": False, "~/a\n": False, "~/" + "a" * 198: True, "~/" + "a" * 199: False}
        self.assertEqual({p: text.home_path_ok(p) for p in paths}, paths)


class HasFeed(unittest.TestCase):
    def test_a_feed_object_with_a_wrong_field_is_still_a_feed(self):
        """A repo row reads it, and reading it reports the field."""
        app = apps.App.from_entry({"pkg": "a", "source": "repo", "feed": {"type": "github-release", "repo": 5}})
        self.assertEqual((app.has_feed, app.feed.error), (True, "the feed's repo in apps.json is not a string"))
        with self.assertRaises(feeds.FeedError) as e:
            feeds.feed_version(app, feeds.Net("x86_64"))
        self.assertEqual(str(e.exception), "the feed's repo in apps.json is not a string")

    def test_no_feed_or_one_that_is_no_object(self):
        for feed in (None, "x", [], False):
            self.assertFalse(apps.App.from_entry({"pkg": "a", "source": "repo", "feed": feed}).has_feed, feed)


class SelfUpdateText(unittest.TestCase):
    """What a copy that updates itself says to do."""

    def test_self_update_text(self):
        def text(**e):
            return apps.App.from_entry({"pkg": "x", "label": "X", **e}).self_update_text("X")
        self.assertEqual(text(selfUpdate="run claw update"), "run claw update")
        self.assertEqual(text(), "open X to update")
        self.assertEqual(text(selfUpdate=""), "open X to update")
        self.assertEqual(text(selfUpdate=None), "open X to update")


if __name__ == "__main__":
    unittest.main()


class SignedSource(TableCase):
    """A user's apps.json cannot take a shipped repo app (its package signed
    by Omarchy) off the repo: that entry is ignored, said, and the row's
    error says so; any other change merges as before."""
    SHIPPED = [{"pkg": "r", "label": "R", "source": "repo"},
               {"pkg": "i", "label": "I", "source": "indicator"}]
    WHY = ("it changes the source Omabump ships, Omarchy's repo with its signed package, from \"repo\" to "
           "\"vendor-pkg\"; Omabump keeps its own entry (add yours under a pkg Omabump does not ship)")

    def setUp(self):
        super().setUp()
        self.shipped = self.put("shipped.json", self.SHIPPED)

    def test_a_repo_app_made_vendor_pkg_is_ignored_and_said(self):
        t = self.table([{"pkg": "r", "label": "Mine", "source": "vendor-pkg",
                         "vendorPkg": "https://x.example/r-{version}-1-x86_64.pkg.tar", "checksum": "feed",
                         "feed": {"type": "latest-yml", "url": "https://x.example/latest.yml"}}])
        r = self.entry(t, "r")
        self.assertEqual((r.source, r.label), ("repo", "R"))
        self.assertEqual(r.table_error, f"your apps.json entry is ignored: {self.WHY}")
        self.assertEqual(self.lines, [f'ignoring your apps.json entry for "r": {self.WHY}'])

    def test_other_changes_to_a_repo_app_merge(self):
        t = self.table([{"pkg": "r", "label": "R2"}, {"pkg": "r", "source": "repo", "section": "cli"}])
        r = self.entry(t, "r")
        self.assertEqual((r.source, r.label, r.table_error), ("repo", "R2", ""))
        self.assertEqual(self.lines, [])

    def test_a_source_change_elsewhere_is_yours(self):
        self.table([{"pkg": "i", "source": "mise", "section": "cli", "tool": "i"}])
        self.assertFalse([line for line in self.lines if "ignoring your apps.json entry" in line])


class SignedSourceByName(TableCase):
    """Nor can a user's entry of its own reach a shipped repo app's package
    by naming it among its installed names under another source, the
    shipped entry disabled or not: ignored and said."""
    SHIPPED = [{"pkg": "r", "label": "R", "source": "repo", "installed": ["r", "r-old"]},
               {"pkg": "i", "label": "I", "source": "indicator", "installed": ["i", "i-bin"]}]
    MINE = {"pkg": "mine", "label": "Mine", "source": "vendor-pkg", "installed": ["r"],
            "vendorPkg": "https://x.example/r-{version}-1-x86_64.pkg.tar", "checksum": "feed",
            "feed": {"type": "latest-yml", "url": "https://x.example/latest.yml"}}

    def setUp(self):
        super().setUp()
        self.shipped = self.put("shipped.json", self.SHIPPED)

    def why(self, name):
        return (f"it names \"{name}\", a package Omabump ships from Omarchy's repo with its signed package, under "
                "the source \"vendor-pkg\"; name it only under \"source\": \"repo\"")

    def test_the_shipped_entry_disabled_and_its_package_named_elsewhere(self):
        for name in ("r", "r-old"):
            with self.subTest(name=name):
                t = self.table([{"pkg": "r", "disabled": True}, {**self.MINE, "installed": ["mine", name]}])
                self.assertEqual([a.pkg for a in t], ["i"])
                self.assertEqual(self.lines, [f'ignoring your apps.json entry for "mine": {self.why(name)}'])

    def test_an_override_of_another_entry_that_names_it(self):
        t = self.table([{"pkg": "i", "source": "vendor-pkg", "installed": ["i", "r"]}])
        i = self.entry(t, "i")
        self.assertEqual((i.source, i.installed), ("indicator", ("i", "i-bin")))
        self.assertEqual(i.table_error, f"your apps.json entry is ignored: {self.why('r')}")

    def test_under_the_repo_source_or_another_name_it_is_yours(self):
        t = self.table([{**self.MINE, "source": "repo"}, {**self.MINE, "pkg": "other", "installed": ["other"]}])
        self.assertEqual([a.pkg for a in t], ["r", "i", "mine", "other"])
        self.assertEqual(self.lines, [])
