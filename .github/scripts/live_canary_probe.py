"""The live canary's probes of the plugin's own code, run by
.github/scripts/live-canary as

    python3 -I live_canary_probe.py PLUGIN_DIR mise APP TOOL OLD
    python3 -I live_canary_probe.py PLUGIN_DIR feeds PAUSE
    python3 -I live_canary_probe.py PLUGIN_DIR owners FILE

mise: the checker's Mise loads mise's inventory and outdated tables
the way a check does, and the row of APP (TOOL installed at OLD under a
"latest" request) must be an update to a newer version, read with no
error, on a backend Omabump asks about.
feeds: feed_version of every apps.json entry with a feed, and Omabump's
own; one that fails is asked again once, after PAUSE seconds.
owners: foreign_owners of the package FILE, the check the installer
makes on a staged copy.

Each prints what it did, and a problem as "FAIL <id>: <text>"; exits 1
when something failed, 0 otherwise.
"""

import json
import os
import sys
import time

plugin_dir = sys.argv[1]
sys.path.insert(0, os.path.join(plugin_dir, "lib"))

from omabump.apps import SELF_APP, apps_table  # noqa: E402
from omabump.env import Env  # noqa: E402
from omabump.feeds import FeedError, Net, feed_version  # noqa: E402
from omabump.mise import SAFE_BACKENDS, Mise, active  # noqa: E402
from omabump.staging import foreign_owners  # noqa: E402
from omabump.vercmp import newer  # noqa: E402

failed = False


def fail(check, text):
    global failed
    print(f"FAIL {check}: {text}", flush=True)
    failed = True


def stderr(line):
    print(line, file=sys.stderr)


def table(env):
    return apps_table(env.shipped_apps, env.user_apps, stderr)


def probe_mise(app_id, tool, old):
    env = Env(plugin_dir)
    apps = table(env)
    app = next((a for a in apps if a.get("pkg") == app_id), None)
    if app is None:
        fail("mise", f"apps.json has no {app_id} entry")
        return
    mise = Mise(env, Net())
    mise.load(True, apps)
    print(f"mise safe keys: {json.dumps(sorted(mise.safe))}")
    print(f"asked mise outdated about: {' '.join(mise.query) or '(nothing)'}")
    for name in ("inventory_error", "backend_error", "error", "bump_error"):
        if getattr(mise, name):
            fail("mise", f"{name}: {getattr(mise, name)}")
    # backend_error does not say what mise said: the same listing again,
    # for its stderr.
    if mise.backend_error:
        args = [x for b in SAFE_BACKENDS for x in ("--backend", b)]
        print(f"mise ls --json {' '.join(args)} says:")
        for line in mise.run("ls", "--json", *args, offline=True).etext.split("\n")[:5]:
            print(line)
    if mise.held.get(tool):
        fail("mise", f"held back: {mise.held[tool]}")
    if mise.fetch_failed.get(tool):
        fail("mise", f"mise could not fetch the versions of {tool}: {mise.fetch_failed[tool]}")
    if tool not in mise.safe:
        fail("mise", f'{tool} is not among the keys mise lists on the backends Omabump asks about, '
                     f'so its row would say "Update check skipped"')
    found = active(app, mise.ls)
    if found is None:
        fail("mise", f"no active tool for {app_id} in mise ls: {json.dumps(mise.ls)}")
        return
    key, have = found
    print(f"active: {key} {have}")
    if have != old:
        fail("mise", f"mise ls reports {key} at {have}, not the {old} installed")
    row = mise.row(key, have)
    print(f"row: state {row['state']}, latest {row['latest'] or '(none)'}, installable "
          f"{str(row['installable']).lower()}"
          + (f", note: {row['note']}" if row["note"] else "")
          + (f", error: {row['feed_error']}" if row["feed_error"] else ""))
    if row["state"] != "update":
        fail("mise", f"the row's state is {row['state']}, not update")
    elif not newer(row["latest"], have):
        fail("mise", f"the row's newest version, {row['latest']}, is not newer than {have}")


def read_feed(app, net):
    """The feed's version, or None and why. Anything feed_version raises
    is the feed's failure: one feed never stops the others."""
    try:
        return feed_version(app, net), ""
    except FeedError as e:
        return None, str(e).strip()[:300]
    except Exception as e:  # noqa: BLE001 - a bug is a failure to report too
        return None, f"{type(e).__name__}: {e}"[:300]


def probe_feeds(pause):
    env = Env(plugin_dir)
    net = Net()
    apps = [a for a in table(env) if isinstance(a.get("feed"), dict)] + [SELF_APP]
    for app in apps:
        pkg = app.get("pkg")
        v, why = read_feed(app, net)
        if v is not None:
            print(f"ok {pkg} {v}", flush=True)
            continue
        print(f"retry {pkg} in {pause}s: {why}", flush=True)
        time.sleep(pause)
        v, why = read_feed(app, net)
        if v is not None:
            print(f"ok {pkg} {v} (second try)", flush=True)
        else:
            fail(f"feed:{pkg}", f"{json.dumps(app.get('feed'), separators=(',', ':'))}: {why}")
    print(f"{len(apps)} feeds read.")


def probe_owners(path):
    owners = foreign_owners(path)
    if owners is None:
        fail("build", f"bsdtar cannot list {path}")
    elif owners:
        fail("build", f"files of {path} pacman would install with another owner than root: {'; '.join(owners)}")


def main():
    what, args = sys.argv[2], sys.argv[3:]
    probes = {("mise", 3): probe_mise, ("feeds", 1): lambda pause: probe_feeds(int(pause)),
              ("owners", 1): probe_owners}
    probe = probes.get((what, len(args)))
    if probe is None:
        stderr("usage: live_canary_probe.py PLUGIN_DIR mise APP TOOL OLD | feeds PAUSE | owners FILE")
        return 2
    try:
        probe(*args)
    except Exception as e:  # noqa: BLE001 - the check's failure, with its id
        fail("build" if what == "owners" else what, f"the probe failed: {type(e).__name__}: {e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
