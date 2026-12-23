"""Whether a release tag of Omabump may be trusted, the one answer both
Omabump's own Update (route_self) and CI's release job
(tests/release-tag.py) go by.

trusted_signers() reads who may sign a release from a commit the caller
already trusts; verify() gives the commit a tag names once the tag is
signed by one of them, carries the release's name and points straight at a
commit whose manifest.json is this plugin at that version. Which commit is
trusted is the caller's: the installed one for Update, the last verified
release before the tag for CI. Either raises NotVerified with the reason,
CannotCheck when the check itself could not run or gave no clear answer.

Every file is read from git's objects, never from the work tree, and git
runs hardened (repo_git).
"""

import base64
import binascii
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
# One entry of git ls-tree -l: mode, type, object, size, path.
_ENTRY = re.compile(r"([0-7]{6}) ([a-z]+) ([0-9a-f]{40}) +(\S+)\t([^\n]*)\n")
# A signer as keys/release-signers writes one. ssh-keygen takes more forms
# (patterns, other options, other keys); a release's file needs none.
_SIGNER = re.compile(rb'[A-Za-z0-9@._+-]+[ \t]+namespaces="git"[ \t]+(ssh-ed25519|sk-ssh-ed25519@openssh\.com)[ \t]+'
                     rb"([A-Za-z0-9+/]+={0,2})(?:[ \t][^\n]*)?")
# The lines git takes as the start of a signature; the last in a tag counts.
_SIGNATURE = re.compile(rb"^-----BEGIN (PGP SIGNATURE|PGP MESSAGE|SIGNED MESSAGE|SSH SIGNATURE)-----", re.M)
# ssh-keygen's words, as git passes them on, for a signature it checked and
# did not accept.
_VERDICT = ("No principal matched.", "Could not verify signature.")
_REJECTION = re.compile(r'Good "git" signature with .*|Signature verification failed: incorrect signature|'
                        r".*: (?:invalid format|missing header|missing footer|namespace does not match)|"
                        r'.*:[0-9]+: key (?:is not permitted for use in signature namespace "git"|has expired: .*|'
                        r"is not yet valid: .*)")
_GIT_ENV = {"GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}


class NotVerified(Exception):
    """Why a release tag cannot be trusted, one terminal-safe line."""


class CannotCheck(NotVerified):
    """The check did not run to its end, which says nothing of the tag: CI
    may not pass over a release for it. Its line is whole: a caller adds
    nothing in front."""

    def __init__(self, why):
        super().__init__(f"cannot verify the release: {why}")


def repo_git(repo, *args, quiet=False, inherit=False):
    """git in a clone of Omabump's repository: HTTPS only, never asking
    for a credential, no replace refs, under a two-minute limit, its stderr
    on the terminal (quiet: only in the Result; inherit: its stdout there too). Your
    git config applies (an insteadOf names the origin as git fetches it)."""
    return procs.run(["git", *GIT_SAFE, "-C", repo, *args], timeout=120, kill_after=10,
                     env=procs.base_env(_GIT_ENV, drop=GIT_ENV_DROP),
                     pass_err=not quiet and not inherit, inherit=inherit)


def _ended(r, what, ok=(0,)):
    """A git command's Result (what: its name), once it ended by itself
    with a status that is an answer."""
    if r.timed_out:
        raise CannotCheck("git took too long")
    if r.rc not in ok:
        raise CannotCheck(f"git {what} failed (exit {r.rc})")
    return r


def _read_blob(repo, commit, relpath):
    """The bytes of the file relpath in the commit, None unless it is a
    regular file there (no link, nor under one) of 1 to BLOB_MAX bytes.
    From git's objects: the work tree's file can differ with git status
    silent (assume-unchanged, skip-worktree)."""
    r = _ended(repo_git(repo, "ls-tree", "-l", commit, "--", relpath, quiet=True), "ls-tree")
    if not r.out:
        return None
    m = _ENTRY.fullmatch(r.text)
    if not m:
        raise CannotCheck(f"git ls-tree gave no readable answer for {relpath}")
    mode, kind, oid, size, path = m.groups()
    if kind != "blob" or mode not in ("100644", "100755") or path != relpath:
        return None
    # "BAD" for an object git cannot read.
    if not re.fullmatch(r"[0-9]{1,18}", size):
        raise CannotCheck(f"git cannot read {relpath} in {commit[:12]}")
    if not 0 < int(size) <= BLOB_MAX:
        return None
    r = _ended(repo_git(repo, "cat-file", "blob", oid, quiet=True), "cat-file")
    if len(r.out) != int(size):
        raise CannotCheck(f"git cannot read {relpath} in {commit[:12]}")
    return r.out


def _usable_signer(line):
    """Whether the line names an Ed25519 key (a security key's too) that
    may sign for git, whole as SSH writes one."""
    m = _SIGNER.fullmatch(line)
    if not m:
        return False
    try:
        key = base64.b64decode(m.group(2), validate=True)
    except binascii.Error:
        return False
    fields = []
    while key:
        end = 4 + int.from_bytes(key[:4])
        if len(key) < end:
            return False
        fields.append(key[4:end])
        key = key[end:]
    return (len(fields) == (2 if m.group(1) == b"ssh-ed25519" else 3) and fields[0] == m.group(1)
            and len(fields[1]) == 32
            and (m.group(1) == b"ssh-ed25519" or (bool(fields[2]) and b"\x00" not in fields[2])))


def trusted_signers(repo, commit, called="commit"):
    """The keys the commit (called so in the reason) pins, for verify(): its
    keys/release-signers, with at least one key in it that can sign one.
    Read before anything is fetched, so that a run that could not verify a
    release does not download one."""
    signers = _read_blob(repo, commit, SIGNERS)
    if signers is None:
        raise NotVerified(f"{called} {commit[:12]} has no regular file {SIGNERS} of at most 64 KiB")
    if not any(map(_usable_signer, signers.split(b"\n"))):
        raise NotVerified(f"{called} {commit[:12]} names no key that can sign a release in {SIGNERS} "
                          '(<name> namespaces="git" ssh-ed25519 <key>)')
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


def _verify_tag(repo, oid, signers, form, quiet=False):
    """git verify-tag of the tag object oid by the keys in the file signers:
    exit 0 or 1. form: --format to print, or -v, with which git passes
    ssh-keygen's words on, on stderr."""
    # Every setting that chooses who verifies or whom to trust is given
    # here, over your own git config: ssh-keygen and the pinned keys alone.
    # The other backends fail, so a key in your PGP or X.509 keyring never
    # counts.
    return _ended(repo_git(repo,
                           "-c", "gpg.ssh.program=/usr/bin/ssh-keygen",
                           "-c", f"gpg.ssh.allowedSignersFile={signers}",
                           "-c", "gpg.program=/bin/false",
                           "-c", "gpg.openpgp.program=/bin/false",
                           "-c", "gpg.x509.program=/bin/false",
                           "-c", "gpg.minTrustLevel=fully",
                           "verify-tag", form, oid, quiet=quiet), "verify-tag", ok=(0, 1))


def _rejected(repo, oid, signers):
    """Whether the object verify-tag exited 1 for is one no release key
    signed: no tag object, one without an SSH signature, or one whose
    signature ssh-keygen says it checked and refused. git exits 1 as well
    when ssh-keygen could not run or was killed, which is no answer."""
    if _ended(repo_git(repo, "cat-file", "-t", oid, quiet=True), "cat-file").line != "tag":
        return True
    r = _ended(repo_git(repo, "cat-file", "tag", oid, quiet=True), "cat-file")
    if _SIGNATURE.findall(r.out)[-1:] != [b"SSH SIGNATURE"]:
        return True
    r = _verify_tag(repo, oid, signers, "-v", quiet=True)
    said = r.eline.replace("\r\n", "\n").split("\n")
    return (r.rc == 1 and any(v in said for v in _VERDICT)
            and all(line in _VERDICT or _REJECTION.fullmatch(line) for line in said))


def _signed_commit(repo, tag, oid, signers):
    """The commit the tag object oid names, once its signature is by a key
    of the file signers. The commit and the tag's name are read from the
    signed object: an older release's tag served under this name still
    verifies, but names itself."""
    # %(type) and %(object) are the tag's own, one step down;
    # %(*objecttype) would follow a tag of a tag to its commit.
    r = _verify_tag(repo, oid, signers, "--format=%(tag)%00%(type)%00%(object)")
    if r.rc != 0:
        if _rejected(repo, oid, signers):
            raise NotVerified(f"the tag {tag} is not signed by a release key in {SIGNERS}")
        raise CannotCheck(f"git verify-tag failed on the tag {tag} without saying that its signature is bad")
    fields = r.out.decode("utf-8", "surrogateescape").rstrip("\r\n").split("\x00")
    if len(fields) != 3:
        raise CannotCheck(f"git verify-tag gave no readable answer for the tag {tag}")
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
    r = _ended(repo_git(repo, "rev-parse", "--verify", "-q", ref), "rev-parse", ok=(0, 1))
    oid = r.line
    if r.rc != 0:
        raise CannotCheck(f"could not read the fetched tag {tag}")
    if not OID.fullmatch(oid):
        raise CannotCheck(f"git rev-parse gave no readable answer for the tag {tag}")
    try:
        with _signers_file(scratch_dir, signers) as path:
            commit = _signed_commit(repo, tag, oid, path)
    except OSError as e:
        raise CannotCheck(f"{scratch_dir}: {e.strerror or e}") from None
    if not _manifest_ok(repo, commit, version):
        raise NotVerified(f"manifest.json in the tag {tag} ({commit[:12]}) is not {PLUGIN_ID} {version}")
    return commit
