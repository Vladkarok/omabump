"""Omabump's own update: the plugin's clone fast-forwarded to the commit
the release tag names, once you have read its log and answered y, then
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

from . import procs
from .env import PLUGIN_ID
from .feeds import FeedError, feed_version
from .pkgs import GIT_ENV_DROP, GIT_SAFE
from .text import term_safe, term_safe_bytes, version_ok
from .vercmp import newer

SELF_REPO = "https://github.com/vladkarok/omabump"
# The validator, Omarchy's own (standalone) or through omarchy.
VALIDATE = ["omarchy-plugin-validate"]
OMARCHY_VALIDATE = ["omarchy", "plugin", "validate"]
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


def plan(run, latest):
    """Fetches the tag v<latest> and nothing else into FETCH_HEAD and checks
    that the clone can fast-forward to it: no local changes, and the
    installed commit an ancestor of the tagged one. The commit, or None
    with the reason on stderr."""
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
    r = self_git(run, "fetch", "-q", "--no-tags", "origin", "--", f"refs/tags/{tag}")
    if r.out:
        procs.flush()
        os.write(2, r.out)
    if r.rc != 0:
        run.io.err(f"could not fetch the tag {tag}")
        return None
    r = self_git(run, "rev-parse", "--verify", "-q", "FETCH_HEAD^{commit}")
    target = _text(r)
    if r.rc != 0:
        run.io.err(f"the tag {tag} names no commit")
        return None
    if self_git(run, "merge-base", "--is-ancestor", "HEAD", target).rc != 0:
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
        run.io.refuse(f"the plugin clone's origin is not {SELF_REPO}; update it with: omarchy plugin update "
                      f"{PLUGIN_ID}")
    target = plan(run, latest)
    if target is None:
        run.io.die(f"not updating to v{latest}. omarchy plugin update {PLUGIN_ID} still works; it installs the "
                   "repository's HEAD")
    run.io.out(f"Release v{latest} is commit {target}.", "")
    short = self_git(run, "rev-parse", "--short", "HEAD")
    run.io.out(f"Commits after the installed {_text(short)}:")
    run.io.write_raw(term_safe_bytes(self_git(run, "--no-pager", "log", "--no-color", "--oneline",
                                           f"HEAD..{target}").out))
    run.io.out("")
    run.io.write_raw(term_safe_bytes(self_git(run, "--no-pager", "diff", "--no-color", "--stat", "HEAD", target).out))
    run.io.out("")
    run.io.prepare_stop(f"Would ask: Update Omabump to {latest}? [y/N]",
                        f"Would run: git merge --ff-only --no-overwrite-ignore {target} in {env.plugin_dir}, "
                        f"{' '.join(validate)} {env.plugin_dir}, the new checker and installer with --help (if any "
                        "fails or the run is stopped before they passed: git reset --hard to the installed commit "
                        "and git clean -fd), "
                        "omarchy-shell shell rescanPlugins")
    r = self_git(run, "rev-parse", "HEAD")
    if r.rc != 0:
        run.io.die(f"git rev-parse HEAD failed in {env.plugin_dir}")
    before = _text(r)
    if ask(run, f"Update Omabump to {latest}? [y/N] ") not in ("y", "Y"):
        run.io.out("Not updated.")
        run.io.exit(0)
    # The prompt can wait for minutes: refuse if the clone changed
    # meanwhile, so a rollback can never discard an edit made while it
    # waited.
    if _text(self_git(run, "rev-parse", "HEAD")) != before:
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


def start_error(run):
    """Why the checker or the installer now in the clone does not start,
    "" when both do. Each runs with --help through its own launcher, in a
    Python of its own, which imports every module it has before it prints
    its usage (the installer's as a usage error, exit 2): the validator
    does not run these. Only --help, which a later release answers too."""
    d = run.env.plugin_dir
    for name, r in (("omabump-check", procs.run([f"{d}/bin/omabump-check", "--help"], timeout=60)),
                    ("omabump-install", procs.run([f"{d}/bin/omabump-install", "--help"], timeout=60))):
        if r.rc == 0 or r.rc == 2 and "usage: " in r.text + r.etext:
            continue
        said = term_safe(r.eline.split("\n")[-1][:300])
        return f"{name} --help exited {r.rc}" + (f": {said}" if said else "")
    return ""


def merge(run, before, target, standalone):
    """Fast-forwards the clone from before to target, validates the result
    and starts it (start_error); if one fails, or the run is stopped or
    fails meanwhile, self_undo puts the clone back. A signal waits for the
    step it comes in (procs.signals_held): rolling back at once would race
    a merge that carries on and lands, and a step cut short would leave a
    plugin no release names or one never validated."""
    with procs.signals_held() as stopped:
        try:
            rc = _held_git(run, "merge", "-q", "--ff-only", "--no-overwrite-ignore", target)
            if stopped:
                self_undo(run, before, "the update stopped part way")
            if rc != 0:
                self_undo(run, before, f"git merge --ff-only {target} failed")
            rc = procs.fg([*VALIDATE, run.env.plugin_dir] if standalone else [*OMARCHY_VALIDATE, run.env.plugin_dir],
                          stdin=procs.DEVNULL)
            if stopped:
                self_undo(run, before, "the update stopped part way")
            if rc != 0:
                self_undo(run, before, "the new version failed validation")
            why = start_error(run)
            if stopped:
                self_undo(run, before, "the update stopped part way")
            if why:
                self_undo(run, before, f"the new version does not start ({why})")
        except Exception:
            self_undo(run, before, "the update stopped part way")


def self_undo(run, before, why):
    """Puts the clone back at the commit before the merge and ends the run
    with why. git clean -fd removes the new files a failed merge left
    untracked; not -x, which would delete ignored files of yours too.
    Signals are ignored from here on: a reset cut short would leave the
    release in place."""
    procs.ignore_signals()
    d = run.env.plugin_dir
    if _held_git(run, "reset", "-q", "--hard", before) == 0 and _held_git(run, "clean", "-qfd") == 0:
        run.io.die(f"{why}; rolled back to {before[:12]}, the old version is still installed")
    run.io.die(f"{why}, and the rollback failed; see git -C {d} status, and restore it with: git -C {d} reset --hard "
               f"{before}")
