"""`lab shell-check [--update]`: the panel on the guest's own shell (with
--update, on current Omarchy first). One TAP line per check, and
.tests/e2e/shell-check.json with each check's result and the versions of
Omarchy, quickshell, Hyprland and the kernel; the screenshots of each step
in .tests/e2e/shell-check.

Once the guest is up, a failing step is a failing check, not the harness's
failure: a shell that will not load the plugin is what this is for. The
guest's own `omarchy update` failing is one too, and says nothing of the
panel: the report counts it apart (updateFailed), for tests/e2e/weekly.
"""

import json
import os
import re
import shutil

from . import desk, vm
from .suite import now, plugin_commit, tostring, write_json
from .tap import Tap, tail
from .vm import LAB, LabError, note

OUT = os.path.join(vm.OUT_DIR, "shell-check")
REPORT = os.path.join(vm.OUT_DIR, "shell-check.json")
JOURNAL_CHECK = "no QML warning or error naming the plugin in the shell's journal since the restart"


class Checks:
    def __init__(self):
        self.tap = Tap()
        self.results = []

    def __call__(self, ok, what, detail="", of="panel"):
        """One check, of the panel or of the guest it runs on ("guest")."""
        self.tap.line(ok, what, detail)
        self.results.append({"check": what, "of": of, "result": "pass" if ok else "fail", "detail": detail})

    @property
    def failed(self):
        return sum(r["result"] == "fail" for r in self.results)

    @property
    def guest_failed(self):
        return any(r["result"] == "fail" and r["of"] == "guest" for r in self.results)


def attempt(step, *args):
    """A step whose failure the checks after it report: noted, not fatal."""
    try:
        step(*args)
    except LabError as e:
        note(f"shell-check: this step failed: {e}")


def versions():
    out = vm.desk("versions")
    try:
        return json.loads(out)
    except ValueError:
        raise LabError(f"desk versions did not print JSON: {out}") from None


def update(check):
    """omarchy update -y in the guest, and a reboot onto what it installed:
    the versions before it."""
    before = versions()
    note(f"shell-check: omarchy update -y in the guest (from {tostring(before.get('omarchyPackage'))} "
         f"{tostring(before.get('omarchy'))})")
    rc, out = vm.ssh(vm.desk_cmd("update"), timeout=3700, merge=True)
    with open(os.path.join(OUT, "update.log"), "w") as f:
        f.write(out + "\n")
    check(rc == 0, f"omarchy update -y brings the guest to current Omarchy (exit {rc})", tail(out, 15), of="guest")
    note("shell-check: rebooting the guest onto the updated system")
    vm.reboot()
    return before


def shell_up():
    """The shell restarted with the plugin, its settings at their defaults, in
    English: (ok, what the steps said)."""
    said = []
    for args in (("prepare",), ("settings", json.dumps(desk.DEFAULTS)), ("lang", "en"), ("restart",)):
        rc, out = vm.ssh(vm.desk_cmd(*args), merge=True)
        said.append(out)
        if rc:
            return False, "\n".join(said)
    return True, ""


def drive(check):
    """The repo-update state on the screen, the panel opened, hovered and
    moved, with a screenshot after each step, and what changed checked."""
    desk.clear_shots()
    # One row with an update from Omarchy's repo, first in the list.
    sc = desk.scenario("repo-update")
    attempt(desk.scene, sc)
    attempt(desk.shot, "1-closed")
    rc, out = vm.ssh(vm.desk_cmd("ipc", "status"), quiet=True)
    out = out.rsplit("\n", 1)[-1]
    check(rc == 0 and out.startswith("Omabump:"),
          f"omarchy-shell io.github.vladkarok.omabump status answers: {out or 'nothing'}", f"exit {rc}")
    attempt(vm.desk, "open")
    attempt(desk.shot, "2-open")
    attempt(desk.point, sc["row"])
    attempt(desk.shot, "3-row-hover")
    attempt(desk.point, sc["button"])
    attempt(desk.shot, "4-button-hover")
    attempt(desk.point, desk.AWAY)
    attempt(desk.shot, "5-pointer-away")
    attempt(vm.desk, "keys", "Down")
    attempt(desk.shot, "6-down")
    attempt(desk.fetch, OUT)

    # A missing screenshot compares as no change.
    def diff(a, b, region):
        return desk.pixels_differ(os.path.join(OUT, f"{a}.png"), os.path.join(OUT, f"{b}.png"), region)
    d = diff("1-closed", "2-open", desk.PANEL_REGION)
    check(d > 20000, f"the panel opens (panel region: {d} pixels changed)")
    d = diff("2-open", "3-row-hover", desk.CARD_REGION)
    check(d > 3000, f"hovering an updatable row shows its card left of the panel ({d} pixels changed)")
    # Its own card: unlike no card, and unlike the row's.
    d_open = diff("2-open", "4-button-hover", desk.CARD_REGION)
    d_row = diff("3-row-hover", "4-button-hover", desk.CARD_REGION)
    check(d_open > desk.OWN_CARD_PIXELS and d_row > desk.OWN_CARD_PIXELS,
          f"hovering the Update button shows its own card ({d_open} pixels from no card, {d_row} from the row's)")
    d = diff("5-pointer-away", "6-down", desk.FRAME)
    check(d > 1000, f"Down moves the keyboard selection ({d} pixels changed)")


def journal(check):
    """The shell's journal since the restart: last, so it covers everything
    the steps before made the panel do. A journal that could not be read
    fails too."""
    rc, lines = vm.ssh(vm.desk_cmd("journal"), merge=True)
    # The shell always logs something as it starts: no line at all means the
    # wrong process or the wrong time was read.
    if rc or not lines:
        check(False, JOURNAL_CHECK, f"could not read it: {lines or 'no lines'}")
        return
    bad = [line for line in (re.sub(r"\x1b\[[0-9;]*m", "", line) for line in lines.split("\n"))
           if "omabump" in line.lower() and "is outside of the config folder" not in line
           and re.search(r"warn|error|crit|fatal", line, re.IGNORECASE)]
    check(not bad, JOURNAL_CHECK, "\n".join(bad))


def cmd(args):
    if args not in ([], ["--update"]):
        raise LabError("usage: tests/e2e/lab shell-check [--update]")
    updated = bool(args)
    shutil.rmtree(OUT, ignore_errors=True)
    if os.path.exists(REPORT):
        os.remove(REPORT)
    os.makedirs(OUT)
    try:
        vm.stop()
        vm.snap_apply(vm.BASE_SNAP)
        vm.start()
        vm.push()
        vm.guest(f"mkdir -p {LAB}/state")
        check = Checks()
        before = update(check) if updated else {}
        now_versions = versions()
        v = {k: tostring(now_versions.get(k)) for k in ("omarchy", "omarchyPackage", "quickshell", "hyprland", "kernel")}
        print(f"# omarchy {v['omarchy']} ({v['omarchyPackage']}), quickshell {v['quickshell']}, "
              f"hyprland {v['hyprland']}, kernel {v['kernel']}")
        if updated:
            # Again: the update may have touched the plugin's directory.
            vm.push()
        ok, said = shell_up()
        if ok:
            drive(check)
        else:
            check(False, "the shell restarts with the plugin and its IPC answers", said)
        journal(check)
        check.tap.plan()
        write_json(REPORT, {
            "ranAt": now(), "pluginCommit": plugin_commit(), "updated": updated, "versionsBefore": before,
            "versions": now_versions, "passed": len(check.results) - check.failed, "failed": check.failed,
            "updateFailed": check.guest_failed,
            "checks": check.results, "screenshots": OUT})
    finally:
        desk.down()
    print(f"# {len(check.results) - check.failed} passed, {check.failed} failed; {REPORT}, screenshots in {OUT}")
    return 1 if check.failed else 0
