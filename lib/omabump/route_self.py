"""Omabump's own update: the plugin's clone fast-forwarded to the commit
the release tag names, once the tag's SSH signature is by a key the
installed release pins (keys/release-signers) and you have read its log
and answered y, then
validated as Omarchy's updater does and started once; rolled back if the
merge, the validation or the start fails, or the run is stopped before
they passed.
`omarchy plugin update` would install the repository's HEAD instead.

git runs hardened, HTTPS only, never asking for a credential, and bounded.
Every module the installer needs is imported before the merge replaces the
plugin's files under it.
"""

import contextlib
import os
import re
import shutil

from . import jsonio, procs
from .env import PLUGIN_ID
from .feeds import FeedError, feed_version
from .pkgs import GIT_ENV_DROP, GIT_SAFE
from .state import temp_name
from .text import term_safe, term_safe_bytes, version_ok
from .vercmp import newer

SELF_REPO = "https://github.com/vladkarok/omabump"
# The validator, Omarchy's own (standalone) or through omarchy.
VALIDATE = ["omarchy-plugin-validate"]
OMARCHY_VALIDATE = ["omarchy", "plugin", "validate"]
# Who may sign a release tag, as ssh-keygen's allowed signers: the file in
# the installed commit, never the work tree's or the fetched release's.
SIGNERS = "keys/release-signers"
SSH_KEYGEN = "/usr/bin/ssh-keygen"
# The most either file read from a commit (SIGNERS, manifest.json) may hold.
BLOB_MAX = 65536
_OID = re.compile(r"[0-9a-f]{40}")
_BLOB = re.compile(r"(?:100644|100755) blob ([0-9a-f]{40}) +([0-9]{1,10})\t([^\n]*)\n")
_GIT_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}


def self_git(run, *args, quiet=False, inherit=False):
    """git in the plugin's clone, its stderr on the terminal (none when
    quiet), under a two-minute limit. Your git config applies (an
    insteadOf names the origin as git fetches it)."""
    return procs.run(["git", *GIT_SAFE, "-C", run.env.plugin_dir, *args], timeout=120, kill_after=10,
                     env=procs.base_env(_GIT_ENV, drop=GIT_ENV_DROP), capture_err=False if quiet else True,
                     pass_err=not quiet and not inherit, inherit=inherit)


def _text(r):
    return r.line


def origin_ok(run):
    """The clone's origin, as git would fetch it, is the canonical
    repository, in any letter case, with or without .git."""
    r = self_git(run, "remote", "get-url", "origin", quiet=True)
    if r.rc != 0:
        return False
    url = _text(r).lower()
    return url in (SELF_REPO, SELF_REPO + ".git")


def head_commit(run):
    """The commit the clone is at, "" when git names none."""
    r = self_git(run, "rev-parse", "--verify", "-q", "HEAD")
    oid = _text(r)
    return oid if r.rc == 0 and _OID.fullmatch(oid) else ""


def _read_blob(run, commit, relpath, max_bytes):
    """The bytes of the file relpath in the commit, None unless it is a
    regular file there (no link, nor under one) of 1 to max_bytes bytes.
    From git's objects: the work tree's file can differ with git status
    silent (assume-unchanged, skip-worktree)."""
    r = self_git(run, "ls-tree", "-l", commit, "--", relpath, quiet=True)
    m = _BLOB.fullmatch(r.text) if r.rc == 0 else None
    if not m or m.group(3) != relpath or not 0 < int(m.group(2)) <= max_bytes:
        return None
    r = self_git(run, "cat-file", "blob", m.group(1), quiet=True)
    return r.out if r.rc == 0 and len(r.out) == int(m.group(2)) else None


@contextlib.contextmanager
def signers_file(run, data):
    """data in a private file of the cache directory, for as long as the
    block runs: ssh-keygen takes the signers by path only."""
    os.makedirs(run.env.cache_dir, mode=0o700, exist_ok=True)
    path = os.path.join(run.env.cache_dir, temp_name("release-signers."))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        yield path
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


def signed_commit(run, tag, oid, signers):
    """The commit the tag object oid names, once its signature is by a key
    of the file signers; None with the reason on stderr. The commit and
    the tag's name are read from the signed object: an older release's tag
    served under this name still verifies, but names itself."""
    # Every setting that chooses who verifies or whom to trust is given
    # here, over your own git config: ssh-keygen and the pinned keys alone.
    # The other backends fail, so a key in your PGP or X.509 keyring never
    # counts. %(type) and %(object) are the tag's own, one step down;
    # %(*objecttype) would follow a tag of a tag to its commit.
    r = self_git(run,
                 "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
                 "-c", f"gpg.ssh.allowedSignersFile={signers}",
                 "-c", "gpg.program=/bin/false",
                 "-c", "gpg.openpgp.program=/bin/false",
                 "-c", "gpg.x509.program=/bin/false",
                 "-c", "gpg.minTrustLevel=fully",
                 "verify-tag", "--format=%(tag)%00%(type)%00%(object)", oid)
    if r.rc != 0:
        run.io.err(f"the tag {tag} is not signed by a release key in {SIGNERS}")
        return None
    fields = r.out.decode("utf-8", "surrogateescape").rstrip("\r\n").split("\x00")
    if len(fields) != 3:
        run.io.err(f"git verify-tag gave no readable answer for the tag {tag}")
        return None
    signed_tag, obj_type, target = fields
    if signed_tag != tag:
        run.io.err(f"the tag fetched as {tag} was signed as {term_safe(signed_tag)}")
        return None
    if obj_type != "commit" or not _OID.fullmatch(target):
        run.io.err(f"the tag {tag} does not name a commit")
        return None
    return target


def manifest_ok(run, target, latest):
    """The commit's own manifest.json says it is this plugin at version
    latest."""
    data = _read_blob(run, target, "manifest.json", BLOB_MAX)
    try:
        doc = jsonio.loads_strict(data) if data is not None else None
    except jsonio.JsonError:
        return False
    return isinstance(doc, dict) and doc.get("id") == PLUGIN_ID and doc.get("version") == latest


def plan(run, latest, before):
    """Fetches the tag v<latest> and nothing else into FETCH_HEAD and checks
    that the clone may fast-forward to it from before, the installed commit:
    no local changes, the tag signed by a key before pins, its commit this
    plugin at that version, and before an ancestor of it. The commit, or None
    with the reason on stderr. Nothing of the release is shown or run
    before its signature passed."""
    tag = f"v{latest}"
    if not version_ok(latest):
        run.io.err(f"'{latest}' is not a release version")
        return None
    # --untracked-files=normal whatever status.showUntrackedFiles says: the
    # rollback's git clean -fd deletes any untracked file this would not see.
    r = self_git(run, "status", "--porcelain", "--untracked-files=normal")
    if r.rc != 0:
        run.io.err(f"git status failed in {run.env.plugin_dir}")
        return None
    if _text(r):
        run.io.err(f"the plugin clone {run.env.plugin_dir} has local changes")
        return None
    signers = _read_blob(run, before, SIGNERS, BLOB_MAX)
    if signers is None:
        run.io.err(f"cannot verify the release: the installed commit {before[:12]} has no regular file {SIGNERS} "
                   "of at most 64 KiB")
        return None
    if not os.access(SSH_KEYGEN, os.X_OK):
        run.io.err(f"cannot verify the release: {SSH_KEYGEN} is missing (install openssh)")
        return None
    r = self_git(run, "fetch", "-q", "--no-tags", "origin", "--", f"refs/tags/{tag}")
    if r.out:
        procs.flush()
        os.write(2, r.out)
    if r.rc != 0:
        run.io.err(f"could not fetch the tag {tag}")
        return None
    # Read once: from here on the tag is this object, whatever becomes of
    # FETCH_HEAD.
    r = self_git(run, "rev-parse", "--verify", "-q", "FETCH_HEAD")
    oid = _text(r)
    if r.rc != 0 or not _OID.fullmatch(oid):
        run.io.err(f"could not read the fetched tag {tag}")
        return None
    try:
        with signers_file(run, signers) as path:
            target = signed_commit(run, tag, oid, path)
    except OSError as e:
        run.io.err(f"cannot verify the release: {run.env.cache_dir}: {e.strerror or e}")
        return None
    if target is None:
        return None
    if not manifest_ok(run, target, latest):
        run.io.err(f"manifest.json in the tag {tag} ({target[:12]}) is not {PLUGIN_ID} {latest}")
        return None
    if self_git(run, "merge-base", "--is-ancestor", before, target).rc != 0:
        run.io.err(f"the tag {tag} ({target[:12]}) does not contain the installed commit, so it is not a fast-forward")
        return None
    return target


def install(run):
    env = run.env
    standalone = shutil.which("omarchy-plugin-validate") is not None
    validate = VALIDATE if standalone else OMARCHY_VALIDATE
    if not shutil.which(validate[0]):
        run.io.die("omarchy-plugin-validate is missing")
    try:
        latest = feed_version(run.app, run.net)
    except FeedError as e:
        run.io.err(str(e).rstrip("\n"))
        run.io.die("could not read Omabump's newest release")
    run.io.out(f"Newest release: {latest}")
    if not newer(latest, run.installed):
        run.now.nothing_newer(run.installed, f"Omabump's newest release is {latest}", "the panel showed")
    if not origin_ok(run):
        run.io.refuse(f"the plugin clone's origin is not {SELF_REPO}; check the clone's remote and git url.insteadOf "
                      "settings, then run Update again")
    # Read once, before any check: what is verified, shown and merged is all
    # from this commit, and the clone must still be at it after your answer.
    before = head_commit(run)
    if not before:
        run.io.die(f"git rev-parse HEAD failed in {env.plugin_dir}")
    target = plan(run, latest, before)
    if target is None:
        run.io.die(f"not updating to v{latest}; nothing changed")
    run.io.out(f"Release v{latest} is commit {target}, its tag signed by a key in {SIGNERS}.", "")
    short = self_git(run, "rev-parse", "--short", before)
    run.io.out(f"Commits after the installed {_text(short)}:")
    run.io.write_raw(term_safe_bytes(self_git(run, "--no-pager", "log", "--no-color", "--oneline",
                                           f"{before}..{target}").out))
    run.io.out("")
    run.io.write_raw(term_safe_bytes(self_git(run, "--no-pager", "diff", "--no-color", "--stat", before, target).out))
    run.io.out("")
    run.io.prepare_stop(f"Would ask: Update Omabump to {latest}? [y/N]",
                        f"Would run: git merge --ff-only --no-squash --no-overwrite-ignore {target} in "
                        f"{env.plugin_dir}, "
                        f"{' '.join(validate)} {env.plugin_dir}, the new checker and installer with --help (if any "
                        "fails or the run is stopped before they passed: git reset --hard to the installed commit "
                        "and git clean -fd), "
                        "omarchy-shell shell rescanPlugins")
    if ask(run, f"Update Omabump to {latest}? [y/N] ") not in ("y", "Y"):
        run.io.out("Not updated.")
        run.io.exit(0)
    # The prompt can wait for minutes: refuse if the clone changed
    # meanwhile, so a rollback can never discard an edit made while it
    # waited.
    if head_commit(run) != before:
        run.io.die("the plugin clone moved while waiting; nothing changed, run Update again")
    r = self_git(run, "status", "--porcelain", "--untracked-files=normal")
    if r.rc != 0:
        # No answer is no clean clone: the rollback could discard an edit.
        run.io.die(f"git status failed in {env.plugin_dir}; nothing changed")
    if _text(r):
        run.io.die("the plugin clone has local changes now; nothing changed")
    merge(run, before, target, standalone)
    r_rescan = procs.run(["omarchy-shell", "shell", "rescanPlugins"], capture_err=False)
    if r_rescan.rc != 0:
        run.io.err(f"omabump: warning: omarchy-shell shell rescanPlugins failed (exit {r_rescan.rc}); "
                   "restart the shell to load the new version")
    r_check = procs.fg([f"{env.plugin_dir}/bin/omabump-check", "--no-notify", "--wait"])
    if r_check != 0:
        run.io.err(f"omabump: warning: post-update check exited {r_check}")
    # rescanPlugins finds the plugin again, but QML it already loaded can
    # stay cached, while the row already reads the new version.
    run.io.out(f"Omabump is now {latest}. Restart the shell to load its new panel: omarchy restart shell")
    run.io.exit(0)


def ask(run, prompt):
    """Your answer, read from the terminal itself (/dev/tty), never stdin:
    "" when there is no terminal to ask on."""
    try:
        tty = open("/dev/tty", "r+b", buffering=0)
    except OSError as e:
        run.io.err(f"omabump: no terminal to ask on (/dev/tty: {e.strerror})")
        return ""
    with tty:
        procs.flush()
        os.write(2, prompt.encode())
        line = b""
        while not line.endswith(b"\n"):
            c = tty.read(1)
            if not c:
                break
            line += c
    return line.decode("utf-8", "surrogateescape").strip(" \t\n")


def _held_git(run, *args):
    """git for the merge and the rollback: under timeout alone, so that a
    Ctrl-C or a closing terminal does not cut it short."""
    return procs.run(["git", *GIT_SAFE, "-C", run.env.plugin_dir, *args], timeout=120, kill_after=10,
                     env=procs.base_env(_GIT_ENV, drop=GIT_ENV_DROP), inherit=True).rc


def start_error(run, check=None):
    """Why the checker or the installer now in the clone does not start,
    "" when both do. Each runs with --help through its own launcher, in a
    Python of its own, which imports every module it has before it prints
    its usage (the installer's as a usage error, exit 2): the validator
    does not run these. Only --help, which a later release answers too.
    With check, it runs before each launcher so a concurrent checkout or
    edit stops before an unverified launcher runs."""
    d = run.env.plugin_dir
    for name, call in (
            ("omabump-check", lambda: procs.run([f"{d}/bin/omabump-check", "--help"], timeout=60)),
            ("omabump-install", lambda: procs.run([f"{d}/bin/omabump-install", "--help"], timeout=60))):
        if check is not None:
            check()
        r = call()
        if r.rc == 0 or r.rc == 2 and "usage: " in r.text + r.etext:
            continue
        said = term_safe(r.eline.split("\n")[-1][:300])
        return f"{name} --help exited {r.rc}" + (f": {said}" if said else "")
    return ""


def not_landed(run, target):
    """Why the clone is not exactly at target after git merge said it
    succeeded, "" when it is. merge also succeeds with nothing to do when
    the clone was moved past target meanwhile, and your branch's
    mergeOptions can change what it does."""
    if head_commit(run) != target:
        return f"git merge --ff-only {target} did not leave the clone at that commit"
    r = self_git(run, "status", "--porcelain", "--untracked-files=normal")
    if r.rc != 0:
        return "git status failed after the merge"
    return "the merge left local changes in the clone" if _text(r) else ""


def merge(run, before, target, standalone):
    """Fast-forwards the clone from before to target, checks that it is
    there (not_landed), validates the result and starts it (start_error);
    if one fails, or the run is stopped or fails meanwhile, self_undo puts
    the clone back. A signal waits for the step it comes in
    (procs.signals_held): rolling back at once would race a merge that
    carries on and lands, and a step cut short would leave a plugin no
    release names or one never validated."""
    with procs.signals_held() as stopped:
        def undo_if(why):
            if stopped:
                why = "the update stopped part way"
            if why:
                self_undo(run, before, target, why)
        def stop_if_moved():
            moved = not_landed(run, target)
            if moved:
                # The merge already landed cleanly at target; any later
                # checkout or local edit belongs to whoever touched the
                # clone meanwhile, so stop without resetting or cleaning it.
                procs.ignore_signals()
                run.io.die(f"{moved} meanwhile, so it was not rolled back; see git -C {run.env.plugin_dir} status")
        landed = False
        try:
            rc = _held_git(run, "merge", "-q", "--ff-only", "--no-squash", "--no-overwrite-ignore", target)
            undo_if(rc != 0 and f"git merge --ff-only {target} failed")
            undo_if(not_landed(run, target))
            landed = True
            rc = procs.fg([*VALIDATE, run.env.plugin_dir] if standalone else [*OMARCHY_VALIDATE, run.env.plugin_dir],
                          stdin=procs.DEVNULL)
            stop_if_moved()
            undo_if(rc != 0 and "the new version failed validation")
            why = start_error(run, stop_if_moved)
            stop_if_moved()
            undo_if(why and f"the new version does not start ({why})")
        except Exception:
            if landed:
                stop_if_moved()
            self_undo(run, before, target, "the update stopped part way")


def self_undo(run, before, target, why):
    """Puts the clone back at the commit before the merge and ends the run
    with why. A clone not positively at before or target (moved to another
    commit, or an unborn/unreadable HEAD) is left as it is, since a reset
    would discard it.
    git clean -fd removes the new files a failed merge left untracked; not
    -x, which would delete ignored files of yours too. Signals are ignored
    from here on: a reset cut short would leave the release in place."""
    procs.ignore_signals()
    d = run.env.plugin_dir
    head = head_commit(run)
    if head not in (before, target):
        where = head[:12] if head else "an unreadable or unborn commit"
        run.io.die(f"{why}; the plugin clone moved to {where} meanwhile, so it was not rolled back; "
                   f"see git -C {d} status")
    if _held_git(run, "reset", "-q", "--hard", before) == 0 and _held_git(run, "clean", "-qfd") == 0:
        run.io.die(f"{why}; rolled back to {before[:12]}, the old version is still installed")
    run.io.die(f"{why}, and the rollback failed; see git -C {d} status, and restore it with: git -C {d} reset --hard "
               f"{before}")
