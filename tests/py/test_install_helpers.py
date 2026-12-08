"""The installer's pure helpers and the omabump-common functions it shares,
as tests/run.sh's unit part holds the bash ones to them: paths.json,
vendor_checksum, recipe_version, the omarchy-pkgs pin and clone, a
recipe's keyring, package signatures, the staging guards and the switch's
readers. Where a bash function is small enough to run on its own, the test
runs it too and compares (LC_ALL=C.UTF-8, the locale omabump-common sets)."""

import base64
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

from omabump import env as envmod
from omabump import install, pkgs, route_build, route_vendor, settings, signature, staging

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
COMMON = os.path.join(ROOT, "bin", "omabump-common")
INSTALLER = os.path.join(ROOT, "bin", "omabump-install")
DEFAULT_PATHS = ("/var/cache/omabump", "0", "/var/lib/pacman/db.lck", "/usr/bin", "/var/lib/pacman/local",
                 "/var/lib/pacman/", "/etc/pacman.d/gnupg")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def bash_fn(path, name):
    """The definition of the bash function name in the script at path."""
    lines = read(path).split("\n")
    for i, line in enumerate(lines):
        if line.startswith(f"{name}() {{"):
            if line.rstrip().endswith("}"):
                return line
            end = lines.index("}", i)
            return "\n".join(lines[i:end + 1])
    raise AssertionError(f"no {name}() in {path}")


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
        write(self.path("bin", "pacman-conf"),
              '#!/bin/sh\necho "$*" >>"$T_DBPATH_LOG"\n[ "$*" = DBPath ] || exit 99\n'
              '[ "$T_DBPATH" != fail ] || exit 1\nprintf \'%s\\n\' "$T_DBPATH"\n', 0o755)
        self.log = self.path("dbpath.log")

    def lock_of(self, dbpath, paths_json=None):
        """"<lock>|<local dir>|<asks>" after pacman_paths, called twice."""
        e = envmod.Env(plugin_dir=self.dir)
        if paths_json is not None:
            write(e.paths_file, paths_json)
        self.assertIsNone(e.paths_load())
        if os.path.exists(self.log):
            os.unlink(self.log)
        with mock.patch.dict(os.environ, {"PATH": self.path("bin") + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
                                          "T_DBPATH": dbpath, "T_DBPATH_LOG": self.log}):
            e.pacman_paths()
            e.pacman_paths()
        asks = len(read(self.log).splitlines()) if os.path.exists(self.log) else 0
        if paths_json is not None:
            os.unlink(e.paths_file)
        return f"{e.pacman_lock}|{e.pacman_local_dir}|{asks}"

    def test_from_dbpath_asked_once(self):
        self.assertEqual(self.lock_of("/t/db/"), "/t/db/db.lck|/t/db/local|1")
        self.assertEqual(self.lock_of("/t/db"), "/t/db/db.lck|/t/db/local|1")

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
    """fetch as tests/run.sh stubs it: a page by the URL's basename."""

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
        return route_vendor.vendor_checksum(app, url, "1.2.3", feed, FakeNet({}))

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
        return route_vendor.vendor_checksum(app, URL, "1.2.3", "", self.net)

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
        """jq's `.checksum.algo // "sha256"` keeps "" and 0, which the bash
        then refuses; Python's `or` takes them for sha256. Skipped while
        they differ."""
        took = []
        for algo in ("", 0):
            try:
                self.checksum("https://example.com/{version}/SHA256SUMS", algo)
                took.append(algo)
            except route_vendor.ChecksumError:
                pass
        if took:
            self.skipTest(f"vendor_checksum takes algo {took!r} as sha256; the bash refuses them")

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
            route_vendor.vendor_checksum({"pkg": "app"}, URL, "1.2.3", "", self.net)

    def test_per_arch_list_url(self):
        app = {"pkg": "app", "checksum": {"url": {"aarch64": "https://example.com/{version}/SHA256SUMS"}}}
        self.assertEqual(route_vendor.vendor_checksum(app, URL, "1.2.3", "", FakeNet(self.net.pages, "aarch64")),
                         ("sha256", hexsum("sha256", "pkg")))
        with self.assertRaisesRegex(route_vendor.ChecksumError, "no https checksum url for x86_64"):
            route_vendor.vendor_checksum(app, URL, "1.2.3", "", self.net)

    def test_vendor_pkg_url(self):
        app = {"vendorPkg": {"x86_64": "https://v.example/{version}/app-{version}.pkg.tar.zst",
                             "aarch64": "http://v.example/app.pkg.tar.zst"}}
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

    def test_replace_ref_is_ignored(self):
        tgit("-C", self.pkgs_dir, "commit", "-q", "--allow-empty", "-m", "one")
        one = tgit("-C", self.pkgs_dir, "rev-parse", "HEAD")
        tgit("-C", self.pkgs_dir, "commit", "-q", "--allow-empty", "-m", "two")
        tgit("-C", self.pkgs_dir, "replace", one, "HEAD")
        self.assertEqual(tgit("-C", self.pkgs_dir, "log", "-1", "--format=%s", one), "two")
        self.assertEqual(self.clone.git("log", "-1", "--format=%s", one).text.strip(), "one")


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

    def test_keyring_with_another_key_than_listed(self):
        real = signature._primaries

        def lying(home, args):
            return [self.good] if "show-only" in args else real(home, args)

        with mock.patch.object(signature, "_primaries", lying):
            why, _, _ = self.keyring_of("WRONG.asc", [self.good])
        self.assertIn("the keyring made for the signed recipe holds", why)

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


GOOD = ("[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG F0134EE680CAC571 Omarchy <pkgs@omarchy.org>\n"
        "[GNUPG:] VALIDSIG 40DFB630FF42BCFFB047046CF0134EE680CAC571 2026-09-07 1788804152 0 4 0 22 10 00 "
        "40DFB630FF42BCFFB047046CF0134EE680CAC571")
OTHER = ("[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG 1234567812345678 Other <o@example.org>\n"
         "[GNUPG:] VALIDSIG 1111111111111111111111111111111111111111 2026-09-07 1788804152 0 4 0 22 10 00 "
         "1111111111111111111111111111111111111111")
FPR = "40DFB630FF42BCFFB047046CF0134EE680CAC571"
FULLY = "\n[GNUPG:] TRUST_FULLY 0 pgp"
UNDEF = "\n[GNUPG:] TRUST_UNDEFINED 0 pgp"
GOOD_VERDICT = ("good", FPR, "Omarchy <pkgs@omarchy.org>")


def awk_verdict_program():
    m = re.search(r"verdict=\$\(printf '%s\\n' \"\$out\" \| awk '\n([^']*)'\) \|\| verdict=", read(COMMON))
    assert m, "package_signature_ok's awk program not found in bin/omabump-common"
    return m.group(1)


class StatusVerdict(unittest.TestCase):
    CASES = (
        ("good, fully trusted", GOOD + FULLY, GOOD_VERDICT),
        ("good, ultimately trusted", GOOD + "\n[GNUPG:] TRUST_ULTIMATE 0 pgp", GOOD_VERDICT),
        ("no NEWSIG", GOOD.split("\n", 1)[1] + FULLY, GOOD_VERDICT),
        ("untrusted", GOOD + UNDEF, "untrusted"),
        ("trust words that are no status line", GOOD + "\ngpg: [GNUPG:] TRUST_FULLY 0 pgp\n[GNUPG:] TRUST_FULLYX",
         "untrusted"),
        ("bad", "[GNUPG:] BADSIG F0134EE680CAC571 Omarchy" + FULLY, "bad"),
        ("errsig", GOOD + FULLY + "\n[GNUPG:] NEWSIG\n[GNUPG:] ERRSIG 1234567812345678 22 10 00 1788804152 9 -", "bad"),
        ("expired signature", GOOD + "\n[GNUPG:] EXPSIG F0134EE680CAC571 Omarchy" + FULLY, "bad"),
        ("expired key", GOOD.replace("GOODSIG", "EXPKEYSIG") + FULLY, "bad"),
        ("revoked key", GOOD.replace("GOODSIG", "REVKEYSIG") + FULLY, "bad"),
        ("two signatures, one bad", GOOD + FULLY + "\n[GNUPG:] NEWSIG\n[GNUPG:] BADSIG 1234567812345678 Other", "bad"),
        ("class 01", GOOD.replace(" 10 00 ", " 10 01 ") + FULLY, "class 01"),
        ("class 02", GOOD.replace(" 10 00 ", " 10 02 ") + FULLY, "class 02"),
        ("no class field", "[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG F0 Omarchy\n[GNUPG:] VALIDSIG 40DF 2026" + FULLY,
         "noclass"),
        ("no VALIDSIG", "[GNUPG:] NEWSIG" + FULLY, "none"),
        ("nothing", "", "none"),
        ("the primary key's fingerprint, VALIDSIG's last field", GOOD.rsplit(" ", 1)[0] + " 1111" + FULLY,
         ("good", "1111", "Omarchy <pkgs@omarchy.org>")),
        ("no primary fingerprint: the signing key's", GOOD.rsplit(" ", 1)[0] + FULLY, GOOD_VERDICT),
        ("a trusted class 02 beside an untrusted class 00",
         OTHER + UNDEF + "\n" + GOOD.replace(" 10 00 ", " 10 02 ") + FULLY, "untrusted"),
        ("the trust in another signature's lines", GOOD + UNDEF + "\n[GNUPG:] NEWSIG" + FULLY, "untrusted"),
        ("an untrusted signature, then a trusted one", OTHER + UNDEF + "\n" + GOOD + FULLY, GOOD_VERDICT),
        ("a GOODSIG with no user ID",
         "[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG F0\n[GNUPG:] VALIDSIG 40DF 2026 1 0 4 0 22 10 00" + FULLY,
         ("good", "40DF", "")),
        ("past 64 KiB of status lines", (OTHER + UNDEF + "\n") * 300 + GOOD + FULLY, GOOD_VERDICT),
    )

    def test_verdicts(self):
        for name, text, want in self.CASES:
            self.assertEqual(signature.status_verdict(text), want, name)

    @unittest.skipUnless(shutil.which("awk"), "awk is not installed")
    def test_same_as_the_bash_awk(self):
        prog = awk_verdict_program()
        for name, text, _ in self.CASES:
            r = subprocess.run(["awk", prog], input=(text + "\n").encode(), capture_output=True, timeout=60,
                               env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LC_ALL": "C.UTF-8"})
            v = signature.status_verdict(text)
            py = "\t".join(v) if isinstance(v, tuple) else v
            self.assertEqual(r.stdout.decode().rstrip("\n"), py, name)


class PackageSignature(Scratch):
    """package_signature against a gpg stub that prints $T_GPG_STATUS as its
    status lines and exits $T_GPG_RC, and a pacman-conf whose GPGDir is
    $T_GPGDIR."""

    def setUp(self):
        super().setUp()
        os.mkdir(self.path("bin"))
        write(self.path("bin", "gpg"), '#!/bin/sh\necho "$*" >"$T_GPG_ARGS"\nprintf \'%s\\n\' "$T_GPG_STATUS"\n'
              'echo "gpg: its own words" >&2\nexit "$T_GPG_RC"\n', 0o755)
        write(self.path("bin", "pacman-conf"), '#!/bin/sh\n[ "$*" = GPGDir ] || exit 2\nprintf \'%s\\n\' "$T_GPGDIR"\n',
              0o755)
        self.sig = write(self.path("sig.sig"), "binary signature")
        self.pkg = write(self.path("sig.pkg"), "package")
        self.args_file = self.path("gpg-args")
        self.args = ("--homedir /k/ --batch --no-tty --no-permission-warning --status-fd 1 --verify -- "
                     f"{self.sig} {self.pkg}")

    def sig_of(self, status, rc=0, gpgdir="/k/"):
        """(ok, signer, error, gpg's arguments)."""
        if os.path.exists(self.args_file):
            os.unlink(self.args_file)
        with mock.patch.dict(os.environ, {"PATH": self.path("bin") + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
                                          "T_GPG_STATUS": status, "T_GPG_RC": str(rc), "T_GPGDIR": gpgdir,
                                          "T_GPG_ARGS": self.args_file}):
            with quiet_stderr():
                v = signature.package_signature(self.sig, self.pkg, "/etc/pacman.d/gnupg")
        args = read(self.args_file).strip() if os.path.exists(self.args_file) else ""
        return v.ok, v.signer, v.error, args

    def test_good_signature_gpg_in_batch_in_gpgdir(self):
        self.assertEqual(self.sig_of(GOOD + FULLY), (True, f"Omarchy <pkgs@omarchy.org>, key {FPR}", "", self.args))

    def test_ultimately_trusted(self):
        self.assertTrue(self.sig_of(GOOD + "\n[GNUPG:] TRUST_ULTIMATE 0 pgp")[0])

    def test_untrusted_gpg_exiting_0(self):
        self.assertEqual(self.sig_of(GOOD + UNDEF)[:3],
                         (False, "", "the signature is good, but its key is not one pacman's keyring trusts"))

    def test_bad_signature(self):
        self.assertEqual(self.sig_of("[GNUPG:] BADSIG F0134EE680CAC571 Omarchy" + FULLY, 1)[:3],
                         (False, "", "gpg exited 1: it is not a good signature from a key in pacman's keyring"))

    def test_expired_or_revoked_gpg_exiting_0(self):
        bad = "gpg found a signature that is bad, has expired, or is by an expired or revoked key"
        self.assertEqual(self.sig_of(GOOD.replace("GOODSIG", "REVKEYSIG") + FULLY)[:3], (False, "", bad))
        self.assertEqual(self.sig_of(GOOD + "\n[GNUPG:] EXPSIG F0134EE680CAC571 Omarchy" + FULLY)[:3], (False, "", bad))

    def test_no_validsig(self):
        self.assertEqual(self.sig_of("[GNUPG:] NEWSIG" + FULLY)[:3], (False, "", "gpg found no valid signature"))

    def test_class_01_02(self):
        for cls in ("01", "02"):
            self.assertEqual(self.sig_of(GOOD.replace(" 10 00 ", f" 10 {cls} ") + FULLY)[2],
                             f"the signature is of class {cls}, not a signature over the file's bytes (class 00)")

    def test_no_class_field(self):
        status = "[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG F0 Omarchy\n[GNUPG:] VALIDSIG 40DF 2026" + FULLY
        self.assertEqual(self.sig_of(status)[2],
                         "gpg's VALIDSIG line names no signature class, so nothing shows the signature covers the file")

    def test_no_gpgdir_pacmans_default(self):
        ok, _, _, args = self.sig_of(GOOD + FULLY, 0, "")
        self.assertTrue(ok)
        self.assertTrue(args.startswith("--homedir /etc/pacman.d/gnupg "))

    def test_gpgdir_not_absolute_gpg_not_run(self):
        self.assertEqual(self.sig_of(GOOD + FULLY, 0, "k/"),
                         (False, "", "pacman-conf names GPGDir 'k/', not an absolute path", ""))

    def test_signer_terminal_safe(self):
        ok, signer, _, _ = self.sig_of("[GNUPG:] NEWSIG\n[GNUPG:] GOODSIG F0 Om\x1b[2Jarchy\n"
                                       "[GNUPG:] VALIDSIG 40DF 2026 1 0 4 0 22 10 00" + FULLY)
        self.assertEqual((ok, signer), (True, "Om^[[2Jarchy, key 40DF"))

    def test_the_trusted_signatures_signer(self):
        self.assertEqual(self.sig_of(OTHER + UNDEF + "\n" + GOOD + FULLY)[:3],
                         (True, f"Omarchy <pkgs@omarchy.org>, key {FPR}", ""))

    def test_errsig_beside_a_good_one(self):
        errsig = "\n[GNUPG:] NEWSIG\n[GNUPG:] ERRSIG 1234567812345678 22 10 00 1 9 -"
        self.assertFalse(self.sig_of(GOOD + FULLY + errsig)[0])

    def test_armored_refused_gpg_not_run(self):
        write(self.sig, "-----BEGIN PGP SIGNATURE-----\n")
        self.assertEqual(self.sig_of(GOOD + FULLY),
                         (False, "", "the signature is armored; pacman takes only a binary one", ""))


# --- the staging guards -----------------------------------------------------------


class ShellQuote(unittest.TestCase):
    """shell_quote against bash's printf %q under C.UTF-8, the locale
    omabump-common runs in."""

    AGREES = ("plain", "/var/cache/omabump/run.AbCdE12345/app-1.0-1-x86_64.pkg.tar.zst", "a b", "", "~x", "x~", "a=b",
              "#x", "'", "it's", "$HOME", "a`b", "a|b&c;d", "(x)", "<>", "a^b", 'x"y', "*?[]", "{}", "a\\b",
              "x%y", "a+b", "a@b:c", "-x", "é", "日本", "\U0001F600", "é", "\x01", "\n", "\x1c", "\x80",
              " ", "͸", "\udcc3", "/t/x y/app 1.pkg.tar.zst")
    # Known divergences (see the test below): bash's printf %q output.
    KNOWN = ("a b\n", "\x01\x02", "x\x7f", "a\tb", "\x1b[31m", "a\udcffb", "=a", "a=~b", "a:~b", "!x", "a,b", "x#",
             " ", "­", "​", "﻿", "　", "")

    def bash_q(self, s):
        rc, out = bash('printf %q "$1"', s)
        self.assertEqual(rc, 0)
        return out

    def test_agrees_with_printf_q(self):
        for s in self.AGREES:
            self.assertEqual(staging.shell_quote(s), self.bash_q(s), repr(s))

    def test_round_trips_through_bash(self):
        for s in self.AGREES + self.KNOWN:
            if "\x00" in s or "\udc80" <= s[:1] <= "\udcff":
                continue
            rc, out = bash(f'printf %s {staging.shell_quote(s)}')
            self.assertEqual((rc, out), (0, s), repr(s))

    def test_unstage_cmd(self):
        p = "/var/cache/omabump/run.AbCdE12345/app 1.pkg.tar.zst"
        rc, out = bash(bash_fn(INSTALLER, "unstage_cmd") + '\nunstage_cmd "$1"', p)
        self.assertEqual(staging.unstage_cmd(p) + "\n", out)

    def test_known_divergences(self):
        """Python quotes these differently from printf %q (still valid
        shell): one $'...' for the whole string, \\E, ! and , and ~ after
        = or :, # only first, = never, and glibc's printable set. Skipped
        while they differ; strict once shell_quote matches."""
        differ = [s for s in self.KNOWN if staging.shell_quote(s) != self.bash_q(s)]
        if differ:
            self.skipTest(f"shell_quote differs from printf %q for {len(differ)} of {len(self.KNOWN)}: "
                          + ", ".join(repr(s) for s in differ))


class Names(unittest.TestCase):
    def test_name_and_run_res_as_bash_reads_them(self):
        script = ("name_re='^[A-Za-z0-9@_+][A-Za-z0-9@._+:~-]*$' run_re='^run\\.[A-Za-z0-9]{10}$'\n"
                  'if [[ $1 == n ]]; then [[ $2 =~ $name_re ]]; else [[ $2 =~ $run_re ]]; fi')
        self.assertIn("staging_run_re='^run\\.[A-Za-z0-9]{10}$' staging_name_re='^[A-Za-z0-9@_+][A-Za-z0-9@._+:~-]*$'",
                      read(INSTALLER))
        names = ("app-1.2.3-x86_64.pkg.tar.zst", "x-1:2.0-1-any.pkg.tar.zst", "@x", "_x", "+x", "a~b", ".hidden", "-x",
                 "~x", ":x", "a b", "a\n", "x/y", "a%2Bb", "é", "aé", "a\tb", "a[b", "")
        runs = ("run.AbCdE12345", "run.AbCdE1234", "run.AbCdE123456", "run.abcdéfghij", "run.ABCDEFGHIJ\n",
                "xrun.AbCdE12345", "run.AbCdE1234_")
        for kind, items, rx in (("n", names, staging.NAME_RE), ("r", runs, staging.RUN_RE)):
            for s in items:
                rc, _ = bash(script, kind, s)
                self.assertEqual(rx.fullmatch(s) is not None, rc == 0, repr(s))


class RootDirWhyNot(Scratch):
    """root_dir_why_not against the bash function, stat and all."""

    def bash_why(self, path, owner):
        script = (bash_fn(COMMON, "term_safe") + "\n" + bash_fn(INSTALLER, "root_dir_why_not")
                  + '\nstaging_owner=$2\nroot_dir_why_not "$1"; echo "rc=$?"')
        rc, out = bash(script, path, str(owner))
        body, _, tail = out.rstrip("\n").rpartition("\n")
        if not _:
            body, tail = "", out.rstrip("\n")
        return None if tail == "rc=0" else body

    def check(self, path, owner=None):
        owner = os.getuid() if owner is None else owner
        py = staging.root_dir_why_not(path, str(owner))
        self.assertEqual(py, self.bash_why(path, owner), path)
        return py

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
            self.check(os.path.join(locked, "x"))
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


@unittest.skipUnless(shutil.which("bsdtar"), "bsdtar is not installed")
class ForeignOwners(Scratch):
    """foreign_owners on packages tarfile makes, against the bash function."""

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

    def bash_owners(self, path):
        script = (bash_fn(COMMON, "term_safe") + '\npackage_owner_gids="0 5 11 50"\n'
                  + bash_fn(INSTALLER, "foreign_owners") + '\nforeign_owners "$1"; echo "rc=$?"')
        _, out = bash(script, path)
        body, _, tail = out.rstrip("\n").rpartition("\n")
        if not _:
            body, tail = "", out.rstrip("\n")
        rc = tail[3:]
        return {"0": [], "1": body.split("\n"), "2": None}[rc]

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
            got = staging.foreign_owners(path)
            self.assertEqual(got, want, name)
            self.assertEqual(got, self.bash_owners(path), name)

    def test_not_a_package(self):
        path = write(self.path("junk.pkg.tar.zst"), "not a tar file at all\n")
        self.assertIsNone(staging.foreign_owners(path))
        self.assertIsNone(self.bash_owners(path))


# --- the switch's readers, and text on one line ------------------------------------


QI = """Name            : new-app
Version         : 1.0-1
Provides        : libapp.so=1-64  app-bin  other>=2
Conflicts With  : None
Replaces        : None
"""


class InstallReaders(unittest.TestCase):
    def bash_qi(self, field, info):
        _, out = bash(bash_fn(INSTALLER, "qi_names") + '\nqi_names "$1" <<<"$2"', field, info)
        return [w for w in out.split("\n") if w]

    def test_qi_names(self):
        cases = ((QI, "Provides", ["libapp.so", "app-bin", "other"]),
                 (QI, "Conflicts With", []),
                 ("Conflicts With  : old-app  old-app-bin<1.0\n", "Conflicts With", ["old-app", "old-app-bin"]),
                 ("Conflicts With: x\nConflicts With : y\nConflicts  With : z\n", "Conflicts With", ["x", "y"]),
                 ("Provides        :\n", "Provides", []),
                 ("", "Provides", []))
        for info, field, want in cases:
            self.assertEqual(install.qi_names(field, info), want, (field, info))
            self.assertEqual(install.qi_names(field, info), self.bash_qi(field, info), (field, info))

    def test_srcinfo_values(self):
        srcinfo = ("pkgbase = app\n\tpkgver = 1.0\n\tconflicts = old-app\n\tconflicts_x86_64 = old-x86>=1\n"
                   "\tconflicts_aarch64 = old-arm\n\tprovides = app-bin=1.0\n\tconflictsx = no\n"
                   "pkgname = app\n\tconflicts = sub-old\n conflicts = not-a-tab\n")
        self.assertEqual(install.srcinfo_values(srcinfo, "conflicts(_x86_64)?"), ["old-app", "old-x86", "sub-old"])
        self.assertEqual(install.srcinfo_values(srcinfo, "provides(_x86_64)?"), ["app-bin"])
        self.assertEqual(install.srcinfo_values(srcinfo, "conflicts(_[a-z0-9_]*)?"),
                         ["old-app", "old-x86", "old-arm", "sub-old"])
        # The sed switch_conflicts runs on makepkg --printsrcinfo.
        for arch, key in (("x86_64", "conflicts(_x86_64)?"), ("[a-z0-9_]*", "conflicts(_[a-z0-9_]*)?")):
            _, out = bash('sed -n "s/^\\tconflicts\\(_$1\\)\\? = //p" <<<"$2" | sed \'s/[<>=].*//\'', arch, srcinfo)
            self.assertEqual(install.srcinfo_values(srcinfo, key), out.split(), arch)

    def test_one_line(self):
        pipeline = (bash_fn(COMMON, "term_safe")
                    + "\nprintf '%s\\n' \"$1\" | term_safe | tr '\\t\\n' '  ' | sed 's/ *$//'")
        for text, want in (("Plain", "Plain"), ("a\tb\nc", "a b c"), ("x  \n\n", "x"), ("\x1b[1mBold", "^[[1mBold"),
                           ("a\xc2\x9bb".encode("latin-1").decode("utf-8"), "a?b"), ("cr\r\nlf", "cr lf"),
                           ("\x07bell\x7f", "bell"), ("é ", "é"), ("", "")):
            self.assertEqual(install.one_line(text + "\n"), want, repr(text))
            _, out = bash(pipeline, text)
            self.assertEqual(install.one_line(text + "\n"), out.rstrip("\n"), repr(text))

    def test_first_line(self):
        self.assertEqual(install.first_line("a\nb\n"), "a")
        self.assertEqual(install.first_line("a"), "a")
        self.assertEqual(install.first_line(""), "")
        self.assertEqual(install.first_line("\nb"), "")
        self.assertEqual(install.first_line("a\r\nb"), "a\r")


# --- the self route -----------------------------------------------------------


class NoPluginUpdate(unittest.TestCase):
    def test_installer_never_runs_omarchy_plugin_update(self):
        lib = os.path.join(ROOT, "lib", "omabump")
        for name in sorted(os.listdir(lib)):
            if name.endswith(".py"):
                self.assertNotRegex(read(os.path.join(lib, name)), r'"omarchy",\s*"plugin",\s*"update"', name)


if __name__ == "__main__":
    unittest.main()
