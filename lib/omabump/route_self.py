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

import os
import shutil

from . import procs, release_tag
from .feeds import FeedError, feed_version
from .release_tag import OID, SIGNERS, CannotCheck, NotVerified
from .text import term_safe, term_safe_bytes, version_ok
from .vercmp import newer

SELF_REPO = "https://github.com/vladkarok/omabump"
# The validator, Omarchy's own (standalone) or through omarchy.
VALIDATE = ["omarchy-plugin-validate"]
OMARCHY_VALIDATE = ["omarchy", "plugin", "validate"]


def self_git(run, *args, quiet=False):
    """git in the plugin's clone (release_tag.repo_git)."""
    return release_tag.repo_git(run.env.plugin_dir, *args, quiet=quiet)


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
    return oid if r.rc == 0 and OID.fullmatch(oid) else ""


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
    try:
        signers = release_tag.trusted_signers(run.env.plugin_dir, before, "the installed commit")
    except CannotCheck as e:
        run.io.err(str(e))
        return None
    except NotVerified as e:
        run.io.err(f"cannot verify the release: {e}")
        return None
    r = self_git(run, "fetch", "-q", "--no-tags", "origin", "--", f"refs/tags/{tag}")
    if r.out:
        procs.flush()
        os.write(2, r.out)
    if r.rc != 0:
        run.io.err(f"could not fetch the tag {tag}")
        return None
    try:
        target = release_tag.verify(run.env.plugin_dir, "FETCH_HEAD", latest, signers, run.env.cache_dir)
    except NotVerified as e:
        run.io.err(str(e))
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
    return release_tag.repo_git(run.env.plugin_dir, *args, inherit=True).rc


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
