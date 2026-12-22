"""The live canary's checks, run by .github/scripts/live-canary as the
canary user, once it has set the container up:

    python3 -I live_canary_probe.py PLUGIN_DIR mise
    python3 -I live_canary_probe.py PLUGIN_DIR feeds
    python3 -I live_canary_probe.py PLUGIN_DIR build [COMMIT]

mise: mise from Arch's repos; crush (the shipped mise:crush entry, aqua
backend) installed at an old version under a "latest" request; then the
checker's Mise loads mise's inventory and outdated tables the way a check
does, and the row must be an update to a newer version, read with no
error, on a backend Omabump asks about.
feeds: feed_version of every apps.json entry with a feed, and Omabump's
own; one that fails is asked again once, after LIVE_CANARY_FEED_PAUSE
seconds (30). Omarchy's repo database too, read as a check reads it, from
the Server Omarchy's pacman.conf names (the container has no [omarchy]):
one that cannot be read is repo:omarchy, and a feed that sorts below the
package the repo has is feed-below:<pkg>, as such a feed can never show a
newer release.
build: bin/omabump-install --build crush-bin, the real run: the pinned
omarchy-pkgs commit, bin/sync-upstream and the recipe's hook, makepkg.
sudo is a stub that refuses all but the mkdir of the run's own staging
directory (pretended: nothing is made), so the run ends at the next sudo
call, which must be the staging of the package it built; its files must
then all be root's (foreign_owners, the check the installer makes on a
staged copy). With a 40-hex COMMIT, at that omarchy-pkgs commit instead,
through the user's pins.json the plugin merges over its own (a pin
candidate). Either way the clone must end at the commit asked for.

Each prints what it did, a problem as "FAIL <id>: <text>" (the id the
check's name, or feed:<pkg>, feed-below:<pkg> or repo:omarchy), and
"END <check>" as its last line once it ran to its end; exits 1 when
something failed, 0 otherwise.
"""

import dataclasses
import json
import os
import re
import subprocess
import sys
import time

plugin_dir = sys.argv[1]
sys.path.insert(0, os.path.join(plugin_dir, "lib"))

from omabump.apps import SELF_APP, apps_table  # noqa: E402
from omabump.env import Env  # noqa: E402
from omabump.feeds import FeedError, Net, feed_version  # noqa: E402
from omabump.i18n import english  # noqa: E402
from omabump.mise import SAFE_BACKENDS, Mise, active  # noqa: E402
from omabump.repo import Repo  # noqa: E402
from omabump.rules import feed_below_repo  # noqa: E402
from omabump.staging import foreign_owners  # noqa: E402
from omabump.vercmp import newer  # noqa: E402

# The mise check: a shipped entry's tool, on the aqua backend through mise's
# registry, about 20 MB, held at a release from 2026-07 so mise outdated has
# a newer one to name.
MISE_APP, MISE_TOOL, MISE_OLD = "mise:crush", "crush", "0.50.0"
# The build check: the smallest download of the CLI apps with "build": true
# (about 30 MB, crush's release tarball), and makepkg only unpacks it.
BUILD_PKG = "crush-bin"
HOME = os.path.expanduser("~")
# The [omarchy] Server as Omarchy's pacman.conf has it, $arch filled in.
OMARCHY_SERVER = "https://pkgs.omarchy.org/stable/{arch}"
# The run's own staging directory, the one sudo call the stub lets through.
STAGING_MKDIR = re.compile(r"mkdir -m 0755 -- /var/cache/omabump/run\.[A-Za-z0-9]{10}")
# The boundary: every sudo call is recorded and refused, but the mkdir of
# the run's own staging directory, which succeeds without making anything
# (the run reads nothing in it before the copy). A missing build dependency
# would come first, as sudo -k pacman -S --asdeps (refused here: the runner
# must have them), so the first two calls of a good run are
# stage_and_install's: that mkdir, then the copy of the package it built
# into the directory.
SUDO_STUB = r"""#!/bin/bash
printf '%s\n' "$*" >>"$HOME/sudo.log"
[[ $* =~ ^mkdir\ -m\ 0755\ --\ /var/cache/omabump/run\.[A-Za-z0-9]{10}$ ]] && exit 0
echo "live-canary: refused sudo $*: the canary installs nothing" >&2
exit 1
"""
# A run's output as the log shows it: without colours and curl's progress
# meter, which is one line of carriage returns.
COLOUR = re.compile(rb"\x1b\[[0-9;]*m")
PROGRESS = re.compile(rb"^ *% Total|^ *Dload|^ *[0-9]+ +[0-9.]+[kKMG]? +[0-9]+ ")

failed = False


def fail(check, text):
    global failed
    print(f"FAIL {check}: {text}", flush=True)
    failed = True


def say(line):
    print(line, flush=True)


def stderr(line):
    print(line, file=sys.stderr)


def run(argv, timeout=None, cwd=None, merge=False, quiet=False):
    """argv to its end, nothing on stdin: its exit status and its stdout,
    with its stderr when merge says, else on ours unless quiet."""
    if timeout:
        argv = ["timeout", str(timeout), *argv]
    err = subprocess.STDOUT if merge else subprocess.DEVNULL if quiet else None
    r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, text=True,
                       errors="replace")
    return r.returncode, r.stdout


def table(env):
    return apps_table(env.shipped_apps, env.user_apps, stderr)


# --- mise --------------------------------------------------------------------------


def check_mise():
    say(f"mise: {run(['mise', '--version'], timeout=60)[1].strip()}")
    # Omarchy's own config asks for its agents at "latest"; the old release
    # installed under it is the version mise ls reports as active.
    os.makedirs(os.path.join(HOME, ".config", "mise"), exist_ok=True)
    with open(os.path.join(HOME, ".config", "mise", "config.toml"), "w") as f:
        f.write(f'[tools]\n{MISE_TOOL} = "latest"\n')
    rc, out = run(["mise", "install", f"{MISE_TOOL}@{MISE_OLD}"], timeout=600, cwd=HOME, merge=True)
    if rc != 0:
        sys.stdout.write(out)
        fail("mise", f"mise could not install {MISE_TOOL}@{MISE_OLD}")
        return
    say(f'Installed {MISE_TOOL}@{MISE_OLD} under a "latest" request.')
    probe_mise(MISE_APP, MISE_TOOL, MISE_OLD)


def probe_mise(app_id, tool, old):
    """The checker's own code reads it, as a check would."""
    env = Env(plugin_dir)
    apps = table(env)
    app = next((a for a in apps if a.pkg == app_id), None)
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
    print(f"row: state {row['state']}, latest {row['latest'] or '(none)'}, route_ok "
          f"{str(row['route_ok']).lower()}"
          + (f", note: {english(row['note_parts'])}" if row["note_parts"] else "")
          + (f", error: {row['feed_error']}" if row["feed_error"] else ""))
    if row["state"] != "update":
        fail("mise", f"the row's state is {row['state']}, not update")
    elif not newer(row["latest"], have):
        fail("mise", f"the row's newest version, {row['latest']}, is not newer than {have}")


# --- feeds -------------------------------------------------------------------------


def read_feed(app, net):
    """The feed's version, or None and why. Anything feed_version raises
    is the feed's failure: one feed never stops the others."""
    try:
        return feed_version(app, net), ""
    except FeedError as e:
        return None, str(e).strip()[:300]
    except Exception as e:  # noqa: BLE001 - a bug is a failure to report too
        return None, f"{type(e).__name__}: {e}"[:300]


def feed_json(feed):
    """The feed as apps.json gives it, the fields it sets."""
    given = {k: v for k, v in dataclasses.asdict(feed).items() if v and k not in ("error", "is_object")}
    return json.dumps(given, separators=(",", ":"))


def read_repo(net, pause):
    """Omarchy's repo with its database loaded, or None once a second try
    failed too."""
    repo = Repo()
    repo.server = OMARCHY_SERVER.format(arch=net.arch)
    repo.servers = [repo.server]
    for left in (1, 0):
        if repo.load(net, net.arch, server_rc=0):
            say(f"ok [omarchy] {repo.server}: {len(repo.entries)} packages")
            return repo
        if left:
            say(f"retry [omarchy] in {pause}s: {repo.error}")
            time.sleep(pause)
    fail("repo:omarchy", f"{repo.error}; no feed compared with the repo")
    return None


def check_feeds():
    pause = int(os.environ.get("LIVE_CANARY_FEED_PAUSE") or 30)
    env = Env(plugin_dir)
    net = Net()
    repo = read_repo(net, pause)
    apps = [a for a in table(env) if a.has_feed] + [SELF_APP]
    for app in apps:
        pkg = app.pkg
        v, why = read_feed(app, net)
        second = ""
        if v is None:
            say(f"retry {pkg} in {pause}s: {why}")
            time.sleep(pause)
            v, why = read_feed(app, net)
            second = " (second try)"
        if v is None:
            fail(f"feed:{pkg}", f"{feed_json(app.feed)}: {why}")
            continue
        say(f"ok {pkg} {v}{second}")
        packaged = repo.lookup(pkg) if repo else None
        if packaged and feed_below_repo(packaged[0], v):
            fail(f"feed-below:{pkg}", f"{feed_json(app.feed)}: gives {v}, which sorts below the {packaged[0]} the "
                                      "[omarchy] repo has: the row can never show a newer release")
    say(f"{len(apps)} feeds read.")


# --- build -------------------------------------------------------------------------


def install_build(stub):
    """bin/omabump-install --build, its output shown as it runs, so a run the
    step's time limit stops still shows how far it got. Its exit status."""
    proc = subprocess.Popen(["timeout", "2400", os.path.join(plugin_dir, "bin", "omabump-install"), "--build", BUILD_PKG],
                            env=dict(os.environ, PATH=f"{stub}:{os.environ.get('PATH', '')}"),
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    rest = b""

    def show(line):
        line = COLOUR.sub(b"", line)
        if not PROGRESS.search(line):
            sys.stdout.buffer.write(line + b"\n")
            sys.stdout.flush()

    while chunk := proc.stdout.read1(65536):
        *lines, rest = re.split(rb"[\r\n]", rest + chunk)
        for line in lines:
            show(line)
    if rest:
        show(rest)
    return proc.wait()


def check_build(commit):
    stub = os.path.join(HOME, "canary-bin")
    user_pins = os.path.join(HOME, ".config", "omarchy", "omabump", "pins.json")
    os.makedirs(stub, exist_ok=True)
    os.makedirs(os.path.dirname(user_pins), exist_ok=True)
    # A candidate goes in the user's pins.json, which the plugin merges over
    # its own: the same run, at another commit.
    if commit:
        with open(user_pins, "w") as f:
            f.write(f'{{"omarchyPkgs": {{"commit": "{commit}"}}}}\n')
        want = commit
        say(f"Pin: {want} (a candidate, through {user_pins})")
    else:
        if os.path.exists(user_pins):
            os.remove(user_pins)
        with open(os.path.join(plugin_dir, "pins.json")) as f:
            want = (json.load(f).get("omarchyPkgs") or {}).get("commit") or ""
        say(f"Pin: {want} (pins.json)")
    sudo_log = os.path.join(HOME, "sudo.log")
    open(sudo_log, "w").close()
    with open(os.path.join(stub, "sudo"), "w") as f:
        f.write(SUDO_STUB)
    os.chmod(os.path.join(stub, "sudo"), 0o755)
    with open(os.path.join(HOME, ".config", "omarchy", "shell.json"), "w") as f:
        f.write('{"plugins": [{"id": "io.github.vladkarok.omabump", "buildAhead": true}]}\n')
    say(f"Running: bin/omabump-install --build {BUILD_PKG}")
    rc = install_build(stub)
    say(f"omabump-install exited {rc}")
    git_rc, head = run(["git", "-C", os.path.join(HOME, ".cache", "omabump", "omarchy-pkgs"), "rev-parse", "-q",
                        "--verify", "HEAD"], quiet=True)
    head = head.strip() if git_rc == 0 else ""
    say(f"omarchy-pkgs clone at: {head or '(none)'}")
    if head != want:
        fail("build", f"the run did not build at {want} (the clone is at {head or 'nothing'})")
        return
    with open(sudo_log) as f:
        calls = f.read().split("\n")
    first, second = (calls + ["", ""])[:2]
    say(f"First sudo calls: {first or '(none)'} | {second or '(none)'}")
    staging = first.removeprefix("mkdir -m 0755 -- ")
    want_copy = f"install -o root -g root -m 0644 -- /dev/stdin {staging}/{BUILD_PKG}-"
    if not STAGING_MKDIR.fullmatch(first) or not (second.startswith(want_copy) and second.endswith(".pkg.tar")):
        fail("build", f"the run did not reach the staging of a built {BUILD_PKG} package (first sudo calls: "
                      f"{first or 'none'} | {second or 'none'}, exit {rc})")
        return
    path = os.path.join(HOME, ".cache", "omabump", "packages", os.path.basename(second))
    if not os.path.isfile(path):
        fail("build", f"the package the run staged is not in {path}")
        return
    qp_rc, line = run(["pacman", "-Qp", "--", path])
    if qp_rc != 0:
        fail("build", f"pacman cannot read {path}")
        return
    line = line.strip()
    say(f"Built: {line} ({run(['du', '-h', path])[1].split()[0]})")
    if line.split(" ")[0] != BUILD_PKG:
        fail("build", f"{path} is {line}, not {BUILD_PKG}")
    # The owner check the installer makes on the staged copy, on the file
    # itself, with bsdtar from where the installer runs it.
    owner_env = Env(plugin_dir)
    owner_env.paths_load()
    owners = foreign_owners(owner_env, path)
    if owners is None:
        fail("build", f"bsdtar cannot list {path}")
    elif owners:
        fail("build", f"files of {path} pacman would install with another owner than root: {'; '.join(owners)}")


def main():
    what, args = sys.argv[2], sys.argv[3:]
    checks = {("mise", 0): check_mise, ("feeds", 0): check_feeds, ("build", 0): lambda: check_build(""),
              ("build", 1): check_build}
    check = checks.get((what, len(args)))
    if check is None:
        stderr("usage: live_canary_probe.py PLUGIN_DIR mise | feeds | build [COMMIT]")
        return 2
    try:
        check(*args)
    except Exception as e:  # noqa: BLE001 - the check's failure, with its id
        fail(what, f"the check failed: {type(e).__name__}: {e}")
    # A log without this line is a check stopped half way.
    say(f"END {what}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
