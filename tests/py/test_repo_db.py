"""omabump.repo: Omarchy's repo [omarchy], its Server from pacman-conf and
its database (repo_server_find, repo_entry_ok, repo_db_entries, repo_load,
repo_lookup), and the URL of a package file in it (repo_file_url, in
route_repo). Its signature checks are tests/py/test_install_helpers.py's PackageSignature and StatusVerdict,
its repo rows tests/py/test_rows.py's RepoRow."""

import hashlib
import io
import os
import shutil
import tarfile
import types
import unittest
from unittest import mock

from omabump import install, procs, repo, route_repo
from omabump.output import Stop
from unit_helpers import Scratch, ServedNet

ARCH = "x86_64"
SUM64 = "a" * 64

# pacman-conf as Omarchy's pacman.conf answers it: SERVERS for --repo
# omarchy Server, exit 1 (not configured) when that is empty.
PACMAN_CONF = r'''[ "$*" = "--repo omarchy Server" ] || exit 2
[ "${SERVERS:-}" != broken ] || { printf 'error: config file /etc/x.conf could not be read: No such\033[2J file\nerror parsing /etc/pacman.conf\n' >&2; exit 1; }
[ -n "${SERVERS:-}" ] || { echo "error: repo 'omarchy' not configured" >&2; exit 1; }
printf '%s\n' "$SERVERS"
'''


def repo_db(*entries):
    """A database as Omarchy's repo serves it (a compressed tar of
    <name>-<version>/desc) from entries (name, version[, file[, extra]]),
    the file this architecture's by default; extra "twice" gives the desc a
    second %NAME%, a 64-hex its sha256 (the file name's own otherwise)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for e in entries:
            name, version = e[0], e[1]
            file = e[2] if len(e) > 2 and e[2] else f"{name}-{version}-{ARCH}.pkg.tar.zst"
            extra = e[3] if len(e) > 3 else ""
            desc = f"%FILENAME%\n{file}\n\n%NAME%\n{name}\n\n"
            if extra == "twice":
                desc += f"%NAME%\n{name}-other\n\n"
            sha = extra if len(extra) == 64 else hashlib.sha256(file.encode()).hexdigest()
            desc += f"%VERSION%\n{version}\n\n%SHA256SUM%\n{sha}\n\n%CSIZE%\n100\n\n"
            data = desc.encode()
            info = tarfile.TarInfo(f"{name}-{version}/desc")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


DB = repo_db(("crush-bin", "0.20.0-1"), ("crush-bin-debug", "0.21.0-1"), ("cursor-cli", "1:2026.11.22.1.e9042b2-2"),
             ("dup", "1.0-1", "dup-1.0-1-any.pkg.tar.zst", "twice"), ("evil", "1.0-1", "../evil-1.0-1-any.pkg.tar.zst"))
SERVER = "https://pkgs.example/edge/x86_64"


class EntryOk(unittest.TestCase):
    def test_the_package_file_of_that_name_version_and_architecture_or_any(self):
        for args in (("crush-bin", "0.20.0-1", f"crush-bin-0.20.0-1-{ARCH}.pkg.tar.zst"),
                     ("x", "1.0-1", "x-1.0-1-any.pkg.tar.xz"),
                     ("cursor-cli", "1:2026.11.22.1.e9042b2-2", f"cursor-cli-1:2026.11.22.1.e9042b2-2-{ARCH}.pkg.tar.zst")):
            self.assertTrue(repo.entry_ok(*args, SUM64, ARCH), args)

    def test_another_names_versions_or_architectures_file_a_path_an_odd_extension_or_sum(self):
        for args in (("crush-bin", "0.20.0-1", "crush-bin-debug-0.20.0-1-any.pkg.tar.zst", SUM64),
                     ("x", "1.0-1", "x-1.0-2-any.pkg.tar.zst", SUM64),
                     ("x", "1.0-1", "x-1.0-1-otherarch.pkg.tar.zst", SUM64),
                     ("x", "1.0-1", "../x-1.0-1-any.pkg.tar.zst", SUM64),
                     ("x", "1.0-1", "a/x-1.0-1-any.pkg.tar.zst", SUM64),
                     ("x", "1.0-1", "x-1.0-1-any.pkg.tar.sh", SUM64),
                     ("x", "1.0-1", "x-1.0-1-any.pkg.tar.zst", SUM64.upper()),
                     ("x", "1.0", "x-1.0-any.pkg.tar.zst", SUM64),
                     ("-x", "1.0-1", "-x-1.0-1-any.pkg.tar.zst", SUM64)):
            self.assertFalse(repo.entry_ok(*args, ARCH), args)

    def test_name_and_full_version_bounded(self):
        n128, v128 = "a" * 128, "1.0-" + "1" * 124
        self.assertTrue(repo.entry_ok(n128, v128, f"{n128}-{v128}-any.pkg.tar.zst", SUM64, ARCH))
        self.assertFalse(repo.entry_ok(n128 + "b", "1.0-1", f"{n128}b-1.0-1-any.pkg.tar.zst", SUM64, ARCH))
        self.assertFalse(repo.entry_ok("x", v128 + "1", f"x-{v128}1-any.pkg.tar.zst", SUM64, ARCH))
        long_rel = "1" * 140000
        self.assertFalse(repo.entry_ok("x", f"1.0-{long_rel}", f"x-1.0-{long_rel}-any.pkg.tar.zst", SUM64, ARCH))


class PacmanConf(Scratch):
    def setUp(self):
        super().setUp()
        self.program("pacman-conf", PACMAN_CONF)

    def world(self, servers):
        return mock.patch.dict(os.environ, {"SERVERS": servers,
                                            "PATH": self.path("bin") + ":" + os.environ.get("PATH", "/usr/bin:/bin")})


class ServerFind(PacmanConf):
    def find(self, servers):
        r = repo.Repo()
        with self.world(servers):
            rc = r.server_find()
        return rc, r.server or r.error

    def test_the_first_https_server_less_its_trailing_slash(self):
        self.assertEqual(self.find("http://mirror.example/x86_64\nhttps://pkgs.omarchy.org/edge/x86_64/\n"
                                   "https://other.example/x86_64"), (0, "https://pkgs.omarchy.org/edge/x86_64"))

    def test_a_server_with_odd_characters_is_passed_over(self):
        self.assertEqual(self.find('https://a.example/x 86\nhttps://a.example/../x\nhttps://a.example/"x"\n'
                                   "https://b.example/x86_64"), (0, "https://b.example/x86_64"))

    def test_no_such_repo_said_so(self):
        self.assertEqual(self.find(""), (1, "No [omarchy] repo in pacman.conf"))

    def test_no_https_server_said_so(self):
        self.assertEqual(self.find("http://mirror.example/x86_64"), (1, "No https Server for [omarchy] in pacman.conf"))

    def test_a_pacman_conf_it_cannot_read_its_first_line_why_control_bytes_gone(self):
        self.assertEqual(self.find("broken"), (2, "pacman-conf could not read pacman.conf: error: config file "
                                                  "/etc/x.conf could not be read: No such[2J file"))


class DbEntries(unittest.TestCase):
    def test_each_package_by_its_exact_name_a_field_twice_or_an_odd_file_name_drops_it(self):
        with tarfile.open(fileobj=io.BytesIO(DB)) as tar:
            text = "".join(tar.extractfile(m).read().decode() for m in tar.getmembers())
        got = sorted(f"{n} {v}" for n, v, _, _ in repo.db_entries(text, ARCH))
        self.assertEqual(got, ["crush-bin 0.20.0-1", "crush-bin-debug 0.21.0-1", "cursor-cli 1:2026.11.22.1.e9042b2-2"])

    def test_a_database_with_no_package_omabump_takes(self):
        self.assertEqual(repo.db_entries("%CSIZE%\n", ARCH), [])


@unittest.skipIf(shutil.which("bsdtar") is None, "bsdtar is not installed")
class Load(PacmanConf):
    def load(self, pkg, db=DB, servers=SERVER):
        """repo_load and repo_lookup: (state, found, error, the fetches with
        their size bound)."""
        net = ServedNet({f"{SERVER}/omarchy.db": db} if db is not None else {})
        r = repo.Repo()
        with self.world(servers):
            r.load(net, ARCH)
        return r.state, r.lookup(pkg), r.error, [f"{s} {c.split()[-1]}" for s, c in zip(net.sizes, net.calls)]

    def test_one_fetch_of_the_database_bounded_crush_bin_is_not_crush_bin_debug(self):
        state, found, error, fetched = self.load("crush-bin")
        self.assertEqual((state, found[:2], error), ("ready", ("0.20.0-1", f"crush-bin-0.20.0-1-{ARCH}.pkg.tar.zst"), ""))
        self.assertEqual(found[2], hashlib.sha256(found[1].encode()).hexdigest())
        self.assertEqual(fetched, [f"8M {SERVER}/omarchy.db"])

    def test_the_epochs_version_and_file_as_the_database_names_them(self):
        self.assertEqual(self.load("cursor-cli")[1][:2],
                         ("1:2026.11.22.1.e9042b2-2", f"cursor-cli-1:2026.11.22.1.e9042b2-2-{ARCH}.pkg.tar.zst"))

    def test_a_package_the_repo_does_not_have(self):
        self.assertEqual(self.load("crush")[:3], ("ready", None, ""))

    def test_a_name_listed_twice_is_none(self):
        db = repo_db(("twin", "1.0-1"), ("twin", "1.1-1"))
        self.assertEqual(self.load("twin", db)[:2], ("ready", None))

    def test_no_such_repo_none_and_nothing_fetched(self):
        self.assertEqual(self.load("crush-bin", servers=""), ("none", None, "No [omarchy] repo in pacman.conf", []))

    def test_a_pacman_conf_it_cannot_read_failed_nothing_fetched(self):
        self.assertEqual(self.load("crush-bin", servers="broken"),
                         ("failed", None, "pacman-conf could not read pacman.conf: error: config file /etc/x.conf "
                                          "could not be read: No such[2J file", []))

    def test_a_database_that_cannot_be_fetched(self):
        self.assertEqual(self.load("crush-bin", db=None),
                         ("failed", None, f"could not fetch Omarchy's repo database from {SERVER} (curl exit 22)",
                          [f"8M {SERVER}/omarchy.db"]))

    def test_one_that_cannot_be_read(self):
        self.assertEqual(self.load("crush-bin", db=b"not an archive")[:3],
                         ("failed", None, f"Omarchy's repo database from {SERVER} could not be read"))

    def test_one_with_no_package_omabump_takes(self):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            info = tarfile.TarInfo("x-1/desc")
            info.size = 8
            tar.addfile(info, io.BytesIO(b"%CSIZE%\n"))
        self.assertEqual(self.load("x", db=buf.getvalue())[0], "failed")

    def test_lookup_before_a_load_is_none(self):
        self.assertIsNone(repo.Repo().lookup("crush-bin"))


class FileUrl(unittest.TestCase):
    """repo_file_url: the package file's URL on the repo's server."""

    def url(self, server, name):
        run = install.Run(types.SimpleNamespace(plugin_dir="/nonexistent", cache_dir="/nonexistent/cache"),
                          types.SimpleNamespace(base=""))
        run.pkg, run.req.prepare, run.repo.server = "cursor-cli", True, server
        run.now = types.SimpleNamespace(replaces_other=False)
        out = []
        run.io.out = lambda *lines: out.extend(lines)

        def stop(*lines):
            raise Stop(0)
        run.io.prepare_stop = stop
        with mock.patch.object(route_repo.staging, "stage_and_install"):
            with self.assertRaises(Stop):
                route_repo._install_file(run, "1:2.0-1", name, SUM64)
        return next(x for x in out if x.startswith("Package: "))[len("Package: "):]

    def test_an_epochs_colon_is_percent_encoded(self):
        self.assertEqual(self.url("https://pkgs.example/x", "cursor-cli-1:2.0-1-any.pkg.tar.zst"),
                         "https://pkgs.example/x/cursor-cli-1%3A2.0-1-any.pkg.tar.zst")

    def test_a_name_without_an_epoch_as_it_is(self):
        self.assertEqual(self.url("https://pkgs.example/x", "x-1.0+b~1-1-x86_64.pkg.tar.zst"),
                         "https://pkgs.example/x/x-1.0+b~1-1-x86_64.pkg.tar.zst")


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(shutil.which("bsdtar") is None, "bsdtar is not installed")
class ToolsByPath(PacmanConf):
    """In the installer (env.tools_by_path), pacman-conf and bsdtar run by
    their path in env.tool_dir, with nothing of your environment but the
    locale (procs.tool_env); the checker's Repo finds them on PATH."""

    def test_the_installers_repo_runs_them_by_path(self):
        tools = self.path("tools")
        os.makedirs(tools)
        os.symlink(self.path("bin", "pacman-conf"), os.path.join(tools, "pacman-conf"))
        os.symlink(shutil.which("bsdtar"), os.path.join(tools, "bsdtar"))
        seen = []
        real = procs.run

        def spy(argv, **kw):
            seen.append((argv[0], kw.get("env")))
            return real(argv, **({**kw, "env": {**kw["env"], "SERVERS": SERVER}} if kw.get("env") else kw))
        env = types.SimpleNamespace(tool_dir=tools, tools_by_path=True)
        r = repo.Repo(env)
        net = ServedNet({f"{SERVER}/omarchy.db": DB})
        with self.world(SERVER), mock.patch.object(procs, "run", spy):
            self.assertTrue(r.load(net, ARCH))
        self.assertEqual(seen, [(f"{tools}/pacman-conf", procs.tool_env()), (f"{tools}/bsdtar", procs.tool_env())])

    def test_the_checkers_finds_them_on_path(self):
        seen = []
        real = procs.run

        def spy(argv, **kw):
            seen.append(argv[0])
            return real(argv, **kw)
        net = ServedNet({f"{SERVER}/omarchy.db": DB})
        with self.world(SERVER), mock.patch.object(procs, "run", spy):
            self.assertTrue(repo.Repo().load(net, ARCH))
        self.assertEqual(seen, ["pacman-conf", "bsdtar"])
