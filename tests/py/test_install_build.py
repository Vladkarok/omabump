"""omabump.install, switch, installed_now and route_build: what no install
run reaches through the contract stubs. A switch's decision, from what
pacman -Qi and -Qip print and a recipe's per-architecture fields (the
makepkg stub prints the plain ones only); staging.why_not; the
owners a built package may carry; and what the makepkg.conf a Build now
writes makes of your PACMAN_AUTH, sourced by bash as makepkg sources
it."""

import contextlib
import errno
import hashlib
import io
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock

from omabump import install, privileged, procs, route_build, staging, switch
from omabump.install import USAGE, parse_args
from omabump.installed_now import InstalledNow
from omabump.output import Output, Stop
from omabump.signature import KeyError_, KeyringNotMade, recipe_keyring


def qi(name, provides="None", conflicts="None"):
    return f"Name            : {name}\nProvides        : {provides}\nConflicts With  : {conflicts}\n"


def recipe(line):
    return f"pkgbase = testpkg\n\t{line}\n\npkgname = testpkg\n"


def pkgfile(qip):
    """A package file, which pacman -Qip prints qip for (None: fails)."""
    return ("-Qip", qip)


QI_X = "Name            : x\nProvides        : a=1  b>=2 c<3\nConflicts With  : None\n"
QI_NEW = ("Name            : new-app\nVersion         : 1.0-1\nProvides        : libapp.so=1-64  app-bin  other>=2\n"
          "Conflicts With  : None\nReplaces        : None\n")
QI_ODD = "Conflicts With: x\nConflicts With : y\nConflicts  With : z\n"
SRC_P = ("pkgbase = p\n\tconflicts = a>=1\n\tconflicts_x86_64 = b\n\tconflicts_armv7h = c\n\tprovides = d=2\n\n"
         "conflicts = not-indented\npkgname = p\n")
SRC_APP = ("pkgbase = app\n\tpkgver = 1.0\n\tconflicts = old-app\n\tconflicts_x86_64 = old-x86>=1\n"
           "\tconflicts_aarch64 = old-arm\n\tprovides = app-bin=1.0\n\tconflictsx = no\n"
           "pkgname = app\n\tconflicts = sub-old\n conflicts = not-a-tab\n")
SWITCH, BOTH, UNREAD = "switch", "keep both", "cannot read"
TP, BIN, ODD = ("testpkg", "testpkg-bin"), qi("testpkg-bin"), "x86-64"


class FakeRun:
    """procs.run answering pacman -Qi and -Qip from a table."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        # pacman by its path, in the tool environment, never PATH's.
        assert argv[0].startswith("/usr/bin/") and kw.get("env") == procs.tool_env(), (argv, kw.get("env"))
        rc, text = self.answers.get((argv[0].rsplit("/", 1)[-1], argv[1]), (1, ""))
        return procs.Result(rc, text.encode(), b"")


# bsdtar from PATH's directory, as on the machine (env.tool_dir).
ENV = types.SimpleNamespace(tool_dir=os.path.dirname(shutil.which("bsdtar") or "/usr/bin/bsdtar"))


class Net:
    def __init__(self, arch):
        self.arch = arch


class SwitchDecisions(unittest.TestCase):
    """switch.require_conflict, the one entry a switch is decided through:
    on when one package declares a conflict with the other (by name or by
    something the other provides), refused when neither does (pacman would
    keep both), dead when pacman or makepkg cannot say. pacman -Qi (the old
    package) and -Qip (a package file) answer from the row. A row: package,
    installed name, the new side (a recipe's srcinfo, None when makepkg
    failed, or pkgfile(-Qip's text)), the old one's -Qi (None: unread),
    the decision[, architecture, x86_64 by default]."""

    CASES = {
        "the recipe conflicts": (*TP, recipe("conflicts = testpkg-bin"), BIN, SWITCH),
        "in this arch's field": (*TP, recipe("conflicts_x86_64 = testpkg-bin"), BIN, SWITCH),
        "in another arch's": (*TP, recipe("conflicts_armv7h = testpkg-bin"), BIN, BOTH),
        "an odd arch takes every arch's": (*TP, recipe("conflicts_armv7h = testpkg-bin"), BIN, SWITCH, ODD),
        "the recipe provides, for this arch, what the old one conflicts with": (
            *TP, recipe("provides_x86_64 = newapi=2"), qi("testpkg-bin", conflicts="newapi"), SWITCH),
        "the old one provides what the recipe conflicts with": ("testpkg", "x", recipe("conflicts = c"), QI_X, SWITCH),
        # Every name of a field that lists several, first and middle too.
        "the old one's first provide": ("testpkg", "x", recipe("conflicts = a"), QI_X, SWITCH),
        "the old one's middle provide": ("testpkg", "x", recipe("conflicts = b"), QI_X, SWITCH),
        "a Replaces is no conflict": ("testpkg", "x", recipe("depends = x"), QI_X + "Replaces        : testpkg\n",
                                      BOTH),
        "makepkg --printsrcinfo failed": (*TP, None, BIN, UNREAD),
        "the old one unread": (*TP, recipe("conflicts = testpkg-bin"), None, UNREAD),
        "the package unread": ("testapp", "testapp-bin", pkgfile(None), qi("testapp-bin"), UNREAD),
        # What pacman -Qip prints of a package file.
        "the package provides it, versions cut": ("new-app", "old-app", pkgfile(QI_NEW),
                                                  qi("old-app", conflicts="other"), SWITCH),
        "the package's first provide": ("new-app", "old-app", pkgfile(QI_NEW),
                                        qi("old-app", conflicts="libapp.so"), SWITCH),
        "the package's middle provide": ("new-app", "old-app", pkgfile(QI_NEW), qi("old-app", conflicts="app-bin"),
                                         SWITCH),
        "Conflicts With: None": ("new-app", "old-app", pkgfile(QI_NEW), qi("old-app"), BOTH),
        "the package conflicts, versions cut": ("new-app", "old-app-bin", pkgfile(
            "Conflicts With  : old-app  old-app-bin<1.0\n"), qi("old-app-bin"), SWITCH),
        "the package's first conflict": ("new-app", "old-app", pkgfile(
            "Conflicts With  : old-app  old-app-bin<1.0\n"), qi("old-app"), SWITCH),
        "no blank before the colon": ("new-app", "x", pkgfile(QI_ODD), qi("x"), SWITCH),
        "two blanks in the field name": ("new-app", "z", pkgfile(QI_ODD), qi("z"), BOTH),
        "an empty Provides": ("new-app", "old-app", pkgfile("Provides        :\n"), qi("old-app"), BOTH),
        "-Qip printing nothing": ("new-app", "old-app", pkgfile(""), qi("old-app"), BOTH),
        # What makepkg --printsrcinfo prints of a recipe.
        "a plain conflict, versions cut": ("p", "a", SRC_P, qi("a"), SWITCH),
        "this arch's conflict": ("p", "b", SRC_P, qi("b"), SWITCH),
        "another arch's conflict": ("p", "c", SRC_P, qi("c"), BOTH),
        "another arch's on an odd arch": ("p", "c", SRC_P, qi("c"), SWITCH, ODD),
        "a line not indented": ("p", "not-indented", SRC_P, qi("not-indented"), BOTH),
        "the recipe provides it": ("p", "old", SRC_P, qi("old", conflicts="d"), SWITCH),
        "in the pkgname section": ("app", "sub-old", SRC_APP, qi("sub-old"), SWITCH),
        "in the pkgbase section, beside the pkgname's": ("app", "old-app", SRC_APP, qi("old-app"), SWITCH),
        "this arch's, versions cut": ("app", "old-x86", SRC_APP, qi("old-x86"), SWITCH),
        "aarch64's on x86_64": ("app", "old-arm", SRC_APP, qi("old-arm"), BOTH),
        "aarch64's on an odd arch": ("app", "old-arm", SRC_APP, qi("old-arm"), SWITCH, ODD),
        "a line indented by a blank": ("app", "not-a-tab", SRC_APP, qi("not-a-tab"), BOTH),
        "a key that only starts with conflicts": ("app", "no", SRC_APP, qi("no"), BOTH),
        "the recipe provides it, versions cut": ("app", "old", SRC_APP, qi("old", conflicts="app-bin"), SWITCH),
        "the old one conflicts by name": ("app", "old", SRC_APP, qi("old", conflicts="app"), SWITCH),
    }
    SAID = {SWITCH: "", BOTH: "omabump: neither {} nor {} declares a conflict with the other, so pacman would keep "
            "both; not switching\n", UNREAD: "omabump: cannot read the conflicts {} or {} declares; not switching\n"}

    def decide(self, pkg, old, new, old_qi, arch="x86_64"):
        """(None, "") when require_conflict goes on, else (exit code, stderr)."""
        answers = {("pacman", "-Qi"): (1, "") if old_qi is None else (0, old_qi)}
        with tempfile.TemporaryDirectory() as d:
            src, srcinfo = d, new
            if isinstance(new, tuple):
                src, srcinfo = os.path.join(d, "new.pkg.tar"), None
                with open(src, "w") as f:
                    f.write("a package")
                answers[("pacman", "-Qip")] = (1, "") if new[1] is None else (0, new[1])
            run = types.SimpleNamespace(pkg=pkg, installed_name=old, net=Net(arch), io=Output(),
                                        env=types.SimpleNamespace(tool_dir="/usr/bin"))
            err = io.StringIO()
            with mock.patch.object(procs, "run", FakeRun(answers)), contextlib.redirect_stderr(err), \
                    contextlib.redirect_stdout(io.StringIO()):
                try:
                    return switch.require_conflict(run, src, srcinfo), err.getvalue()
                except Stop as e:
                    return e.code, err.getvalue()

    def test_decisions(self):
        for name, (pkg, old, new, old_qi, want, *arch) in self.CASES.items():
            with self.subTest(name):
                self.assertEqual(self.decide(pkg, old, new, old_qi, *arch),
                                 (None if want == SWITCH else 1, self.SAID[want].format(pkg, old)))


class GuardVersion(unittest.TestCase):
    def guard(self, full, switch, installed="testapp 1.0.0-1"):
        now = InstalledNow(None, Output(), "testapp", "repo", "testapp", "1.0.0-1", switch)
        now.package = lambda name: installed if name == "testapp" else None
        change = staging.SWITCH if switch else staging.UPGRADE
        return staging.why_not(now, staging.Package("", "testapp", full, change=change))

    def test_update_needs_a_newer_full_version(self):
        self.assertIsNone(self.guard("2.0.0-1", False))
        self.assertEqual(self.guard("1.0.0-1", False), "1.0.0-1 is not newer than the installed testapp 1.0.0-1")

    def test_switch_takes_the_same_or_newer_epochs_counted(self):
        self.assertIsNone(self.guard("1.0.0-1", True))
        self.assertIsNone(self.guard("1:0.9-1", True))
        self.assertEqual(self.guard("0.9-1", True), "0.9-1 is older than the installed testapp 1.0.0-1")


class ForeignOwners(unittest.TestCase):
    """The entries a uid or gid other than root's (or root's group, tty,
    ftp and games) owns: 3 shown, then a count; None for junk."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def tar(self, name, entries):
        path = os.path.join(self.dir, name)
        with tarfile.open(path, "w", format=tarfile.GNU_FORMAT) as t:
            for member, uid, gid in entries:
                ti = tarfile.TarInfo(member)
                if member.endswith("/"):
                    ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                ti.uid, ti.gid, ti.uname, ti.gname = uid, gid, "", ""
                t.addfile(ti, io.BytesIO(b""))
        return path

    OK = [(".PKGINFO", 0, 0), ("tty", 0, 5), ("ftp", 0, 11), ("games", 0, 50)]

    def test_root_and_the_fixed_groups_pass(self):
        self.assertEqual(staging.foreign_owners(ENV, self.tar("ok.tar", self.OK)), [])

    def test_three_shown_then_a_count(self):
        bad = self.OK + [(p, 1001, 1001) for p in ("opt/", "opt/a b/", "opt/a b/f1", "opt/a b/f2", "opt/a b/f3", "opt/a b/f4")]
        self.assertEqual(staging.foreign_owners(ENV, self.tar("bad.tar", bad)),
                         ["1001:1001 opt/", "1001:1001 opt/a b/", "1001:1001 opt/a b/f1", "and 3 more"])

    def test_escapes(self):
        self.assertEqual(staging.foreign_owners(ENV, self.tar("esc.tar", self.OK + [("x\x1b[31m", 1000, 0)])),
                         ["1000:0 x\\033[31m"])

    def test_a_staged_copy_with_foreign_owners_goes_before_the_refusal(self):
        # Every route checks the package before sudo, so only a file that
        # changed after that check gets here: the copy goes first.
        path = self.tar("staged.tar", self.OK + [("opt/x", 1001, 1001)])
        said = []

        def refuse(msg):
            said.append(msg)
            raise Stop(1)
        io_ = types.SimpleNamespace(refuse=refuse)
        copy = mock.Mock()
        copy.remove.side_effect = lambda: said.append("removed")
        with self.assertRaises(Stop):
            staging.require_root_owners(types.SimpleNamespace(io=io_, env=ENV), path, "x 1-1", "the package stays in f",
                                        copy)
        self.assertEqual(said[0], "removed")
        self.assertIn("x 1-1 has files that pacman would install with an owner other than root:\n  1001:1001 opt/x\n",
                      said[1])
        self.assertTrue(said[1].endswith("; the package stays in f"))

    def test_junk(self):
        junk = os.path.join(self.dir, "junk.tar")
        with open(junk, "w") as f:
            f.write("not a package")
        self.assertIsNone(staging.foreign_owners(ENV, junk))


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class PacmanAuth(unittest.TestCase):
    """The makepkg.conf Build now writes, sourced as makepkg sources it,
    after yours: whatever yours sets, makepkg's pacman is /usr/bin/pacman
    and its PACMAN_AUTH fails (/usr/bin/false), so that nothing makepkg runs
    reaches root through it; makepkg never gets -s, -i or -r anyway."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.conf = os.path.join(cls.dir, "makepkg.conf")
        with open(cls.conf, "w") as f:
            f.write(route_build.MAKEPKG_CONF)
        cls.home = os.path.join(cls.dir, "home")
        os.makedirs(os.path.join(cls.home, ".config", "pacman"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def auth(self, yours):
        with open(os.path.join(self.home, ".config", "pacman", "makepkg.conf"), "w") as f:
            f.write(yours + "\n")
        env = {"HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "LC_ALL": "C",
               "PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        r = subprocess.run([shutil.which("bash"), "-c",
                            'source "$1" >/dev/null 2>&1 || echo "source failed:"; echo "$PACMAN|${PACMAN_AUTH[*]}"',
                            "_", self.conf], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=30)
        return r.stdout.rstrip("\n")

    def test_none_of_yours_reaches_root(self):
        for yours in ("PACMAN_AUTH=()", "unset PACMAN_AUTH", "PACMAN_AUTH=(sudo)", "PACMAN_AUTH=sudo",
                      "PACMAN_AUTH=(sudo-rs)", "PACMAN_AUTH=(doas)", 'PACMAN_AUTH=(sudo -p "enter -k" %c)',
                      "PACMAN_AUTH=(run0 --background=)", "set -u\nPACMAN_AUTH=()"):
            self.assertEqual(self.auth(yours), "/usr/bin/pacman|/usr/bin/false", yours)

    def test_your_pacman_is_not_makepkgs(self):
        self.assertEqual(self.auth("PACMAN=$HOME/bin/pacman"), "/usr/bin/pacman|/usr/bin/false")
        self.assertEqual(self.auth("PACMAN=powerpill"), "/usr/bin/pacman|/usr/bin/false")


class MakepkgEnvironment(unittest.TestCase):
    """What of your environment reaches Build now's makepkg: none of what
    chooses its pacman, its way to root, its configuration or its recipe
    file."""

    def test_dropped(self):
        yours = {"PACMAN": "/home/u/pacman", "PACMAN_AUTH": "sudo", "PACMAN_OPTS": "--noconfirm",
                 "MAKEPKG_CONF": "/home/u/m.conf", "BUILDFILE": "/home/u/PKGBUILD", "BUILDSCRIPT": "x",
                 "PACKAGER": "Me <me@example.org>"}
        with mock.patch.dict(os.environ, yours):
            env = route_build._makepkg_env("/k")
        for k in ("PACMAN", "PACMAN_AUTH", "PACMAN_OPTS", "MAKEPKG_CONF", "BUILDFILE", "BUILDSCRIPT"):
            self.assertNotIn(k, env)
        self.assertEqual((env["GNUPGHOME"], env["PACKAGER"]), ("/k", "Me <me@example.org>"))


class MakepkgConfWritten(unittest.TestCase):
    """write_makepkg_conf: a file made anew, 0600, whatever was at its path:
    a link is replaced, not followed, and a file another process holds
    open is not the one makepkg reads."""

    def test_fresh_file_not_a_link_target(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "elsewhere")
            with open(target, "w") as f:
                f.write("PACMAN_AUTH=(sudo)\n")
            os.symlink(target, os.path.join(d, "makepkg.conf"))
            run = types.SimpleNamespace(env=types.SimpleNamespace(cache_dir=d))
            route_build.write_makepkg_conf(run)
            path = os.path.join(d, "makepkg.conf")
            self.assertFalse(os.path.islink(path))
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            with open(path) as f:
                self.assertEqual(f.read(), route_build.MAKEPKG_CONF)
            with open(target) as f:
                self.assertEqual(f.read(), "PACMAN_AUTH=(sudo)\n")

    def test_rewritten_before_each_makepkg_read(self):
        with tempfile.TemporaryDirectory() as d:
            run = types.SimpleNamespace(env=types.SimpleNamespace(cache_dir=d))
            with open(os.path.join(d, "makepkg.conf"), "w") as f:
                f.write("left by the recipe's hook\n")
            os.chmod(os.path.join(d, "makepkg.conf"), 0o666)
            seen = []

            def fake(argv, **kw):
                with open(argv[2]) as f:
                    seen.append((f.read(), os.stat(argv[2]).st_mode & 0o777))
                return procs.Result(0, b"", b"")
            with mock.patch.object(procs, "run", fake):
                route_build.mkpkg_read(run, d, "/k", "--packagelist")
            self.assertEqual(seen, [(route_build.MAKEPKG_CONF, 0o600)])


class MakepkgBuild(unittest.TestCase):
    def test_nosign_whatever_your_buildenv_says(self):
        # BUILDENV=(... sign) with the recipe's keyring, which has no key
        # of yours, ends makepkg with exit 16.
        with tempfile.TemporaryDirectory() as d, mock.patch.object(procs, "fg", return_value=0) as fg:
            run = types.SimpleNamespace(env=types.SimpleNamespace(cache_dir=d))
            self.assertEqual(route_build.makepkg_build(run, d, "/k"), 0)
        self.assertEqual(fg.call_args.args[0], ["makepkg", "--config", f"{d}/makepkg.conf", "--nosign", "-fC"])
        self.assertEqual(fg.call_args.kwargs["env"]["GNUPGHOME"], "/k")

    @unittest.skipUnless(os.path.isfile("/usr/bin/makepkg") and os.path.isfile("/etc/makepkg.conf")
                         and shutil.which("fakeroot") is not None, "makepkg or fakeroot is not installed")
    @unittest.skipIf(os.geteuid() == 0, "makepkg refuses to run as root")
    def test_the_systems_makepkg_builds_with_sign_in_buildenv(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("recipe", "home/.config/pacman", "gnupg", "out"):
                os.makedirs(os.path.join(d, name), mode=0o700)
            with open(os.path.join(d, "recipe", "PKGBUILD"), "w") as f:
                f.write("pkgname=app\npkgver=1.0\npkgrel=1\narch=(any)\noptions=(!strip !debug !zipman)\npackage() { :; }\n")
            with open(os.path.join(d, "home", ".config", "pacman", "makepkg.conf"), "w") as f:
                f.write("BUILDENV=(!distcc !color !ccache !check sign)\n")
            env = {"HOME": f"{d}/home", "XDG_CONFIG_HOME": f"{d}/home/.config", "PKGEXT": ".pkg.tar",
                   **{k: f"{d}/out" for k in ("PKGDEST", "SRCDEST", "BUILDDIR", "LOGDEST")}}
            run = types.SimpleNamespace(env=types.SimpleNamespace(cache_dir=d))
            real = procs.fg
            log = os.path.join(d, "makepkg.log")
            with mock.patch.dict(os.environ, env), open(log, "w+b") as out, \
                    mock.patch.object(procs, "fg", lambda argv, **kw: real(argv, stdout=out, stderr=out, **kw)):
                rc = route_build.makepkg_build(run, f"{d}/recipe", f"{d}/gnupg")
                out.seek(0)
                said = out.read().decode("utf-8", "replace")
            self.assertEqual(rc, 0, said)
            self.assertEqual(sorted(n for n in os.listdir(f"{d}/out") if n.startswith("app-")), ["app-1.0-1-any.pkg.tar"])


class StaleSources(unittest.TestCase):
    """What an earlier run left in SRCDEST: a file under a source's name
    without the recipe's checksum goes before makepkg, which would take it
    for the download on every retry."""

    GOOD, STALE = b"the release\n", b"the release before it\n"

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        p = mock.patch.dict(os.environ, {"SRCDEST": self.dir})
        p.start()
        self.addCleanup(p.stop)

    def srcinfo(self, *fields):
        return "pkgbase = app\n" + "".join(f"\t{f}\n" for f in fields) + "\npkgname = app\n"

    def left(self, **files):
        for name, data in files.items():
            with open(os.path.join(self.dir, name), "wb") as f:
                f.write(data)

    def drop(self, srcinfo):
        said = []
        io_ = types.SimpleNamespace(out=said.append, err=said.append)
        route_build.drop_stale_sources(types.SimpleNamespace(io=io_), srcinfo)
        return sorted(os.listdir(self.dir)), said

    def sha(self, data, algo="sha256"):
        return hashlib.new(algo, data).hexdigest()

    def test_only_a_source_with_its_checksum_stays(self):
        self.left(app=self.GOOD, stale=self.STALE, sig=self.GOOD, arm=self.STALE, both=self.GOOD, mine=self.STALE,
                  local=self.STALE)
        srcinfo = self.srcinfo(
            "source = https://x.example/v1/app", "source = stale::https://x.example/dl?v=1",
            "source = https://x.example/sig", "source = local", "source = https://x.example/both",
            *(f"sha256sums = {v}" for v in (self.sha(self.GOOD), self.sha(self.GOOD), "SKIP", "SKIP", self.sha(self.GOOD))),
            *(f"b2sums = {v}" for v in ("SKIP", "SKIP", "SKIP", "SKIP", self.sha(self.GOOD, "blake2b"))),
            "source_aarch64 = https://x.example/arm", f"sha256sums_aarch64 = {self.sha(self.GOOD)}")
        left, said = self.drop(srcinfo)
        # local is a file of the recipe's own, mine no source of it.
        self.assertEqual(left, ["app", "both", "local", "mine"])
        self.assertEqual([line.split(",")[0] for line in said], ["Removed stale", "Removed sig", "Removed arm"])

    def test_every_checksum_must_hold(self):
        self.left(app=self.GOOD)
        left, _ = self.drop(self.srcinfo("source = https://x.example/app", f"md5sums = {self.sha(self.GOOD, 'md5')}",
                                         f"sha512sums = {self.sha(self.STALE, 'sha512')}"))
        self.assertEqual(left, [])

    def test_a_source_name_never_leaves_srcdest(self):
        outside = os.path.join(self.dir, "victim")
        self.left(victim=self.STALE)
        os.makedirs(os.path.join(self.dir, "src"))
        with mock.patch.dict(os.environ, {"SRCDEST": os.path.join(self.dir, "src")}):
            self.drop(self.srcinfo("source = ../victim::https://x.example/a", "sha256sums = SKIP"))
        self.assertTrue(os.path.isfile(outside))

    def test_a_retry_after_a_checksum_failure_downloads_again(self):
        # The run that failed left what the vendor served then; makepkg
        # takes what is there, else downloads, and compares.
        srcinfo = self.srcinfo("source = https://x.example/app", f"sha256sums = {self.sha(self.GOOD)}")
        path, ran = os.path.join(self.dir, "app"), []

        def makepkg(run, recipe_dir, keyring):
            if not os.path.exists(path):
                self.left(app=self.served)
            with open(path, "rb") as f:
                ran.append(f.read())
            return 0 if ran[-1] == self.GOOD else 1

        def build():
            stop = mock.Mock(side_effect=lambda rc: (_ for _ in ()).throw(Stop(rc)))
            run = types.SimpleNamespace(
                pkg="app", io=mock.Mock(exit=stop, die=mock.Mock(side_effect=Stop(1))), req=mock.Mock(prepare=False),
                now=mock.Mock(replaces_other=False), env=types.SimpleNamespace(cache_dir=self.dir))
            with mock.patch.multiple(route_build, makepkg_build=makepkg, build_deps=lambda *a: [],
                                     _runs_check=lambda *a: False,
                                     mkpkg_read=lambda run, d, k, what, quiet=False:
                                     srcinfo if what == "--printsrcinfo" else "/none/app-1-1-any.pkg.tar\n"), \
                    mock.patch.object(staging, "pkg_file_ok"), self.assertRaises(Stop) as cm:
                route_build.build_and_install(run, self.dir, "app", "1-1", "/k")
            return cm.exception.code
        self.served = self.STALE
        build()
        self.served = self.GOOD
        build()
        self.assertEqual(ran, [self.STALE, self.GOOD])


class BuildDeps(unittest.TestCase):
    """What Build now installs before makepkg builds: the pkgbase's
    depends, makedepends and checkdepends (and this architecture's), never
    a package section's own, and only what pacman -T says is missing; a
    dependency pacman could read as an option is refused."""

    SRCINFO = ("pkgbase = app\n\tpkgver = 1\n\tdepends = glibc\n\tdepends = libfoo.so=1-64\n"
               "\tmakedepends = nodejs>=20\n\tmakedepends_x86_64 = nasm\n\tmakedepends_aarch64 = arm-only\n"
               "\tcheckdepends = xvfb\n\tdepends = glibc\n\npkgname = app\n\tdepends = runtime-only\n")

    def test_srcinfo_deps(self):
        self.assertEqual(route_build.srcinfo_deps(self.SRCINFO, "x86_64"),
                         ["glibc", "libfoo.so=1-64", "nodejs>=20", "nasm", "xvfb"])

    def run_with(self, srcinfo, rc=0, missing="", explicit=""):
        calls = []

        def fake(argv, **kw):
            calls.append((argv, kw.get("env")))
            if len(argv) > 1 and argv[1] == "-Qei":
                return procs.Result(0 if explicit else 1, explicit.encode(), b"")
            return procs.Result(rc, missing.encode(), b"")
        said = []
        io_ = types.SimpleNamespace(refuse=lambda m: (said.append(m), (_ for _ in ()).throw(Stop(1))),
                                    die=lambda m: (said.append(m), (_ for _ in ()).throw(Stop(1))))
        run = types.SimpleNamespace(env=types.SimpleNamespace(tool_dir="/usr/bin"), net=Net("x86_64"), pkg="app",
                                    io=io_)
        with mock.patch.object(procs, "run", fake):
            try:
                got = route_build.build_deps(run, srcinfo)
            except Stop:
                got = None
        return got, calls, said

    def test_missing_only(self):
        got, calls, _ = self.run_with(self.SRCINFO, 127, "nodejs>=20\nnasm\n")
        self.assertEqual(got, ["nodejs>=20", "nasm"])
        self.assertEqual(calls[0][0], ["/usr/bin/pacman", "-T", "--", "glibc", "libfoo.so=1-64", "nodejs>=20", "nasm",
                                       "xvfb"])
        self.assertEqual(calls[0][1], procs.tool_env())

    def test_none_missing(self):
        self.assertEqual(self.run_with(self.SRCINFO, 0)[0], [])
        self.assertEqual(self.run_with("pkgbase = app\n\npkgname = app\n")[:2], ([], []))

    def test_option_like_or_odd_dependency_refused_pacman_not_run(self):
        for odd in ("--config=/tmp/x", "-Syu", "-libX11.so", "a b", "x>=", "x;id", ".x", "x/y"):
            got, calls, said = self.run_with(f"pkgbase = app\n\tmakedepends = {odd}\n")
            self.assertIsNone(got, odd)
            self.assertEqual(calls, [], odd)
            self.assertIn("build dependency Omabump does not hand pacman", said[0], odd)

    def test_upper_case_sonames_are_dependencies(self):
        srcinfo = ("pkgbase = app\n\tdepends = libX11.so\n\tdepends = libQt6Core.so=6-64\n"
                   "\tdepends = libFLAC.so=12-64\n\tmakedepends = Foo\n")
        got, calls, said = self.run_with(srcinfo, 127, "libFLAC.so=12-64\n")
        self.assertEqual((got, said), (["libFLAC.so=12-64"], []))
        self.assertEqual(calls[0][0][3:], ["libX11.so", "libQt6Core.so=6-64", "libFLAC.so=12-64", "Foo"])

    def test_checkdepends_only_when_the_checks_run(self):
        self.assertEqual(route_build.srcinfo_deps(self.SRCINFO, "x86_64", checks=False),
                         ["glibc", "libfoo.so=1-64", "nodejs>=20", "nasm"])

    def test_pacman_answer_it_was_not_asked_is_a_failure(self):
        got, _, said = self.run_with(self.SRCINFO, 127, "something-else\n")
        self.assertIsNone(got)
        self.assertIn("pacman -T could not say", said[0])


class BuildKeyring(unittest.TestCase):
    def test_a_keyring_name_taken_is_not_this_runs(self):
        # Another run's keyring under the same name: refused as not made,
        # which tells Build now not to remove it on the way out.
        with tempfile.TemporaryDirectory() as d:
            home = os.path.join(d, "gnupg.abcdef")
            os.mkdir(home, 0o700)
            with open(os.path.join(home, "pubring.kbx"), "w") as f:
                f.write("theirs")
            with self.assertRaises(KeyringNotMade) as cm:
                recipe_keyring(None, "0" * 40, "app", home, [])
            self.assertIsInstance(cm.exception, KeyError_)
            self.assertTrue(os.path.exists(os.path.join(home, "pubring.kbx")))

    def test_a_keyring_stopped_part_way_goes(self):
        def stopped(clone, rev, recipe, home, fprs):
            os.mkdir(home, 0o700)
            raise procs.Signalled(signal.SIGINT)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(route_build, "recipe_keyring", stopped):
            run = types.SimpleNamespace(env=types.SimpleNamespace(cache_dir=d), clone=None, pkg="app", io=Output())
            with self.assertRaises(procs.Signalled), route_build._keyring(run, "0" * 40, []):
                self.fail("the block ran without a keyring")
            self.assertEqual(os.listdir(d), [])


class CredentialKept(unittest.TestCase):
    """Build now's cleanup beside a credential sudo -k did not clear: no
    git and no gpgconf runs, and what stays is named."""

    def leave(self, forget_rc):
        """What the clone's and the keyring's blocks ran on the way out of
        an install that left a credential, and what they said."""
        ran, said = [], []
        with tempfile.TemporaryDirectory() as d:
            clone = types.SimpleNamespace(git=lambda *a: ran.append("git " + a[0]) or procs.Result(0, b"", b""))
            run = types.SimpleNamespace(env=types.SimpleNamespace(cache_dir=d, pkgs_dir="/clone"), clone=clone, pkg="app",
                                        io=types.SimpleNamespace(err=said.append), sudo=install.Sudo())
            with mock.patch.object(route_build, "recipe_keyring", lambda *a: os.mkdir(a[3], 0o700)), \
                    mock.patch.object(route_build, "_drop_index", return_value=True), \
                    mock.patch.object(procs, "run", lambda argv, **_: ran.append(argv[0])), \
                    mock.patch.object(privileged, "forget", return_value=forget_rc), \
                    mock.patch.object(sys, "stderr"):
                with route_build._checkout(run, "0" * 40), route_build._keyring(run, "0" * 40, []):
                    ran.clear()
                    run.sudo.cached = True
        return ran, said

    def test_nothing_runs_while_sudo_k_fails(self):
        ran, said = self.leave(1)
        self.assertEqual(ran, [])
        self.assertEqual(len(said), 2, said)
        self.assertIn("so the recipe keyring stays in ", said[0])
        self.assertIn("so /clone/pkgbuilds/app stays as built", said[1])

    def test_both_go_once_it_works(self):
        self.assertEqual(self.leave(0), (["gpgconf", "git checkout", "git clean"], []))


class HungUpTerminal(unittest.TestCase):
    def test_a_line_the_terminal_cannot_take_is_lost_and_the_run_goes_on(self):
        class Dead:
            def write(self, _):
                raise OSError(errno.EIO, "Input/output error")
            flush = write

        saved = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = Dead()
        try:
            Output().out("a", "b")
            Output().err("c")
        finally:
            sys.stdout, sys.stderr = saved


class Usage(unittest.TestCase):
    def test_no_package_after_the_options(self):
        for argv in (["--prepare", "--switch"], [], ["--build", ""], ["--other", "x"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(Stop) as cm:
                parse_args(argv, Output())
            self.assertEqual((cm.exception.code, err.getvalue()), (2, USAGE + "\n"), argv)

    def test_the_options_and_the_package(self):
        req = parse_args(["--prepare", "--build", "app"], Output())
        self.assertEqual((req.pkg, req.prepare, req.switch, req.build, req.action), ("app", True, False, True,
                                                                                     "Build now"))
        self.assertEqual(parse_args(["--switch", "app"], Output()).action, "Update")


if __name__ == "__main__":
    unittest.main()


class KeysKept(unittest.TestCase):
    """After bin/sync-upstream: the synced recipe's validpgpkeys, as
    makepkg --printsrcinfo lists them, must still hold every key the pinned
    commit's lists, or the build refuses (a sync that drops a key would
    make makepkg take sources no key it trusts signed)."""

    A, B = "A" * 40, "B" * 40

    def keys_kept(self, srcinfo):
        said = []
        io_ = types.SimpleNamespace(refuse=lambda m: (said.append(m), (_ for _ in ()).throw(Stop(1))),
                                    die=lambda m: (said.append(m), (_ for _ in ()).throw(Stop(1))))
        run = types.SimpleNamespace(pkg="app", io=io_)
        asked = []

        def read(run_, recipe_dir, keyring, *args, quiet=False):
            asked.append((recipe_dir, keyring, args, quiet))
            return srcinfo
        try:
            with mock.patch.object(route_build, "mkpkg_read", read):
                route_build._keys_kept(run, [self.A, self.B], "/recipe", "/keyring")
        except Stop:
            pass
        self.assertEqual(asked, [("/recipe", "/keyring", ("--printsrcinfo",), True)])
        return said

    def srcinfo(self, *keys):
        return ("pkgbase = app\n\tpkgver = 1\n" + "".join(f"\tvalidpgpkeys = {k}\n" for k in keys)
                + "\npkgname = app\n")

    def test_kept_and_added_pass(self):
        self.assertEqual(self.keys_kept(self.srcinfo(self.B.lower(), self.A, "C" * 40)), [])

    def test_a_key_taken_out_refuses(self):
        self.assertEqual(self.keys_kept(self.srcinfo(self.A)),
                         [f"bin/sync-upstream took {self.B} out of the app recipe's validpgpkeys, which the pinned "
                          "commit lists; not building"])

    def test_all_taken_out_refuses(self):
        self.assertEqual(len(self.keys_kept(self.srcinfo())), 1)

    def test_an_entry_not_a_fingerprint_refuses(self):
        self.assertEqual(self.keys_kept(self.srcinfo(self.A, self.B, "F0134EE680CAC571")),
                         ["the app recipe after bin/sync-upstream: validpgpkeys lists 'F0134EE680CAC571', not a "
                          "40-hex fingerprint; not building"])

    def test_srcinfo_failing_refuses(self):
        self.assertEqual(self.keys_kept(None), ["makepkg --printsrcinfo failed on the app recipe after "
                                                "bin/sync-upstream; not building"])


@unittest.skipUnless(os.path.isfile("/usr/bin/makepkg") and os.path.isfile("/etc/makepkg.conf"),
                     "makepkg is not installed")
@unittest.skipIf(os.geteuid() == 0, "makepkg refuses to run as root")
class KeysKeptAsBashReadsThem(unittest.TestCase):
    """The synced recipe read by the system's own makepkg --printsrcinfo:
    a recipe whose text still names the keys, but which bash leaves without
    them, refuses, as a line parser would not have."""

    A, B = "A" * 40, "B" * 40

    def keys_kept(self, pkgbuild):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        recipe = os.path.join(d, "recipe")
        os.makedirs(recipe)
        with open(os.path.join(recipe, "PKGBUILD"), "w", encoding="utf-8") as f:
            f.write("pkgname=app\npkgver=1.0\npkgrel=1\narch=(any)\n" + pkgbuild)
        said = []
        io_ = types.SimpleNamespace(refuse=lambda m: (said.append(m), (_ for _ in ()).throw(Stop(1))),
                                    die=lambda m: (said.append(m), (_ for _ in ()).throw(Stop(1))))
        run = types.SimpleNamespace(pkg="app", io=io_, env=types.SimpleNamespace(cache_dir=os.path.join(d, "cache")))
        home = os.path.join(d, "home")
        # Your own makepkg configuration stays out of it.
        env = {"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config")}
        try:
            with mock.patch.dict(os.environ, env):
                route_build._keys_kept(run, [self.A, self.B], recipe, os.path.join(d, "gnupg"))
        except Stop:
            pass
        return said

    def test_keys_bash_keeps_pass(self):
        self.assertEqual(self.keys_kept(f"validpgpkeys=('{self.A}')\nvalidpgpkeys+=('{self.B}')\n"), [])

    def test_reset_by_a_later_assignment_refuses(self):
        self.assertEqual(len(self.keys_kept(f"validpgpkeys=('{self.A}' '{self.B}')\nvalidpgpkeys=()\n")), 1)

    def test_unset_after_the_array_refuses(self):
        self.assertEqual(len(self.keys_kept(f"validpgpkeys=('{self.A}' '{self.B}'); unset validpgpkeys\n")), 1)


class RunsCheck(unittest.TestCase):
    """Whether makepkg -fC runs the recipe's check(), so that Build now
    installs its checkdepends only then, as makepkg -s would: a check
    function in the recipe, and BUILDENV not ending on !check."""

    SYSTEM = "#-- BUILDENV=(!distcc !color !ccache check !sign)\nBUILDENV=(!distcc color !ccache check !sign)\n"
    WITH = "pkgname=app\nbuild() { make; }\ncheck() {\n  make test\n}\n"

    def test_a_recipe_with_check_and_checks_on(self):
        self.assertTrue(route_build.runs_check(self.WITH, [self.SYSTEM]))
        for form in ("check () {", "function check {", "  function check() {", "check(){"):
            self.assertTrue(route_build.runs_check(f"pkgname=app\n{form} :; }}\n", [self.SYSTEM]), form)

    def test_no_check_function(self):
        for text in ("pkgname=app\nbuild() { make check; }\n", "pkgname=app\nprecheck() { :; }\n",
                     "pkgname=app\n# check() { :; }\n"):
            self.assertFalse(route_build.runs_check(text, [self.SYSTEM]), text)

    def test_checks_off_in_your_configuration(self):
        for mine in ("BUILDENV=(!distcc color !ccache !check !sign)\n", "BUILDENV+=('!check')\n",
                     "BUILDENV=(\n  !distcc\n  !check # no tests\n)\n"):
            self.assertFalse(route_build.runs_check(self.WITH, [self.SYSTEM, mine]), mine)
        self.assertTrue(route_build.runs_check(self.WITH, [self.SYSTEM, "BUILDENV+=(!check check)\n"]))

    def test_a_recipe_that_sets_buildenv_counts_as_checks_on(self):
        # makepkg decides after sourcing the recipe.
        self.assertTrue(route_build.runs_check(self.WITH + "BUILDENV+=(check)\n",
                                               [self.SYSTEM, "BUILDENV+=(!check)\n"]))

    def test_control_flow_in_the_configuration_counts_as_checks_on(self):
        # bash leaves check on here; a reader of plain assignments would
        # take the !check inside the if.
        for mine in ("BUILDENV=(check)\nif false; then\n  BUILDENV=(!check)\nfi\n",
                     "[[ -n $NOCHECK ]] && BUILDENV+=(!check)\n",
                     "for x in 1; do BUILDENV+=(!check); done\n"):
            self.assertIsNone(route_build.buildenv([self.SYSTEM, mine]), mine)
            self.assertTrue(route_build.runs_check(self.WITH, [self.SYSTEM, mine]), mine)

    def test_check_defined_on_a_line_with_other_code_or_at_run_time(self):
        for text in ("pkgname=app\nbuild() { make; }; check() { make test; }\n",
                     "pkgname=app\neval 'check() { make test; }'\n",
                     "pkgname=app\nsource ./more.sh\n"):
            self.assertTrue(route_build.runs_check(text, [self.SYSTEM]), text)

    def test_a_form_it_does_not_read_counts_as_checks_on(self):
        for mine in ('BUILDENV=("${BUILDENV[@]/check/!check}")\n', "BUILDENV[3]=!check\n",
                     "BUILDENV=(!check); BUILDENV+=(check)\n", "BUILDENV=(!check\n"):
            self.assertIsNone(route_build.buildenv([self.SYSTEM, mine]), mine)
            self.assertTrue(route_build.runs_check(self.WITH, [self.SYSTEM, mine]), mine)
