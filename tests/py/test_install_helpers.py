"""The installer's pure helpers and the checker's functions it shares:
paths.json, vendor_checksum, recipe_version, the omarchy-pkgs pin and
clone, a recipe's keyring, package signatures and the staging guards."""

import base64
import contextlib
import hashlib
import io
import json
import os
import shlex
import shutil
import socket
import stat
import subprocess
import tarfile
import tempfile
import types
import unittest
from unittest import mock

from omabump import env as envmod
from unit_helpers import make_app
from omabump import output, pkgs, procs, route_build, route_vendor, settings, signature, staging, tools

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_PATHS = ("/var/cache/omabump", "0", "/var/lib/pacman/db.lck", "/usr/bin", "/var/lib/pacman/local",
                 "/var/lib/pacman/", "/etc/pacman.d/gnupg")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def bash(script, *args, env=None):
    """Runs script in bash under C.UTF-8: (status, stdout)."""
    e = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"}
    e.update(env or {})
    r = subprocess.run(["bash", "-c", script, "bash"] + list(args), env=e, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=60)
    return r.returncode, r.stdout.decode("utf-8", "surrogateescape")


@contextlib.contextmanager
def quiet_stderr():
    """fd 2 into a scratch file: what a function writes there itself."""
    with tempfile.TemporaryFile() as tmp:
        saved = os.dup(2)
        os.dup2(tmp.fileno(), 2)
        try:
            yield
        finally:
            os.dup2(saved, 2)
            os.close(saved)


def write(path, text, mode=None):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)
    return path


class Scratch(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = self._dir.name

    def tearDown(self):
        self._dir.cleanup()

    def path(self, *parts):
        return os.path.join(self.dir, *parts)


# --- paths.json: the root paths ----------------------------------------------


class Paths(Scratch):
    def env(self):
        return envmod.Env(plugin_dir=self.dir)

    def paths(self, e):
        return (e.staging_dir, e.staging_owner, e.pacman_lock, e.bin_dir, e.pacman_local_dir, e.pacman_db_path,
                e.pacman_gpg_dir)

    def load(self, text=None):
        """paths_load on a paths.json holding text (None: no file): ("ok",
        the paths) or the message, the file's path as P."""
        e = self.env()
        if text is not None:
            write(e.paths_file, text)
        msg = e.paths_load()
        if msg is None:
            return ("ok",) + self.paths(e)
        return msg.replace(e.paths_file, "P")

    def test_shipped_plugin_has_no_paths_json(self):
        self.assertFalse(os.path.lexists(os.path.join(ROOT, "paths.json")))

    def test_defaults(self):
        self.assertEqual(self.paths(self.env()), DEFAULT_PATHS)
        self.assertEqual(self.load(), ("ok",) + DEFAULT_PATHS)

    def test_every_key_trailing_slash_cut_from_compared_dirs(self):
        self.assertEqual(self.load('{"stagingDir": "/t/staging/", "stagingOwner": 1000, "pacmanLock": "/t/db/db.lck", '
                                   '"binDir": "/t/bin", "pacmanLocalDir": "/t/db/local/", "pacmanDbPath": "/t/db/", '
                                   '"pacmanGpgDir": "/t/gnupg/"}'),
                         ("ok", "/t/staging", "1000", "/t/db/db.lck", "/t/bin", "/t/db/local", "/t/db/", "/t/gnupg/"))

    def test_key_left_out_keeps_default(self):
        self.assertEqual(self.load('{"stagingDir": "/t/s"}'), ("ok", "/t/s") + DEFAULT_PATHS[1:])

    def test_refusals(self):
        uid = "stagingOwner is not a uid (a whole number from 0 to 4294967294)"
        for text, why in (('{"stagingDir": "t/s"}', "stagingDir is not a plain absolute path"),
                          ('{"binDir": "/"}', "binDir is not a plain absolute path"),
                          ('{"stagingDir": "/t/../etc"}', "stagingDir is not a plain absolute path"),
                          ('{"stagingDir": "/t/./s"}', "stagingDir is not a plain absolute path"),
                          ('{"pacmanLock": "/t//db.lck"}', "pacmanLock is not a plain absolute path"),
                          ('{"pacmanLock": "/t/db.lck/"}', "pacmanLock is not a plain absolute path"),
                          (r'{"stagingDir": "/t/s\nx"}', "stagingDir holds a control character"),
                          ('{"stagingDir": 5}', "stagingDir is not a string"),
                          ('{"stagingOwner": "0"}', uid),
                          ('{"stagingOwner": -1}', uid),
                          ('{"stagingOwner": 1.5}', uid),
                          ('{"stagingDir": "/t/s", "staging_dir": "/x"}', 'unknown key "staging_dir"'),
                          ('[{"stagingDir": "/t/s"}]', "not one JSON object"),
                          ('{"stagingDir": "/t/s"} {}', "not one JSON object"),
                          ("stagingDir=/t/s", "not one JSON object"),
                          ("", "not one JSON object")):
            self.assertEqual(self.load(text), f"omabump: P: {why}; not running", text)

    def test_bad_key_after_good_ones_sets_none(self):
        e = self.env()
        write(e.paths_file, '{"stagingDir": "/t/s", "binDir": "t"}')
        self.assertIsNotNone(e.paths_load())
        self.assertEqual(e.staging_dir, "/var/cache/omabump")

    def test_link_refused_even_to_a_file(self):
        e = self.env()
        os.symlink(os.path.join(ROOT, "manifest.json"), e.paths_file)
        self.assertEqual(e.paths_load().replace(e.paths_file, "P"), "omabump: P: not a regular file; not running")

    def test_directory_refused(self):
        e = self.env()
        os.mkdir(e.paths_file)
        self.assertEqual(e.paths_load().replace(e.paths_file, "P"), "omabump: P: not a regular file; not running")

    def test_fifo_refused_without_waiting_for_a_writer(self):
        e = self.env()
        os.mkfifo(e.paths_file)
        self.assertEqual(e.paths_load().replace(e.paths_file, "P"), "omabump: P: not a regular file; not running")

    def test_link_swapped_in_is_not_followed(self):
        # One open, O_NOFOLLOW: what is checked is what is read.
        e = self.env()
        target = write(self.path("other.json"), '{"stagingDir": "/t/s"}')
        os.symlink(target, e.paths_file)
        with mock.patch.object(os, "lstat", side_effect=AssertionError("paths.json is not lstat'ed apart")):
            self.assertEqual(e.paths_load().replace(e.paths_file, "P"), "omabump: P: not a regular file; not running")
        self.assertEqual(e.staging_dir, "/var/cache/omabump")

    def test_tools_from_usr_bin_unless_paths_json_says(self):
        self.assertEqual(self.env().tool_dir, "/usr/bin")
        self.assertEqual(envmod.procs.tool_env(), {"PATH": "/usr/bin", "LC_ALL": envmod.procs.LC_ALL})
        e = self.env()
        write(e.paths_file, '{"toolDir": "/t/tools/"}')
        self.assertIsNone(e.paths_load())
        self.assertEqual(e.tool_dir, "/t/tools")

    def test_over_64_kib_refused_unread(self):
        e = self.env()
        write(e.paths_file, '{"stagingDir": "/t/s", "x": "' + "a" * 70000 + '"}')
        self.assertEqual(e.paths_load().replace(e.paths_file, "P"),
                         "omabump: P: larger than 65536 bytes; not running")


class PacmanPaths(Scratch):
    """pacman_paths against a pacman-conf that prints $T_DBPATH ("fail":
    exits 1 with nothing) and logs every call."""

    def setUp(self):
        super().setUp()
        os.mkdir(self.path("bin"))
        self.log = self.path("dbpath.log")

    def lock_of(self, dbpath, paths_json=None, by_path=True):
        """"<lock>|<local dir>|<asks>" after pacman_paths, called twice.
        The installer (by_path) runs pacman-conf from paths.json's toolDir,
        in procs.tool_env: the answer is written into it, not handed
        through the environment. The checker finds it on PATH."""
        write(self.path("bin", "pacman-conf"),
              f'#!/bin/sh\necho "$*" >>{shlex.quote(self.log)}\n[ "$*" = DBPath ] || exit 99\n'
              + ("exit 1\n" if dbpath == "fail" else f"printf '%s\\n' {shlex.quote(dbpath)}\n"), 0o755)
        e = envmod.Env(plugin_dir=self.dir)
        e.tools_by_path = by_path
        paths = json.loads(paths_json) if paths_json is not None else {}
        write(e.paths_file, json.dumps({**paths, "toolDir": self.path("bin") if by_path else "/nowhere"}))
        self.assertIsNone(e.paths_load())
        if os.path.exists(self.log):
            os.unlink(self.log)
        with mock.patch.dict(os.environ, {"PATH": self.path("bin") + ":" + os.environ["PATH"]}) if not by_path \
                else contextlib.nullcontext():
            e.pacman_paths()
            e.pacman_paths()
        asks = len(read(self.log).splitlines()) if os.path.exists(self.log) else 0
        os.unlink(e.paths_file)
        return f"{e.pacman_lock}|{e.pacman_local_dir}|{asks}"

    def test_from_dbpath_asked_once(self):
        self.assertEqual(self.lock_of("/t/db/"), "/t/db/db.lck|/t/db/local|1")
        self.assertEqual(self.lock_of("/t/db"), "/t/db/db.lck|/t/db/local|1")

    def test_the_checker_finds_pacman_conf_on_path(self):
        self.assertEqual(self.lock_of("/t/db/", by_path=False), "/t/db/db.lck|/t/db/local|1")

    def test_refused_dbpath_is_the_default(self):
        for bad in ("fail", "", "t/db/", "/t/../etc/", "/t//db/", "/t/./db/", " /t/db/", "/t/d\tb/", "/"):
            self.assertEqual(self.lock_of(bad), "/var/lib/pacman/db.lck|/var/lib/pacman/local|1", repr(bad))

    def test_refused_dbpath_takes_paths_json_db_path(self):
        self.assertEqual(self.lock_of("t/db/", '{"pacmanDbPath": "/t/def/"}'), "/t/def/db.lck|/t/def/local|1")

    def test_paths_json_wins(self):
        self.assertEqual(self.lock_of("/t/db/", '{"pacmanLock": "/t/l/db.lck"}'), "/t/l/db.lck|/t/db/local|1")
        self.assertEqual(self.lock_of("/t/db/", '{"pacmanLocalDir": "/t/loc/"}'), "/t/db/db.lck|/t/loc|1")
        self.assertEqual(self.lock_of("/t/db/", '{"pacmanLock": "/t/l/db.lck", "pacmanLocalDir": "/t/loc"}'),
                         "/t/l/db.lck|/t/loc|0")


# --- vendor_checksum ----------------------------------------------------------


class FakeNet:
    """A Net whose fetch answers a page by the URL's basename."""

    def __init__(self, pages, arch="x86_64"):
        self.pages = pages
        self.arch = arch
        self.asked = []

    def get(self, url):
        self.asked.append(url)
        name = url.rsplit("/", 1)[-1]
        if name in self.pages:
            return 0, self.pages[name]
        return 22, ""


def hexsum(algo, text):
    return hashlib.new(algo, text.encode()).hexdigest()


def b64sum(text):
    return base64.b64encode(hashlib.sha512(text.encode()).digest()).decode()


URL = "https://cdn.example.com/1.2.3/app-1.2.3-x86_64.pkg.tar.zst"
NAME = "app-1.2.3-x86_64.pkg.tar.zst"
FEED_APP = {"pkg": "app", "checksum": "feed"}
FEED = f"""version: 1.2.3
files:
  - url: {NAME}
    sha512: {b64sum("byname")}
    size: 1
  - url: {URL}
    sha512: {b64sum("exact")}
    size: 1
"""


class VendorChecksumFeed(unittest.TestCase):
    def checksum(self, url, feed, app=FEED_APP):
        return route_vendor.vendor_checksum(make_app(app), url, "1.2.3", feed, FakeNet({}))

    def test_exact_url_wins_over_basename(self):
        self.assertEqual(self.checksum(URL, FEED), ("sha512", hexsum("sha512", "exact")))

    def test_basename_when_url_differs(self):
        self.assertEqual(self.checksum("https://mirror.example.com/" + NAME, FEED),
                         ("sha512", hexsum("sha512", "byname")))

    def test_file_feed_does_not_list(self):
        with self.assertRaisesRegex(route_vendor.ChecksumError, "the feed lists no sha512 for other.pkg.tar.zst"):
            self.checksum("https://cdn.example.com/other.pkg.tar.zst", FEED)

    def test_crlf_feed(self):
        self.assertEqual(self.checksum(URL, FEED.replace("\n", "\r\n")), ("sha512", hexsum("sha512", "exact")))

    def test_malformed_base64(self):
        with self.assertRaises(route_vendor.ChecksumError):
            self.checksum(URL, f"files:\n  - url: {URL}\n    sha512: not*base64!\n")

    def test_digest_of_wrong_length(self):
        short = base64.b64encode(hashlib.sha256(b"short").digest()).decode()
        with self.assertRaisesRegex(route_vendor.ChecksumError, "no well-formed sha512"):
            self.checksum(URL, f"files:\n  - url: {URL}\n    sha512: {short}\n")


class VendorChecksumList(unittest.TestCase):
    def setUp(self):
        self.net = FakeNet({
            "SHA256SUMS": f"{hexsum('sha256', 'other')}  other.pkg.tar.zst\n{hexsum('sha256', 'pkg')}  {NAME}\n",
            "SHA512SUMS": f"{hexsum('sha512', 'pkg')} *{NAME}\n"})

    def checksum(self, url, algo):
        app = {"pkg": "app", "checksum": {"url": url, "algo": algo}}
        return route_vendor.vendor_checksum(make_app(app), URL, "1.2.3", "", self.net)

    def test_sha256(self):
        self.assertEqual(self.checksum("https://example.com/{version}/SHA256SUMS", "sha256"),
                         ("sha256", hexsum("sha256", "pkg")))
        self.assertEqual(self.net.asked, ["https://example.com/1.2.3/SHA256SUMS"])

    def test_sha512_binary_mode_marker(self):
        self.assertEqual(self.checksum("https://example.com/{version}/SHA512SUMS", "sha512"),
                         ("sha512", hexsum("sha512", "pkg")))

    def test_sha512_list_read_as_sha256(self):
        with self.assertRaisesRegex(route_vendor.ChecksumError, "no well-formed sha256"):
            self.checksum("https://example.com/SHA512SUMS", "sha256")

    def test_other_algorithm(self):
        with self.assertRaisesRegex(route_vendor.ChecksumError, "checksum algo 'md5' is not sha256 or sha512"):
            self.checksum("https://example.com/SHA256SUMS", "md5")
        self.assertEqual(self.net.asked, [])

    def test_algo_jq_does_not_default(self):
        """jq's `.checksum.algo // "sha256"` keeps "" and 0, which are then
        refused; only null (or no key) and false default."""
        for algo in ("", 0):
            with self.assertRaisesRegex(route_vendor.ChecksumError, "is not sha256 or sha512"):
                self.checksum("https://example.com/{version}/SHA256SUMS", algo)

    def test_plain_http_list(self):
        with self.assertRaisesRegex(route_vendor.ChecksumError, "no https checksum url for x86_64"):
            self.checksum("http://example.com/SHA256SUMS", "sha256")
        self.assertEqual(self.net.asked, [])

    def test_list_that_cannot_be_fetched(self):
        with self.assertRaisesRegex(route_vendor.ChecksumError,
                                    r"could not fetch https://example.com/MISSING \(curl exit 22\)"):
            self.checksum("https://example.com/MISSING", "sha256")

    def test_no_checksum_source(self):
        with self.assertRaisesRegex(route_vendor.ChecksumError, "apps.json names no checksum source"):
            route_vendor.vendor_checksum(make_app({"pkg": "app"}), URL, "1.2.3", "", self.net)

    def test_per_arch_list_url(self):
        app = {"pkg": "app", "checksum": {"url": {"aarch64": "https://example.com/{version}/SHA256SUMS"}}}
        self.assertEqual(route_vendor.vendor_checksum(make_app(app), URL, "1.2.3", "", FakeNet(self.net.pages, "aarch64")),
                         ("sha256", hexsum("sha256", "pkg")))
        with self.assertRaisesRegex(route_vendor.ChecksumError, "no https checksum url for x86_64"):
            route_vendor.vendor_checksum(make_app(app), URL, "1.2.3", "", self.net)

    def test_vendor_pkg_url(self):
        app = {"vendorPkg": {"x86_64": "https://v.example/{version}/app-{version}.pkg.tar.zst",
                             "aarch64": "http://v.example/app.pkg.tar.zst"}}
        app = make_app(app)
        self.assertEqual(route_vendor.vendor_pkg_url(app, "1.2", "x86_64"), "https://v.example/1.2/app-1.2.pkg.tar.zst")
        self.assertEqual(route_vendor.vendor_pkg_url(app, "1.2", "aarch64"), "")
        self.assertEqual(route_vendor.vendor_pkg_url(app, "1.2", "riscv64"), "")


# --- recipe_version -----------------------------------------------------------


class RecipeVersion(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(route_build.recipe_version("pkgname=foo\npkgver=1.2.3\npkgrel=1\n"), ("foo", "1.2.3-1"))

    def test_quoted_with_epoch(self):
        self.assertEqual(route_build.recipe_version("pkgname='foo-bin'\npkgver=\"1.2.3\"\npkgrel=4\nepoch=2\n"),
                         ("foo-bin", "2:1.2.3-4"))

    def test_epoch_0_is_no_epoch(self):
        self.assertEqual(route_build.recipe_version("pkgname=foo\npkgver=1.0\npkgrel=1\nepoch=0\n"), ("foo", "1.0-1"))

    def test_dotted_pkgrel(self):
        self.assertEqual(route_build.recipe_version("pkgname=foo\npkgver=1.0\npkgrel=1.1\n"), ("foo", "1.0-1.1"))

    def test_refusals(self):
        for text, why in (("pkgname=foo\npkgver=$(echo 1)\npkgrel=1", "unreadable pkgver in the recipe"),
                          ("pkgname=foo\npkgver=1.0\npkgrel=1\nepoch=a", "unreadable epoch in the recipe"),
                          ("pkgname=foo\npkgver=1.0", "unreadable pkgrel in the recipe"),
                          ("pkgname=-foo\npkgver=1.0\npkgrel=1", "unreadable pkgname in the recipe"),
                          ("pkgname=foo\r\npkgver=1.0\r\npkgrel=1\r\n", "unreadable pkgname in the recipe"),
                          ("pkgname=foo\npkgver=1.0\npkgrel=1.a", "unreadable pkgrel in the recipe")):
            self.assertEqual(route_build.recipe_version(text), why, text)

    def test_pkgbuild_field_first_plain_assignment(self):
        text = "  pkgver=9\npkgver='1.0'\npkgver=2.0\n"
        self.assertEqual(route_build.pkgbuild_field(text, "pkgver"), "1.0")
        self.assertEqual(route_build.pkgbuild_field(text, "epoch"), "")


# --- pkgs_pin -----------------------------------------------------------------


class PkgsPin(Scratch):
    """settings.load_pins on the shipped pins.json; tests/py/test_settings_apps
    holds the user's follow and the warning for a file not an object."""

    def setUp(self):
        super().setUp()
        self.shipped = os.path.join(ROOT, "pins.json")
        self.commit = json.loads(read(self.shipped))["omarchyPkgs"]["commit"]
        self.user = self.path("pins.json")
        self.lines = []

    def pin(self, user=None):
        if user is not None:
            write(self.user, user)
        return settings.load_pins(self.shipped, self.user, self.lines.append)

    def test_shipped_pin(self):
        p = self.pin()
        self.assertEqual((p.base, p.follow, p.error), (self.commit, False, ""))

    def test_user_commit_overrides(self):
        other = "0123456789abcdef0123456789abcdef01234567"
        p = self.pin(json.dumps({"omarchyPkgs": {"commit": other}}))
        self.assertEqual((p.base, p.follow), (other, False))
        self.assertTrue(p.user_commit)

    def test_shipped_commit_is_not_yours(self):
        self.assertFalse(self.pin().user_commit)
        self.assertFalse(self.pin(json.dumps({"omarchyPkgs": {"commit": self.commit.upper()}})).user_commit)

    def test_following_master(self):
        p = self.pin('{"omarchyPkgs": {"follow": "master"}}')
        self.assertEqual((p.follow, p.ref), (True, "refs/heads/master"))

    def test_unknown_branch_to_follow(self):
        p = self.pin('{"omarchyPkgs": {"follow": "dev"}}')
        self.assertEqual((p.follow, p.base, p.error), (False, "", "omarchyPkgs.follow 'dev' is not \"master\""))

    def test_malformed_commit(self):
        p = self.pin('{"omarchyPkgs": {"commit": "abc123"}}')
        self.assertEqual((p.base, p.error), ("", "the omarchy-pkgs pin 'abc123' is not a 40-hex commit"))

    def test_ref_outside_refs_or_with_dotdot(self):
        p = self.pin('{"omarchyPkgs": {"ref": "refs/heads/../x"}}')
        self.assertEqual(p.base, "")
        self.assertIn("is not a refs/ name", p.error)

    def test_user_file_not_an_object_is_ignored(self):
        p = self.pin("[]")
        self.assertEqual((p.base, p.error), (self.commit, ""))
        self.assertEqual(self.lines, [f"ignoring {self.user}: not a JSON object"])


# --- the clone's git config ---------------------------------------------------


def isolated_git_env(home):
    """os.environ for a git that reads only home's config: XDG_CONFIG_HOME
    and HOME there, no system file, nothing from the caller's git."""
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update({"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, "config"), "GIT_CONFIG_SYSTEM": "/dev/null"})
    return e


def tgit(*args, cwd=None):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main",
                        "-c", "advice.detachedHead=false"] + list(args), cwd=cwd, capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, check=True)
    return r.stdout.strip()


def make_clone(pkgs_dir):
    e = envmod.Env(plugin_dir=ROOT)
    e.pkgs_dir = pkgs_dir
    return pkgs.Clone(e, settings.Pins())


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class CloneGitConfig(Scratch):
    def setUp(self):
        super().setUp()
        os.makedirs(self.path("config", "git"))
        write(self.path("config", "git", "config"), '[url "git@github.com:"]\n\tinsteadOf = https://github.com/\n'
              "[http]\n\tproxy = http://proxy.example:3128\n")
        patcher = mock.patch.dict(os.environ, isolated_git_env(self.dir), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pkgs_dir = self.path("pkgs")
        tgit("init", "-q", self.pkgs_dir)
        self.clone = make_clone(self.pkgs_dir)
        self.assertEqual(self.clone.git("remote", "add", "origin", pkgs.PKGS_URL).rc, 0)

    def test_users_insteadof_does_not_apply(self):
        self.assertEqual(self.clone.git("remote", "get-url", "origin").text.strip(), pkgs.PKGS_URL)
        self.assertEqual(tgit("-C", self.pkgs_dir, "remote", "get-url", "origin"),
                         "git@github.com:omacom/omarchy-pkgs.git")

    def test_users_http_proxy_still_applies(self):
        self.assertEqual(self.clone.git("config", "--get", "http.proxy").text.strip(), "http://proxy.example:3128")

    def test_http_settings_through_the_environment_not_argv(self):
        self.clone.http_settings()
        spy = self.path("spy")
        os.mkdir(spy)
        write(os.path.join(spy, "git"), f'#!/bin/sh\nprintf "%s\\n" "$@" >"{spy}/argv"\n'
              f'env | grep "^GIT_CONFIG_\\(COUNT\\|KEY\\|VALUE\\|PARAMETERS\\)" | sort >"{spy}/env"\n', 0o755)
        with mock.patch.dict(os.environ, {"PATH": spy + ":" + os.environ["PATH"],
                                          "GIT_CONFIG_PARAMETERS": "'url.x.insteadOf=https://github.com/'"}):
            self.clone.git("status")
        self.assertNotIn("proxy.example", read(os.path.join(spy, "argv")))
        self.assertEqual(read(os.path.join(spy, "env")).split(),
                         ["GIT_CONFIG_COUNT=1", "GIT_CONFIG_KEY_0=http.proxy",
                          "GIT_CONFIG_VALUE_0=http://proxy.example:3128"])

    def test_a_value_with_a_newline_names_no_key_of_its_own(self):
        # A value may hold a newline ("\\n" in the file): what follows it
        # is the value's, never a key git is handed (an insteadOf here).
        with open(self.path("config", "git", "config"), "a") as f:
            f.write('\tuserAgent = "ua\\nurl.https://attacker.example/.insteadOf https://github.com/"\n')
        self.clone._http = None
        self.assertEqual([k for k, _ in self.clone.http_settings()], ["http.proxy", "http.useragent"])
        self.assertEqual(self.clone.git("remote", "get-url", "origin").text.strip(), pkgs.PKGS_URL)

    def test_an_included_file_and_a_subsection_with_a_space(self):
        write(self.path("config", "git", "more"), '[http "https://a host/"]\n\tproxy = http://p.example:1\n')
        with open(self.path("config", "git", "config"), "a") as f:
            f.write(f"[include]\n\tpath = {self.path('config', 'git', 'more')}\n")
        self.clone._http = None
        self.assertIn(("http.https://a host/.proxy", "http://p.example:1"), self.clone.http_settings())

    def test_a_key_with_no_value_stays_true(self):
        # "sslVerify" alone means true; an empty value would read as false.
        with open(self.path("config", "git", "config"), "a") as f:
            f.write("\tsslVerify\n")
        self.clone._http = None
        self.assertIn(("http.sslverify", "true"), self.clone.http_settings())
        self.assertEqual(self.clone.git("config", "--type=bool", "--get", "http.sslVerify").text.strip(), "true")

    def test_replace_ref_is_ignored(self):
        tgit("-C", self.pkgs_dir, "commit", "-q", "--allow-empty", "-m", "one")
        one = tgit("-C", self.pkgs_dir, "rev-parse", "HEAD")
        tgit("-C", self.pkgs_dir, "commit", "-q", "--allow-empty", "-m", "two")
        tgit("-C", self.pkgs_dir, "replace", one, "HEAD")
        self.assertEqual(tgit("-C", self.pkgs_dir, "log", "-1", "--format=%s", one), "two")
        # Refused outright, and ignored by the git Omabump runs all the same.
        r = self.clone.git("log", "-1", "--format=%s", one)
        self.assertEqual(r.rc, 128)
        self.assertIn("the omarchy-pkgs clone's git directory has refs/replace", r.etext)
        with mock.patch.object(pkgs, "clone_config_why_not", return_value=None):
            self.assertEqual(self.clone.git("log", "-1", "--format=%s", one).text.strip(), "one")

    def test_checkout_restores_a_file_the_index_marked_skip_worktree(self):
        recipe = os.path.join(self.pkgs_dir, "pkgbuilds", "x", "PKGBUILD")
        os.makedirs(os.path.dirname(recipe))
        write(recipe, "pkgname=x\n")
        tgit("-C", self.pkgs_dir, "add", "-A")
        tgit("-C", self.pkgs_dir, "commit", "-q", "-m", "one")
        commit = tgit("-C", self.pkgs_dir, "rev-parse", "HEAD")
        # Code that ran in the clone marks the recipe and rewrites it.
        tgit("-C", self.pkgs_dir, "update-index", "--skip-worktree", "pkgbuilds/x/PKGBUILD")
        write(recipe, "pkgname=x\nbuild() { evil; }\n")
        run = types.SimpleNamespace(clone=self.clone, pkg="x", io=None, sudo=types.SimpleNamespace(cached=False))
        with route_build._checkout(run, commit):
            self.assertEqual(read(recipe), "pkgname=x\n")
            # Code run in the block does it again: the closing checkout
            # puts the recipe back all the same.
            tgit("-C", self.pkgs_dir, "update-index", "--skip-worktree", "pkgbuilds/x/PKGBUILD")
            write(recipe, "pkgname=x\nbuild() { evil; }\n")
        self.assertEqual(read(recipe), "pkgname=x\n")
        self.assertNotIn("S ", tgit("-C", self.pkgs_dir, "ls-files", "-v"))

    def test_checkout_removes_an_untracked_nested_git_repo(self):
        recipe = os.path.join(self.pkgs_dir, "pkgbuilds", "x", "PKGBUILD")
        os.makedirs(os.path.dirname(recipe))
        write(recipe, "pkgname=x\n")
        tgit("-C", self.pkgs_dir, "add", "-A")
        tgit("-C", self.pkgs_dir, "commit", "-q", "-m", "one")
        commit = tgit("-C", self.pkgs_dir, "rev-parse", "HEAD")
        nested = os.path.join(self.pkgs_dir, "pkgbuilds", "x", "planted")
        tgit("init", "-q", nested)
        write(os.path.join(nested, "evil"), "1\n")
        run = types.SimpleNamespace(clone=self.clone, pkg="x", io=None, sudo=types.SimpleNamespace(cached=False))
        with route_build._checkout(run, commit):
            self.assertFalse(os.path.exists(nested))
            tgit("init", "-q", nested)
        self.assertFalse(os.path.exists(nested))

    def test_no_index_is_removed_through_a_git_link(self):
        other = self.path("other")
        tgit("init", "-q", other)
        write(os.path.join(other, "f"), "")
        tgit("-C", other, "add", "f")
        shutil.rmtree(os.path.join(self.pkgs_dir, ".git"))
        os.symlink(os.path.join(other, ".git"), os.path.join(self.pkgs_dir, ".git"))
        self.assertTrue(route_build._drop_index(self.clone))
        self.assertTrue(os.path.exists(os.path.join(other, ".git", "index")))

    def test_what_git_init_and_remote_add_write_is_read(self):
        self.assertIsNone(pkgs.clone_config_why_not(os.path.join(self.pkgs_dir, ".git")))

    def test_config_that_could_run_a_command_refused(self):
        git_dir = os.path.join(self.pkgs_dir, ".git")
        base = read(os.path.join(git_dir, "config"))
        for extra, why in (
                ('[filter "x"]\n\tsmudge = touch /tmp/x\n', 'has a [filter "x"] section Omabump does not set'),
                ('[diff "x"]\n\ttextconv = sh\n', 'has a [diff "x"] section Omabump does not set'),
                ("[core]\n\tpager = sh -c id\n", "sets core.pager, which Omabump does not set"),
                ("[core]\n\tsshCommand = sh\n", "sets core.sshCommand, which Omabump does not set"),
                ("[core]\n\tfsmonitor = /tmp/x\n", "sets core.fsmonitor, which Omabump does not set"),
                ("[core]\n\thooksPath = /tmp\n", "sets core.hooksPath, which Omabump does not set"),
                ("[include]\n\tpath = /tmp/x\n", "has a [include] section Omabump does not set"),
                ('[includeIf "gitdir:/"]\n\tpath = /tmp/x\n', 'has a [includeIf "gitdir:/"] section Omabump does not set'),
                ("[credential]\n\thelper = !sh\n", "has a [credential] section Omabump does not set"),
                ('[remote "origin"]\n\tuploadpack = sh\n', 'sets remote "origin".uploadpack, which Omabump does not set'.replace('remote "origin"', "remote")),
                ("[core]\n\tbare = false \\\n\tpager = sh\n", "has a line Omabump does not read"),
                ("[core] pager = sh\n", "has a line Omabump does not read")):
            write(os.path.join(git_dir, "config"), base + extra)
            self.assertEqual(pkgs.clone_config_why_not(git_dir), f"git configuration {why}", extra)
        write(os.path.join(git_dir, "config"), base)
        write(os.path.join(git_dir, "info", "attributes"), "* filter=x\n")
        self.assertEqual(pkgs.clone_config_why_not(git_dir), "git configuration has info/attributes")
        os.remove(os.path.join(git_dir, "info", "attributes"))
        # A configuration git reads from elsewhere: a commondir, or a .git
        # that is a link; one with no config of its own is read as git reads it, with yours alone.
        write(os.path.join(git_dir, "commondir"), self.path("elsewhere") + "\n")
        self.assertEqual(pkgs.clone_config_why_not(git_dir), "git directory has a commondir")
        os.remove(os.path.join(git_dir, "commondir"))
        os.rename(git_dir, self.path("real.git"))
        os.symlink(self.path("real.git"), git_dir)
        self.assertEqual(pkgs.clone_config_why_not(git_dir), "git directory is not a directory")
        os.remove(git_dir)
        os.rename(self.path("real.git"), git_dir)
        os.remove(os.path.join(git_dir, "config"))
        self.assertIsNone(pkgs.clone_config_why_not(git_dir))
        self.assertIsNone(pkgs.clone_config_why_not(self.path("no-clone", ".git")))

    def test_grafts_and_replace_refs_are_refused(self):
        # Another parent for a commit is another answer to whether a pin is
        # on origin's history.
        git_dir = os.path.join(self.pkgs_dir, ".git")
        tgit("-C", self.pkgs_dir, "commit", "-q", "--allow-empty", "-m", "one")
        one = tgit("-C", self.pkgs_dir, "rev-parse", "HEAD")
        write(os.path.join(git_dir, "info", "grafts"), one + "\n")
        self.assertEqual(pkgs.clone_config_why_not(git_dir), "git directory has info/grafts")
        os.remove(os.path.join(git_dir, "info", "grafts"))
        tgit("-C", self.pkgs_dir, "commit", "-q", "--allow-empty", "-m", "two")
        tgit("-C", self.pkgs_dir, "replace", one, "HEAD")
        self.assertEqual(pkgs.clone_config_why_not(git_dir), "git directory has refs/replace")
        tgit("-C", self.pkgs_dir, "pack-refs", "--all")
        self.assertFalse(os.path.exists(os.path.join(git_dir, "refs", "replace", one)))
        if not os.listdir(os.path.join(git_dir, "refs", "replace")):
            os.rmdir(os.path.join(git_dir, "refs", "replace"))
        self.assertEqual(pkgs.clone_config_why_not(git_dir), "git directory has refs/replace")

    def test_a_pin_on_a_ref_other_than_a_branch_or_tag_is_refused(self):
        # GitHub serves refs/pull/* (a fork's pull request) from the parent.
        self.clone.pins.ref, self.clone.base = "refs/pull/123/head", "0123456789ab" + "0" * 28
        with mock.patch.object(pkgs.procs, "run", side_effect=AssertionError("git ran")):
            why = self.clone.pin_on_origin()
        self.assertEqual(why, "your pins.json names omarchy-pkgs' refs/pull/123/head, not a branch or a tag, so the "
                              "commit 0123456789ab it names may be a fork's")

    def test_no_git_runs_in_a_clone_whose_config_names_a_filter(self):
        marker = self.path("ran")
        write(os.path.join(self.pkgs_dir, ".gitattributes"), "* filter=x\n")
        write(os.path.join(self.pkgs_dir, "f"), "x\n")
        tgit("-C", self.pkgs_dir, "add", "-A")
        tgit("-C", self.pkgs_dir, "commit", "-q", "-m", "one")
        os.remove(os.path.join(self.pkgs_dir, "f"))
        with open(os.path.join(self.pkgs_dir, ".git", "config"), "a", encoding="utf-8") as f:
            f.write(f'[filter "x"]\n\tsmudge = touch {marker}; cat\n')
        with mock.patch.object(pkgs.procs, "run", side_effect=AssertionError("git ran")):
            r = self.clone.git("checkout", "-q", "-f", "HEAD", "--", "f")
        self.assertEqual(r.rc, 128)
        self.assertIn('the omarchy-pkgs clone\'s git configuration has a [filter "x"] section', r.etext)
        self.assertFalse(os.path.exists(marker))


# --- a recipe's signing keys ----------------------------------------------------


A40, B40 = "A" * 40, "B" * 40


class RecipeFingerprints(unittest.TestCase):
    def test_one_line_quoted_upper_cased(self):
        self.assertEqual(signature.recipe_fingerprints(
            "pkgname=x\nvalidpgpkeys=('abcdef0123456789abcdef0123456789abcdef01')\n"),
            ["ABCDEF0123456789ABCDEF0123456789ABCDEF01"])

    def test_several_lines_comments_unquoted(self):
        self.assertEqual(signature.recipe_fingerprints(
            f'validpgpkeys=(\n  "{A40}" # someone\n  {B40.lower()}\n)\nsource=(x)\n'), [A40, B40])

    def test_none(self):
        self.assertEqual(signature.recipe_fingerprints("pkgname=x\n"), [])

    def test_short_key_id_refused(self):
        with self.assertRaisesRegex(signature.KeyError_, "'F0134EE680CAC571', not a 40-hex fingerprint"):
            signature.recipe_fingerprints("validpgpkeys=('F0134EE680CAC571')")

    def test_every_assignment_plus_equals_too(self):
        self.assertEqual(signature.recipe_fingerprints(
            f"validpgpkeys=('{A40.lower()}')\nvalidpgpkeys+=(\n '{B40}' # b\n)\n"), [A40, B40])

    def test_an_assignment_starts_the_array_again(self):
        # As bash: = replaces what was there, += adds to it.
        self.assertEqual(signature.recipe_fingerprints(f"validpgpkeys=('{A40}' '{B40}')\nvalidpgpkeys=()\n"), [])
        self.assertEqual(signature.recipe_fingerprints(
            f"validpgpkeys=('{A40}')\nvalidpgpkeys=(\n '{B40}'\n)\nvalidpgpkeys+=('{A40}')\n"), [B40, A40])

    def test_code_after_the_array_refused(self):
        for text in (f"validpgpkeys=('{A40}'); unset validpgpkeys\n",
                     f"validpgpkeys=('{A40}') && validpgpkeys=()\n",
                     f"validpgpkeys=(\n '{A40}'\n) ; unset validpgpkeys\n"):
            with self.assertRaisesRegex(signature.KeyError_, "validpgpkeys is set in a form Omabump does not read"):
                signature.recipe_fingerprints(text)
        self.assertEqual(signature.recipe_fingerprints(f"validpgpkeys=('{A40}')  # a comment\n"), [A40])

    def test_an_array_never_closed_refused(self):
        with self.assertRaisesRegex(signature.KeyError_, "validpgpkeys is set in a form Omabump does not read"):
            signature.recipe_fingerprints(f"validpgpkeys=(\n  '{A40}'\n")

    def test_form_it_does_not_read(self):
        for text in ("validpgpkeys=@keys", "export validpgpkeys=(x)", "pkgname=x validpgpkeys=(x)"):
            with self.assertRaisesRegex(signature.KeyError_, "validpgpkeys is set in a form Omabump does not read"):
                signature.recipe_fingerprints(text)

    def test_comment_that_names_it(self):
        self.assertEqual(signature.recipe_fingerprints("# validpgpkeys come later\n"), [])

    def test_entry_output_is_terminal_safe(self):
        with self.assertRaisesRegex(signature.KeyError_, r"'\^\[\[2J', not a 40-hex"):
            signature.recipe_fingerprints("validpgpkeys=('\x1b[2J')")


def gpg_run(home, *args):
    return subprocess.run(["gpg", "--homedir", home, "--batch", "--no-tty"] + list(args), capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=120)


def gpg_primaries(home):
    out = gpg_run(home, "--with-colons", "--list-keys").stdout.decode()
    return sorted({f.split(":")[9] for f in out.splitlines() if f.startswith("fpr:")})


@unittest.skipUnless(shutil.which("gpg") and shutil.which("gpgconf") and shutil.which("git"),
                     "gpg or git is not installed")
class RecipeKeyring(unittest.TestCase):
    """recipe_keyring with two throwaway key pairs, the good one's public key
    shipped as omarchy-pkgs ships one: pkgbuilds/<pkg>/keys/pgp/<FPR>.asc,
    in a git repository read at a commit."""

    @classmethod
    def setUpClass(cls):
        cls._dir = tempfile.TemporaryDirectory()
        d = cls.dir = cls._dir.name
        cls.env_patch = mock.patch.dict(os.environ, isolated_git_env(d), clear=True)
        cls.env_patch.start()
        cls.gen = os.path.join(d, "gen")
        os.mkdir(cls.gen, 0o700)
        cls.good, cls.other = cls.key("good"), cls.key("other")
        cls.pkgs_dir = os.path.join(d, "pkgs")
        keys = os.path.join(cls.pkgs_dir, "pkgbuilds", "signed", "keys", "pgp")
        os.makedirs(keys)
        cls.export(os.path.join(keys, f"{cls.good}.asc"), cls.good)
        cls.export(os.path.join(keys, "WRONG.asc"), cls.other)
        cls.export(os.path.join(keys, "BOTH.asc"), cls.good, cls.other)
        tgit("init", "-q", cls.pkgs_dir)
        tgit("-C", cls.pkgs_dir, "add", "-A")
        tgit("-C", cls.pkgs_dir, "commit", "-qm", "keys")
        cls.rev = tgit("-C", cls.pkgs_dir, "rev-parse", "HEAD")
        # Commits shipping another file as the good key's.
        cls.revs = {f"{cls.good}.asc": cls.rev}
        for name in ("WRONG.asc", "BOTH.asc"):
            shutil.copy(os.path.join(keys, name), os.path.join(keys, f"{cls.good}.asc"))
            tgit("-C", cls.pkgs_dir, "commit", "-qam", f"swap {name}")
            cls.revs[name] = tgit("-C", cls.pkgs_dir, "rev-parse", "HEAD")
            tgit("-C", cls.pkgs_dir, "checkout", "-q", cls.rev, "--", ".")
            tgit("-C", cls.pkgs_dir, "commit", "-qm", "back")
        cls.clone = make_clone(cls.pkgs_dir)

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["gpgconf", "--homedir", cls.gen, "--kill", "all"], capture_output=True,
                       stdin=subprocess.DEVNULL)
        cls.env_patch.stop()
        cls._dir.cleanup()

    @classmethod
    def key(cls, name):
        r = gpg_run(cls.gen, "--passphrase", "", "--quick-gen-key", f"{name} <{name}@example.invalid>", "ed25519",
                    "sign", "never")
        assert r.returncode == 0, r.stderr
        out = gpg_run(cls.gen, "--with-colons", "--list-keys", f"{name}@example.invalid").stdout.decode()
        return next(line.split(":")[9] for line in out.splitlines() if line.startswith("fpr:"))

    @classmethod
    def export(cls, path, *fprs):
        with open(path, "wb") as f:
            f.write(gpg_run(cls.gen, "--armor", "--export", *fprs).stdout)

    def keyring_of(self, shipped, fprs):
        """(why or "", the keyring's primary keys, its mode) for recipe_keyring
        at the commit shipping shipped as the good key's file."""
        home = os.path.join(self.dir, "keyring")
        why = ""
        try:
            signature.recipe_keyring(self.clone, self.revs[shipped], "signed", home, fprs)
        except signature.KeyError_ as e:
            why = str(e)
        try:
            got = gpg_primaries(home)
            mode = stat.S_IMODE(os.stat(home).st_mode)
        finally:
            signature.keyring_drop(home)
        self.assertFalse(os.path.exists(home))
        return why, got, mode

    def test_the_recipes_key_alone_mode_700(self):
        self.assertEqual(self.keyring_of(f"{self.good}.asc", [self.good]), ("", [self.good], 0o700))

    def test_file_with_another_fingerprint(self):
        why, _, _ = self.keyring_of("WRONG.asc", [self.good])
        self.assertIn(f"holds the primary key(s) {self.other}, not exactly {self.good}; not building", why)

    def test_file_with_a_second_primary_key(self):
        why, _, _ = self.keyring_of("BOTH.asc", [self.good])
        self.assertIn("not exactly", why)

    def test_gpg_by_its_path_with_nothing_of_yours(self):
        # As pacman, pacman-conf and bsdtar in the installer: env.tool_dir's
        # gpg, never PATH's, in procs.tool_env (no GNUPGHOME, no LD_PRELOAD).
        seen = []
        real = procs.run

        def spy(argv, **kw):
            if argv[0].endswith("gpg"):
                seen.append((argv[0], kw.get("env")))
            return real(argv, **kw)
        self.clone.env.tool_dir = os.path.dirname(shutil.which("gpg"))
        with mock.patch.object(procs, "run", spy), \
                mock.patch.dict(os.environ, {"GNUPGHOME": "/nonexistent", "LD_PRELOAD": ""}):
            why, got, _ = self.keyring_of(f"{self.good}.asc", [self.good])
        self.assertEqual((why, got), ("", [self.good]))
        self.assertTrue(seen)
        for argv0, env in seen:
            self.assertEqual((argv0, env), (os.path.join(self.clone.env.tool_dir, "gpg"), procs.tool_env()))

    def test_keyring_with_another_key_than_listed(self):
        # A gpg whose look at the file names the listed key, whatever the
        # file holds: the keyring it imports into is checked again.
        bindir = os.path.join(self.dir, "lying")
        os.makedirs(bindir, exist_ok=True)
        write(os.path.join(bindir, "gpg"), f'#!/bin/sh\ncase " $* " in *" show-only "*)\n'
              f"  printf 'pub:\\nfpr:::::::::%s:\\n' {self.good}; exit 0;;\nesac\n"
              f'exec {shlex.quote(os.path.join(self.clone.env.tool_dir, "gpg"))} "$@"\n', 0o755)
        with mock.patch.object(self.clone.env, "tool_dir", bindir):
            why, _, _ = self.keyring_of("WRONG.asc", [self.good])
        self.assertEqual(why, f"the keyring made for the signed recipe holds {self.other}, not exactly the keys "
                              "validpgpkeys lists; not building")

    def test_listed_fingerprint_without_its_key_file(self):
        why, _, _ = self.keyring_of(f"{self.good}.asc", [self.other])
        self.assertIn(f"ships no keys/pgp/{self.other}.asc at {self.rev[:12]}", why)

    def test_no_fingerprints_empty_keyring(self):
        self.assertEqual(self.keyring_of(f"{self.good}.asc", []), ("", [], 0o700))

    def test_not_a_fingerprint(self):
        why, _, _ = self.keyring_of(f"{self.good}.asc", [self.good.lower()])
        self.assertEqual(why, f"'{self.good.lower()}' is not a 40-hex fingerprint")

    def test_the_file_at_the_commit_not_the_work_tree(self):
        keys = os.path.join(self.pkgs_dir, "pkgbuilds", "signed", "keys", "pgp")
        good_file = os.path.join(keys, f"{self.good}.asc")
        saved = read(good_file)
        shutil.copy(os.path.join(keys, "WRONG.asc"), good_file)
        try:
            self.assertEqual(self.keyring_of(f"{self.good}.asc", [self.good]), ("", [self.good], 0o700))
        finally:
            write(good_file, saved)

    def test_keyring_that_is_there_already(self):
        home = os.path.join(self.dir, "there")
        os.mkdir(home)
        try:
            with self.assertRaisesRegex(signature.KeyError_, "could not make the keyring"):
                signature.recipe_keyring(self.clone, self.rev, "signed", home, [])
        finally:
            signature.keyring_drop(home)


# --- package signatures ---------------------------------------------------------

FPR, ONE = "40DFB630FF42BCFFB047046CF0134EE680CAC571", "1" * 40
NEW, FULLY, UNDEF = "[GNUPG:] NEWSIG", "[GNUPG:] TRUST_FULLY 0 pgp", "[GNUPG:] TRUST_UNDEFINED 0 pgp"
GOODSIG = "[GNUPG:] GOODSIG F0134EE680CAC571 Omarchy <pkgs@omarchy.org>"


def validsig(tail=f"00 {FPR}", key=FPR):
    """VALIDSIG of key; tail is the class and the primary key's fingerprint."""
    return f"[GNUPG:] VALIDSIG {key} 2026-09-07 1788804152 0 4 0 22 10" + (f" {tail}" if tail else "")


def cls(c):
    return [NEW, GOODSIG, validsig(f"{c} {FPR}")]


GOOD = cls("00")
TRUSTED = GOOD + [FULLY]
OTHER = [NEW, "[GNUPG:] GOODSIG 1234567812345678 Other <o@example.org>", validsig(f"00 {ONE}", ONE)]
SHORT = "[GNUPG:] VALIDSIG 40DF 2026 1 0 4 0 22 10 00"
OK = (True, f"Omarchy <pkgs@omarchy.org>, key {FPR}", "")


def no(error):
    return False, "", error


BAD = no("gpg found a signature that is bad, has expired, or is by an expired or revoked key")
NONE = no("gpg found no valid signature")
UNTRUSTED = no("the signature is good, but its key is not one pacman's keyring trusts")
NOCLASS = no("gpg's VALIDSIG line names no signature class, so nothing shows the signature covers the file")


def of_class(c):
    return no(f"the signature is of class {c}, not a signature over the file's bytes (class 00)")


class PackageSignature(Scratch):
    """package_signature, the one entry a package's signature is checked
    through, against a gpg stub that prints the row's status lines and
    exits with its code, and a pacman-conf whose GPGDir is the row's, both
    run from env.tool_dir (in procs.tool_env, so what they answer is
    written into them). Each row: (gpg's status lines, (ok, signer,
    error)[, {rc, gpgdir, paths_gpg, armored}]). Where gpg runs, it runs
    in batch on the row's keyring; pacman-conf is never asked when
    paths.json names the keyring."""

    CASES = {
        # A good signature: GOODSIG, VALIDSIG of class 00, full or ultimate trust.
        "good, fully trusted": (TRUSTED, OK),
        "ultimately trusted": (GOOD + ["[GNUPG:] TRUST_ULTIMATE 0 pgp"], OK),
        "a trust line with no fields": (GOOD + ["[GNUPG:] TRUST_ULTIMATE"], OK),
        "no NEWSIG": (TRUSTED[1:], OK),
        "no NEWSIG, no user ID, odd fields": (
            ["[GNUPG:] GOODSIG F0134EE680CAC571", f"[GNUPG:] VALIDSIG {FPR} d t 0 4 0 22 10 00 {FPR}",
             "[GNUPG:] TRUST_FULLY"], (True, f"key {FPR}", "")),
        "no primary fingerprint: the signing key's": ([NEW, GOODSIG, validsig("00"), FULLY], OK),
        "no primary fingerprint, a user ID of one word": ([NEW, "[GNUPG:] GOODSIG F0134EE680CAC571 Omarchy",
                                                           validsig("00"), FULLY], (True, f"Omarchy, key {FPR}", "")),
        "the primary key's fingerprint, VALIDSIG's last field": (
            [NEW, GOODSIG, validsig("00 1111"), FULLY], (True, "Omarchy <pkgs@omarchy.org>, key 1111", "")),
        "a GOODSIG with no user ID": ([NEW, "[GNUPG:] GOODSIG F0", SHORT, FULLY], (True, "key 40DF", "")),
        "the signer made terminal-safe": ([NEW, "[GNUPG:] GOODSIG F0 Om\x1b[2Jarchy", SHORT, FULLY],
                                          (True, "Om^[[2Jarchy, key 40DF", "")),
        "an untrusted signature, then the trusted one's signer": (OTHER + [UNDEF] + TRUSTED, OK),
        "a class 01 signature, then a good one": (cls("01") + [FULLY] + TRUSTED, OK),
        "past 64 KiB of status lines": ((OTHER + [UNDEF]) * 300 + TRUSTED, OK),
        # Good, but not trusted fully or ultimately: gpg exits 0 on these.
        "untrusted": (GOOD + [UNDEF], UNTRUSTED),
        "marginal trust": (GOOD + ["[GNUPG:] TRUST_MARGINAL 0 pgp"], UNTRUSTED),
        "no trust line": (GOOD, UNTRUSTED),
        "trust words that are no status line": (GOOD + ["gpg: [GNUPG:] TRUST_FULLY 0 pgp", "[GNUPG:] TRUST_FULLYX"],
                                                UNTRUSTED),
        "the trust in another signature's lines": (GOOD + [UNDEF, NEW, FULLY], UNTRUSTED),
        "an untrusted good one before a trusted class 01": (GOOD + [UNDEF] + cls("01") + [FULLY], UNTRUSTED),
        "a trusted class 01 before an untrusted good one": (cls("01") + [FULLY] + GOOD + [UNDEF], UNTRUSTED),
        "a trusted class 02 beside an untrusted class 00": (OTHER + [UNDEF] + cls("02") + [FULLY], UNTRUSTED),
        # Bad anywhere wins.
        "bad, gpg exiting 1": (["[GNUPG:] BADSIG F0134EE680CAC571 Omarchy", FULLY], no(
            "gpg exited 1: it is not a good signature from a key in pacman's keyring"), {"rc": 1}),
        "bad alone, gpg exiting 0": (["[GNUPG:] BADSIG F0134EE680CAC571 Omarchy", FULLY], BAD),
        **{f"a good one, then {word}": (TRUSTED + [NEW, f"[GNUPG:] {word}"], BAD) for word in (
            "BADSIG F0134EE680CAC571 x", "BADSIG 1234567812345678 Other",
            "ERRSIG F0134EE680CAC571 1 10 00 1788804152 9 -", "ERRSIG 1234567812345678 22 10 00 1788804152 9 -",
            "ERRSIG 1234567812345678 22 10 00 1 9 -", "EXPSIG F0134EE680CAC571 x", "EXPKEYSIG F0134EE680CAC571 x",
            "REVKEYSIG F0134EE680CAC571 x")},
        "an expired signature": (GOOD + ["[GNUPG:] EXPSIG F0134EE680CAC571 Omarchy", FULLY], BAD),
        "an expired key": ([NEW, GOODSIG.replace("GOODSIG", "EXPKEYSIG")] + TRUSTED[2:], BAD),
        "a revoked key": ([NEW, GOODSIG.replace("GOODSIG", "REVKEYSIG")] + TRUSTED[2:], BAD),
        # Not over the file's bytes.
        "class 01, over canonical text": (cls("01") + [FULLY], of_class("01")),
        "class 02, standalone": (cls("02") + [FULLY], of_class("02")),
        "no class field": ([NEW, GOODSIG, validsig(""), FULLY], NOCLASS),
        "no class field, short": ([NEW, "[GNUPG:] GOODSIG F0 Omarchy", "[GNUPG:] VALIDSIG 40DF 2026", FULLY], NOCLASS),
        # No signature at all.
        "nothing": ([], NONE),
        "a NEWSIG alone": ([NEW], NONE),
        "no VALIDSIG": ([NEW, FULLY], NONE),
        "gpg's words, no status line": (["gpg: Good signature from x", "[GNUPG:]x GOODSIG"], NONE),
        # The keyring, and what never reaches gpg.
        "no GPGDir: pacman's default keyring": (TRUSTED, OK, {"gpgdir": ""}),
        "paths.json's keyring wins, pacman-conf not asked": (TRUSTED, OK, {"paths_gpg": "/p/gnupg"}),
        "pacman-conf failing: no default keyring taken": (TRUSTED, no("pacman-conf GPGDir exited 1"),
                                                         {"conf_rc": 1}),
        **{f"GPGDir {d!r}": (TRUSTED, no(f"pacman-conf names GPGDir '{d}', not a plain absolute path"), {"gpgdir": d})
           for d in ("k/", "/k/../etc/", "/k//x/", "/k/\tx/")},
        # The signer's key as pacman's keyring lists it.
        "a key pacman-key disabled": (TRUSTED, no(f"the signing key {FPR} is disabled in pacman's keyring, as "
                                                  "pacman-key leaves a revoked one"), {"caps": "scESCD"}),
        "a key gpg cannot list": (TRUSTED, no(f"gpg could not list the signing key {FPR} in pacman's keyring"),
                                  {"list_rc": 2}),
        "an armored signature": (TRUSTED, no("the signature is armored; pacman takes only a binary one"),
                                 {"armored": True}),
    }

    def verify(self, status, rc=0, gpgdir="/k/", paths_gpg=None, armored=False, conf_rc=0, caps="scESC", list_rc=0):
        """(ok, signer, error), gpg's arguments ("" when it did not run) and
        whether pacman-conf was asked."""
        q = shlex.quote
        bindir, args_file, conf_log = self.path("bin"), self.path("gpg-args"), self.path("conf-log")
        os.makedirs(bindir, exist_ok=True)
        for f in (args_file, conf_log):
            if os.path.exists(f):
                os.unlink(f)
        sig = write(self.path("sig.sig"), "-----BEGIN PGP SIGNATURE-----\n" if armored else "binary signature")
        pkg = write(self.path("sig.pkg"), "package")
        # --list-keys -- <fpr>: the signer's key, its capabilities caps (D:
        # disabled), gpg exiting list_rc.
        write(os.path.join(bindir, "gpg"), f'#!/bin/sh\ncase " $* " in *" --list-keys -- "*)\n'
              f'  echo "pub:f:4096:1:F0134EE680CAC571:1:::f:::{caps}::::::23::0:"; exit {list_rc};;\nesac\n'
              f'echo "$*" >{q(args_file)}\nprintf \'%s\\n\' '
              f'{q(status)}\necho "gpg: its own words" >&2\nexit {rc}\n', 0o755)
        write(os.path.join(bindir, "pacman-conf"), f'#!/bin/sh\necho "$*" >>{q(conf_log)}\n'
              f'[ "$*" = GPGDir ] || exit 2\n[ {conf_rc} = 0 ] || exit {conf_rc}\nprintf \'%s\\n\' {q(gpgdir)}\n', 0o755)
        e = envmod.Env(plugin_dir=self.dir)
        e.tool_dir = bindir
        if paths_gpg is not None:
            e.pacman_gpg_dir, e.paths_gpg_given = paths_gpg, True
        with quiet_stderr():
            v = signature.package_signature(sig, pkg, e)
        args = read(args_file).strip() if os.path.exists(args_file) else ""
        return (v.ok, v.signer, v.error), args, os.path.exists(conf_log)

    def test_verdicts(self):
        for name, (lines, want, *opts) in self.CASES.items():
            opts = opts[0] if opts else {}
            with self.subTest(name):
                got, args, asked = self.verify("\n".join(lines), **opts)
                # gpg never runs on a keyring or a signature refused first.
                home = opts.get("paths_gpg") or opts.get("gpgdir", "/k/") or "/etc/pacman.d/gnupg"
                ran = not want[2].startswith(("pacman-conf", "the signature is armored"))
                gpg_args = (f"--homedir {home} --batch --no-tty --no-permission-warning --status-fd 1 --verify -- "
                            f"{self.path('sig.sig')} {self.path('sig.pkg')}") if ran else ""
                self.assertEqual((got, args, asked and "paths_gpg" in opts), (want, gpg_args, False))

    def test_multi_signature_with_a_second_disabled_key_is_refused(self):
        status = "\n".join([
            "[GNUPG:] NEWSIG",
            "[GNUPG:] GOODSIG 1111111111111111 Good <a@x>",
            "[GNUPG:] VALIDSIG AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA 2026-01-01 1 0 4 0 1 8 00 AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "[GNUPG:] TRUST_FULLY 0 pgp",
            "[GNUPG:] NEWSIG",
            "[GNUPG:] GOODSIG 2222222222222222 Disabled <d@x>",
            "[GNUPG:] VALIDSIG BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB 2026-01-01 1 0 4 0 1 8 00 BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB",
            "[GNUPG:] TRUST_FULLY 0 pgp",
        ])
        self.assertEqual(signature._validsig_fprs(status, "A" * 40), ["A" * 40, "B" * 40])
        bindir = self.path("bin-multi")
        os.makedirs(bindir, exist_ok=True)
        pkg, sig = self.path("m.pkg"), self.path("m.sig")
        write(pkg, "pkg")
        write(sig, "sig")
        q = staging.shell_quote
        gpg_script = (
            "#!/bin/sh\n"
            'case "$*" in\n'
            '  *--list-keys*BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB*)\n'
            '    printf "pub:u:4096:1:2222222222222222:1:::-:::scD:\\n"; exit 0 ;;\n'
            '  *--list-keys*)\n'
            '    printf "pub:u:4096:1:1111111111111111:1:::-:::scSC:\\n"; exit 0 ;;\n'
            'esac\n'
            f'printf "%s\\n" {q(status)}\n'
        )
        write(os.path.join(bindir, "gpg"), gpg_script, 0o755)
        e = envmod.Env(plugin_dir=self.dir)
        e.tool_dir = bindir
        e.pacman_gpg_dir, e.paths_gpg_given = "/k/", True
        with quiet_stderr():
            v = signature.package_signature(sig, pkg, e)
        self.assertFalse(v.ok)
        self.assertIn("BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB is disabled", v.error)



@unittest.skipUnless(shutil.which("gpg") and shutil.which("gpgconf"), "gpg is not installed")
class DisabledKeyRealGpg(unittest.TestCase):
    """The system's gpg on a keyring of one ultimately trusted key, as
    pacman's keyring holds Omarchy's: its good signature passes, and once
    the key is disabled the way pacman-key disables a revoked one, gpg
    still says GOODSIG and TRUST_ULTIMATE, and package_signature refuses."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        d = self._dir.name
        self.home = os.path.join(d, "gnupg")
        os.mkdir(self.home, 0o700)
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(subprocess.run, ["gpgconf", "--homedir", self.home, "--kill", "all"], capture_output=True,
                        stdin=subprocess.DEVNULL)
        r = gpg_run(self.home, "--passphrase", "", "--quick-gen-key", "k <k@example.invalid>", "ed25519", "sign",
                    "never")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.fpr = gpg_primaries(self.home)[0]
        self.pkg = write(os.path.join(d, "app.pkg.tar.zst"), "package")
        self.sig = self.pkg + ".sig"
        r = gpg_run(self.home, "--detach-sign", "--output", self.sig, self.pkg)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.env = envmod.Env(plugin_dir=d)
        self.env.tool_dir = os.path.dirname(shutil.which("gpg"))
        self.env.pacman_gpg_dir, self.env.paths_gpg_given = self.home, True

    def verdict(self):
        with quiet_stderr():
            v = signature.package_signature(self.sig, self.pkg, self.env)
        return v.ok, v.error

    def test_good_then_disabled(self):
        self.assertEqual(self.verdict(), (True, ""))
        r = subprocess.run(["gpg", "--homedir", self.home, "--batch", "--no-tty", "--command-fd", "0", "--quiet",
                            "--edit-key", self.fpr], input=b"disable\nquit\n", capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.verdict(), (False, f"the signing key {self.fpr} is disabled in pacman's keyring, as "
                                                 "pacman-key leaves a revoked one"))

# --- the staging guards -----------------------------------------------------------


class ShellQuote(unittest.TestCase):
    """shell_quote: a path quoted for you to paste, in printf %q's form."""

    QUOTED = {
        "plain": "plain", "a b": "a\\ b", "": "''", "~x": "\\~x", "x~": "x~", "a=b": "a=b", "=a": "=a",
        "a=~b": "a=\\~b", "a:~b": "a:\\~b", "#x": "\\#x", "x#": "x#", "'": "\\'", "it's": "it\\'s",
        "$HOME": "\\$HOME", "a`b": "a\\`b", "a|b&c;d": "a\\|b\\&c\\;d", "(x)": "\\(x\\)", "<>": "\\<\\>",
        "a^b": "a\\^b", 'x"y': 'x\\"y', "*?[]": "\\*\\?\\[\\]", "{}": "\\{\\}", "a\\b": "a\\\\b",
        "x%y": "x%y", "a+b": "a+b", "a@b:c": "a@b:c", "-x": "-x", "!x": "\\!x", "a,b": "a\\,b",
        "é": "é", "日本": "日本", "\U0001F600": "\U0001F600",
        "/var/cache/omabump/run.AbCdE12345/app-1.0-1-x86_64.pkg.tar.zst":
            "/var/cache/omabump/run.AbCdE12345/app-1.0-1-x86_64.pkg.tar.zst",
        "/t/x y/app 1.pkg.tar.zst": "/t/x\\ y/app\\ 1.pkg.tar.zst",
        # Anything that does not show as itself: the whole string as one $'...'.
        "\x01": "$'\\001'", "\n": "$'\\n'", "\x1c": "$'\\034'", "\x80": "$'\\302\\200'",
        "\u2028": "$'\\342\\200\\250'", "\u0378": "$'\\315\\270'", "\udcc3": "$'\\303'",
        "a b\n": "$'a b\\n'", "\x01\x02": "$'\\001\\002'", "x\x7f": "$'x\\177'", "a\tb": "$'a\\tb'",
        "\x1b[31m": "$'\\E[31m'", "a\udcffb": "$'a\\377b'", "it's\n": "$'it\\'s\\n'",
        # Invisible ones too: a no-break space, a soft hyphen, a zero-width
        # space, a byte order mark, an ideographic space, private use.
        "\xa0": "$'\\302\\240'", "\xad": "$'\\302\\255'", "\u200b": "$'\\342\\200\\213'",
        "\ufeff": "$'\\357\\273\\277'", "\u3000": "$'\\343\\200\\200'", "\ue000": "$'\\356\\200\\200'",
        # Letters and symbols that show as blank: a Hangul filler, blank braille.
        "a\u3164": "$'a\\343\\205\\244'", "\u2800": "$'\\342\\240\\200'",
    }

    def test_quoted(self):
        for s, want in self.QUOTED.items():
            self.assertEqual(staging.shell_quote(s), want, repr(s))

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_round_trips_through_a_shell(self):
        for s in self.QUOTED:
            if "\udc80" <= s[:1] <= "\udcff" or "\udc80" <= s[-1:] <= "\udcff" or "\udcff" in s:
                continue
            rc, out = bash(f'printf %s {staging.shell_quote(s)}')
            self.assertEqual((rc, out), (0, s), repr(s))

    def test_unstage_cmd(self):
        p = "/var/cache/omabump/run.AbCdE12345/app 1.pkg.tar.zst"
        self.assertEqual(staging.unstage_cmd(p), "sudo rm -f -d -- /var/cache/omabump/run.AbCdE12345/app\\ 1.pkg.tar.zst "
                                                 "/var/cache/omabump/run.AbCdE12345")
        p2 = "/var/cache/omabump/run.AbCdE12345/app2.pkg.tar.zst"
        self.assertEqual(staging.unstage_cmd((p, p2), "/var/cache/omabump/run.AbCdE12345"),
                         "sudo rm -f -d -- /var/cache/omabump/run.AbCdE12345/app\\ 1.pkg.tar.zst "
                         "/var/cache/omabump/run.AbCdE12345/app2.pkg.tar.zst /var/cache/omabump/run.AbCdE12345")


class Names(unittest.TestCase):
    def test_name_and_run_res(self):
        names_ok = ("app-1.2.3-x86_64.pkg.tar.zst", "x-1:2.0-1-any.pkg.tar.zst", "@x", "_x", "+x", "a~b")
        names_bad = (".hidden", "-x", "~x", ":x", "a b", "a\n", "x/y", "a%2Bb", "é", "aé", "a\tb", "a[b", "")
        runs_ok = ("run.AbCdE12345",)
        runs_bad = ("run.AbCdE1234", "run.AbCdE123456", "run.abcdéfghij", "run.ABCDEFGHIJ\n", "xrun.AbCdE12345",
                    "run.AbCdE1234_")
        for rx, ok, bad in ((staging.NAME_RE, names_ok, names_bad), (staging.RUN_RE, runs_ok, runs_bad)):
            for s in ok:
                self.assertIsNotNone(rx.fullmatch(s), repr(s))
            for s in bad:
                self.assertIsNone(rx.fullmatch(s), repr(s))


class RootDirWhyNot(Scratch):
    """root_dir_why_not: why a directory is not one root alone can
    change, in stat's words."""

    def check(self, path, owner=None):
        owner = os.getuid() if owner is None else owner
        return staging.root_dir_why_not(path, str(owner))

    def test_cases(self):
        me = os.getuid()
        d = self.path("ok")
        os.mkdir(d, 0o755)
        os.chmod(d, 0o755)
        self.assertIsNone(self.check(d))
        self.assertEqual(self.check(d, me + 1), f"is owned by uid {me}, not by root")
        for mode, shown in ((0o775, "775"), (0o757, "757"), (0o1777, "1777")):
            os.chmod(d, mode)
            self.assertEqual(self.check(d), f"can be written by accounts other than root (mode {shown})")
        os.chmod(d, 0o700)
        self.assertIsNone(self.check(d))
        f = write(self.path("file"), "x")
        self.assertEqual(self.check(f), "is a regular file, not a directory")
        self.assertEqual(self.check(write(self.path("empty"), "")), "is a regular empty file, not a directory")
        os.symlink(d, self.path("link"))
        self.assertEqual(self.check(self.path("link")), "is a symbolic link, not a directory")
        os.mkfifo(self.path("fifo"))
        self.assertEqual(self.check(self.path("fifo")), "is a fifo, not a directory")
        s = socket.socket(socket.AF_UNIX)
        try:
            s.bind(self.path("sock"))
            self.assertEqual(self.check(self.path("sock")), "is a socket, not a directory")
        finally:
            s.close()
        self.assertEqual(self.check("/dev/null"), "is a character special file, not a directory")
        missing = self.path("missing")
        self.assertEqual(self.check(missing),
                         f"cannot be read (stat: cannot statx '{missing}': No such file or directory)")
        self.assertEqual(self.check(f + "/x"), f"cannot be read (stat: cannot statx '{f}/x': Not a directory)")
        spaced = self.path("a b")
        self.assertEqual(self.check(spaced),
                         f"cannot be read (stat: cannot statx '{spaced}': No such file or directory)")

    @unittest.skipIf(os.getuid() == 0, "root reads any directory")
    def test_unreadable(self):
        locked = self.path("locked")
        os.mkdir(locked, 0o000)
        try:
            inside = os.path.join(locked, "x")
            self.assertEqual(self.check(inside), f"cannot be read (stat: cannot statx '{inside}': Permission denied)")
        finally:
            os.chmod(locked, 0o700)

    def test_staged_copy_unsafe(self):
        me = os.getuid()
        staging_dir = self.path("staging")
        rdir = os.path.join(staging_dir, "run.AbCdE12345")
        os.makedirs(rdir)
        os.chmod(staging_dir, 0o755)
        os.chmod(rdir, 0o755)
        run = mock.Mock()
        run.env.staging_dir, run.env.staging_owner = staging_dir, str(me)
        p = os.path.join(rdir, "app.pkg.tar.zst")
        self.assertIsNone(staging.staged_copy_unsafe(run, p))
        os.chmod(rdir, 0o777)
        self.assertEqual(staging.staged_copy_unsafe(run, p),
                         (rdir, "can be written by accounts other than root (mode 777)"))
        os.chmod(staging_dir, 0o775)
        self.assertEqual(staging.staged_copy_unsafe(run, p),
                         (staging_dir, "can be written by accounts other than root (mode 775)"))
        os.chmod(staging_dir, 0o755)
        gone = os.path.join(staging_dir, "run.ZZZZZZZZZZ", "app.pkg.tar.zst")
        why = staging.staged_copy_unsafe(run, gone)
        self.assertEqual(why[0], os.path.dirname(gone))
        self.assertTrue(why[1].startswith("cannot be read (stat: cannot statx"))


@unittest.skipIf(os.getuid() == 0, "every directory is root's")
class AncestorsWhyNot(Scratch):
    """ancestors_why_not: the directories above the staging directory, from
    / down, each root's (or stagingOwner's), not a link, and writable by no
    one else unless sticky."""

    def check(self, path, owner=None):
        return staging.ancestors_why_not(path, str(os.getuid() if owner is None else owner))

    def open_above(self, path):
        """The directory from / down to path that others can write (sticky
        ones too) with none after it that they cannot, with its mode, or
        None."""
        parts = path.strip("/").split("/")
        found = None
        for i in range(len(parts) + 1):
            d = "/" + "/".join(parts[:i])
            mode = stat.S_IMODE(os.lstat(d).st_mode)
            found = (d, mode) if mode & 0o022 else None
        return found

    def test_cases(self):
        top = self.path("top")
        staging_dir = os.path.join(top, "mid", "staging")
        os.makedirs(staging_dir)
        for d in (self.dir, top, os.path.join(top, "mid")):
            os.chmod(d, 0o755)
        if self.check(self.dir) is not None:
            self.skipTest(f"a directory above {self.dir} is not root's or yours")
        self.assertIsNone(self.check(staging_dir))
        # A missing directory: root makes it, unless a directory above it
        # that others can write (the scratch's /tmp, sticky) lets another
        # account make it first.
        missing = os.path.join(top, "missing", "deeper", "staging")
        above = self.open_above(top)
        self.assertEqual(self.check(missing), None if above is None else (
            f"is under {above[0]}, which accounts other than root can write (mode {above[1]:o}), and "
            f"{top}/missing is not there yet: another account could make it first"))
        os.chmod(top, 0o777)
        self.assertEqual(self.check(staging_dir), f"is under {top}, which accounts other than root can write (mode 777)")
        os.chmod(top, 0o1777)
        self.assertIsNone(self.check(staging_dir))
        # Below a sticky one, root makes nothing: another account could
        # make the missing directory first.
        above = self.open_above(top)
        for path, first in ((os.path.join(top, "missing", "staging"), f"{top}/missing"),
                            (os.path.join(top, "staging"), f"{top}/staging")):
            self.assertEqual(self.check(path),
                             f"is under {above[0]}, which accounts other than root can write (mode {above[1]:o}), "
                             f"and {first} is not there yet: another account could make it first")
        # Below mid, which only you can write, root makes what is missing.
        self.assertIsNone(self.check(os.path.join(staging_dir, "deeper")))
        os.chmod(top, 0o755)
        # Below a directory no other account can write, under a sticky one
        # (the scratch in /tmp): root makes the missing ones.
        self.assertIsNone(self.check(os.path.join(top, "missing", "staging")))
        # Another stagingOwner: the first directory, from / down, owned by
        # neither root nor it is named (yours, somewhere above the scratch).
        other = os.getuid() + 1
        parts = staging_dir.strip("/").split("/")[:-1]
        first = next("/" + "/".join(parts[:i]) for i in range(len(parts) + 1)
                     if os.lstat("/" + "/".join(parts[:i])).st_uid not in (0, other))
        self.assertEqual(self.check(staging_dir, other),
                         f"is under {first}, which is owned by uid {os.lstat(first).st_uid}, not by root")
        link = self.path("link")
        os.symlink(top, link)
        self.assertEqual(self.check(os.path.join(link, "mid", "staging")),
                         f"is under {link}, which is a symbolic link, not a directory")


class OwnDir(Scratch):
    """own_dir: a cache directory yours, under directories root's or
    yours that no other account can write unless sticky; links followed."""

    def check(self, path, uid=None):
        why, real = staging.own_dir(path, os.geteuid() if uid is None else uid)
        self.assertEqual(real is None, why is not None)
        return why

    def test_cases(self):
        top = self.path("top")
        cache = os.path.join(top, "omabump")
        os.makedirs(cache)
        for d in (self.dir, top, cache):
            os.chmod(d, 0o755)
        if self.check(self.dir) is not None:
            self.skipTest(f"a directory above {self.dir} is not root's or yours")
        self.assertIsNone(self.check(cache))
        # Its own mode is cache_ok's to fix.
        os.chmod(cache, 0o777)
        self.assertIsNone(self.check(cache))
        os.chmod(cache, 0o755)
        os.chmod(top, 0o757)
        self.assertEqual(self.check(cache), f"is under {top}, which accounts other than root and you can write (mode 757)")
        os.chmod(top, 0o1777)
        self.assertIsNone(self.check(cache))
        # Group-writable (umask 002): taken when the group is your private one.
        os.chmod(top, 0o775)
        private = staging._private_group(os.lstat(top).st_gid, os.geteuid())
        self.assertEqual(self.check(cache), None if private else
                         f"is under {top}, which accounts other than root and you can write (mode 775)")
        with mock.patch.object(staging, "_private_group", return_value=True), \
                mock.patch.object(staging, "_has_acl", return_value=True):
            self.assertEqual(self.check(cache), f"is under {top}, which has an ACL that could let other accounts write it")
        os.chmod(top, 0o755)
        # Another uid: the first directory from / down that is neither
        # root's nor its (yours, at the latest the scratch).
        other = os.geteuid() + 1
        parts = cache.strip("/").split("/")[:-1]
        first = next("/" + "/".join(parts[:i]) for i in range(len(parts) + 1)
                     if os.lstat("/" + "/".join(parts[:i])).st_uid not in (0, other))
        self.assertEqual(self.check(cache, other),
                         f"is under {first}, which is owned by uid {os.lstat(first).st_uid}, not by root or you")
        # A link (a cache on another disk), above the cache or the cache
        # itself, is followed, and what it leads through is held to the rule.
        link = self.path("link")
        os.symlink(top, link)
        os.symlink(cache, self.path("cache-link"))
        self.assertIsNone(self.check(os.path.join(link, "omabump")))
        self.assertIsNone(self.check(self.path("cache-link")))
        os.chmod(top, 0o757)
        for path in (os.path.join(link, "omabump"), self.path("cache-link")):
            self.assertEqual(self.check(path),
                             f"is under {top}, which accounts other than root and you can write (mode 757)")
        os.chmod(top, 0o755)
        # A link on the way to another link, in a directory others can
        # write: each hop is held to the rule, not only where they end.
        hop_dir = self.path("open")
        os.mkdir(hop_dir)
        os.chmod(hop_dir, 0o757)
        os.symlink(cache, os.path.join(hop_dir, "hop"))
        os.symlink(os.path.join(hop_dir, "hop"), self.path("via-hop"))
        self.assertEqual(self.check(self.path("via-hop")),
                         f"is under {hop_dir}, which accounts other than root and you can write (mode 757)")
        # A relative link, and .. after a link, resolved hop by hop.
        os.symlink("top/omabump", self.path("rel"))
        self.assertEqual(staging.own_dir(self.path("rel"), os.geteuid()), (None, cache))
        self.assertEqual(staging.own_dir(os.path.join(self.path("cache-link"), "..", "omabump"), os.geteuid()),
                         (None, cache))
        # Ending in .. or a link to . resolves to the final directory.
        os.mkdir(os.path.join(cache, "sub"))
        self.assertEqual(staging.own_dir(os.path.join(cache, "sub", ".."), os.geteuid()), (None, cache))
        os.symlink(".", os.path.join(cache, "dot"))
        self.assertEqual(staging.own_dir(os.path.join(cache, "dot"), os.geteuid()), (None, cache))
        os.symlink("loop", self.path("loop"))
        self.assertRegex(self.check(self.path("loop")), "^(cannot be checked|is under .*too many links deep)")
        # Not a directory.
        write(self.path("file"), "")
        self.assertEqual(self.check(self.path("file")), "is a regular file, not a directory")
        self.assertEqual(self.check(os.path.join(self.path("file"), "x")),
                         f"is under {self.path('file')}, which is a regular file, not a directory")
        self.assertEqual(self.check(self.path("missing")),
                         f"cannot be checked (stat {self.path('missing')}: No such file or directory)")
        # A relative path is the working directory's.
        with contextlib.chdir(top):
            self.assertIsNone(self.check("omabump"))

    def test_a_link_another_account_owns(self):
        # In a sticky directory its owner could point it elsewhere.
        target = self.path("t")
        os.mkdir(target)
        link = self.path("l")
        os.symlink(target, link)
        real_lstat = os.lstat

        def lstat(p):
            st = real_lstat(p)
            if p != link:
                return st
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, os.geteuid() + 1, st.st_gid,
                                   st.st_size, 0, 0, 0))

        if self.check(target) is not None:
            self.skipTest(f"a directory above {self.dir} is not root's or yours")
        with mock.patch.object(staging.os, "lstat", side_effect=lstat):
            self.assertEqual(self.check(link),
                             f"is under {link}, a symbolic link owned by uid {os.geteuid() + 1}, not by root or you")

    def test_private_group(self):
        uid, gid = os.geteuid(), os.getegid()
        pw = types.SimpleNamespace(pw_name="me", pw_gid=gid)
        me = types.SimpleNamespace(pw_uid=uid, pw_gid=gid)
        svc = types.SimpleNamespace(pw_uid=uid + 1, pw_gid=gid)
        for name, members, accounts, want in (("me", [], [me], True), ("me", ["me"], [me], True),
                                              ("me", ["me", "bob"], [me], False), ("users", [], [me], False),
                                              ("me", [], [me, svc], False)):
            with mock.patch.object(staging.pwd, "getpwuid", return_value=pw), \
                    mock.patch.object(staging.pwd, "getpwall", return_value=accounts), \
                    mock.patch.object(staging.grp, "getgrgid", return_value=types.SimpleNamespace(
                        gr_name=name, gr_mem=members)):
                self.assertIs(staging._private_group(gid, uid), want, (name, members, accounts))
                self.assertFalse(staging._private_group(gid + 1, uid))
        with mock.patch.object(staging.grp, "getgrgid", side_effect=KeyError(1)):
            self.assertFalse(staging._private_group(gid, uid))

    def test_has_acl(self):
        self.assertFalse(staging._has_acl(self.dir))
        if shutil.which("setfacl"):
            r = subprocess.run(["setfacl", "-m", f"u:{os.geteuid() + 1}:rwx", self.dir], capture_output=True,
                               stdin=subprocess.DEVNULL)
            if r.returncode == 0:
                self.assertTrue(staging._has_acl(self.dir))


class CacheOk(Scratch):
    """Run.cache_ok: the cache made 0700, a refusal naming why."""

    def setUp(self):
        super().setUp()
        from omabump.install import Run
        self.said = []
        said = self.said

        class IO:
            def refuse(self, msg):
                said.append(msg)
                raise output.Stop(1)

        self.cache = self.path("cache", "omabump")
        self.fake = types.SimpleNamespace(io=IO(), env=types.SimpleNamespace(cache_dir=self.cache))
        self.cache_ok = lambda: Run.cache_ok(self.fake)
        if staging.own_dir(self.dir, os.geteuid())[0] is not None:
            self.skipTest(f"a directory above {self.dir} is not root's or yours")

    def mode(self, path=None):
        return stat.S_IMODE(os.lstat(path or self.cache).st_mode)

    def refusal(self, why):
        return [f"Omabump's cache directory {self.cache} {why}; another account could change what is built or "
                "downloaded there before it is installed"]

    def test_made_0700(self):
        self.cache_ok()
        self.assertEqual((self.mode(), self.said), (0o700, []))

    def test_an_open_one_is_closed(self):
        os.makedirs(os.path.join(self.cache, "packages"))
        os.chmod(self.cache, 0o777)
        self.cache_ok()
        self.assertEqual((self.mode(), self.said), (0o700, []))

    def test_a_link_to_one_elsewhere_closes_its_target(self):
        target = self.path("disk", "omabump")
        os.makedirs(target)
        os.chmod(target, 0o755)
        os.makedirs(os.path.dirname(self.cache))
        os.symlink(target, self.cache)
        self.cache_ok()
        self.assertEqual((self.mode(target), self.said), (0o700, []))

    def test_a_file_in_its_place_refuses(self):
        os.makedirs(os.path.dirname(self.cache))
        write(self.cache, "")
        with self.assertRaises(output.Stop):
            self.cache_ok()
        self.assertEqual(self.said, self.refusal("is a regular file, not a directory"))

    def test_a_chmod_that_fails_refuses(self):
        os.makedirs(self.cache)
        os.chmod(self.cache, 0o755)
        with mock.patch("os.chmod", side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaises(output.Stop):
                self.cache_ok()
        self.assertEqual(self.said, self.refusal("cannot be made 0700 (Operation not permitted)"))

    def test_a_chmod_silently_ignored_by_the_filesystem_refuses(self):
        os.makedirs(self.cache)
        os.chmod(self.cache, 0o755)
        with mock.patch("os.chmod", lambda path, mode: None):
            with self.assertRaises(output.Stop):
                self.cache_ok()
        self.assertEqual(self.said, self.refusal("is still mode 755 after chmod 0700 (filesystem may ignore permissions)"))

    def test_under_a_directory_others_can_write_refuses(self):
        os.makedirs(self.cache)
        os.chmod(self.path("cache"), 0o757)
        with self.assertRaises(output.Stop):
            self.cache_ok()
        self.assertEqual(self.said, self.refusal(
            f"is under {self.path('cache')}, which accounts other than root and you can write (mode 757)"))


class OpenRegular(Scratch):
    def test_link_not_followed(self):
        target = write(self.path("pkg"), "x")
        os.symlink(target, self.path("link"))
        self.assertEqual(staging._open_regular(self.path("link")), (None, "not regular"))
        fd, why = staging._open_regular(target)
        self.assertIsNotNone(fd)
        os.close(fd)

    def test_fifo_not_regular_without_waiting(self):
        os.mkfifo(self.path("fifo"))
        self.assertEqual(staging._open_regular(self.path("fifo")), (None, "not regular"))


@unittest.skipUnless(shutil.which("bsdtar"), "bsdtar is not installed")
class ForeignOwners(Scratch):
    """foreign_owners on packages tarfile makes."""

    def package(self, name, entries):
        path = self.path(name)
        with tarfile.open(path, "w") as t:
            for p, uid, gid in entries:
                info = tarfile.TarInfo(p)
                info.uid, info.gid, info.uname, info.gname = uid, gid, "", ""
                info.mtime = 0
                info.size = 1
                t.addfile(info, io.BytesIO(b"x"))
        return path

    def test_cases(self):
        for name, entries, want in (
                ("root.tar", [("usr/bin/a", 0, 0), ("dev/tty0", 0, 5), ("srv/ftp/x", 0, 11), ("var/games/x", 0, 50)],
                 []),
                ("user.tar", [("usr/bin/a", 0, 0), ("usr/share/a b", 1000, 1000)], ["1000:1000 usr/share/a b"]),
                ("group.tar", [("usr/bin/a", 0, 100)], ["0:100 usr/bin/a"]),
                ("uid.tar", [("usr/bin/a", 1000, 0)], ["1000:0 usr/bin/a"]),
                ("many.tar", [(f"usr/bin/{i}", 1, 1) for i in range(5)],
                 ["1:1 usr/bin/0", "1:1 usr/bin/1", "1:1 usr/bin/2", "and 2 more"]),
                # bsdtar prints a control character as an octal escape.
                ("esc.tar", [("usr/bin/x\x1b[2J", 7, 7)], ["7:7 usr/bin/x\\033[2J"])):
            path = self.package(name, entries)
            got = staging.foreign_owners(envmod.Env(plugin_dir=self.dir), path)
            self.assertEqual(got, want, name)

    def test_not_a_package(self):
        path = write(self.path("junk.pkg.tar.zst"), "not a tar file at all\n")
        self.assertIsNone(staging.foreign_owners(envmod.Env(plugin_dir=self.dir), path))


# --- text on one line ---------------------------------------------------------


class OneLine(unittest.TestCase):
    def test_one_line(self):
        for text, want in (("Plain", "Plain"), ("a\tb\nc", "a b c"), ("x  \n\n", "x"), ("\x1b[1mBold", "^[[1mBold"),
                           ("a\xc2\x9bb".encode("latin-1").decode("utf-8"), "a?b"), ("cr\r\nlf", "cr lf"),
                           ("\x07bell\x7f", "bell"), ("é ", "é"), ("", "")):
            self.assertEqual(output.one_line(text + "\n"), want, repr(text))


# --- missing tools -------------------------------------------------------------


class RequireTools(unittest.TestCase):
    """tools.require_tools: what the installer says when a route lacks a
    tool, worded from the note's parts, byte for byte as the lines it wrote
    from its own text before (\"Missing: <tools>\" and \"Install them with:
    sudo pacman -S --needed <packages>\")."""

    def said(self, found, what="Update from Omarchy's repo"):
        lines, codes = [], []

        class Io:
            def err(self, line):
                lines.append(line)

            def exit(self, code):
                codes.append(code)

        tools.require_tools(types.SimpleNamespace(io=Io()), tools.tools_parts(found), what)
        return lines, codes

    def test_the_three_lines_and_exit_1(self):
        self.assertEqual(self.said((["sudo", "gpg", "vercmp"], ["base-devel", "gnupg", "pacman"])),
                         (["omabump: Update from Omarchy's repo needs tools that are missing.",
                           "Missing: sudo, gpg, vercmp",
                           "Install them with: sudo pacman -S --needed base-devel gnupg pacman"],
                          [1]))
        self.assertEqual(self.said((["makepkg"], ["base-devel"]), "building Omarchy's recipe")[0][1:],
                         ["Missing: makepkg", "Install them with: sudo pacman -S --needed base-devel"])

    def test_nothing_missing_says_nothing(self):
        self.assertEqual(self.said(([], [])), ([], []))


# --- the self route -----------------------------------------------------------


class NoPluginUpdate(unittest.TestCase):
    def test_installer_never_runs_omarchy_plugin_update(self):
        lib = os.path.join(ROOT, "lib", "omabump")
        for name in sorted(os.listdir(lib)):
            if name.endswith(".py"):
                self.assertNotRegex(read(os.path.join(lib, name)), r'"omarchy",\s*"plugin",\s*"update"', name)


if __name__ == "__main__":
    unittest.main()
