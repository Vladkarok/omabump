"""Update on a mise row: mise install <tool>@<version>.

mise outdated finds the version the configured request reaches (an exact
pin or a range), the policy the check used, and like it runs with no
release-age cooldown; mise install puts in exactly that version, so the
target the panel showed is the one installed here. What mise's answer means
is the check's own reading of it (Mise.row), here for the one tool.
"""

import re

from .i18n import english
from .mise import Mise, active
from .text import tool_name_ok

_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]*")


def _active_version(run):
    a = active(run.app, run.mise.ls)
    return a[1].split("\n", 1)[0] if a else ""


def install(run):
    """mise install of the version the request reaches now; the version
    active after it."""
    tool, label = run.installed_name, run.label
    mise = run.mise or Mise(run.env, run.net)
    run.mise = mise
    if not tool:
        run.io.die(mise.inventory_error or f"mise has no active {label}")
    mise.load(True, [run.app], only=tool)
    m = mise.row(tool, run.installed)
    state, latest = m["state"], m["latest"]
    if state == "unchecked":
        run.io.refuse(f"{english(m['note_parts'])}; Omabump updates mise tools on mise's own backends only. "
                      f"Update {tool} with mise up yourself.")
    elif state == "error":
        run.io.die(m["feed_error"])
    elif state == "pinned":
        if m["request"] == "latest":
            run.io.refuse(f"{label} is held back at {run.installed} by your mise settings ({latest} exists); mise "
                          "up would not move it. See mise settings.")
        run.io.refuse(f"{label} is held at {run.installed} by its mise request '{m['request']}' ({latest} exists); "
                      "mise up would not move it. Change the request with mise use.")
    elif state == "current":
        run.now.nothing_newer(run.installed, f"mise keeps {label} at {run.installed}", "mise showed at the last check")
    elif state != "update":
        run.io.die(f"no reading of mise's answer for {tool}")
    target = latest
    # The version the request reaches now, installed as it is: mise neither
    # looks for the newest again nor lists every release, and the request
    # in your config, unchanged, makes it the active one.
    if not _VERSION.fullmatch(target):
        run.io.die(f"mise gave {tool} an odd version '{target}'")
    run.io.out(f"mise install -- {tool}@{target}")
    run.io.prepare_stop(f"Would run: mise install -- {tool}@{target} (in {run.env.home})")
    if not tool_name_ok(tool):
        run.io.die(f"'{tool}' is not a mise tool name Omabump accepts")
    _mise(run, 900, True, "install", "--", f"{tool}@{target}")
    mise.load(False, [])
    if mise.inventory_error:
        run.io.die(f"{mise.inventory_error}; not running mise up")
    now = _active_version(run)
    # Installed but not the active one: a lockfile can keep the request on
    # the old version, which mise up rewrites. That is the slower way, as
    # it finds the version again and lists every release.
    if now != target:
        run.io.out(f"{label} is {now or 'not active'} after mise install; running mise up -- {tool}, which also "
                   "updates a lockfile.")
        _mise(run, 900, False, "up", "--", tool)
        mise.load(False, [])
        now = _active_version(run)
    if now == target:
        run.io.out(f"{label} is now {now}.")
    elif now and now != run.installed:
        # mise up looks for the newest again: a release since mise outdated.
        run.io.out(f"{label} is now {now}: mise up found a release past {target}.")
    else:
        run.io.die(f"{label} is {now or 'not active'} after mise up, expected {target}. See mise ls {tool}.")
    return now


def _mise(run, timeout, versions_host, *args):
    """mise with its output on the terminal; a failure ends the run with
    mise's status."""
    m = run.mise
    m.timeout, m.versions_host = timeout, versions_host
    try:
        rc = m.run(*args, inherit=True).rc
    finally:
        m.timeout, m.versions_host = 120, False
    if rc != 0:
        run.io.exit(rc)
