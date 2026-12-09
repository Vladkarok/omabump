"""`lab run`: scenarios against the fake world in the guest, as TAP, with
.tests/e2e/summary.json and each command's output in .tests/e2e/logs.

A Scenario is one scenario's run: the world set up with guest/world, the
plugin's own commands (check, Update, Build now) in its directory in the
guest, and assertions on their exit and output, the row the check wrote to
status.json, pacman's log and what the run left behind. Each assertion is
one TAP line named after the scenario; a failing one fails the scenario,
and the next assertions still run.
"""

import datetime
import json
import os
import shutil
import time

from . import vm
from .tap import Tap, tail
from .vm import LAB, PLUGIN_REL, STATUS_REL, LabError

PKG = "grok-cli"
REPO_PACKAGER = "Omabump Lab Repo <repo@lab.invalid>"
LOG_DIR = os.path.join(vm.OUT_DIR, "logs")
SUMMARY = os.path.join(vm.OUT_DIR, "summary.json")

# A transaction on the package in pacman.log.
_TRANSACTIONS = ("installed", "upgraded", "downgraded", "reinstalled", "removed")


def tostring(v):
    """A JSON value as jq's tostring writes it."""
    return v if isinstance(v, str) else json.dumps(v, separators=(",", ":"), ensure_ascii=False)


class Scenario:
    def __init__(self, tap, name):
        self.tap = tap
        self.name = name
        self.logs = os.path.join(LOG_DIR, name)
        self.start = time.monotonic()
        self.commands = []
        self.failed = []
        self.todos = []
        self.out = ""  # the last plugin command's stdout and stderr
        self.rc = 0  # and its exit
        self.status = {}  # status.json, as last read
        self.row = {}  # its grok-cli row
        self.mark = 0  # pacman.log's length at log_mark()

    def begin(self, about):
        os.makedirs(self.logs, exist_ok=True)
        print(f"# {self.name}: {about}")
        vm.guest(f": >{LAB}/access.log")
        self.setup("reset")

    def result(self):
        return {"scenario": self.name, "result": "fail" if self.failed else "pass",
                "seconds": int(time.monotonic() - self.start), "commands": self.commands,
                "failedAssertions": self.failed, "knownPluginIssues": self.todos}

    # --- TAP ---

    def ok(self, ok, what, detail=""):
        self.tap.line(ok, f"{self.name}: {what}", detail)
        if not ok:
            self.failed.append(what)

    def todo(self, ok, what, detail=""):
        """A suspected plugin bug: reported as TAP TODO, never failing the scenario."""
        self.tap.line(ok, f"{self.name}: {what}", detail, todo=True)
        if not ok:
            self.todos.append(what)

    # --- the world and the plugin ---

    def setup(self, *args):
        """World setup in the guest. A failure is the harness's, and fails the
        scenario with what the world said."""
        rc, out = vm.ssh(vm.world_cmd(*args), merge=True)
        with open(os.path.join(self.logs, "world.log"), "a") as f:
            f.write(f"$ world {' '.join(args)}\n{out}\n")
        if rc:
            self.ok(False, f"setup: world {' '.join(args)}", out)

    def plug(self, cmd):
        """A plugin command, run in the plugin's directory in the guest: sets
        out (stdout and stderr) and rc, and records it for summary.json."""
        t0 = time.monotonic()
        self.rc, self.out = vm.ssh(f"cd ~/{PLUGIN_REL} && {cmd}", timeout=900, merge=True)
        with open(os.path.join(self.logs, f"{len(self.commands) + 1:02d}.log"), "w") as f:
            f.write(f"$ {cmd}\n{self.out}\n[exit {self.rc}]\n")
        self.commands.append({"cmd": cmd, "exit": self.rc, "seconds": int(time.monotonic() - t0)})

    def check(self):
        self.plug("bin/omabump-check --no-notify --wait")
        self.row_read()

    def update(self):
        self.plug(f"yes | bin/omabump-install {PKG}")

    def build(self):
        self.plug(f"yes | bin/omabump-install --build {PKG}")

    def row_read(self):
        rc, text = vm.ssh(f"cat ~/{STATUS_REL}", quiet=True)
        try:
            self.status = json.loads(text) if rc == 0 else {}
        except ValueError:
            self.status = {}
        apps = self.status.get("apps") if isinstance(self.status, dict) else None
        self.row = next((a for a in apps if isinstance(a, dict) and a.get("pkg") == PKG), {}) \
            if isinstance(apps, list) else {}

    def field(self, name):
        v = self.row.get(name)
        return "<missing>" if v is None else tostring(v)

    def status_at(self, *path):
        """status.json's value at path, as jq -r prints it."""
        v = self.status
        for k in path:
            v = v.get(k) if isinstance(v, dict) else None
        return "null" if v is None else tostring(v)

    def installed(self):
        return vm.read(f"pacman -Q {PKG} 2>/dev/null | cut -d' ' -f2")

    # --- assertions ---

    def expect_rc(self, want):
        self.ok(self.rc == want, f"exit {want}", f"got exit {self.rc}; output tail:\n{tail(self.out, 8)}")

    def expect_out(self, text):
        self.ok(text in self.out, f"output says: {text}", tail(self.out, 8))

    def expect_eq(self, got, want, what):
        self.ok(got == want, what, f"got '{got}', want '{want}'")

    def expect_row(self, **fields):
        """Each field of the row, as jq's tostring writes it: true, 1.2.0."""
        for name, want in fields.items():
            want = tostring(want)
            self.expect_eq(self.field(name), want, f"row {name} = {want}")

    def expect_row_has(self, name, text):
        self.ok(text in self.field(name), f"row {name} mentions: {text}", f"got '{self.field(name)}'")

    def expect_installed(self, version):
        self.expect_eq(self.installed(), version, f"pacman -Q {PKG} is {version}")

    def expect_packager(self, kind):
        """kind repo: the repo's signed build is installed; local: a build of
        Build now's."""
        p = vm.read(f"LC_ALL=C pacman -Qi {PKG} | sed -n 's/^Packager *: //p'")
        if kind == "repo":
            self.expect_eq(p, REPO_PACKAGER, "installed package is the repo's signed build")
        else:
            self.ok(p != REPO_PACKAGER, f"installed package is a local build (Packager: {p})")

    def log_mark(self):
        self.mark = int(vm.guest("wc -l </var/log/pacman.log"))

    def log_since(self):
        return vm.guest(f"tail -n +{self.mark + 1} /var/log/pacman.log")

    def expect_log(self, text):
        lines = self.log_since()
        self.ok(text in lines, f"pacman.log: {text}", tail(lines, 5))

    def expect_no_transaction(self):
        """No package went in or out (pacman may still have run and been told no)."""
        lines = "\n".join(line for line in self.log_since().split("\n")
                          if any(f"[ALPM] {t} {PKG} " in line for t in _TRANSACTIONS))
        self.ok(not lines, f"pacman.log: no {PKG} transaction", lines)

    def expect_pacman_not_run(self):
        """pacman was never started: the run refused before sudo."""
        lines = "\n".join(line for line in self.log_since().split("\n") if "[PACMAN] Running" in line)
        self.ok(not lines, "pacman.log: pacman never ran", lines)

    def expect_none(self, where, expr=""):
        """No file in the guest matches the find expression expr under where
        (an absolute path, or one relative to the guest's home)."""
        d = where if where.startswith("/") else f"./{where}"
        left = vm.read(f"find {d} -mindepth 1 {expr} 2>/dev/null | head -n 5")
        self.ok(not left, f"nothing left: {where}{' ' + expr if expr else ''}", left)

    def expect_staging_empty(self):
        """No run.* directory and no copy left in /var/cache/omabump, and the
        directory, when it is there, root's, 0755 and no link."""
        self.expect_none("/var/cache/omabump")
        st = vm.read("stat -c '%U %a %F' /var/cache/omabump 2>/dev/null || echo absent")
        self.ok(st in ("root 755 directory", "absent"), "/var/cache/omabump is root's and 0755, or not there", st)

    def expect_clone_clean(self, pin):
        want = vm.guest(f"cat {LAB}/state/{pin}.sha")
        clone = "~/.cache/omabump/omarchy-pkgs"
        head = vm.ssh(f"git -C {clone} rev-parse HEAD", merge=True)[1]
        dirty = vm.ssh(f"git -C {clone} status --porcelain", merge=True)[1]
        self.expect_eq(head, want, f"omarchy-pkgs clone is back at the {pin} pin")
        self.ok(not dirty, "omarchy-pkgs clone has no changes", dirty)

    def expect_build_leftovers_none(self):
        self.expect_none(".cache/omabump", "-maxdepth 1 -name 'gnupg.*'")
        self.expect_none(".cache/omabump/build")
        self.expect_none(".cache/omabump/scratch")
        self.expect_staging_empty()


def run(scenarios, names):
    """The scenarios named (all, in order, by default) from the mapping
    name -> (about, function of a Scenario): exit 0 when all pass."""
    t0 = time.monotonic()
    names = names or list(scenarios)
    for name in names:
        if name not in scenarios:
            raise LabError(f"no scenario '{name}' (tests/e2e/lab list)")
    if not vm.world_present():
        raise LabError("no lab world in the guest; run: tests/e2e/lab up")
    shutil.rmtree(LOG_DIR, ignore_errors=True)
    os.makedirs(LOG_DIR)
    vm.push()
    vm.server_up()
    tap = Tap()
    results = []
    for name in names:
        about, steps = scenarios[name]
        s = Scenario(tap, name)
        s.begin(about)
        steps(s)
        results.append(s.result())
    tap.plan()
    summary = {"ranAt": now(), "pluginCommit": plugin_commit(), "seconds": int(time.monotonic() - t0),
               "passed": sum(r["result"] == "pass" for r in results),
               "failed": sum(r["result"] == "fail" for r in results), "scenarios": results}
    write_json(SUMMARY, summary)
    print(f"# {summary['passed']} passed, {summary['failed']} failed in {summary['seconds']} s; summary: {SUMMARY}")
    return 1 if summary["failed"] else 0


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def plugin_commit():
    return vm.run(["git", "-C", vm.ROOT, "rev-parse", "HEAD"], 30)[1].strip()


def write_json(path, value):
    with open(path, "w") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)
        f.write("\n")
