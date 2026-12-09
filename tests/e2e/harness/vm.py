"""The lab VM from the host: the libvirt session domain, the offline qemu-img
snapshots of its disk, and commands in the guest over ssh.

Every command here runs with a timeout and stdin from /dev/null (or the
bytes it is given), never the host's stdin. A step the lab cannot go on
without raises LabError, which ends the command with "lab: <why>".
"""

import contextlib
import os
import re
import shlex
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT_DIR = os.path.join(ROOT, ".tests", "e2e")

HOST = os.environ.get("OMABUMP_LAB_HOST") or "omarchy-vm"
DOMAIN = os.environ.get("OMABUMP_LAB_DOMAIN") or "oskar"
DISK = os.environ.get("OMABUMP_LAB_DISK") or os.path.expanduser("~/.local/share/omarchy-vm/osk-omarchy.qcow2")
BASE_SNAP = "base-0.3.1"
WORLD_SNAP = "lab-world"

# In the guest: the lab's scripts and state, and the plugin's paths under
# the desktop user's home (where ssh starts).
LAB = "/srv/omabump-lab"
PLUGIN_REL = ".config/omarchy/plugins/io.github.vladkarok.omabump"
STATUS_REL = ".local/state/omarchy/plugins/io.github.vladkarok.omabump/status.json"
GUEST_SCRIPTS = ("world", "server.py", "desk")

_RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
SSH_OPTS = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "ServerAliveInterval=10",
            "-o", "ControlMaster=auto", "-o", f"ControlPath={_RUNTIME}/omabump-lab-%C",
            "-o", "ControlPersist=120"]
_RSYNC_SSH = ["-e", shlex.join(["ssh", *SSH_OPTS])]


class LabError(Exception):
    pass


def note(msg):
    print(f"lab: {msg}", file=sys.stderr, flush=True)


def run(argv, timeout, *, data=None, stdout=subprocess.PIPE, stderr=None, cwd=None):
    """argv bounded as timeout(1) bounds it: (exit, stdout as text), exit 124
    when the time ran out and 127, as a shell has it, when argv[0] cannot
    run.

    argv runs in a process group of its own, and when the time runs out, or
    the lab is stopped (Ctrl-C, TERM) while it runs, the whole group goes,
    not only argv: an rsync's ssh transport, say, which would otherwise go
    on in the guest after the lab released the VM's lock."""
    sys.stdout.flush()
    try:
        p = subprocess.Popen(argv, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                             stdout=stdout, stderr=stderr, cwd=cwd, start_new_session=True)
    except OSError as e:
        note(f"{argv[0]}: {e.strerror}")
        return 127, ""
    try:
        out, _ = p.communicate(data, timeout=timeout)
    except subprocess.TimeoutExpired:
        _end_group(p)
        return 124, ""
    except BaseException:
        _end_group(p)
        raise
    return p.returncode, _text(out)


def _end_group(p, grace=2):
    """TERM to p's process group, and KILL to what is left of it once p has
    exited or grace seconds passed; then p reaped. p stays a zombie until
    then, so its group id cannot be reused by an unrelated group in between."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(p.pid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
            break
        time.sleep(0.05)
    with contextlib.suppress(ProcessLookupError):
        os.killpg(p.pid, signal.SIGKILL)
    # Its pipes may still be held by a process that left the group (an ssh
    # master daemonizes): do not wait on them.
    for f in (p.stdin, p.stdout, p.stderr):
        if f:
            f.close()
    p.wait()


def _text(b):
    return b.decode(errors="replace") if b else ""


def must(argv, timeout, what, **kw):
    """run() that has to succeed."""
    rc, out = run(argv, timeout, **kw)
    if rc:
        raise LabError(f"{what} failed (exit {rc})")
    return out


# --- the guest --------------------------------------------------------------

def ssh(cmd, *, timeout=300, merge=False, quiet=False, show=False, data=None):
    """The bash command cmd in the guest: (exit, its stdout less trailing
    newlines, as $(...) has it). merge adds its stderr to the output, quiet
    drops it, and otherwise it goes to ours; show passes stdout through."""
    stderr = subprocess.STDOUT if merge else subprocess.DEVNULL if quiet else None
    rc, out = run(["ssh", *SSH_OPTS, HOST, "bash -c " + shlex.quote(cmd)], timeout, data=data,
                  stdout=sys.stdout if show else subprocess.PIPE, stderr=stderr)
    return rc, out.rstrip("\n")


def guest(cmd, what=None, **kw):
    """ssh() that has to succeed: its output."""
    rc, out = ssh(cmd, **kw)
    if rc:
        raise LabError(f"{what or 'in the guest: ' + cmd} failed (exit {rc})")
    return out


def read(cmd):
    """What cmd prints in the guest, whether or not it succeeds: for
    assertions, which report a wrong answer themselves."""
    return ssh(cmd)[1]


def world_cmd(*args):
    return f"{LAB}/bin/world {shlex.join(args)}"


def desk_cmd(*args):
    return f"{LAB}/bin/desk {shlex.join(args)}"


def desk(*args, **kw):
    """guest/desk's verb in the guest, which has to succeed: its output."""
    return guest(desk_cmd(*args), f"desk {' '.join(args)}", **kw)


def put(data, path):
    """The bytes data as the guest file path."""
    guest("cat >" + shlex.quote(path), f"copying {path} into the guest", data=data, timeout=60)


def fetch(remote_dir, local_dir):
    """The guest directory remote_dir's files into the host's local_dir."""
    must(["rsync", "-a", *_RSYNC_SSH, f"{HOST}:{remote_dir}/", f"{local_dir}/"], 120,
         f"fetching {remote_dir} from the guest")


def push():
    """The worktree's plugin code and the lab's guest scripts into the guest."""
    guest(f"sudo -n mkdir -p {LAB}/bin && sudo -n chown $(id -un): {LAB} {LAB}/bin")
    must(["rsync", "-a", "--delete", "--exclude", ".git", "--exclude", ".claude", "--exclude", ".tests",
          "--exclude", "__pycache__", *_RSYNC_SSH, f"{ROOT}/", f"{HOST}:{PLUGIN_REL}/"], 120,
         "copying the plugin into the guest")
    must(["rsync", "-a", *_RSYNC_SSH, *(os.path.join(HERE, "guest", f) for f in GUEST_SCRIPTS),
          f"{HOST}:{LAB}/bin/"], 60, "copying the guest scripts into the guest")


_SERVER_UP = """sudo -n systemctl restart omabump-lab.service
n=0; until [[ $(curl -s --max-time 5 -o /dev/null -w '%{http_code}' https://x.ai/ 2>/dev/null) != 000 ]]; do
  (( ++n < 30 )) || exit 1; sleep 1; done"""


def server_up():
    """The lab server running the pushed server.py and answering."""
    guest(_SERVER_UP, "the lab server answering in the guest")


def world_present():
    return ssh(f"test -x {LAB}/bin/world && test -f {LAB}/state/main.sha")[0] == 0


def _poll(done, what, tries=100, every=3):
    """Waits until done() holds: tries times, every seconds apart."""
    for _ in range(tries):
        if done():
            return
        time.sleep(every)
    raise LabError(what)


def reboot():
    """The guest rebooted, and answering again on its new boot."""
    boot_id = "cat /proc/sys/kernel/random/boot_id"
    before = guest(boot_id)
    ssh("sudo -n systemctl reboot", quiet=True)
    ssh_close()

    def new_boot():
        rc, now = ssh(boot_id, timeout=10, quiet=True)
        return rc == 0 and now != before and re.fullmatch(r"[0-9a-f-]+", now) is not None
    _poll(new_boot, "the guest did not come back from its reboot within 5 minutes")


# --- the domain and its disk ------------------------------------------------

def _virsh(*args):
    return must(["virsh", "-c", "qemu:///session", *args], 60, f"virsh {' '.join(args)}")


def state():
    rc, out = run(["virsh", "-c", "qemu:///session", "domstate", DOMAIN], 60, stderr=subprocess.DEVNULL)
    return out.split("\n", 1)[0] if rc == 0 else ""


def ssh_close():
    run(["ssh", *SSH_OPTS, "-O", "exit", HOST], 10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop():
    ssh_close()
    if state() == "running":
        run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HOST, "sudo -n systemctl poweroff"], 30,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _poll(lambda: state() == "shut off", f"{DOMAIN} did not shut off within 5 minutes")


def start():
    if state() != "running":
        _virsh("start", DOMAIN)
    _poll(lambda: run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", HOST, "true"], 5,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)[0] == 0,
          f"no ssh to {HOST} after 5 minutes")


def _disk_idle():
    """qemu-img only ever runs on the domain's own disk, with the domain shut off."""
    if state() != "shut off":
        raise LabError("refusing qemu-img on a running domain")
    disks = [f[3] for f in (line.split() for line in _virsh("domblklist", DOMAIN, "--details").splitlines())
             if len(f) >= 4 and f[1] == "disk"]
    if DISK not in disks:
        raise LabError(f"{DISK} is not a disk of {DOMAIN}; refusing qemu-img")


def snap_has(name):
    _disk_idle()
    listing = must(["qemu-img", "snapshot", "-l", DISK], 60, "qemu-img snapshot -l")
    return name in (line.split()[1] for line in listing.splitlines()[2:] if len(line.split()) > 1)


def snap_apply(name):
    _disk_idle()
    note(f"reverting the guest disk to {name}")
    must(["qemu-img", "snapshot", "-a", name, DISK], 300, f"reverting to {name}")


def snap_save_world():
    _disk_idle()
    if snap_has(WORLD_SNAP):
        must(["qemu-img", "snapshot", "-d", WORLD_SNAP, DISK], 300, f"deleting {WORLD_SNAP}")
    must(["qemu-img", "snapshot", "-c", WORLD_SNAP, DISK], 300, f"saving {WORLD_SNAP}")
    note(f"saved the snapshot {WORLD_SNAP}")
