"""Whether a release tag of Omabump may be trusted, the one answer both
Omabump's own Update (route_self) and CI's release job
(tests/release-tag.py) go by.

trusted_signers() reads who may sign a release from a commit the caller
already trusts; verify() gives the commit a tag names once the tag is
signed by one of them, carries the release's name and points straight at a
commit whose manifest.json is this plugin at that version. Which commit is
trusted is the caller's: the installed one for Update, the last verified
release before the tag for CI. Either raises NotVerified with the reason,
CannotCheck when the check itself could not run.

Every file is read from git's objects, never from the work tree, and git
runs hardened (repo_git).
"""

import contextlib
import os
import re

from . import jsonio, procs
from .env import PLUGIN_ID
from .pkgs import GIT_ENV_DROP, GIT_SAFE
from .state import temp_name
from .text import term_safe

# Who may sign a release tag, as ssh-keygen's allowed signers.
SIGNERS = "keys/release-signers"
SSH_KEYGEN = "/usr/bin/ssh-keygen"
# The most either file read from a commit (SIGNERS, manifest.json) may hold.
BLOB_MAX = 65536
OID = re.compile(r"[0-9a-f]{40}")
_BLOB = re.compile(r"(?:100644|100755) blob ([0-9a-f]{40}) +([0-9]{1,10})\t([^\n]*)\n")
_GIT_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}


class NotVerified(Exception):
    """Why a release tag cannot be trusted, one terminal-safe line."""


class CannotCheck(NotVerified):
    """The check did not run to its end, which says nothing of the tag: CI
    may not pass over a release for it."""


def repo_git(repo, *args, quiet=False, inherit=False):
    """git in a clone of Omabump's repository: HTTPS only, never asking
    for a credential, no replace refs, under a two-minute limit, its stderr
    on the terminal (none when quiet; inherit: its stdout there too). Your
    git config applies (an insteadOf names the origin as git fetches it)."""
    return procs.run(["git", *GIT_SAFE, "-C", repo, *args], timeout=120, kill_after=10,
                     env=procs.base_env(_GIT_ENV, drop=GIT_ENV_DROP), capture_err=not quiet,
                     pass_err=not quiet and not inherit, inherit=inherit)


def _ended(r):
    """A git command's Result, once it ended by itself."""
    if r.timed_out:
        raise CannotCheck("cannot verify the release: git took too long")
    return r


def _read_blob(repo, commit, relpath):
    """The bytes of the file relpath in the commit, None unless it is a
    regular file there (no link, nor under one) of 1 to BLOB_MAX bytes.
    From git's objects: the work tree's file can differ with git status
    silent (assume-unchanged, skip-worktree)."""
    r = _ended(repo_git(repo, "ls-tree", "-l", commit, "--", relpath, quiet=True))
    m = _BLOB.fullmatch(r.text) if r.rc == 0 else None
    if not m or m.group(3) != relpath or not 0 < int(m.group(2)) <= BLOB_MAX:
        return None
    r = _ended(repo_git(repo, "cat-file", "blob", m.group(1), quiet=True))
    return r.out if r.rc == 0 and len(r.out) == int(m.group(2)) else None


def trusted_signers(repo, commit, called="commit"):
    """The keys the commit (called so in the reason) pins, for verify(): its
    keys/release-signers.
    Read before anything is fetched, so that a run that could not verify a
    release does not download one."""
    signers = _read_blob(repo, commit, SIGNERS)
    if signers is None:
        raise NotVerified(f"{called} {commit[:12]} has no regular file {SIGNERS} of at most 64 KiB")
    if not os.access(SSH_KEYGEN, os.X_OK):
        raise CannotCheck(f"{SSH_KEYGEN} is missing (install openssh)")
    return signers


@contextlib.contextmanager
def _signers_file(directory, data):
    """data in a private file of the directory, for as long as the block
    runs: ssh-keygen takes the signers by path only."""
    os.makedirs(directory, mode=0o700, exist_ok=True)
    path = os.path.join(directory, temp_name("release-signers."))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        yield path
    finally:
        with contextlib.suppress(OSError):
            os.unlink(path)


def _signed_commit(repo, tag, oid, signers):
    """The commit the tag object oid names, once its signature is by a key
    of the file signers. The commit and the tag's name are read from the
    signed object: an older release's tag served under this name still
    verifies, but names itself."""
    # Every setting that chooses who verifies or whom to trust is given
    # here, over your own git config: ssh-keygen and the pinned keys alone.
    # The other backends fail, so a key in your PGP or X.509 keyring never
    # counts. %(type) and %(object) are the tag's own, one step down;
    # %(*objecttype) would follow a tag of a tag to its commit.
    r = repo_git(repo,
                 "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
                 "-c", f"gpg.ssh.allowedSignersFile={signers}",
                 "-c", "gpg.program=/bin/false",
                 "-c", "gpg.openpgp.program=/bin/false",
                 "-c", "gpg.x509.program=/bin/false",
                 "-c", "gpg.minTrustLevel=fully",
                 "verify-tag", "--format=%(tag)%00%(type)%00%(object)", oid)
    if _ended(r).rc != 0:
        raise NotVerified(f"the tag {tag} is not signed by a release key in {SIGNERS}")
    fields = r.out.decode("utf-8", "surrogateescape").rstrip("\r\n").split("\x00")
    if len(fields) != 3:
        raise NotVerified(f"git verify-tag gave no readable answer for the tag {tag}")
    signed_tag, obj_type, target = fields
    if signed_tag != tag:
        raise NotVerified(f"the tag fetched as {tag} was signed as {term_safe(signed_tag)}")
    if obj_type != "commit" or not OID.fullmatch(target):
        raise NotVerified(f"the tag {tag} does not name a commit")
    return target


def _manifest_ok(repo, commit, version):
    """The commit's own manifest.json says it is this plugin at version."""
    data = _read_blob(repo, commit, "manifest.json")
    try:
        doc = jsonio.loads_strict(data) if data is not None else None
    except jsonio.JsonError:
        return False
    return isinstance(doc, dict) and doc.get("id") == PLUGIN_ID and doc.get("version") == version


def verify(repo, ref, version, signers, scratch_dir):
    """The commit of the release v<version>, whose tag object the repo has
    at ref, checked against signers (trusted_signers'). ssh-keygen reads
    them from a private file in scratch_dir, made if missing and gone
    after."""
    tag = f"v{version}"
    # Read once: from here on the tag is this object, whatever becomes of
    # the ref.
    r = _ended(repo_git(repo, "rev-parse", "--verify", "-q", ref))
    oid = r.line
    if r.rc != 0 or not OID.fullmatch(oid):
        raise NotVerified(f"could not read the fetched tag {tag}")
    try:
        with _signers_file(scratch_dir, signers) as path:
            commit = _signed_commit(repo, tag, oid, path)
    except OSError as e:
        raise CannotCheck(f"cannot verify the release: {scratch_dir}: {e.strerror or e}") from None
    if not _manifest_ok(repo, commit, version):
        raise NotVerified(f"manifest.json in the tag {tag} ({commit[:12]}) is not {PLUGIN_ID} {version}")
    return commit
