"""omabump.installed on apps that update themselves: an AppImage or an npm
package under your home, read and never run, and which copy of an app
counts as installed (tests/run.sh's apps that update themselves)."""

import os
import shutil
import types
import unittest
import zipfile
from unittest import mock

from omabump import installed
from unit_helpers import Scratch, make_app

AI_APP = {"pkg": "x", "source": "repo", "appImage": "~/apps/X.AppImage"}
NP_REL = "~/claw/tools/node/lib/node_modules/claw"
NP_APP = {"pkg": "x", "source": "repo", "npmPackage": NP_REL, "appImage": "~/apps/X.AppImage"}

# A fake 7z that "extracts" the desktop entry from the file next to the
# AppImage, <AppImage>.desktop, when asked as appimage_version asks.
FAKE_7Z = '[ "$1 $2 $3 $4 $5 $7" = "e -so -r- -x!*/* -- *.desktop" ] || exit 7\ncat "$6.desktop" 2>/dev/null || exit 2\n'


class Packages(installed.Installed):
    """Installed with pacman's answers from a dict."""

    def __init__(self, home, have=None):
        super().__init__(types.SimpleNamespace(home=home, plugin_dir="/nonexistent"), {})
        self.have = have or {}

    def pacman_line(self, name):
        return f"{name} {self.have[name]}" if name in self.have else None


class Home(Scratch):
    def setUp(self):
        super().setUp()
        self.home = self.path("home")
        os.makedirs(self.path("home", "apps"))
        self.image = self.path("home", "apps", "X.AppImage")
        # The AppImage leaves a mark if anything runs it.
        self.put("home/apps/X.AppImage", f'#!/bin/sh\n: >"{self.path("ai-ran")}"\n', 0o755)
        self.program("7z", FAKE_7Z)
        np_dir = self.path("home", "claw", "tools", "node-v24", "lib", "node_modules", "claw")
        os.makedirs(np_dir)
        os.symlink("node-v24", self.path("home", "claw", "tools", "node"))
        self.np_dir = np_dir
        self.put("home/claw/tools/node-v24/lib/node_modules/claw/claw.mjs", f'#!/bin/sh\n: >"{self.path("np-ran")}"\n',
                 0o755)
        self.np_json = os.path.join(np_dir, "package.json")
        self.np_put('{"version": "2026.10.9"}')

    def tearDown(self):
        try:
            self.assertFalse(os.path.exists(self.path("ai-ran")), "something ran the AppImage")
            self.assertFalse(os.path.exists(self.path("np-ran")), "something ran the npm package")
        finally:
            super().tearDown()

    def np_put(self, text):
        with open(self.np_json, "w", encoding="utf-8") as f:
            f.write(text)

    def desktop(self, text):
        """What appimage_version reads from a desktop entry of text."""
        with open(self.image + ".desktop", "w", encoding="utf-8") as f:
            f.write(text)
        with self.bin_path():
            return installed.appimage_version(self.image)

    def of(self, app, have=None):
        with self.bin_path():
            return Packages(self.home, have).of(make_app(app))


class AppImageFile(Home):
    def test_a_regular_file_of_yours_under_home(self):
        self.assertEqual(installed.home_file(self.home, "~/apps/X.AppImage", 100), self.image)

    def test_an_app_without_app_image_or_with_none(self):
        p = Packages(self.home)
        for app in ({"pkg": "x", "source": "repo"}, {"pkg": "x", "source": "repo", "appImage": ""},
                    {"pkg": "x", "source": "repo", "appImage": False}):
            self.assertIsNone(p.appimage(make_app(app)), app)

    def test_a_path_the_rules_refuse(self):
        self.assertIsNone(Packages(self.home).appimage(make_app({"appImage": "~/apps/../apps/X.AppImage"})))

    def test_a_symlink_a_directory_or_nothing_is_not_read(self):
        os.rename(self.image, self.path("home", "apps", "real"))
        os.symlink("real", self.image)
        self.assertIsNone(installed.home_file(self.home, "~/apps/X.AppImage", 100))
        os.unlink(self.image)
        os.mkdir(self.image)
        self.assertIsNone(installed.home_file(self.home, "~/apps/X.AppImage", 100))
        os.rmdir(self.image)
        self.assertIsNone(installed.home_file(self.home, "~/apps/X.AppImage", 100))

    def test_a_file_of_another_user_is_not_read(self):
        with mock.patch("os.getuid", return_value=os.getuid() + 1):
            self.assertIsNone(installed.home_file(self.home, "~/apps/X.AppImage", 100))

    def test_at_the_bound_it_is_past_it_not(self):
        size = os.path.getsize(self.image)
        self.assertEqual(installed.home_file(self.home, "~/apps/X.AppImage", size), self.image)
        self.assertIsNone(installed.home_file(self.home, "~/apps/X.AppImage", size - 1))
        self.assertEqual(installed.APPIMAGE_MAX_BYTES, 2 * 1024 ** 3)


class AppImageVersion(Home):
    def test_x_appimage_version_of_the_desktop_entry(self):
        self.assertEqual(self.desktop("[Desktop Entry]\nName=T3 Code\nX-AppImage-Version=0.1.0\nComment=x\n"), "0.1.0")

    def test_blanks_around_equals_a_crlf_line_a_pre_release(self):
        self.assertEqual(self.desktop("[Desktop Entry]\r\nX-AppImage-Version = 0.1.1-nightly.20261019.1 \r\n"),
                         "0.1.1-nightly.20261019.1")

    def test_a_leading_v_before_a_digit_goes(self):
        for v, want in (("v0.1.1", "0.1.1"), ("V1.0", "1.0"), ("v1.2.0-beta.1", "1.2.0-beta.1"),
                        ("vv0.1", "vv0.1"), ("vnext", "vnext"), ("continuous", "continuous")):
            self.assertEqual(self.desktop(f"[Desktop Entry]\nX-AppImage-Version={v}\n"), want, v)

    def test_only_the_desktop_entry_group_counts(self):
        self.assertEqual(self.desktop("[Desktop Action x]\nX-AppImage-Version=9.9\n[Desktop Entry]\n"
                                      "X-AppImage-Version[de]=8.8\nX-AppImage-Version=2.0\n"), "2.0")

    def test_no_version(self):
        for entry in ("[Desktop Entry]\nName=T3 Code\n", "X-AppImage-Version=1.0\n",
                      "[Desktop Entry]\nX-AppImage-Version=1.0\nX-AppImage-Version=1.1\n",
                      "[Desktop Entry]\nX-AppImage-Version=1.0\n[Desktop Entry]\nX-AppImage-Version=1.0\n",
                      "[Desktop Entry]\nX-AppImage-Version=1 0\n", "[Desktop Entry]\nX-AppImage-Version=../1\n",
                      "[Desktop Entry]\nX-AppImage-Version=\n", ""):
            self.assertIsNone(self.desktop(entry), repr(entry))

    def test_an_entry_of_64_kib_is_read_a_larger_one_is_not(self):
        head = "[Desktop Entry]\nX-AppImage-Version=1.0\n"
        self.assertEqual(self.desktop(head + "0" * 65400 + "\n"), "1.0")
        self.assertIsNone(self.desktop(head + "0" * 65600 + "\n"))

    def test_without_7z_no_version(self):
        self.desktop("[Desktop Entry]\nX-AppImage-Version=0.1.0\n")
        with mock.patch.dict(os.environ, {"PATH": self.path("no-such-dir")}):
            self.assertIsNone(installed.appimage_version(self.image))


@unittest.skipIf(shutil.which("7z") is None, "7z is not installed")
class RealSevenZip(Home):
    """The real 7z on a zip named like an AppImage."""

    def zip(self, *specs):
        with zipfile.ZipFile(self.image, "w") as z:
            for spec in specs:
                name, _, version = spec.partition("=")
                z.writestr(name, f"[Desktop Entry]\nX-AppImage-Version={version}\n" if version else "x\n")
        return installed.appimage_version(self.image)

    def test_the_top_level_entry_not_a_nested_one_or_a_directorys(self):
        self.assertEqual(self.zip("usr/share/applications/a.desktop=9.9", "top.desktop=1.0", "dir.desktop/inner=8.8"),
                         "1.0")

    def test_two_top_level_entries_are_no_version(self):
        self.assertIsNone(self.zip("a.desktop=1.0", "b.desktop=1.0"))

    def test_a_file_that_is_no_archive_is_no_version(self):
        with open(self.image, "w") as f:
            f.write("not an archive\n")
        self.assertIsNone(installed.appimage_version(self.image))


class NpmPackage(Home):
    def test_the_version_of_its_package_json(self):
        self.np_put('{"name": "claw", "version": "2026.10.9", "bin": {"claw": "claw.mjs"}}')
        self.assertEqual(installed.npm_package_version(self.np_json), "2026.10.9")
        self.np_put('{"name": "claw", "version": "2026.10.9-beta.1"}')
        self.assertEqual(installed.npm_package_version(self.np_json), "2026.10.9-beta.1")

    def test_no_version(self):
        for doc in ('{"name": "claw"}', '{"version": 5}', '{"version": "1 0"}', '{"version": "../1"}',
                    '{"version": ""}', '["1.0"]', '"1.0"', '{"version": "1.0"} {"version": "1.1"}', "not json", ""):
            self.np_put(doc)
            self.assertIsNone(installed.npm_package_version(self.np_json), doc)

    def test_the_npm_package_as_apps_json_writes_it_and_the_version(self):
        self.assertEqual(Packages(self.home).npm(make_app(NP_APP)), (NP_REL, "2026.10.9"))

    def test_an_app_without_npm_package_or_with_none(self):
        p = Packages(self.home)
        for app in ({"pkg": "x", "source": "repo"}, {"pkg": "x", "source": "repo", "npmPackage": ""},
                    {"pkg": "x", "label": '"npmPackage"'}):
            self.assertIsNone(p.npm(make_app(app)), app)

    def test_a_path_the_rules_refuse(self):
        self.assertIsNone(Packages(self.home).npm(make_app({"npmPackage": "~/claw/../claw/tools/node/lib/node_modules/claw"})))

    def test_a_package_json_that_is_a_symlink_or_missing_is_not_read(self):
        os.rename(self.np_json, os.path.join(self.np_dir, "real.json"))
        os.symlink("real.json", self.np_json)
        self.assertIsNone(Packages(self.home).npm(make_app(NP_APP)))
        os.unlink(self.np_json)
        self.assertIsNone(Packages(self.home).npm(make_app(NP_APP)))

    def test_nor_one_of_another_user(self):
        with mock.patch("os.getuid", return_value=os.getuid() + 1):
            self.assertIsNone(Packages(self.home).npm(make_app(NP_APP)))

    def test_nor_one_larger_than_npm_package_max_bytes(self):
        self.np_put('{"version": "2026.10.9", "pad": "' + "x" * installed.NPM_PACKAGE_MAX_BYTES + '"}')
        self.assertIsNone(Packages(self.home).npm(make_app(NP_APP)))

    def test_a_version_it_cannot_read_is_empty(self):
        self.np_put('{"name": "claw"}')
        self.assertEqual(Packages(self.home).npm(make_app(NP_APP)), (NP_REL, ""))


class InstalledApp(Home):
    def setUp(self):
        super().setUp()
        self.desktop("[Desktop Entry]\nX-AppImage-Version=0.1.0\n")

    def test_the_app_image_as_apps_json_writes_it_and_the_version(self):
        with self.bin_path():
            self.assertEqual(Packages(self.home).appimage(make_app(AI_APP)), ("~/apps/X.AppImage", "0.1.0"))

    def test_an_app_installed_as_its_app_image(self):
        self.assertEqual(self.of(make_app(AI_APP)), ("~/apps/X.AppImage", "0.1.0"))

    def test_its_package_wins(self):
        self.assertEqual(self.of(make_app(AI_APP), {"x": "1.0-1"}), ("x", "1.0-1"))

    def test_an_empty_installed_list_names_no_package(self):
        app = make_app({**AI_APP, "installed": []})
        self.assertEqual(self.of(app, {"x": "1.0-1"}), ("~/apps/X.AppImage", "0.1.0"))

    def test_no_package_and_no_app_image_not_installed(self):
        self.assertIsNone(Packages(self.path("no-such-home")).of(make_app(AI_APP)))

    def test_an_app_image_of_empty_names_no_file(self):
        self.assertIsNone(self.of(make_app({"pkg": "x", "source": "repo", "appImage": ""})))

    def test_an_app_image_version_it_cannot_read_is_empty(self):
        self.desktop("[Desktop Entry]\n")
        with self.bin_path():
            self.assertEqual(Packages(self.home).appimage(make_app(AI_APP)), ("~/apps/X.AppImage", ""))
        self.assertEqual(self.of(make_app(AI_APP)), ("~/apps/X.AppImage", ""))

    def test_an_app_installed_as_its_npm_package(self):
        self.assertEqual(self.of(make_app(NP_APP)), (NP_REL, "2026.10.9"))

    def test_the_npm_package_wins_over_its_seed_package_and_the_app_image(self):
        self.assertEqual(self.of(make_app(NP_APP), {"x": "1.0-1"}), (NP_REL, "2026.10.9"))

    def test_without_its_package_json_the_package_again(self):
        os.unlink(self.np_json)
        self.assertEqual(self.of(make_app(NP_APP), {"x": "1.0-1"}), ("x", "1.0-1"))

    def test_the_installed_names_of_a_copy_start_with_home(self):
        # The check takes a copy that updates itself by its name (self_updating_name).
        self.assertTrue(self.of(make_app(AI_APP))[0].startswith("~/"))
        self.assertTrue(self.of(make_app(NP_APP))[0].startswith("~/"))
        self.assertFalse(self.of(make_app(AI_APP), {"x": "1.0-1"})[0].startswith("~/"))


if __name__ == "__main__":
    unittest.main()
