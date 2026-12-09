"""The panel on the guest's desktop, for `lab shots` and `lab shell-check`:
no fake world, only a crafted status.json (the plugin's checker is a no-op
there, see guest/desk prepare) and the panel driven as a person would,
through guest/desk.

A shot scenario (tests/e2e/shots/scenarios.json) patches one row of
shots/base.json and may set the widget's settings; scene() puts it on the
screen with the panel closed and the pointer away from it. Both files hold
the rows' facts only: what the panel shows of them, each row's view and the
check's failures, is made by the checker's own code (lib/omabump) when a
fixture is built, so a fixture shows what a check would write.
"""

import json
import os
import re
import subprocess
import sys
import time

from . import vm
from .vm import LAB, LabError, note

sys.path.insert(0, os.path.join(vm.ROOT, "lib"))
from omabump import state  # noqa: E402

SHOTS_SRC = os.path.join(vm.HERE, "shots")
DESK_OUT = "/tmp/omabump-desk"  # in the guest
# The screen is 1920x1080 and the panel sits top right. A crop of the panel
# and the card that opens left of it, framed as the repo's preview.png.
FRAME = "736x652+1180+26"
PANEL_REGION = "384x652+1532+26"
CARD_REGION = "350x652+1180+26"
AWAY = (900, 600)
DEFAULTS = {"buildAhead": False, "mutedApps": [], "skippedVersions": {}}
# The first row's main button: its text button nearest the icons, Update
# or Build now (Build now on a row with both, which has no notes button).
# The icons right of it (release notes, Skip, Mute) and the scroll bar fix
# its right edge, at x 1777 with the notes button there; the word, which
# the language sets, moves only its left edge, so a label much narrower
# than "Update" would leave the point. The point is well in from the right
# edge: 1780 was in the gap once the notes button came.
_SCENE_DEFAULTS = {"select": "first", "row": [1640, 155], "button": [1750, 155]}
# How many pixels of CARD_REGION at least a button's own card changes from
# the row's (lab shell-check and lab shots).
OWN_CARD_PIXELS = 1500


def _load(name):
    with open(os.path.join(SHOTS_SRC, name)) as f:
        return json.load(f)


def names():
    return [sc["name"] for sc in _load("scenarios.json")]


def scenario(name):
    """The shot scenario name, with its defaults; LabError when there is none."""
    for sc in _load("scenarios.json"):
        if sc.get("name") == name:
            return _SCENE_DEFAULTS | sc
    raise LabError(f"no shots scenario '{name}' (tests/e2e/shots/scenarios.json)")


def fixture(sc):
    """The status.json the scenario sc shows: shots/base.json with the target
    row patched, moved to the front unless sc names the rows it keeps (only)
    or asks to keep the order (keepOrder), written as the checker writes it
    (state.Status.to_json: each row with its view, and the failures)."""
    status = _load("base.json")
    target = sc.get("target")
    apps = [a | sc.get("patch", {}) if a.get("pkg") == target else a for a in status["apps"]]
    if _jq_true(sc.get("only")):
        apps = [a for a in apps if a.get("pkg") in sc["only"]]
    elif not _jq_true(sc.get("keepOrder")):
        apps = [a for a in apps if a.get("pkg") == target] + [a for a in apps if a.get("pkg") != target]
    parsed = state.Status.from_json(status | {"apps": apps})
    if parsed is None:
        raise LabError(f"shots scenario '{sc.get('name')}': not a status.json of schema {state.STATUS_SCHEMA}")
    return parsed.to_json()


def has_main_button(sc):
    """Whether the scenario sc's target row offers Update, Build now or
    Switch: a main button, whose own card the shot at sc's button shows."""
    return any(row["pkg"] == sc.get("target") and row["view"]["actions"] for row in fixture(sc)["apps"])


def _jq_true(v):
    """jq's truth, which scenarios.json is written for: all but null and false."""
    return v is not None and v is not False


def settings(values):
    vm.desk("settings", json.dumps(values, separators=(",", ":")))


def up(lang):
    """The guest from the base snapshot, with the worktree's plugin, a no-op
    checker, ydotool, the widget's settings at their defaults and Omarchy's
    language lang, and a shell restarted on all that."""
    vm.stop()
    vm.snap_apply(vm.BASE_SNAP)
    vm.start()
    vm.push()
    vm.desk("prepare")
    settings(DEFAULTS)
    vm.desk("lang", lang)
    vm.desk("restart")
    clear_shots()


def clear_shots():
    vm.guest(f"rm -rf {DESK_OUT} && mkdir -p {DESK_OUT}")


def down():
    """Whatever happened, the guest ends as `lab down` leaves it: reverted and off."""
    try:
        vm.stop()
        vm.snap_apply(vm.BASE_SNAP)
    except LabError as e:
        note(f"could not revert the guest: {e}")


def scene(sc):
    """The scenario sc's status.json and settings in the guest, with the panel
    closed and the pointer away from it."""
    vm.desk("close")
    point(AWAY)
    settings(DEFAULTS | sc.get("settings", {}))
    vm.put(json.dumps(fixture(sc), indent=2, ensure_ascii=False).encode() + b"\n", f"{LAB}/state/fixture.json")
    vm.desk("status", f"{LAB}/state/fixture.json")
    time.sleep(1)


def point(xy):
    vm.desk("point", str(xy[0]), str(xy[1]))


def shot(name):
    vm.desk("shot", f"{DESK_OUT}/{name}.png")


def select_keys(sc):
    """Keys that put the keyboard cursor on the scenario's target: the first
    row, or the last one (Omabump's own row ends the list). The first key may
    only show the cursor; the rest run into the end of the list."""
    return ["Down"] + ["Down" if sc["select"] == "last" else "Up"] * 16


def fetch(local_dir):
    """The screenshots from the guest into the host directory local_dir."""
    vm.fetch(DESK_OUT, local_dir)


def pixels_differ(a, b, region):
    """How many pixels of the screenshots a and b differ within the geometry
    region (0 when they cannot be compared, a missing file say)."""
    rc, out = vm.run(["magick", "compare", "-metric", "AE", "-fuzz", "6%", f"{a}[{region}]", f"{b}[{region}]",
                      "null:"], 120, stderr=subprocess.STDOUT)
    # A count (IM7 may write it as 1.2e+04); anything else, an error, is 0.
    count = (out.split(None, 1) or [""])[0]
    return round(float(count)) if re.fullmatch(r"[0-9]+(\.[0-9]+)?(e\+?[0-9]+)?", count) else 0
