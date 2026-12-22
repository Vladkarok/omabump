"""The live-canary part of tests/run, its other half: .github/scripts/
live_canary_probe.py, the checks themselves, run as the workflow runs them
(python3 -I live_canary_probe.py PLUGIN_DIR mise | feeds | build COMMIT)
against this checkout's lib/omabump: the real apps.json, App and Feed. The
world is the contract suite's (tests/contract/run's World): a scratch home,
and stubs on PATH for mise, curl, git, makepkg and pacman, so nothing
reaches the network or the host's own tools. What the probe says of the
world is checked, and that it ran to its end: a probe calling lib/omabump
the way an older version had it dies with "FAIL <check>: the check
failed"."""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

from tap import ROOT, Checks, scratch

PROBE = os.path.join(ROOT, ".github", "scripts", "live_canary_probe.py")

_loader = importlib.machinery.SourceFileLoader("contract_run", os.path.join(ROOT, "tests", "contract", "run"))
_spec = importlib.util.spec_from_loader("contract_run", _loader)
contract = importlib.util.module_from_spec(_spec)
_loader.exec_module(contract)

# The build check stages into /var/cache/omabump, which its sudo stub
# matches by name; here the run's staging directory is the world's. The
# probe as the workflow runs it, with those two names moved there.
STAGED = r'''import importlib.util, re, sys
probe, staging = sys.argv[1], sys.argv[2]
sys.argv = [probe] + sys.argv[3:]
spec = importlib.util.spec_from_file_location("live_canary_probe", probe)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.STAGING_MKDIR = re.compile(m.STAGING_MKDIR.pattern.replace("/var/cache/omabump", re.escape(staging)))
m.SUDO_STUB = m.SUDO_STUB.replace("/var/cache/omabump", staging.replace(".", "\\."))
sys.exit(m.main())
'''

# mise as the canary's container has it: crush installed at 0.50.0 under a
# "latest" request, on the aqua backend, 0.60.1 the newest.
MISE_LS = {"crush": [{"version": "0.50.0", "requested_version": "latest", "installed": True, "active": True}]}
MISE_RULES = [
    {"args": "--version", "stdout": "2026.12.0 linux-x64 (2026-12-01)\n"},
    {"args": "install crush@0.50.0", "stdout": "mise crush@0.50.0 ✓ installed\n"},
    {"args": "ls --json", "stdoutJson": MISE_LS},
    {"glob": "ls --json --backend *", "stdoutJson": {"crush": MISE_LS["crush"]}},
]
OUTDATED = {"crush": {"name": "crush", "requested": "latest", "current": "0.50.0", "latest": "0.60.1"}}
BUMP = {"crush": {"name": "crush", "requested": "latest", "current": "0.50.0", "latest": "0.60.1", "bump": "0.60.1"}}
RATE_LIMIT = {"https://api.github.com/rate_limit": {
    "bodyJson": {"resources": {"core": {"remaining": 4999, "limit": 5000}}}}}


# Where the probe reads Omarchy's repo; the world's machine is x86_64.
SERVER = "https://pkgs.omarchy.org/stable/x86_64"


class Case:
    def __init__(self, cid, world):
        self.id, self.dir, self.spec = cid, ROOT, {"world": world}


class Probe(Checks):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="live-canary-probe.", dir=scratch())

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def world(self, name, spec):
        w = contract.World(Case(f"live-canary/{name}", spec), os.path.join(self.dir, name))
        w.build()
        return w

    def probe(self, w, *args, staged=False):
        """The probe in the world as the canary user runs it: its exit
        status and its output, stderr merged."""
        env = {"HOME": w.home, "PATH": w.stubs + ":" + w.hostbin, "XDG_CONFIG_HOME": w.config,
               "XDG_STATE_HOME": os.path.join(w.home, ".local", "state"),
               "XDG_CACHE_HOME": os.path.join(w.home, ".cache"),
               "XDG_DATA_HOME": os.path.join(w.home, ".local", "share"),
               "XDG_RUNTIME_DIR": os.path.join(w.root, "tmp"), "TMPDIR": os.path.join(w.root, "tmp"),
               "LANG": "C.UTF-8", "TZ": "UTC", "TERM": "dumb", "LIVE_CANARY_FEED_PAUSE": "0"}
        argv = [sys.executable, "-I", PROBE, w.plugin, *args]
        if staged:
            wrapper = os.path.join(self.dir, "staged.py")
            with open(wrapper, "w") as f:
                f.write(STAGED)
            argv = [sys.executable, "-I", wrapper, PROBE, w.staging, w.plugin, *args]
        r = subprocess.run(argv, env=env, cwd=w.home, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, errors="replace", timeout=300)
        return r.returncode, r.stdout.rstrip("\n")

    def ran_through(self, check, out):
        lines = out.split("\n")
        self.same(f"probe {check}: the probe runs to its end", f"END {check}", lines[-1])
        self.refuse(f"probe {check}: and does not die on the way", any(
            line.startswith(f"FAIL {check}: the check failed") for line in lines), out)

    # --- mise ----------------------------------------------------------------------

    def test_mise(self):
        w = self.world("mise", {"http": RATE_LIMIT, "commands": {"mise": MISE_RULES + [
            {"args": "outdated --json -- crush", "stdoutJson": OUTDATED},
            {"args": "outdated --bump --json -- crush", "stdoutJson": BUMP}]}})
        rc, out = self.probe(w, "mise")
        self.ran_through("mise", out)
        self.same("probe mise: an update to a newer version passes: exit 0", 0, rc)
        self.check("probe mise: the row is read off mise.row", "row: state update, latest 0.60.1, route_ok true"
                   in out.split("\n"), out)
        self.check("probe mise: crush is active at the version installed", "active: crush 0.50.0" in out.split("\n"), out)
        self.check("probe mise: and mise outdated was asked about it", "asked mise outdated about: crush"
                   in out.split("\n"), out)
        self.refuse("probe mise: nothing failed", "FAIL " in out, out)

    def test_mise_note(self):
        # Held back by mise's own settings: a row with a note, which the
        # probe words in English.
        w = self.world("mise-note", {"http": RATE_LIMIT, "commands": {"mise": MISE_RULES + [
            {"args": "outdated --json -- crush", "stdoutJson": {}},
            {"args": "outdated --bump --json -- crush", "stdoutJson": BUMP}]}})
        rc, out = self.probe(w, "mise")
        self.ran_through("mise", out)
        self.same("probe mise: a row that is no update fails: exit 1", 1, rc)
        self.check("probe mise: the row's note is worded in English",
                   "row: state pinned, latest 0.60.1, route_ok false, note: Held back by your mise settings, "
                   "0.60.1 exists" in out.split("\n"), out)
        self.check("probe mise: the failure names the state", "FAIL mise: the row's state is pinned, not update"
                   in out.split("\n"), out)

    # --- feeds ---------------------------------------------------------------------

    def test_feeds(self):
        with open(os.path.join(ROOT, "apps.json")) as f:
            shipped = [e for e in json.load(f) if isinstance(e.get("feed"), dict) and e.get("disabled") is not True]
        repos = [e["feed"]["repo"] for e in shipped if e["feed"].get("type") == "github-release"]
        http = {f"https://github.com/{r}/releases/latest": {
            "status": 302, "redirect": f"https://github.com/{r}/releases/tag/v9.1.{i}"}
            for i, r in enumerate(repos + ["vladkarok/omabump"])}
        http["https://registry.npmjs.org/openclaw/latest"] = {"bodyJson": {"version": "2026.12.3"}}
        # crush's feed is below what the repo has, a vendor that numbers its
        # releases anew; openclaw's is the repo's own version, t3code's ahead.
        repo = {"server": SERVER, "packages": [{"name": "crush-bin", "version": "2026.9.7-7"},
                                               {"name": "openclaw", "version": "2026.12.3-1"},
                                               {"name": "t3code-bin", "version": "0.1.17-1"}]}
        # A user entry whose feed is no object has no feed to read.
        w = self.world("feeds", {"http": http, "repo": repo,
                                 "apps": [{"pkg": "ct-nofeed", "source": "repo", "feed": "x"}]})
        rc, out = self.probe(w, "feeds")
        lines = out.split("\n")
        self.ran_through("feeds", out)
        self.same("probe feeds: a feed that fails fails the check: exit 1", 1, rc)
        self.check("probe feeds: every apps.json feed and Omabump's own are read",
                   f"{len(shipped) + 1} feeds read." in lines, out)
        self.check("probe feeds: a github-release feed is read off its tag", "ok crush-bin 9.1." + str(
            repos.index("charmbracelet/crush")) in lines, out)
        self.check("probe feeds: Omabump's own too", f"ok self:omabump 9.1.{len(repos)}" in lines, out)
        self.check("probe feeds: a json feed", "ok openclaw 2026.12.3" in lines, out)
        self.check("probe feeds: a feed that cannot be fetched is asked again",
                   any(line.startswith("retry claude-desktop in 0s: could not fetch ") for line in lines), out)
        self.check("probe feeds: then fails with the feed as apps.json gives it", any(line.startswith(
            'FAIL feed:claude-desktop: {"type":"apt-index","url":"https://downloads.claude.ai/claude-desktop/apt/'
            'stable/dists/stable/main/binary-amd64/Packages","package":"claude-desktop"}: could not fetch ')
            for line in lines), out)
        self.check("probe feeds: a per-architecture url too", any(line.startswith(
            'FAIL feed:zcode: {"type":"zcode-manifest","url":{"x86_64":') for line in lines), out)
        self.refuse("probe feeds: a feed that is no object is not read", "ct-nofeed" in out, out)
        self.check("probe feeds: Omarchy's repo database is read", f"ok [omarchy] {SERVER}: 3 packages" in lines, out)
        self.same("probe feeds: a feed below the version Omarchy's repo has fails, and no other",
                  ['FAIL feed-below:crush-bin: {"type":"github-release","repo":"charmbracelet/crush"}: gives 9.1.'
                   f"{repos.index('charmbracelet/crush')}, which sorts below the 2026.9.7-7 the [omarchy] repo has: the "
                   "row can never show a newer release"],
                  [line for line in lines if line.startswith("FAIL feed-below:")])
        self.refuse("probe feeds: the repo that was read fails nothing", "FAIL repo:omarchy" in out, out)

    def test_repo_unreachable(self):
        w = self.world("no-repo", {"http": {}})
        rc, out = self.probe(w, "feeds")
        lines = out.split("\n")
        self.ran_through("feeds", out)
        self.same("probe feeds: Omarchy's repo unreachable: exit 1", 1, rc)
        self.check("probe feeds: the repo is asked again", any(
            line.startswith(f"retry [omarchy] in 0s: could not fetch Omarchy's repo database from {SERVER} ")
            for line in lines), out)
        self.check("probe feeds: then fails under its own name", any(
            line.startswith("FAIL repo:omarchy: could not fetch Omarchy's repo database from ") for line in lines), out)
        self.refuse("probe feeds: and no feed counts as below it", "FAIL feed-below:" in out, out)

    # --- build ---------------------------------------------------------------------

    def test_build(self):
        w = self.world("build", {
            "http": {"https://github.com/charmbracelet/crush/releases/latest": {
                "status": 302, "redirect": "https://github.com/charmbracelet/crush/releases/tag/v0.60.1"}},
            "realGit": True,
            "gitRepos": {"$CACHE/omarchy-pkgs": {
                "origin": "https://github.com/omacom/omarchy-pkgs.git", "pin": True,
                "files": {
                    "bin/sync-upstream": {"text": "#!/bin/bash\nsed -i \"s/^pkgver=.*/pkgver=0.60.1/\" "
                                                  "\"pkgbuilds/$1/PKGBUILD\"\n", "mode": "0755"},
                    "pkgbuilds/crush-bin/.omarchy/package.json": "{\"upstream\": {\"type\": \"github\"}}\n",
                    "pkgbuilds/crush-bin/PKGBUILD": "pkgname=crush-bin\npkgver=0.50.0\npkgrel=1\narch=(x86_64)\n"}}}})
        # The staging directory as the canary's container has it; du, which
        # the contract's runs never call.
        os.makedirs(w.staging)
        du = shutil.which("du")
        if du:
            os.symlink(du, os.path.join(w.hostbin, "du"))
        with open(os.path.join(w.config, "omarchy", "omabump", "pins.json")) as f:
            commit = json.load(f)["omarchyPkgs"]["commit"]
        rc, out = self.probe(w, "build", commit, staged=True)
        lines = out.split("\n")
        self.ran_through("build", out)
        self.same("probe build: a run that reached the staging of its package passes: exit 0", 0, rc)
        self.check("probe build: the candidate goes through the user's pins.json", f"Pin: {commit} (a candidate, through "
                   f"{os.path.join(w.config, 'omarchy', 'omabump', 'pins.json')})" in lines, out)
        self.check("probe build: the clone ends at the commit asked for", f"omarchy-pkgs clone at: {commit}" in lines, out)
        self.check("probe build: the run staged the package it built", any(
            line.startswith("Built: crush-bin 0.60.1-1 (") for line in lines), out)
        self.refuse("probe build: nothing failed", "FAIL " in out, out)
