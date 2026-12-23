"""A signed repo package, from where it is to a verified file the staging
can take: pacman's CacheDir, or a server pacman is configured with. Update,
Update all and Rollback say what they want (Wanted) and all get it here.

announce says where each comes from and verifies those in pacman's cache;
fetch downloads one of the others into the packages cache and checks its
sha256 and signature. Neither the repo's database nor Omabump's rollback
record is signed, so the sha256 only names a file: the signature, by a key
pacman's keyring trusts, is what makes it one to install.

With --prepare, fetch says each step where a real run takes it, from the
same lines of code, so the two cannot drift; would_install says that of a
whole plan, up to pacman -U.
"""

import dataclasses

from . import pkgcache, procs, staging
from .signature import package_signature

REPO_DATABASE = "Omarchy's repo database"
ROLLBACK_RECORD = "Omabump's rollback record"

# How a package's version must stand to the one installed, by the change
# the plan expects of it (staging.why_not).
_THAN = {staging.UPGRADE: "newer than", staging.SWITCH: "not older than", staging.DOWNGRADE: "older than"}


@dataclasses.dataclass(frozen=True)
class Wanted:
    """One package to get. package: what the plan installs once it is there,
    its file, digest and signature included (staging.Package). url: where it
    is downloaded from, "" for one in pacman's cache, whose digest is not
    known until announce has read it. lister: who gave the sha256."""
    package: staging.Package
    url: str = ""
    lister: str = ""

    @property
    def files(self):
        return self.package.file, self.package.sig


def file_url(server, file):
    """The file's URL on a server of pacman's: file is a single path
    component of the characters repo.entry_ok takes; only an epoch's ":" is
    percent-encoded."""
    return f"{server}/{file.replace(':', '%3A')}"


def on_server(run, package, server, file, sha, lister=REPO_DATABASE):
    """package (its name, version and place in the plan) as the server's
    file, to be downloaded into the packages cache."""
    dest = f"{run.env.cache_dir}/packages/{file}"
    return Wanted(dataclasses.replace(package, file=dest, algo="sha256", digest=sha, sig=dest + ".sig"),
                  file_url(server, file), lister)


def announce(run, wanted):
    """Says where each package comes from, before anything is downloaded.
    One in pacman's cache is verified at once, --prepare or not: it is only
    read, and stays pacman's, so a bad one is not removed. Returns wanted
    with those packages' digests, which the staged copies must have."""
    io, out = run.io, []
    for w in wanted:
        p = w.package
        # Update all's are several apps' packages: each by its name.
        what = (f"Package ({p.name})" if run.req.all else f"Companion package ({p.name})" if p.companion
                else "Package")
        if w.url:
            io.out(f"{what}: {w.url}", f"sha256 in {w.lister}: {p.digest}")
        else:
            io.out(f"{what}: {p.file} (pacman's cache)")
            # No digest means no regular file, which gpg could wait on.
            sha = pkgcache.digest_or_empty("sha256", p.file)
            if not sha:
                io.die(f"cannot read {p.file}; not installing")
            v = package_signature(p.sig, p.file, run.env)
            if not v.ok:
                io.die(f"the signature of {p.file} did not verify ({v.error}); not installing")
            io.out(f"Signature: good, by {v.signer}")
            w = dataclasses.replace(w, package=dataclasses.replace(p, algo="sha256", digest=sha))
        out.append(w)
    return out


def fetch(run, w, removed=None):
    """Downloads w's package and its signature into the cache and checks
    them; the run dies on the first that fails. A bad download goes, and
    removed, when given, is called then. With --prepare it only says each
    step: a step's line and what it does stay together here (_does)."""
    p, io = w.package, run.io

    def bad(why):
        pkgcache.rm_f(*w.files)
        if removed is not None:
            removed()
        io.die(why)

    if _does(run, f"Would download: {w.url} to {p.file}, and its signature {w.url}.sig to {p.sig}"):
        got = pkgcache.cached_or_download(io, w.url, p.file, p.algo, p.digest)
        if got is None:
            io.die(f"could not download {w.url}")
        # A Ctrl-C curl finished in spite of still ends the run here.
        procs.go_on()
        # The signature comes fresh each time; a few hundred bytes.
        pkgcache.rm_f(p.sig)
        if not pkgcache.download(w.url + ".sig", p.sig, max_time=30, max_size="8M"):
            io.die(f"could not download {w.url}.sig")
        procs.go_on()
    if _does(run, f"Would check: {p.algo}sum of {p.file} is {p.digest}"):
        if got != p.digest:
            bad(f"{p.algo} of the download is {got}, {w.lister} lists {p.digest}; removed the file, not installing")
        io.out(f"{p.algo} matches.")
    # Before sudo, so a bad file never asks for a password; the staged copy
    # is checked again.
    if _does(run, f"Would check: gpg --verify {p.sig} {p.file} (pacman's keyring) finds a good signature by a key "
                  "pacman trusts"):
        v = package_signature(p.sig, p.file, run.env)
        if not v.ok:
            bad(f"the signature of {p.file_name} did not verify ({v.error}). Removed the download, not installing")
        io.out(f"Signature: good, by {v.signer}")


def _does(run, would):
    """Whether the run takes the step; with --prepare it says would."""
    if run.req.prepare:
        run.io.out(would)
    return not run.req.prepare


def would_install(run, wanted):
    """--prepare, with something to download, so no file to read: what
    fetch does for each download, then the staging's checks of the files
    before sudo (staging.check_package's), then the staging itself."""
    plan = [w.package for w in wanted]
    for w in wanted:
        if w.url:
            fetch(run, w)
    for p in plan:
        run.io.out(f"Would check: pacman -Qp {p.file} is {p.line}, {_THAN[p.change]} the installed "
                   f"{p.installed or 'nothing'}",
                   f"Would check: every file in {p.file} is owned by root, in group root, tty, ftp or games")
        if p.replaces:
            run.io.out(f"Would check: {p.name} or {p.replaces} declares a conflict with the other, and show their "
                       "install scripts")
    staging.would_stage(run, plan)
