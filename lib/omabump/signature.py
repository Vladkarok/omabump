"""OpenPGP signatures: a package's, checked in pacman's keyring
(package_signature), and the keyring Build now gives makepkg, made from
the keys a recipe ships (recipe_fingerprints, recipe_keyring).

gpg runs in batch, with -- before its files, and only its status lines
(--status-fd 1) decide anything: never its exit status alone, never a word
of its human output.
"""

import os
import re
import shutil
import stat

from . import procs
from .text import term_safe, term_safe_bytes

_BAD = frozenset(("BADSIG", "ERRSIG", "EXPSIG", "EXPKEYSIG", "REVKEYSIG"))
_TRUSTED = re.compile(r"\[GNUPG:\] TRUST_(FULLY|ULTIMATE)( .*)?")
_GOODSIG = re.compile(r"\[GNUPG:\] GOODSIG [^ ]* ?")
_FPR = re.compile(r"[0-9A-F]{40}")
_FPR_ANY = re.compile(r"[0-9A-Fa-f]{40}")
_ARMOR = b"BEGIN PGP SIGNATURE"
_SIG_MAX = 8 * 1024 * 1024


class Verdict:
    """package_signature's answer: ok, and the signer ("<user ID>, key
    <fingerprint>", terminal-safe) or the error that says why not."""

    def __init__(self, ok, signer="", error=""):
        self.ok, self.signer, self.error = ok, signer, error


def _check_sig_file(path):
    """Reads path without following a link or blocking on a FIFO, enforcing
    regular-file type and size cap; returns an error string or ''."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)
    except OSError as e:
        return f"cannot read signature file {path} ({e.strerror or e})"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return f"signature file {path} is not a regular file"
        if st.st_size > _SIG_MAX:
            return f"signature file {path} exceeds {_SIG_MAX} bytes"
        tail = b""
        seen = 0
        with os.fdopen(fd, "rb") as f:
            fd = -1
            while True:
                chunk = f.read(65536)
                if not chunk:
                    return ""
                seen += len(chunk)
                if seen > _SIG_MAX:
                    return f"signature file {path} exceeds {_SIG_MAX} bytes"
                if _ARMOR in tail + chunk:
                    return "the signature is armored; pacman takes only a binary one"
                tail = chunk[-len(_ARMOR):]
    except OSError as e:
        return f"cannot read signature file {path} ({e.strerror or e})"
    finally:
        if fd >= 0:
            os.close(fd)


def status_verdict(text):
    """The status lines of one gpg --verify, read per signature (each from
    its NEWSIG to the next): bad, none, untrusted, "class <c>", noclass, or
    ("good", fingerprint, user ID) for the first signature that has all of
    a GOODSIG, a VALIDSIG of class 00 and a TRUST_FULLY or TRUST_ULTIMATE.
    A BADSIG, ERRSIG, EXPSIG, EXPKEYSIG or REVKEYSIG anywhere is bad."""
    bad = seen = noclass = untrusted = False
    other = ""
    found = None
    cur = {}

    def done():
        nonlocal seen, noclass, untrusted, other, found
        good, valid, cls = cur.get("good"), cur.get("valid"), cur.get("class", "")
        if good and valid and cls == "00" and cur.get("trusted") and found is None:
            found = (cur.get("fpr", ""), cur.get("uid", ""))
        if good and valid:
            seen = True
            if cls == "":
                noclass = True
            elif cls != "00":
                other = cls
            elif not cur.get("trusted"):
                untrusted = True
        cur.clear()

    for line in text.split("\n"):
        f = line.split()
        if not f or f[0] != "[GNUPG:]":
            continue
        word = f[1] if len(f) > 1 else ""
        if word == "NEWSIG":
            done()
            continue
        if word in _BAD:
            bad = True
        if word == "GOODSIG":
            cur["good"] = True
            cur["uid"] = _GOODSIG.sub("", line, count=1)
        if word == "VALIDSIG":
            cur["valid"] = True
            cur["class"] = f[10] if len(f) > 10 else ""
            cur["fpr"] = f[11] if len(f) > 11 and f[11] else (f[2] if len(f) > 2 else "")
        if _TRUSTED.fullmatch(line):
            cur["trusted"] = True
    done()
    if bad:
        return "bad"
    if found is not None:
        return ("good",) + found
    if not seen:
        return "none"
    if untrusted:
        return "untrusted"
    if other:
        return f"class {other}"
    return "noclass"


def package_signature(sig, file, env):
    """Whether file carries a good signature, the detached binary one sig,
    by a key pacman's keyring trusts fully or ultimately, as pacman trusts
    a package. pacman-key --verify cannot say so: pacman 7.1.0 tests the
    trust in a PIPESTATUS an earlier test has reset, so a good signature by
    a key in the keyring but not trusted passes. gpg may exit 0 on an
    expired or revoked signature, which pacman's gpgme refuses: the status
    lines must hold no BADSIG, ERRSIG, EXPSIG, EXPKEYSIG or REVKEYSIG, and
    one signature a GOODSIG, a VALIDSIG of class 00 (01 is over canonical
    text, 02 a standalone one that does not cover the file) and full or
    ultimate trust, by a key the keyring has not disabled. An armored
    signature is refused, as pacman-key refuses one. pacman's keyring is env.gpg_home's, gpg env.tool_dir's. On a
    failure gpg's own words go to stderr, terminal-safe."""
    home, said = env.gpg_home()
    if home is None:
        return Verdict(False, error=said)
    sig_err = _check_sig_file(sig)
    if sig_err:
        return Verdict(False, error=sig_err)
    r = procs.run([f"{env.tool_dir}/gpg", "--homedir", home, "--batch", "--no-tty", "--no-permission-warning",
                   "--status-fd", "1", "--verify", "--", sig, file], timeout=60, kill_after=5, env=procs.tool_env())
    verdict = status_verdict(r.text)
    error = ""
    if r.rc:
        error = f"gpg exited {r.rc}: it is not a good signature from a key in pacman's keyring"
    elif verdict == "bad":
        error = "gpg found a signature that is bad, has expired, or is by an expired or revoked key"
    elif verdict == "none":
        error = "gpg found no valid signature"
    elif isinstance(verdict, str) and verdict.startswith("class "):
        error = f"the signature is of class {verdict[6:]}, not a signature over the file's bytes (class 00)"
    elif verdict == "untrusted":
        error = "the signature is good, but its key is not one pacman's keyring trusts"
    elif verdict == "noclass":
        error = "gpg's VALIDSIG line names no signature class, so nothing shows the signature covers the file"
    if error:
        procs.flush()
        os.write(2, term_safe_bytes(r.err))
        return Verdict(False, error=error)
    _, fpr, uid = verdict
    for key_fpr in _validsig_fprs(r.text, fpr):
        why = _key_disabled(env, home, key_fpr)
        if why:
            return Verdict(False, error=why)
    signer = term_safe((f"{uid}, " if uid else "") + f"key {fpr}").replace("\t", " ").replace("\n", " ")
    return Verdict(True, signer=signer)


def _validsig_fprs(text, first):
    """Every distinct signing key fingerprint named on [GNUPG:] VALIDSIG
    lines, starting with first."""
    out = [first] if first else []
    for line in text.split("\n"):
        f = line.split()
        if len(f) > 2 and f[0] == "[GNUPG:]" and f[1] == "VALIDSIG":
            fpr = f[11] if len(f) > 11 and f[11] else f[2]
            if fpr and fpr not in out:
                out.append(fpr)
    return out


def _key_disabled(env, home, fpr):
    """Why the key fpr names may not sign for pacman, or "": pacman-key
    disables a key it revokes from its keyring, and gpg still verifies a
    signature by it (the disabled state shows only on stderr), so its
    listing is read: a primary key with D in its capabilities is
    disabled, as pacman's gpgme sees it. A listing gpg cannot give
    refuses too."""
    r = procs.run([f"{env.tool_dir}/gpg", "--homedir", home, "--batch", "--no-tty", "--no-permission-warning",
                   "--with-colons", "--list-keys", "--", fpr], timeout=60, kill_after=5, env=procs.tool_env())
    pubs = [line.split(":") for line in r.text.split("\n") if line.startswith("pub:")]
    if r.rc or not pubs:
        procs.flush()
        os.write(2, term_safe_bytes(r.err))
        return f"gpg could not list the signing key {term_safe(fpr)} in pacman's keyring"
    if any(len(f) > 11 and "D" in f[11] for f in pubs):
        return f"the signing key {term_safe(fpr)} is disabled in pacman's keyring, as pacman-key leaves a revoked one"
    return ""


# --- the keys a recipe's sources are signed with --------------------------------
#
# A recipe that checks a vendor's signature on its sources lists the keys
# in validpgpkeys, and omarchy-pkgs ships each one beside it as
# keys/pgp/<FINGERPRINT>.asc. makepkg verifies such a source against
# GNUPGHOME: the build gets a keyring made here from those files alone, at
# the pinned commit, never your own keyring and never a keyserver, and
# never --skippgpcheck.

_VALIDPGP_START = re.compile(r"[ \t]*validpgpkeys[ \t]*\+?=[ \t]*\(")
_COMMENT = re.compile(r"[ \t]*#")


class KeyError_(Exception):
    """Why a recipe's keys cannot make its keyring; the run refuses."""


class KeyringNotMade(KeyError_):
    """The keyring home could not be made, so it is not this run's to remove:
    a directory of that name may be another run's keyring."""


def recipe_fingerprints(text):
    """The fingerprints PKGBUILD text lists in validpgpkeys, upper case, as
    bash would leave the array: each = assignment starts it again, each +=
    adds to it. Parsed, never sourced, and read strictly, so that whatever
    it accepts bash reads the same: a mention of validpgpkeys outside a
    comment in any other form, code after an array's closing parenthesis
    (`) ; unset validpgpkeys`), an array that is never closed, or an entry
    that is not a 40-hex fingerprint raises KeyError_."""
    for line in text.split("\n"):
        if _COMMENT.match(line) or "validpgpkeys" not in line:
            continue
        if not _VALIDPGP_START.match(line):
            raise KeyError_("validpgpkeys is set in a form Omabump does not read")
    out = []
    on = False
    for line in text.split("\n"):
        if not on:
            m = _VALIDPGP_START.match(line)
            if not m:
                continue
            on = True
            if "+=" not in m.group(0):
                out = []
            line = line[m.end():]
        line = line.split("#", 1)[0]
        if ")" in line:
            line, rest = line.split(")", 1)
            if rest.strip():
                raise KeyError_("validpgpkeys is set in a form Omabump does not read")
            on = False
        for word in line.split():
            word = word.replace('"', "").replace("'", "")
            if not word:
                continue
            if not _FPR_ANY.fullmatch(word):
                raise KeyError_(f"validpgpkeys lists '{term_safe(word)}', not a 40-hex fingerprint")
            out.append(word.upper())
    if on:
        raise KeyError_("validpgpkeys is set in a form Omabump does not read")
    return out


def srcinfo_fingerprints(srcinfo):
    """The fingerprints makepkg --printsrcinfo lists in validpgpkeys, upper
    case: the array as bash left it once the recipe ran. An entry that is
    not a 40-hex fingerprint raises KeyError_."""
    out = []
    for line in srcinfo.split("\n"):
        if line.startswith("\tvalidpgpkeys = "):
            word = line[len("\tvalidpgpkeys = "):]
            if not _FPR_ANY.fullmatch(word):
                raise KeyError_(f"validpgpkeys lists '{term_safe(word)}', not a 40-hex fingerprint")
            out.append(word.upper())
    return out


def _primaries(tool_dir, home, args):
    r = procs.run([f"{tool_dir}/gpg", "--homedir", home, "--batch", "--no-tty", "--with-colons"] + args,
                  timeout=30, kill_after=5, capture_err=False, env=procs.tool_env())
    out = []
    want = False
    for line in r.text.split("\n"):
        f = line.split(":")
        if f[0] == "pub":
            want = True
        elif f[0] == "fpr" and want and len(f) > 9:
            out.append(f[9].upper())
            want = False
    return out


def recipe_keyring(clone, rev, recipe, home, fprs):
    """Makes the keyring home, a new directory (mode 700), from the key
    files the recipe ships at commit rev for the fingerprints fprs: each
    keys/pgp/<FPR>.asc, read from git at that commit (not a work tree a
    sync or a hook may have touched), whose one primary key must be that
    fingerprint exactly; and the keyring must end up holding those keys
    and no other. With none it is empty. Raises KeyError_ with why; the
    caller removes home (keyring_drop), unless it is KeyringNotMade. gpg
    is the installer's, by its path (clone.env.tool_dir), with nothing of
    your environment (procs.tool_env)."""
    tool_dir = clone.env.tool_dir if fprs else ""
    try:
        os.mkdir(home, 0o700)
    except OSError:
        raise KeyringNotMade(f"could not make the keyring {home}")
    with open(os.path.join(home, "gpg.conf"), "w") as f:
        f.write("no-auto-key-retrieve\nno-auto-key-locate\n")
    for fpr in fprs:
        if not _FPR.fullmatch(fpr):
            raise KeyError_(f"'{fpr}' is not a 40-hex fingerprint")
        rc, data, why = clone.file_bytes(rev, recipe, f"keys/pgp/{fpr}.asc")
        if rc == 1:
            raise KeyError_(f"the {recipe} recipe lists the key {fpr} in validpgpkeys, but omarchy-pkgs ships no "
                            f"keys/pgp/{fpr}.asc at {rev[:12]}; not building")
        if rc:
            raise KeyError_(why)
        path = os.path.join(home, f"{fpr}.asc")
        with open(path, "wb") as f:
            f.write(data)
        got = _primaries(tool_dir, home, ["--import-options", "show-only", "--import", "--", path])
        if got != [fpr]:
            raise KeyError_(f"keys/pgp/{fpr}.asc of the {recipe} recipe holds the primary key(s) "
                            f"{' '.join(got) or 'none'}, not exactly {fpr}; not building")
        r = procs.run([f"{tool_dir}/gpg", "--homedir", home, "--batch", "--no-tty", "--quiet", "--import", "--",
                       path], timeout=30, kill_after=5, capture_err=False, env=procs.tool_env())
        if r.rc:
            raise KeyError_(f"gpg could not import keys/pgp/{fpr}.asc of the {recipe} recipe; not building")
        os.unlink(path)
    if not fprs:
        return
    got = sorted(set(_primaries(tool_dir, home, ["--list-keys"])))
    if got != sorted(set(fprs)):
        raise KeyError_(f"the keyring made for the {recipe} recipe holds {' '.join(got)}, not exactly the keys "
                        "validpgpkeys lists; not building")


def keyring_drop(home):
    """Stops the gpg-agent a keyring of recipe_keyring's started and
    removes it. Never fails."""
    if not home or not os.path.isdir(home):
        return
    procs.run(["gpgconf", "--homedir", home, "--kill", "all"], timeout=10, kill_after=None, capture_err=False)
    shutil.rmtree(home, ignore_errors=True)
