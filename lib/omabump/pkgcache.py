"""The package files a run downloads or builds in your cache
(PKGDEST, SRCDEST, BUILDDIR under ~/.cache/omabump): fetched, read, and
removed once installed. Those of a run that ends before it installed them
stay for a retry, and the run says where (Leftovers).
"""

import contextlib
import errno
import hashlib
import os
import stat
import time

from . import procs
from .output import AlreadyInstalled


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


def file_digest(algo, path):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not a regular file", path)
        os.set_blocking(fd, True)
        h = hashlib.new(algo)
        with os.fdopen(fd, "rb") as f:
            fd = -1
            while True:
                chunk = f.read(1 << 20)
                if not chunk:
                    return h.hexdigest()
                h.update(chunk)
    finally:
        if fd >= 0:
            os.close(fd)


def digest_or_empty(algo, path):
    """file_digest, "" when the file cannot be read (or is not there)."""
    try:
        return file_digest(algo, path)
    except OSError:
        return ""


def cached_or_download(io, url, dest, algo, want):
    """The package at url in dest, and its digest (by algo, "" when it
    cannot be read): an earlier run's download when its digest is want,
    else downloaded anew, a file of another digest (a package the vendor
    published again, a file changed since) removed first. None when the
    download failed. The caller checks the digest against want."""
    got = digest_or_empty(algo, dest)
    if got == want:
        io.out(f"Using the download from an earlier run: {dest}")
        return got
    rm_f(dest)
    if not download(url, dest):
        return None
    return digest_or_empty(algo, dest)


def download(url, dest, max_time=1800, max_size="4G"):
    """curl into dest.part, then dest: HTTPS only, redirects included,
    bounded in time and size (a package's, unless told a signature's),
    its progress on the terminal. However it ends, dest.part goes, and a
    curl still writing it when a signal ends the run is stopped first."""
    part = dest + ".part"
    try:
        rc = procs.fg(["curl", "--no-insecure", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout",
                       "15", "--max-time", str(max_time), "--max-filesize", max_size, "-fL", "--retry", "2",
                       "-o", part, url], stop_on_signal=True)
        if rc != 0:
            return False
        os.replace(part, dest)
        return True
    except OSError:
        return False
    finally:
        # Not there once it is dest.
        with contextlib.suppress(OSError):
            rm_f(part)


def package_line(env, path):
    """pacman -Qp: "<name> <full version>", or None."""
    r = procs.run([f"{env.tool_dir}/pacman", "-Qp", "--", path], timeout=60, kill_after=5, pass_err=True,
                  env=procs.tool_env())
    return r.line if r.rc == 0 else None


def clean_after_install(io, *files):
    """After pacman -U succeeded: the package files the run downloaded or
    built go, and any an earlier run kept for a retry that no run came back
    for in a week. Only files in Omabump's own PKGDEST: a package that
    Rollback took from pacman's CacheDir is pacman's, never removed here,
    and never said to be."""
    pkgdest = os.environ["PKGDEST"]
    ours = [f for f in files if os.path.dirname(f) == pkgdest and os.path.isfile(f)]
    rm_f(*ours)
    if ours:
        io.out(f"Removed the installed package file from {pkgdest}.")
    n = remove_old_files(pkgdest)
    if n:
        io.out(f"Removed {n} package file(s) older than a week from {pkgdest}.")


class Leftovers:
    """A with block that downloads or builds into the cache: a run that
    ends inside it, before done() (the files installed and removed, or
    removed as bad), says that they stay; but not one that ends because
    something else installed the package first (AlreadyInstalled):
    staging.stage_and_install removed its files then."""

    def __init__(self, io, cache_dir):
        self.io, self.cache_dir = io, cache_dir
        self.left = True

    def done(self):
        self.left = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            procs.ending()
        if exc_type is not None and self.left and not issubclass(exc_type, AlreadyInstalled):
            self.io.err(f"omabump: the build and download files stay in {self.cache_dir}/{{build,packages,sources}}")
