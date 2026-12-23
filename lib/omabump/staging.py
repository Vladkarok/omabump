"""Every pacman route's install, from the files it verified to installed
(stage_and_install): the root-owned copies pacman -U installs, and the
records of copies a stopped run left (clear_staged_left). A route only
gets the files (a download, a build) and says in one plan, a flat list of
Package, what each must be and what is to become of it. One guard judges
the whole plan against what pacman has, before sudo and again right before
pacman (guard).

pacman -U reads the package from a copy root makes, in a directory of this
run's own, <staging>/run.<10 random letters or digits>, which root makes
0755 in the staging directory, itself root's and writable by root alone
(staging_parent): no other account can put anything there, nor replace or
remove the copy between its checks and pacman, and an update of the same
package by another account stages in a directory of its own. The verified
file in your cache could otherwise be swapped by any process running as
you between the last check and the moment pacman opens it.

The copy is checked again (its digest, its signature on the repo route,
pacman -Qp's name and full version, who owns its files) before pacman, and
pacman asks before it installs. Once pacman is done the copy goes, then its
directory (rm -d: only when empty), whether it installed or not; so does a
copy a stopped run leaves (StagedCopy, on the run's way out, or, when it
could not, or sudo or pacman was still running, the next Update:
clear_staged_left). A copy that fails its digest or version check stays,
and the message says where. Nothing is staged while pacman's lock file is
there.

Every root command is privileged's; the guards they rely on are here.
"""

import contextlib
import dataclasses
import errno
import grp
import os
import pwd
import re
import secrets
import stat
import string
import unicodedata

from . import pkgcache, privileged, procs, switch
from .installed_now import QueryError
from .output import AlreadyInstalled, Stop
from .signature import package_signature
from .text import full_version_ok, term_safe, upstream_part
from .vercmp import newer

RUN_RE = re.compile(r"run\.[A-Za-z0-9]{10}")
# A staged package file's name: letters, digits and what pacman file names
# hold (an epoch's colon included), nothing a shell reads, no dot first.
NAME_RE = re.compile(r"[A-Za-z0-9@_+][A-Za-z0-9@._+:~-]*")
_ALNUM = string.ascii_letters + string.digits
# The groups Arch's own packages use with a fixed ID beside root's: tty,
# ftp, games.
PACKAGE_OWNER_GIDS = ("0", "5", "11", "50")

# The characters a shell reads, each backslashed in a word.
_BACKSLASHED = frozenset(" \t\n'\"\\|&;()<>!{}*[?]^$`,")
_ANSIC = {"\a": "\\a", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t", "\v": "\\v",
          "\x1b": "\\E", "'": "\\'", "\\": "\\\\"}


# Letters and symbols that show as blank: the Hangul fillers and the blank
# braille pattern.
_BLANK = frozenset("\u115f\u1160\u3164\uffa0\u2800")


def _shown(ch):
    """Whether a character shows as itself: printable ASCII, or a letter,
    mark, number, punctuation or symbol that is not blank. Spaces other
    than the blank, format and control characters, private-use and
    unassigned code points, and bytes that are no UTF-8 (surrogateescape's)
    do not."""
    if ch.isascii():
        return " " <= ch <= "~"
    return unicodedata.category(ch)[0] in "LMNPS" and ch not in _BLANK


def shell_quote(s):
    """A path quoted for you to paste into a shell, in the form bash's
    printf %q writes: '' when empty; the whole string as one $'...' when
    any character does not show as itself (so nothing invisible or
    terminal-driving is printed); else each character a shell reads
    backslashed (# only first, ~ first or after : or =)."""
    if s == "":
        return "''"
    if not all(_shown(ch) for ch in s):
        out = []
        for ch in s:
            if ch in _ANSIC:
                out.append(_ANSIC[ch])
            elif _shown(ch):
                out.append(ch)
            else:
                out.append("".join(f"\\{b:03o}" for b in ch.encode("utf-8", "surrogateescape")))
        return "$'" + "".join(out) + "'"
    out = []
    for i, ch in enumerate(s):
        if ch in _BACKSLASHED or (ch == "#" and i == 0) or (ch == "~" and (i == 0 or s[i - 1] in ":=")):
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def unstage_cmd(staged, run_dir=None):
    """The command that removes the staged copy (or copies), then its run
    directory, quoted for a shell, as it is printed for you to paste."""
    paths = (staged,) if isinstance(staged, str) else tuple(staged)
    rdir = _parent(paths[0]) if run_dir is None else run_dir
    return f"sudo rm -f -d -- {' '.join(shell_quote(p) for p in paths)} {shell_quote(rdir)}"


def _parent(p):
    return p.rsplit("/", 1)[0]


def _exists(p):
    return os.path.lexists(p)


_TYPES = {stat.S_IFREG: "regular file", stat.S_IFLNK: "symbolic link", stat.S_IFCHR: "character special file",
          stat.S_IFBLK: "block special file", stat.S_IFIFO: "fifo", stat.S_IFSOCK: "socket"}


def root_dir_why_not(path, owner):
    """Why path is not a directory root alone can change, or None when it
    is one: a directory, not a link to one (lstat), owned by owner,
    writable by no one else. Once it is, only root can change what it
    holds or what it is, so what lstat saw holds."""
    try:
        st = os.lstat(path)
    except OSError as e:
        return f"cannot be read (stat: cannot statx '{path}': {e.strerror})"
    if not stat.S_ISDIR(st.st_mode):
        kind = _TYPES.get(stat.S_IFMT(st.st_mode), "weird file")
        if kind == "regular file" and st.st_size == 0:
            kind = "regular empty file"
        return f"is a {kind}, not a directory"
    if str(st.st_uid) != str(owner):
        return f"is owned by uid {st.st_uid}, not by root"
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o022:
        return f"can be written by accounts other than root (mode {mode:o})"
    return None


def ancestors_why_not(path, owner):
    """Why a directory above path lets another account change what path
    names, or None when none does: each one there, from / down, must be a
    directory, not a link to one (lstat), owned by root or owner, and
    writable by no one else unless it is sticky. One that is not there yet
    (path itself among them) is made by root (install -d), but only under
    directories no other account can write: below a sticky one (/tmp's
    1777), another account could make it first, so the run refuses."""
    parts = path.strip("/").split("/")
    open_above = None
    for i in range(len(parts) + 1):
        d = "/" + "/".join(parts[:i])
        try:
            st = os.lstat(d)
        except FileNotFoundError:
            if open_above is not None:
                return (f"is under {open_above[0]}, which accounts other than root can write (mode "
                        f"{open_above[1]:o}), and {d} is not there yet: another account could make it first")
            return None
        except OSError as e:
            return f"is under {d}, which cannot be read (stat: {e.strerror})"
        if i == len(parts):
            # path itself, there: root_dir_why_not's to judge.
            return None
        if not stat.S_ISDIR(st.st_mode):
            kind = _TYPES.get(stat.S_IFMT(st.st_mode), "weird file")
            return f"is under {d}, which is a {kind}, not a directory"
        if st.st_uid not in (0, int(owner)):
            return f"is under {d}, which is owned by uid {st.st_uid}, not by root"
        # Sticky (/tmp's 1777): others may add names there, but not rename
        # or remove one they do not own, and what is below is held to the
        # same owner rule.
        mode = stat.S_IMODE(st.st_mode)
        if mode & 0o022 and not mode & stat.S_ISVTX:
            return f"is under {d}, which accounts other than root can write (mode {mode:o})"
        # A directory no other account can write ends what one above it
        # allowed: nobody else can add a name below it.
        open_above = (d, mode) if mode & 0o022 else None
    return None


def own_dir(path, uid):
    """(why, real): why another account could put another directory where
    path is, or None when none could, and the directory path then leads
    to. path must be a directory owned by uid; each directory on the way
    to it owned by root or uid and writable by no other account unless it
    is sticky. A group-writable one counts as yours only when its group
    is your user private group (umask 002's) and no ACL could let another
    account write it. A link on the way (a cache on another disk) is
    followed one hop at a time: it must be root's or uid's, and sits in a
    directory already held to the rule, so no other account can point it
    elsewhere; where it leads is held to the rule as well. What path's own mode lets others
    do is the caller's to fix."""
    if not path.startswith("/"):
        path = os.getcwd() + "/" + path
    todo = [c for c in path.split("/") if c not in ("", ".")]
    done = []
    hops = 0
    why = _way_why_not("/", uid)
    if why:
        return why, None
    while todo:
        c = todo.pop(0)
        if c == "..":
            # done holds no link: each was lstat'ed a directory.
            if done:
                done.pop()
            continue
        d = "/" + "/".join(done + [c])
        try:
            st = os.lstat(d)
        except OSError as e:
            return f"cannot be checked (stat {d}: {e.strerror})", None
        if stat.S_ISLNK(st.st_mode):
            # In a sticky directory, the account that owns a link can
            # point it elsewhere.
            if st.st_uid not in (0, uid):
                return f"is under {d}, a symbolic link owned by uid {st.st_uid}, not by root or you", None
            hops += 1
            try:
                target = os.readlink(d)
            except OSError as e:
                return f"cannot be checked (readlink {d}: {e.strerror})", None
            if hops > 40:
                return f"is under {d}, a symbolic link too many links deep", None
            if target.startswith("/"):
                done = []
            todo = [x for x in target.split("/") if x not in ("", ".")] + todo
            continue
        last = not todo
        if not stat.S_ISDIR(st.st_mode):
            kind = _TYPES.get(stat.S_IFMT(st.st_mode), "weird file")
            return (f"is a {kind}, not a directory" if last else
                    f"is under {d}, which is a {kind}, not a directory"), None
        if last:
            return (None, d) if st.st_uid == uid else (f"is owned by uid {st.st_uid}, not by you", None)
        why = _way_why_not(d, uid, st)
        if why:
            return why, None
        done.append(c)
    if not done:
        return "is /, not a directory of yours", None
    d = "/" + "/".join(done)
    try:
        st = os.lstat(d)
    except OSError as e:
        return f"cannot be checked (stat {d}: {e.strerror})", None
    if not stat.S_ISDIR(st.st_mode):
        kind = _TYPES.get(stat.S_IFMT(st.st_mode), "weird file")
        return f"is a {kind}, not a directory", None
    return (None, d) if st.st_uid == uid else (f"is owned by uid {st.st_uid}, not by you", None)


def _way_why_not(d, uid, st=None):
    """Why another account could change what the directory d, on the way
    to one of yours, holds (own_dir), or None."""
    if st is None:
        try:
            st = os.lstat(d)
        except OSError as e:
            return f"cannot be checked (stat {d}: {e.strerror})"
    if st.st_uid not in (0, uid):
        return f"is under {d}, which is owned by uid {st.st_uid}, not by root or you"
    mode = stat.S_IMODE(st.st_mode)
    if mode & stat.S_ISVTX:
        return None
    if mode & 0o002 or (mode & 0o020 and not _private_group(st.st_gid, uid)):
        return f"is under {d}, which accounts other than root and you can write (mode {mode:o})"
    if mode & 0o020 and _has_acl(d):
        return f"is under {d}, which has an ACL that could let other accounts write it"
    return None


def _private_group(gid, uid):
    """Whether gid is uid's user private group: its own group, named as
    the account is, with no other account in it, as a listed member or by
    its own group (of the accounts the system lists)."""
    try:
        pw = pwd.getpwuid(uid)
        gr = grp.getgrgid(gid)
    except KeyError:
        return False
    if gid != pw.pw_gid or gr.gr_name != pw.pw_name or any(m != pw.pw_name for m in gr.gr_mem):
        return False
    return all(p.pw_gid != gid or p.pw_uid == uid for p in pwd.getpwall())


def _has_acl(d):
    """Whether the directory d carries an access ACL (named users or
    groups beyond its mode bits); one that cannot be read counts as one."""
    try:
        os.getxattr(d, "system.posix_acl_access", follow_symlinks=False)
    except OSError as e:
        return e.errno not in (errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP)
    return True


def staging_why_not(run):
    """Why the staging directory is not one root alone can change, or None:
    itself (root_dir_why_not), then the directories above it
    (ancestors_why_not)."""
    env = run.env
    return (root_dir_why_not(env.staging_dir, env.staging_owner)
            or ancestors_why_not(env.staging_dir, env.staging_owner))


def staged_copy_unsafe(run, p):
    """"<directory> <why>" for the first of the staging directory (and the
    directories above it) and p's run directory that is not root's alone,
    or None when both are. The record only spells a path: what is on disk
    decides."""
    why = staging_why_not(run)
    if why is not None:
        return run.env.staging_dir, why
    why = root_dir_why_not(_parent(p), run.env.staging_owner)
    if why is not None:
        return _parent(p), why
    return None


# --- the records of stopped runs -----------------------------------------------


def _record_lines(path):
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "surrogateescape").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _is_copy_path(run, p):
    """A path of the form stage_and_install makes: <staging>/run.<10
    letters or digits>/<a name NAME_RE takes>."""
    d, _, f = p.rpartition("/")
    parent, _, base = d.rpartition("/")
    return parent == run.env.staging_dir and RUN_RE.fullmatch(base) is not None and NAME_RE.fullmatch(f) is not None


def staged_left_copies(run):
    """The copies earlier runs of this app recorded whose copy or run
    directory is still there. The record is a file of yours: only the form
    stage_and_install makes counts."""
    out = []
    for p in _record_lines(run.staged_left):
        if _is_copy_path(run, p) and (_exists(p) or _exists(_parent(p))):
            out.append(p)
    return out


def _odd_name(run, p):
    """A recorded path in a run directory of the staging directory whose
    file name NAME_RE refuses (none starting with a dot): never removed,
    only named."""
    d, _, f = p.rpartition("/")
    parent = d.rpartition("/")[0]
    return (parent == run.env.staging_dir and re.search(r"/run\.[A-Za-z0-9]{10}\Z", d) is not None
            and NAME_RE.fullmatch(f) is None and f != "" and not f.startswith("."))


def staged_left_groups(run):
    """staged_left_copies grouped by run directory (rdir, copies), preserving
    order and deduplicating paths within a run directory."""
    groups = {}
    for p in staged_left_copies(run):
        rdir = _parent(p)
        bucket = groups.setdefault(rdir, [])
        if p not in bucket:
            bucket.append(p)
    return list(groups.items())


def clear_staged_left(run):
    """Removes the copies stopped runs left, now that a terminal is there
    for sudo to ask on. While pacman's lock file is there a pacman may be
    reading one: they stay recorded. Only what staged_left_copies names, in
    directories root alone can change (staged_copy_unsafe), reaches sudo
    rm; other lines, and copies gone with their directory, are dropped. A
    copy in an unsafe place is named without a command: while the staging
    directory itself is the unsafe one it stays recorded, for the Update
    after it is fixed; one whose run directory is unsafe is dropped. A copy
    that cannot go is named and stays recorded. A recorded copy whose name
    NAME_RE refuses is never removed: while it or its directory is there
    it is named and dropped, with the command that removes them when both
    directories are safe."""
    if not os.path.isfile(run.staged_left):
        return
    env = run.env
    env.pacman_paths()
    for p in _record_lines(run.staged_left):
        if not _odd_name(run, p):
            continue
        bad = staged_copy_unsafe(run, p)
        if bad is not None:
            if not _exists(p):
                continue
            run.io.err(f"omabump: a stopped run recorded a staged copy whose name this Omabump does not remove: "
                       f"{shell_quote(p)}; {bad[0]} {bad[1]}, so root removes nothing there. Look at it, and remove "
                       "it by hand if it is a staged copy")
        elif _exists(p) or os.path.exists(_parent(p)):
            run.io.err(f"omabump: a stopped run recorded a staged copy whose name this Omabump does not remove: "
                       f"{shell_quote(p)}; remove it with: {unstage_cmd(p)}")
    keep = []
    groups = list(staged_left_groups(run))
    interrupted = False
    for idx, (rdir, copies) in enumerate(groups):
        label = copies[0] if len(copies) == 1 else ", ".join(copies)
        cmd = unstage_cmd(copies, rdir)
        bad = staged_copy_unsafe(run, copies[0])
        if bad is not None:
            run.io.err(f"omabump: not removing {label}, which a stopped run recorded as its staged copy: {bad[0]} "
                       f"{bad[1]}, so root removes nothing there. Look at it, and remove it by hand if it is a staged "
                       "copy")
            if bad[0] == env.staging_dir:
                keep.extend(copies)
            continue
        if os.path.exists(env.pacman_lock):
            run.io.err(f"omabump: pacman's lock file {env.pacman_lock} is there, so a pacman may be reading the staged "
                       f"copy a stopped run left; it stays in {label}. Once pacman has ended, remove it with: "
                       f"{cmd} (the next Update of {run.label} removes it too)")
            keep.extend(copies)
        elif run.req.prepare:
            run.io.out(f"Would run: {cmd} (the staged copy a stopped run left, then its directory)")
        # -k: this sudo neither uses a cached credential nor caches one of
        # its own, so it adds nothing the recipe code and downloads that
        # come next could reuse. One cached before the run stays (sudo -k
        # with a command leaves it) until forget, or sudo's own timeout.
        elif privileged.unstage_recorded(copies, rdir) == 0:
            run.io.out(f"Removed the staged copy a stopped run left: {label}")
            if procs.interrupted(clear=False):
                for _, rest_copies in groups[idx + 1:]:
                    keep.extend(rest_copies)
                interrupted = True
                break
        else:
            run.io.err(f"omabump: could not remove the staged copy a stopped run left; remove it with: "
                       f"{cmd}")
            keep.extend(copies)
            if procs.interrupted(clear=False):
                for _, rest_copies in groups[idx + 1:]:
                    keep.extend(rest_copies)
                interrupted = True
                break
    if run.req.prepare:
        return
    if keep:
        with open(run.staged_left, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write("".join(p + "\n" for p in keep))
    else:
        try:
            os.unlink(run.staged_left)
        except FileNotFoundError:
            pass
    if interrupted:
        procs.go_on()


def record_left(run, p):
    """Appends p to the app's record; False when it could not."""
    try:
        os.makedirs(_parent(run.staged_left), exist_ok=True)
        with open(run.staged_left, "a", encoding="utf-8", errors="surrogateescape") as f:
            f.write(p + "\n")
        return True
    except OSError:
        return False


# --- the staging ------------------------------------------------------------------


def staging_parent(run):
    """Makes the staging directory, root's and 0755, when nothing (not even
    a dangling link) is there; one that is there must be a directory root
    alone can change, or the run refuses and nothing is staged. With
    --prepare it says what it would run or refuse."""
    env = run.env
    d = env.staging_dir
    # The directories above it first: before root makes it there, and
    # before one that is there is judged (and a command to remove it is
    # offered).
    _ancestors_ok(run, d)
    if not _exists(d):
        if run.req.prepare:
            run.io.out(f"Would run: sudo install -d -o root -g root -m 0755 -- {d}")
            return
        run.sudo.cached = True
        if privileged.make_staging_dir(d) != 0:
            run.io.declined(f"could not make {d}; nothing was staged")
    why = root_dir_why_not(d, env.staging_owner)
    if why is None:
        # The directories above it: root makes its run directories there.
        _ancestors_ok(run, d)
        return
    if why.startswith("cannot be read"):
        run.io.die(f"{d}, where packages are staged for pacman, {why}; nothing was staged")
    run.io.refuse(f"{d}, where packages are staged for pacman, {why}; nothing was staged. Remove it with: "
                  f"sudo rm -rf -- {d} ({run.req.action} makes it again, root's)")


def _ancestors_ok(run, d):
    """Refuses when a directory above the staging directory d lets another
    account change what d names (ancestors_why_not)."""
    why = ancestors_why_not(d, run.env.staging_owner)
    if why is not None:
        run.io.refuse(f"{d}, where packages are staged for pacman, {why}; nothing was staged")


def pkg_file_ok(run, name):
    """Refuses a package file name root would not stage."""
    if NAME_RE.fullmatch(name):
        return
    run.io.refuse(f"the package file name {shell_quote(name)} holds characters Omabump does not stage "
                  "(letters, digits and @._+:~- only); nothing was staged")


def foreign_owners(env, path):
    """Up to 3 entries of the package whose owner pacman would install as
    other than root ("<uid>:<gid> <path>", terminal-safe), then "and <n>
    more"; [] when there is none; None when the package cannot be listed.
    pacman installs each file with the numeric owner its package records
    and looks up no names, so every file must be root's, in root's group
    or one Arch's own packages use with a fixed ID."""
    r = procs.run([f"{env.tool_dir}/bsdtar", "-tvf", path, "--numeric-owner"], timeout=60, kill_after=5,
                  capture_err=False, env=procs.tool_env())
    if r.rc != 0:
        return None
    bad = []
    n = 0
    for line in r.text.split("\n"):
        f = line.split()
        if not f:
            continue
        uid = f[2] if len(f) > 2 else ""
        gid = f[3] if len(f) > 3 else ""
        if uid != "0" or gid not in PACKAGE_OWNER_GIDS:
            n += 1
            if n <= 3:
                p = line
                for _ in range(8):
                    p = re.sub(r"^ *[^ ]+ +", "", p, count=1)
                bad.append(f"{uid}:{gid} {p}")
    if n > 3:
        bad.append(f"and {n - 3} more")
    return [term_safe(b) for b in bad]


def require_root_owners(run, path, line, where, copy=None):
    """Refuses the package path ("<name> <full version>" line) when
    foreign_owners finds an entry it does not take; where says where the
    package stays. copy, when given, is the StagedCopy to remove first."""
    owners = foreign_owners(run.env, path)
    if owners == []:
        return
    if copy is not None:
        copy.remove()
    if owners is None:
        run.io.die(f"could not list the files of {path} to check who owns them; not installing")
    listed = "\n  ".join(owners)
    run.io.refuse(f"{line} has files that pacman would install with an owner other than root:\n  {listed}\n"
                  "On this machine those IDs can belong to another account, which could then replace the files. "
                  f"Not installing (omarchy-pkgs refuses such packages too); {where}")


class StagedCopy:
    """This run's root-owned copy of the package, from the moment its name
    is picked, as a with block. However the block ends (a check that
    fails, Ctrl-C, TERM, the terminal closing), a copy still the run's
    goes with sudo -n; when root may still be at it (root: sudo making the
    run directory or copying, pacman reading the copy), or sudo -n cannot
    (the terminal is gone, and with it the password sudo kept for it), it
    is recorded for the next Update to remove instead. The removal comes
    first, then sudo -k (the credential sudo cached goes before anything
    else runs), then the record, and the message last. A block that ended
    well but could not remove its copy does the same without the sudo -k,
    and the run goes on."""

    def __init__(self, run, paths, rdir=None):
        self.run = run
        self.paths = (paths,) if isinstance(paths, str) else tuple(paths)
        self.rdir = _parent(self.paths[0]) if rdir is None else rdir
        self.ours = True
        # "sudo" while sudo makes the run directory or copies the package
        # (it may be asking for the password), "pacman" while pacman may
        # read the copy; "" while root is not at it.
        self.root_at = ""

    @contextlib.contextmanager
    def root(self, what):
        """Marks root at work on the copy for the block (what: "sudo" or
        "pacman"); a run that ends inside leaves it marked."""
        self.root_at = what
        yield
        self.root_at = ""

    def disown(self):
        """The copy is not the run's to remove: a run directory it did not
        make, or a copy that failed its check, kept and named."""
        self.ours = False

    def remove(self):
        """Removes the staged copies, then their run directory. What cannot
        go stays the run's: __exit__ tries once more, unattended, and
        names what is left."""
        if privileged.unstage(self.paths, self.rdir) == 0:
            self.ours = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None and not self.ours:
            return
        procs.ending()
        left = self._unstage() if self.ours else ()
        if exc_type is not None:
            self.run.sudo.forget()
        if left:
            self._name_left(left)
        if exc_type is None:
            # pacman is done and only the removal failed: the run goes on,
            # its credential kept for what stage_and_install has left to
            # do, unless a signal or a Ctrl-C came meanwhile. That raises
            # here, and stage_and_install drops the credential.
            procs.go_on()

    def _unstage(self):
        """The copies (or their run directory) maybe still there removed
        with sudo -n: () when they went or were never made, else the copies'
        paths, left behind."""
        paths = self.paths
        # Root still at it: no sudo -n rm beside it, only the record.
        if self.root_at:
            return paths
        if any(os.path.exists(p) for p in paths) or os.path.exists(self.rdir):
            if privileged.unstage_unattended(paths, self.rdir) != 0:
                return paths
        return ()

    def _name_left(self, left):
        """The copies left behind recorded for the next Update and named."""
        run = self.run
        recorded = [record_left(run, p) for p in left]
        later = f" (the next Update of {run.label} removes it too)" if all(recorded) else ""
        cmd = unstage_cmd(left, self.rdir)
        shown = left[0] if len(left) == 1 else ", ".join(left)
        if self.root_at == "pacman":
            run.io.err(f"omabump: pacman may still be reading the staged copy, so it stays in {shown}; once pacman "
                       f"has ended, remove it with: {cmd}{later}")
        elif self.root_at == "sudo":
            run.io.err(f"omabump: sudo was still making the staging directory {self.rdir} or copying the "
                       f"package to {shown}, so they may appear there; once sudo has ended, remove them with: "
                       f"{cmd}{later}")
        elif not any(os.path.exists(p) for p in left):
            run.io.err(f"omabump: the staging directory {self.rdir} stays; remove it with: {cmd}{later}")
        else:
            run.io.err(f"omabump: the staged copy stays in {shown}; remove it with: {cmd}{later}")


def _open_regular(path):
    """The file opened for reading as you, or None when it is not a
    regular file: a link swapped in is not followed (O_NOFOLLOW: ELOOP is
    no regular file), so it cannot make root copy a file you cannot read,
    and a FIFO or device cannot feed root an endless copy. Opened without
    blocking, so a FIFO cannot hang the run either."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC | os.O_NOFOLLOW)
    except OSError as e:
        if e.errno == errno.ELOOP:
            return None, "not regular"
        return None, "cannot open"
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None, "not regular"
    os.set_blocking(fd, True)
    return fd, ""


@contextlib.contextmanager
def _opened(run, file):
    """The verified file, opened as you for root to read (_open_regular),
    for the block; the run dies when it is no regular file."""
    src, why = _open_regular(file)
    if src is None:
        run.io.die(f"cannot open {file}" if why == "cannot open" else f"{file} is not a regular file; not installing")
    try:
        yield src
    finally:
        os.close(src)


def run_dir_name(staging_dir):
    return f"{staging_dir}/run.{''.join(secrets.choice(_ALNUM) for _ in range(10))}"


# What a plan expects of a package: pacman -U puts it in at a newer version
# than is there, at the same or a newer one (--switch), or at an older one
# (Rollback's alone); or it is left out of pacman -U, to stay as it is.
UPGRADE, SWITCH, DOWNGRADE, KEEP = "upgrade", "switch", "downgrade", "keep"


@dataclasses.dataclass(frozen=True)
class Package:
    """One package of an install plan: the file a route has in hand and what
    it must be, name at version, the full version, or with upstream the
    upstream part alone (a vendor's feed knows no epoch or pkgrel; the file
    gives them). algo and digest: what the route verified it by, which the
    copy must have too; sig, on the repo route, the detached signature the
    copy must carry (signature.package_signature). installed: the version
    the run started from, which must still be there. change: what the plan
    expects of it (UPGRADE...). companion: a declared companion of the app
    being installed, which a refusal says. row and replaces are
    row_package's to set: the package of the row the run is for, and the
    other name its app is installed under, which goes."""
    file: str
    name: str
    version: str
    algo: str = ""
    digest: str = ""
    sig: str = ""
    upstream: bool = False
    installed: str = ""
    change: str = UPGRADE
    companion: bool = False
    row: bool = False
    replaces: str = ""

    @property
    def line(self):
        """"<name> <version>", as pacman -Q and -Qp say it."""
        return f"{self.name} {self.version}"

    @property
    def file_name(self):
        return self.file.rsplit("/", 1)[-1]


def row_package(run, file, version, algo="", digest="", sig="", upstream=False):
    """The run's own row's package, as Update, Switch and Build now install
    it: in place of the name the app is installed under, when that is
    another one."""
    replaces = run.installed_name if run.now.replaces_other else ""
    return Package(file, run.pkg, version, algo, digest, sig, upstream, installed=run.installed, row=True,
                   replaces=replaces, change=SWITCH if replaces and run.now.switch else UPGRADE)


def kept(name, version):
    """A companion the plan leaves out of pacman -U: it must stay at
    version, or with "" stay absent."""
    return Package("", name, version, change=KEEP, companion=True)


def _installs(plan):
    """The packages of the plan that go to pacman -U, in its order."""
    return [p for p in plan if p.change != KEEP]


def _locked(env):
    return (f"pacman's lock file {env.pacman_lock} is there: a pacman is running, or one ended without removing "
            "it")


def would_stage(run, plan):
    """--prepare: the commands the staging would run and the checks it
    would make on the copies. Calls no sudo."""
    env = run.env
    env.pacman_paths()
    installs = _installs(plan)
    names = []
    for p in installs:
        pkg_file_ok(run, p.file_name)
        if p.file_name in names:
            run.io.refuse(f"duplicate staged package file name {shell_quote(p.file_name)}; nothing was staged")
        names.append(p.file_name)
    rdir = f"{env.staging_dir}/run.XXXXXXXXXX"
    staged_paths = [f"{rdir}/{name}" for name in names]
    if os.path.exists(env.pacman_lock):
        run.io.out(f"Would refuse while {_locked(env)}")
    staging_parent(run)
    run.io.out(f"Would run: sudo mkdir -m 0755 -- {rdir} (this run's own directory, the X's random)")
    for p, staged in zip(installs, staged_paths):
        run.io.out(f"Would run: sudo install -o root -g root -m 0644 -- /dev/stdin {staged} <{p.file}")
        if p.algo:
            run.io.out(f"Would check: {p.algo}sum of {staged} is {p.digest}")
        if p.sig:
            run.io.out(f"Would check: gpg --verify {p.sig} {staged} (pacman's keyring) finds a good signature by a "
                       "key pacman trusts")
        run.io.out(f"Would check: pacman -Qp {staged} is {p.line}",
                   f"Would check: every file in {staged} is owned by root, in group root, tty, ftp or games")
    joined = " ".join(staged_paths)
    run.io.out(f"Would run: sudo pacman -U -- {joined} (pacman asks before it installs)",
               f"Would run: {unstage_cmd(staged_paths, rdir)} (the copy, then its directory, whether pacman installed "
               "it or not)")


def stage_and_install(run, plan, files=(), hint="", then=None):
    """Carries out the plan, the files a route verified and the packages
    that must stay as they are (Package), as one pacman -U: the checks
    before sudo (_ready), the root-owned copies, checked again, the guard
    once more, pacman -U and what pacman has after it; then
    (the vendor's orphan link, with the credential still cached), sudo -k
    on every way out, and files (the packages and what came with them)
    removed once installed or installed by something else first (never
    under --prepare, which only says so). hint: a line for when pacman
    fails. With --prepare it checks the files and says the rest. Returns
    the full version of the first package installed."""
    try:
        plan = _ready(run, plan)
        if run.req.prepare:
            would_stage(run, plan)
        else:
            _stage_and_install(run, plan, hint)
        if then is not None and not procs.interrupted(clear=False):
            then()
        # Inside the try: a sudo -k a signal cuts short runs again below,
        # with the signals ignored, before any block around this one.
        if not run.req.prepare:
            run.sudo.forget()
    except BaseException as e:
        # However the run ends from here (pacman refused or failed, a
        # check, a stop), the credential sudo cached goes now: before the
        # with blocks around this one clean up (the recipe's keyring, the
        # clone checked out again), and before any other code runs.
        if run.sudo.cached:
            procs.ending()
            run.sudo.forget()
        if isinstance(e, AlreadyInstalled) and not run.req.prepare:
            pkgcache.rm_f(*files)
        raise
    if not run.req.prepare:
        pkgcache.clean_after_install(run.io, *files)
    return _installs(plan)[0].version


# --- the guard --------------------------------------------------------------------


def guard(run, plan, after, before=None):
    """The one rule for whether the plan may go in over what pacman has now,
    asked with the files in hand before sudo and again right before pacman;
    each package at its full version. Returns when it may. Anything else
    ends the run: AlreadyInstalled when something else put in all the run
    was for (_verdict), else a refusal with why and after (called, when it
    can be, once before is done); so does a pacman that does not say what
    is installed. before runs before either end (the staged copies
    removed)."""
    try:
        done, why = _verdict(run.now, plan)
    except QueryError as e:
        done, why = None, str(e)
    if done is None and why is None:
        return
    if before is not None:
        before()
    if done is not None:
        raise AlreadyInstalled(done)
    run.io.refuse(f"{why}; {after() if callable(after) else after}")


def _verdict(now, plan):
    """(done, why) of a plan: the version installed when the run has nothing
    left to do, or why the plan may not go in; both None when nothing stands
    against it.

    The packages to keep are judged first, so that one that moved refuses
    even when what was to be installed is there already. Nothing is left to
    do once every package to install is there, of a plan for the row's own
    app or of one that installs a single package. With any still to come,
    one that is there refuses instead, for it moved since the run started:
    the rest of the plan must not be skipped for it. So do Update all's
    plan of several apps and a Rollback of several packages."""
    for p in plan:
        why = _moved(now, p) if p.change == KEEP else None
        if why is not None:
            return None, why
    installs = _installs(plan)
    own = any(p.row for p in installs)
    judged = [_judge(now, p, own) for p in installs]
    if (own or len(installs) == 1) and all(done for done, _ in judged):
        return next((done for p, (done, _) in zip(installs, judged) if p.row), judged[0][0]), None
    return None, next((why for _, why in judged if why is not None), None)


def _moved(now, p):
    """Why a package to keep is not as it was, or None."""
    was = p.line if p.version else None
    there = now.package(p.name)
    if there == was:
        return None
    return ("companion " if p.companion else "") + (
        f"{was} changed to {there or 'nothing'}" if was else f"{there} was installed") + " while this run worked"


def _judge(now, p, own):
    """(done, why) of one package to install: the version of it installed
    when that leaves nothing to do for it, and why it may not go in, or
    None. pacman is asked once for each name, so that both, and the change
    since the run started, are judged on the same answer.

    Nothing is left to do once the package is at the version to install or,
    in the plan of the row's own app (own), came in newer since the run
    started."""
    who = "companion " if p.companion else ""
    if not p.installed and not p.row:
        return None, (f"{who}{p.name} has no installed version to "
                      f"{'roll back' if p.change == DOWNGRADE else 'upgrade'} from")
    old, new = _installed(now, p)
    was = f"{p.replaces or p.name} {p.installed}" if p.installed else None
    # The old name gone: what took its place, if anything.
    there = old or new
    done = None
    if there and there.startswith(f"{p.name} "):
        have = there.split(" ", 1)[1]
        # Newer counts only when it came meanwhile: an Update pressed on
        # something newer already is refused.
        if have == p.version or (own and there != was and not newer(p.version, have)):
            done = have
    if there != was:
        return done, f"{who}{was or 'nothing'} changed to {there or 'nothing'} while this run worked"
    return done, _why_not(p, old, new)


def _installed(now, p):
    """What pacman has now under the name the package is to go in over, and
    under its own when that is another one (else None)."""
    return now.package(p.replaces or p.name), now.package(p.name) if p.replaces else None


def why_not(now, p):
    """Why the package's full version may not go in over what pacman has
    now, by the change the plan expects of it, or None; whatever the run
    started from (Build now asks before it builds). One that replaces a
    package installed under another name reads both names: something else
    may have put the package in meanwhile."""
    return _why_not(p, *_installed(now, p))


def _why_not(p, old, new):
    """why_not, of what _installed read."""
    if old:
        have = old.split(" ", 1)[1]
        if p.change == DOWNGRADE:
            wrong = "" if newer(have, p.version) else "not older"
        elif p.change == SWITCH:
            wrong = "older" if newer(have, p.version) else ""
        else:
            wrong = "" if newer(p.version, have) else "not newer"
        if wrong:
            return f"{'companion ' if p.companion else ''}{p.version} is {wrong} than the installed {old}"
    if new and not newer(p.version, new.split(" ", 1)[1]):
        return f"{p.name} is installed now, at {new.split(' ', 1)[1]}, which {p.version} is not newer than"
    return None


# --- the plan carried out ---------------------------------------------------------


def _read(run, p):
    """The package with the full version its file has, which must be the
    one the route expects."""
    line = pkgcache.package_line(run.env, p.file)
    if line is None:
        run.io.die(f"cannot read {p.file}")
    got, _, full = line.partition(" ")
    if got != p.name or not full_version_ok(full) or (upstream_part(full) if p.upstream else full) != p.version:
        run.io.die(f"the package is '{line}', expected '{p.line}'; not installing")
    return dataclasses.replace(p, version=full, upstream=False)


def check_package(run, p):
    """The checks before sudo of one package, as a plan of its own: what the
    file in hand is, the guard, who owns its files."""
    p = _read(run, p)
    guard(run, (p,), "not installing")
    require_root_owners(run, p.file, p.line, f"the package stays in {p.file}")


def _ready(run, plan):
    """The checks before sudo, on the files in your cache; the plan, each
    package at its full version. Under --prepare a switch's scripts are
    shown from its file; a real run shows them from the staged copy."""
    env = run.env
    ready, files, names = [], set(), set()
    for p in plan:
        if p.change == KEEP:
            ready.append(p)
            continue
        pkg_file_ok(run, p.file_name)
        if p.file_name in files:
            run.io.refuse(f"duplicate staged package file name {shell_quote(p.file_name)}; not installing")
        files.add(p.file_name)
        if p.name in names:
            run.io.refuse(f"duplicate package {p.name} in one install; not installing")
        names.add(p.name)
        ready.append(_read(run, p))
    installs = _installs(ready)
    env.pacman_paths()
    if not run.req.prepare and os.path.exists(env.pacman_lock):
        run.io.die(f"{_locked(env)}. Not staging {installs[0].file_name}; run {run.req.action} again once no pacman "
                   f"runs (if none does, the lock file is stale: sudo rm {env.pacman_lock})")
    # What is installed may have moved since the run read it (a download
    # or a build takes minutes).
    guard(run, ready, "not installing")
    for p in installs:
        require_root_owners(run, p.file, p.line, f"the package stays in {p.file}")
        run.io.out(f"Package file: {p.file} ({p.line})")
        # A switch the package's conflicts rule out stops here, before sudo.
        if p.replaces:
            if run.req.prepare:
                switch.show(run, p.file)
            else:
                switch.require_conflict(run, p.file)
    return tuple(ready)


def _stage_and_install(run, plan, hint):
    env, installs = run.env, _installs(plan)
    # Opened here, as you, and root only writes what it reads.
    with contextlib.ExitStack() as opened:
        srcs = [opened.enter_context(_opened(run, p.file)) for p in installs]
        staging_parent(run)
        # Here, and after each sudo below: a Ctrl-C it finished in spite of
        # ends the run before the next step.
        procs.go_on()
        # The name is picked here, as you, so that a run stopped while
        # sudo mkdir asks for the password can record it. Root makes the
        # directory, and mkdir fails on a name that is there already.
        rdir = run_dir_name(env.staging_dir)
        staged_paths = tuple(f"{rdir}/{p.file_name}" for p in installs)
        with StagedCopy(run, staged_paths, rdir) as copy:
            with copy.root("sudo"):
                run.sudo.cached = True
                rc = privileged.make_run_dir(rdir)
                if rc != 0:
                    # A directory this run did not make is not its to remove.
                    copy.disown()
            if rc != 0:
                run.io.declined(f"could not make the staging directory {rdir}; nothing was staged")
            # With root's part over, so that the copies are removed.
            procs.go_on()
            for src, p, staged in zip(srcs, installs, staged_paths):
                with copy.root("sudo"):
                    rc = privileged.copy_to_stage(src, staged)
                if rc != 0:
                    run.io.declined(f"could not copy {p.file} to {staged}")
                procs.go_on()
            for p, staged in zip(installs, staged_paths):
                _check_copy(run, copy, staged, p)
            # A switch: the scripts pacman will run as root, read from the
            # copy pacman installs (root's, checked above), not from the
            # file in your cache.
            for p, staged in zip(installs, staged_paths):
                if p.replaces:
                    try:
                        switch.show(run, staged)
                    except Stop:
                        copy.remove()
                        raise
            # Once more, with the password answered and the copies checked:
            # pacman takes its lock next. A refusal says the copies were
            # removed only when they were.
            removed = staged_paths[0] if len(staged_paths) == 1 else rdir
            guard(run, plan, lambda: "not installing" if copy.ours else f"removed {removed}, not installing",
                  copy.remove)
            # pacman asks "Proceed with installation?": that prompt is where
            # you can still stop. A run that ends meanwhile leaves the copy
            # to pacman.
            with copy.root("pacman"):
                rc = privileged.pacman_install(staged_paths)
            # pacman fails when you answer n, and also when a hook or
            # install script fails after the package went in: what is
            # installed now tells them apart.
            try:
                nows = [(p, run.now.package(p.name) or "") for p in installs]
            except QueryError as e:
                copy.remove()
                msg = f"{e}; pacman -U ended with {rc}, look at its output above"
                if rc != 0:
                    run.io.declined(msg)
                run.io.die(msg)
            copy.remove()
    missing = [(p, there) for p, there in nows if there != p.line]
    if missing:
        p, there = missing[0]
        if rc == 0:
            run.io.die(f"pacman -Q says '{there or 'nothing'}' after the install, expected '{p.line}'")
        if hint:
            run.io.err(f"omabump: {hint}")
        if len(installs) == 1:
            run.io.declined(f"pacman did not install {p.line} (you answered no, or it failed above). The verified "
                            f"package stays in {p.file} for a retry")
        where = " and ".join(dict.fromkeys(_parent(q.file) for q in installs))
        run.io.declined(f"pacman did not install {p.line} (you answered no, or it failed above). The verified "
                        f"packages stay in {where} for a retry")
    if rc != 0:
        run.io.err(f"omabump: warning: pacman reported an error, but {installs[0].line} is installed; read pacman's "
                   "output above for the hook or install script that failed")
    for p in installs:
        if p.replaces:
            switch.confirm_replaced(run, p.line)
    for _, there in nows:
        run.io.out(f"Installed {there}.")


def _check_copy(run, copy, staged, p):
    """The staged copy checked again before pacman: its digest, its
    signature, pacman -Qp's name and version, its owners. A copy that
    fails is kept and named, except one with a bad signature or a foreign
    owner, which goes."""
    kept = f"the copy stays in {staged}" if len(copy.paths) == 1 else f"the staged copies stay in {copy.rdir}"
    removed = staged if len(copy.paths) == 1 else copy.rdir
    if p.algo:
        try:
            got = pkgcache.file_digest(p.algo, staged)
        except OSError:
            got = ""
        if got != p.digest:
            copy.disown()
            run.io.die(f"{p.algo} of the staged copy is {got}, expected {p.digest}; not installing ({kept})")
    if p.sig:
        v = package_signature(p.sig, staged, run.env)
        if not v.ok:
            copy.remove()
            end = "not installing" if copy.ours else f"removed {removed}, not installing"
            run.io.die(f"the staged copy's signature did not verify ({v.error}); {end}")
    r = procs.run([f"{run.env.tool_dir}/pacman", "-Qp", "--", staged], timeout=60, kill_after=5, pass_err=True,
                  env=procs.tool_env())
    if r.rc != 0:
        copy.disown()
        there = "the copy stays there" if len(copy.paths) == 1 else f"the staged copies stay in {copy.rdir}"
        run.io.die(f"cannot read {staged}; not installing ({there})")
    line = r.line
    if line != p.line:
        copy.disown()
        run.io.die(f"the staged copy is '{line}', expected '{p.line}'; not installing ({kept})")
    require_root_owners(run, staged, p.line, f"the package stays in {p.file}", copy)
    run.io.out(f"Staged copy checked: {staged}")
