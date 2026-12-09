"""omabump.install, switch, installed_now and route_build: what no install
run reaches through the contract stubs. A switch's conflicts read from a
recipe's per-architecture fields (the makepkg stub prints the plain ones
only) and from a package pacman cannot read; the -Qi / --printsrcinfo
parsers; InstalledNow.why_not; the owners a built package may carry; and
what the makepkg.conf a Build now writes makes of your PACMAN_AUTH, sourced
by bash as makepkg sources it."""

import contextlib
import errno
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

from omabump import procs, route_build, staging, switch
from omabump.install import USAGE, parse_args
from omabump.installed_now import InstalledNow
from omabump.output import Output, Stop
from omabump.signature import KeyError_, KeyringNotMade, recipe_keyring
from omabump.switch import qi_names, srcinfo_values


def qi(name, provides="None", conflicts="None"):
    return f"Name            : {name}\nProvides        : {provides}\nConflicts With  : {conflicts}\n"


class Parsers(unittest.TestCase):
    def test_qi_names(self):
        info = "Name            : x\nProvides        : a=1  b>=2 c<3\nConflicts With  : None\n"
        self.assertEqual(qi_names("Provides", info), ["a", "b", "c"])
        self.assertEqual(qi_names("Conflicts With", info), [])
        self.assertEqual(qi_names("Replaces", info), [])

    def test_srcinfo_values(self):
        srcinfo = ("pkgbase = p\n\tconflicts = a>=1\n\tconflicts_x86_64 = b\n\tconflicts_armv7h = c\n"
                   "\tprovides = d=2\n\nconflicts = not-indented\npkgname = p\n")
        self.assertEqual(srcinfo_values(srcinfo, "conflicts"), ["a"])
        self.assertEqual(srcinfo_values(srcinfo, "conflicts(_x86_64)?"), ["a", "b"])
        self.assertEqual(srcinfo_values(srcinfo, "conflicts(_[a-z0-9_]*)?"), ["a", "b", "c"])
        self.assertEqual(srcinfo_values(srcinfo, "provides(_x86_64)?"), ["d"])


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


def make_run(pkg, installed_name, arch="x86_64"):
    return types.SimpleNamespace(pkg=pkg, installed_name=installed_name, net=Net(arch),
                                 env=types.SimpleNamespace(tool_dir="/usr/bin"))


class SwitchConflicts(unittest.TestCase):
    """switch.conflicts: 0 when one package declares a conflict with the
    other, 1 when neither does, 2 when pacman or makepkg cannot say."""

    def setUp(self):
        self.saved = procs.run
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        procs.run = self.saved
        shutil.rmtree(self.dir)

    def conflicts(self, old_qi, srcinfo, arch="x86_64", old_rc=0):
        procs.run = FakeRun({("pacman", "-Qi"): (old_rc, old_qi)})
        return switch.conflicts(make_run("testpkg", "testpkg-bin", arch), self.dir, srcinfo)

    @staticmethod
    def recipe(line):
        return f"pkgbase = testpkg\n\t{line}\n\npkgname = testpkg\n"

    def test_recipe_plain_conflicts(self):
        self.assertEqual(self.conflicts(qi("testpkg-bin"), self.recipe("conflicts = testpkg-bin")), 0)

    def test_recipe_conflicts_of_this_architecture(self):
        self.assertEqual(self.conflicts(qi("testpkg-bin"), self.recipe("conflicts_x86_64 = testpkg-bin")), 0)

    def test_recipe_not_another_architectures(self):
        self.assertEqual(self.conflicts(qi("testpkg-bin"), self.recipe("conflicts_armv7h = testpkg-bin")), 1)

    def test_recipe_provides_of_this_architecture_the_old_one_conflicts_with(self):
        self.assertEqual(self.conflicts(qi("testpkg-bin", conflicts="newapi"), self.recipe("provides_x86_64 = newapi=2")), 0)

    def test_recipe_odd_architecture_takes_every_one(self):
        self.assertEqual(self.conflicts(qi("testpkg-bin"), self.recipe("conflicts_armv7h = testpkg-bin"), arch="x86-64"), 0)

    def test_recipe_makepkg_failed(self):
        self.assertEqual(self.conflicts(qi("testpkg-bin"), None), 2)

    def test_old_package_unreadable(self):
        self.assertEqual(self.conflicts("", self.recipe("conflicts = testpkg-bin"), old_rc=1), 2)

    def test_package_pacman_cannot_read(self):
        pkg = os.path.join(self.dir, "new.pkg.tar")
        with open(pkg, "w") as f:
            f.write("not a package")
        procs.run = FakeRun({("pacman", "-Qi"): (0, qi("testapp-bin"))})  # -Qip fails
        self.assertEqual(switch.conflicts(make_run("testapp", "testapp-bin"), pkg), 2)


class GuardVersion(unittest.TestCase):
    def guard(self, full, switch, installed="testapp 1.0.0-1"):
        now = InstalledNow(None, Output(), "testapp", "repo", "testapp", "1.0.0-1", switch)
        now.package = lambda name: installed if name == "testapp" else None
        return now.why_not(full)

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

    def run_with(self, srcinfo, rc=0, missing=""):
        calls = []

        def fake(argv, **kw):
            calls.append((argv, kw.get("env")))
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
