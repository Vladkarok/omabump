"""The root-owned copy pacman -U installs, and the records of copies a
stopped run left (stage_and_install, clear_staged_left).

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
copy a stopped run leaves (the run's on_exit, or, when it could not, or
sudo or pacman was still running, the next Update: clear_staged_left). A
copy that fails its digest or version check stays, and the message says
where. Nothing is staged while pacman's lock file is there.

Every root command is privileged's; the guards they rely on are here.
"""

import hashlib
import os
import re
import secrets
import stat
import string
import unicodedata
import time

from . import privileged, procs
from .text import term_safe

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


def unstage_cmd(staged):
    """The command that removes the staged copy, then its run directory,
    quoted for a shell, as it is printed for you to paste."""
    return f"sudo rm -f -d -- {shell_quote(staged)} {shell_quote(_parent(staged))}"


def rm_f(*paths):
    """rm -f: each file, when it is there."""
    for p in paths:
        try:
            os.unlink(p)
        except (FileNotFoundError, IsADirectoryError):
            pass


def remove_old_files(directory, days=7):
    """find DIR -mindepth 1 -maxdepth 1 -type f -mtime +days -delete: how
    many it removed."""
    n = 0
    now = time.time()
    try:
        names = os.listdir(directory)
    except OSError:
        return 0
    for name in names:
        p = os.path.join(directory, name)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not (st.st_mode & 0o170000 == 0o100000):
            continue
        if int((now - st.st_mtime) // 86400) > days:
            try:
                os.unlink(p)
                n += 1
            except OSError:
                pass
    return n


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


def staged_copy_unsafe(run, p):
    """"<directory> <why>" for the first of the staging directory and p's
    run directory that is not root's alone, or None when both are. The
    record only spells a path: what is on disk decides."""
    for d in (run.env.staging_dir, _parent(p)):
        why = root_dir_why_not(d, run.env.staging_owner)
        if why is not None:
            return d, why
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
            run.err(f"omabump: a stopped run recorded a staged copy whose name this Omabump does not remove: "
                    f"{shell_quote(p)}; {bad[0]} {bad[1]}, so root removes nothing there. Look at it, and remove "
                    "it by hand if it is a staged copy")
        elif _exists(p) or os.path.exists(_parent(p)):
            run.err(f"omabump: a stopped run recorded a staged copy whose name this Omabump does not remove: "
                    f"{shell_quote(p)}; remove it with: {unstage_cmd(p)}")
    keep = []
    for p in staged_left_copies(run):
        bad = staged_copy_unsafe(run, p)
        if bad is not None:
            run.err(f"omabump: not removing {p}, which a stopped run recorded as its staged copy: {bad[0]} {bad[1]}, "
                    "so root removes nothing there. Look at it, and remove it by hand if it is a staged copy")
            if bad[0] == env.staging_dir:
                keep.append(p)
            continue
        if os.path.exists(env.pacman_lock):
            run.err(f"omabump: pacman's lock file {env.pacman_lock} is there, so a pacman may be reading the staged "
                    f"copy a stopped run left; it stays in {p}. Once pacman has ended, remove it with: "
                    f"{unstage_cmd(p)} (the next Update of {run.label} removes it too)")
            keep.append(p)
        elif run.prepare:
            run.out(f"Would run: {unstage_cmd(p)} (the staged copy a stopped run left, then its directory)")
        # -k: this sudo neither uses a cached credential nor caches one of
        # its own, so it adds nothing the recipe code and downloads that
        # come next could reuse. One cached before the run stays (sudo -k
        # with a command leaves it) until forget, or sudo's own timeout.
        elif privileged.unstage_recorded(p) == 0:
            run.out(f"Removed the staged copy a stopped run left: {p}")
        else:
            run.err(f"omabump: could not remove the staged copy a stopped run left; remove it with: {unstage_cmd(p)}")
            keep.append(p)
    if run.prepare:
        return
    if keep:
        with open(run.staged_left, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write("".join(p + "\n" for p in keep))
    else:
        try:
            os.unlink(run.staged_left)
        except FileNotFoundError:
            pass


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
    if not _exists(d):
        if run.prepare:
            run.out(f"Would run: sudo install -d -o root -g root -m 0755 -- {d}")
            return
        run.sudo_used = True
        if privileged.make_staging_dir(d) != 0:
            run.die(f"could not make {d}; nothing was staged")
    why = root_dir_why_not(d, env.staging_owner)
    if why is None:
        return
    if why.startswith("cannot be read"):
        run.die(f"{d}, where packages are staged for pacman, {why}; nothing was staged")
    run.refuse(f"{d}, where packages are staged for pacman, {why}; nothing was staged. Remove it with: "
               f"sudo rm -rf -- {d} ({run.action} makes it again, root's)")


def pkg_file_ok(run, name):
    """Refuses a package file name root would not stage."""
    if NAME_RE.fullmatch(name):
        return
    run.refuse(f"the package file name {shell_quote(name)} holds characters Omabump does not stage "
               "(letters, digits and @._+:~- only); nothing was staged")


def file_digest(algo, path):
    h = hashlib.new(algo)
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                return h.hexdigest()
            h.update(chunk)


def foreign_owners(path):
    """Up to 3 entries of the package whose owner pacman would install as
    other than root ("<uid>:<gid> <path>", terminal-safe), then "and <n>
    more"; [] when there is none; None when the package cannot be listed.
    pacman installs each file with the numeric owner its package records
    and looks up no names, so every file must be root's, in root's group
    or one Arch's own packages use with a fixed ID."""
    r = procs.run(["bsdtar", "-tvf", path, "--numeric-owner"], capture_err=False)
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


def require_root_owners(run, path, line, where, staged=None):
    """Refuses the package path ("<name> <full version>" line) when
    foreign_owners finds an entry it does not take; where says where the
    package stays. staged, when given, is a copy to remove first."""
    owners = foreign_owners(path)
    if owners == []:
        return
    if staged:
        unstage(run, staged)
    if owners is None:
        run.die(f"could not list the files of {path} to check who owns them; not installing")
    listed = "\n  ".join(owners)
    run.refuse(f"{line} has files that pacman would install with an owner other than root:\n  {listed}\n"
               "On this machine those IDs can belong to another account, which could then replace the files. "
               f"Not installing (omarchy-pkgs refuses such packages too); {where}")


def unstage(run, staged):
    """Removes the staged copy, then its run directory. What cannot go is
    named, not fatal: pacman has finished either way."""
    if privileged.unstage(staged) != 0:
        run.err(f"omabump: could not remove the staged copy and its directory; remove them with: "
                f"{unstage_cmd(staged)}")
    run.staged_copy = ""


def _open_regular(path):
    """The file opened for reading as you, or None when it is not a
    regular file: a link swapped in cannot make root copy a file you
    cannot read, and a FIFO or device cannot feed root an endless copy.
    Opened without blocking, so a FIFO cannot hang the run either."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        return None, "cannot open"
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None, "not regular"
    os.set_blocking(fd, True)
    return fd, ""


def run_dir_name(staging_dir):
    return f"{staging_dir}/run.{''.join(secrets.choice(_ALNUM) for _ in range(10))}"


def stage_and_install(run, file, expect, algo="", want="", sig=""):
    """Stages the verified file (expect is its "<name> <full version>"),
    checks the copy and has pacman install it. algo and want, when given,
    are the digest the copy must have; sig, a detached signature the copy
    must carry (signature.package_signature), the signed file itself. With
    --prepare it prints the commands and calls no sudo."""
    from .signature import package_signature
    env = run.env
    env.pacman_paths()
    locked = (f"pacman's lock file {env.pacman_lock} is there: a pacman is running, or one ended without "
              "removing it")
    name = file.rsplit("/", 1)[-1]
    pkg_file_ok(run, name)
    if run.prepare:
        rdir = f"{env.staging_dir}/run.XXXXXXXXXX"
        staged = f"{rdir}/{name}"
        if os.path.exists(env.pacman_lock):
            run.out(f"Would refuse while {locked}")
        staging_parent(run)
        run.out(f"Would run: sudo mkdir -m 0755 -- {rdir} (this run's own directory, the X's random)",
                f"Would run: sudo install -o root -g root -m 0644 /dev/stdin {staged} <{file}")
        if algo:
            run.out(f"Would check: {algo}sum of {staged} is {want}")
        if sig:
            run.out(f"Would check: gpg --verify {sig} {staged} (pacman's keyring) finds a good signature by a key "
                    "pacman trusts")
        run.out(f"Would check: pacman -Qp {staged} is {expect}",
                f"Would check: every file in {staged} is owned by root, in group root, tty, ftp or games",
                f"Would run: sudo pacman -U -- {staged} (pacman asks before it installs)",
                f"Would run: {unstage_cmd(staged)} (the copy, then its directory, whether pacman installed it or not)")
        return
    if os.path.exists(env.pacman_lock):
        run.die(f"{locked}. Not staging {name}; run {run.action} again once no pacman runs (if none does, the "
                f"lock file is stale: sudo rm {env.pacman_lock})")
    version = expect.split(" ", 1)[1]
    # What is installed may have moved since the file was checked (a build
    # takes minutes, sudo may wait for a password): both names again.
    run.guard_again(version, "not installing")
    # Opened here, as you, and root only writes what it reads.
    src, why = _open_regular(file)
    if src is None:
        run.die(f"cannot open {file}" if why == "cannot open" else f"{file} is not a regular file; not installing")
    try:
        staging_parent(run)
        # The name is picked here, as you, so that a run stopped while
        # sudo mkdir asks for the password can record it. Root makes the
        # directory, and mkdir fails on a name that is there already.
        rdir = run_dir_name(env.staging_dir)
        staged = f"{rdir}/{name}"
        # From here on_exit removes the copy and its directory if the run
        # ends early, or records the copy while sudo mkdir or sudo install
        # runs; one that fails its check is kept and named instead.
        run.staged_copy, run.staging_running = staged, True
        run.sudo_used = True
        if privileged.make_run_dir(rdir) != 0:
            # A directory this run did not make is not its to remove.
            run.staged_copy = ""
            run.die(f"could not make the staging directory {rdir}; nothing was staged")
        rc = privileged.copy_to_stage(src, staged)
        run.staging_running = False
    finally:
        os.close(src)
    if rc != 0:
        run.die(f"could not copy {file} to {staged}")
    if algo:
        try:
            got = file_digest(algo, staged)
        except OSError:
            got = ""
        if got != want:
            run.staged_copy = ""
            run.die(f"{algo} of the staged copy is {got}, expected {want}; not installing (the copy stays in {staged})")
    if sig:
        v = package_signature(sig, staged, env.pacman_gpg_dir)
        if not v.ok:
            unstage(run, staged)
            run.die(f"the staged copy's signature did not verify ({v.error}); removed {staged}, not installing")
    r = procs.run(["pacman", "-Qp", "--", staged], pass_err=True)
    if r.rc != 0:
        run.staged_copy = ""
        run.die(f"cannot read {staged}; not installing (the copy stays there)")
    line = r.text.rstrip("\n")
    if line != expect:
        run.staged_copy = ""
        run.die(f"the staged copy is '{line}', expected '{expect}'; not installing (the copy stays in {staged})")
    require_root_owners(run, staged, expect, f"the package stays in {file}", staged)
    run.out(f"Staged copy checked: {staged}")
    # Once more, with the password answered and the copy checked: pacman
    # takes its lock next.
    run.guard_again(version, f"removed {staged}, not installing", staged)
    # pacman asks "Proceed with installation?": that prompt is where you
    # can still stop. A run that ends meanwhile leaves the copy to pacman.
    run.pacman_running = True
    rc = privileged.pacman_install(staged)
    run.pacman_running = False
    if rc == 0:
        unstage(run, staged)
        run.confirm_replaced(expect)
        return
    # pacman fails when you answer n, and also when a hook or install
    # script fails after the package went in: what is installed now tells
    # them apart.
    now = run.installed_package(expect.split(" ", 1)[0]) or ""
    unstage(run, staged)
    if now == expect:
        run.err(f"omabump: warning: pacman reported an error, but {expect} is installed; read pacman's output above "
                "for the hook or install script that failed")
        run.confirm_replaced(expect)
        return
    if run.pacman_hint:
        run.err(f"omabump: {run.pacman_hint}")
    run.die(f"pacman did not install {expect} (you answered no, or it failed above). The verified package stays in "
            f"{file} for a retry")
