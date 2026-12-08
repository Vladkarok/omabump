"""omabump.install and route_build: what no install run reaches through the
contract stubs. A switch's conflicts read from a recipe's per-architecture
fields (the makepkg stub prints the plain ones only) and from a package
pacman cannot read; the -Qi / --printsrcinfo parsers; guard_version; the
owners a built package may carry; and what the makepkg.conf a Build now
writes makes of your PACMAN_AUTH, sourced by bash as makepkg sources it."""

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest

from omabump import procs, route_build, staging
from omabump.install import Run, qi_names, srcinfo_values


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
        rc, text = self.answers.get(tuple(argv[:2]), (1, ""))
        return procs.Result(rc, text.encode(), b"")


class Net:
    def __init__(self, arch):
        self.arch = arch


def make_run(pkg, installed_name, arch="x86_64"):
    run = Run.__new__(Run)
    run.pkg, run.installed_name, run.net = pkg, installed_name, Net(arch)
    return run


class SwitchConflicts(unittest.TestCase):
    """switch_conflicts: 0 when one package declares a conflict with the
    other, 1 when neither does, 2 when pacman or makepkg cannot say."""

    def setUp(self):
        self.saved = procs.run
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        procs.run = self.saved
        shutil.rmtree(self.dir)

    def conflicts(self, old_qi, srcinfo, arch="x86_64", old_rc=0):
        procs.run = FakeRun({("pacman", "-Qi"): (old_rc, old_qi)})
        return make_run("testpkg", "testpkg-bin", arch).switch_conflicts(self.dir, srcinfo)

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
        self.assertEqual(make_run("testapp", "testapp-bin").switch_conflicts(pkg), 2)


class GuardVersion(unittest.TestCase):
    def guard(self, full, switch, installed="testapp 1.0.0-1"):
        run = make_run("testapp", "testapp")
        run.switch = switch
        run.installed_package = lambda name: installed if name == "testapp" else None
        return run.guard_version(full)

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
        self.assertEqual(staging.foreign_owners(self.tar("ok.tar", self.OK)), [])

    def test_three_shown_then_a_count(self):
        bad = self.OK + [(p, 1001, 1001) for p in ("opt/", "opt/a b/", "opt/a b/f1", "opt/a b/f2", "opt/a b/f3", "opt/a b/f4")]
        self.assertEqual(staging.foreign_owners(self.tar("bad.tar", bad)),
                         ["1001:1001 opt/", "1001:1001 opt/a b/", "1001:1001 opt/a b/f1", "and 3 more"])

    def test_escapes(self):
        self.assertEqual(staging.foreign_owners(self.tar("esc.tar", self.OK + [("x\x1b[31m", 1000, 0)])),
                         ["1000:0 x\\033[31m"])

    def test_junk(self):
        junk = os.path.join(self.dir, "junk.tar")
        with open(junk, "w") as f:
            f.write("not a package")
        self.assertIsNone(staging.foreign_owners(junk))


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class PacmanAuth(unittest.TestCase):
    """The makepkg.conf Build now writes, sourced as makepkg sources it,
    after yours: a sudo gets -k (so no credential is cached for the
    recipe's code), doas, run0 and the rest stay yours, and with no
    PACMAN_AUTH and no sudo makepkg makes its own choice."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.conf = os.path.join(cls.dir, "makepkg.conf")
        with open(cls.conf, "w") as f:
            f.write(route_build.MAKEPKG_CONF)
        cls.home = os.path.join(cls.dir, "home")
        os.makedirs(os.path.join(cls.home, ".config", "pacman"))
        cls.with_sudo = os.path.join(cls.dir, "pa-sudo")
        cls.no_sudo = os.path.join(cls.dir, "pa-nosudo")
        os.makedirs(cls.with_sudo)
        os.makedirs(cls.no_sudo)
        sudo = os.path.join(cls.with_sudo, "sudo")
        with open(sudo, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(sudo, 0o755)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def auth(self, yours, sudo=True):
        with open(os.path.join(self.home, ".config", "pacman", "makepkg.conf"), "w") as f:
            f.write(yours + "\n")
        env = {"HOME": self.home, "XDG_CONFIG_HOME": os.path.join(self.home, ".config"), "LC_ALL": "C"}
        r = subprocess.run([shutil.which("bash"), "-c",
                            'PATH=$2; source "$1" >/dev/null 2>&1 || echo "source failed:"; echo "${PACMAN_AUTH[*]}"',
                            "_", self.conf, self.with_sudo if sudo else self.no_sudo],
                           env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        return r.stdout.rstrip("\n")

    def test_the_same_text_as_the_bash_installer_writes(self):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(root, "bin", "omabump-install"), encoding="utf-8") as f:
            text = f.read()
        start = text.index("cat >\"$cache_dir/makepkg.conf\" <<'EOF'\n") + len("cat >\"$cache_dir/makepkg.conf\" <<'EOF'\n")
        self.assertEqual(route_build.MAKEPKG_CONF, text[start:text.index("\nEOF\n", start) + 1])

    def test_none_gives_sudo_k(self):
        self.assertEqual(self.auth("PACMAN_AUTH=()"), "sudo -k")
        self.assertEqual(self.auth("unset PACMAN_AUTH"), "sudo -k")

    def test_none_and_no_sudo_left_empty(self):
        self.assertEqual(self.auth("PACMAN_AUTH=()", sudo=False), "")
        self.assertEqual(self.auth("set -u\nPACMAN_AUTH=()", sudo=False), "")

    def test_sudo_gets_k(self):
        self.assertEqual(self.auth("PACMAN_AUTH=(sudo)"), "sudo -k")
        self.assertEqual(self.auth("PACMAN_AUTH=(/usr/bin/sudo)"), "/usr/bin/sudo -k")

    def test_a_string_is_one_word(self):
        self.assertEqual(self.auth("PACMAN_AUTH=sudo"), "sudo -k")
        self.assertEqual(self.auth("PACMAN_AUTH=/usr/bin/sudo"), "/usr/bin/sudo -k")

    def test_k_goes_first(self):
        self.assertEqual(self.auth('PACMAN_AUTH=(sudo -p "enter -k" %c)'), "sudo -k -p enter -k %c")
        self.assertEqual(self.auth("PACMAN_AUTH=(sudo --preserve-env %c)"), "sudo -k --preserve-env %c")

    def test_k_there_already(self):
        self.assertEqual(self.auth("PACMAN_AUTH=(sudo -k)"), "sudo -k")
        self.assertEqual(self.auth("PACMAN_AUTH=(sudo --reset-timestamp)"), "sudo --reset-timestamp")

    def test_others_stay(self):
        self.assertEqual(self.auth("PACMAN_AUTH=(doas)"), "doas")
        self.assertEqual(self.auth("PACMAN_AUTH=(run0 --background=)"), "run0 --background=")


class BuildKeyring(unittest.TestCase):
    def test_a_keyring_name_taken_is_not_this_runs(self):
        # Another run's keyring under the same name: refused as not made,
        # which tells Build now not to remove it on the way out.
        from omabump.signature import KeyError_, KeyringNotMade, recipe_keyring
        with tempfile.TemporaryDirectory() as d:
            home = os.path.join(d, "gnupg.abcdef")
            os.mkdir(home, 0o700)
            with open(os.path.join(home, "pubring.kbx"), "w") as f:
                f.write("theirs")
            with self.assertRaises(KeyringNotMade) as cm:
                recipe_keyring(None, "0" * 40, "app", home, [])
            self.assertIsInstance(cm.exception, KeyError_)
            self.assertTrue(os.path.exists(os.path.join(home, "pubring.kbx")))


class HungUpTerminal(unittest.TestCase):
    def test_a_line_the_terminal_cannot_take_is_lost_and_the_run_goes_on(self):
        import errno
        import sys

        class Dead:
            def write(self, _):
                raise OSError(errno.EIO, "Input/output error")
            flush = write

        saved = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = Dead()
        try:
            Run.out(None, "a", "b")
            Run.err(None, "c")
        finally:
            sys.stdout, sys.stderr = saved


class Usage(unittest.TestCase):
    # bash's ${1:?usage} exits 1 with the shell's own error (DIFFS.md).
    def test_no_package_after_the_options(self):
        import contextlib
        from omabump.install import USAGE, Stop
        for argv in (["--prepare", "--switch"], [], ["--build", ""]):
            run = Run.__new__(Run)
            run.prepare = run.switch = run.build = False
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(Stop) as cm:
                Run.args(run, argv)
            self.assertEqual((cm.exception.code, err.getvalue()), (2, USAGE + "\n"), argv)


if __name__ == "__main__":
    unittest.main()
