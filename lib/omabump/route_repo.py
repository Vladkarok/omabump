"""Update from Omarchy's repo [omarchy]: the package omarchy update would
install from it, now.

The repo's database is read again here, never taken from status.json, and
it is not signed (pacman.conf has DatabaseOptional), so it only names the
file and its sha256: every claim is checked on the file itself. curl
fetches the package and its .sig over HTTPS into the packages cache; its
sha256 must be the database's; gpg must find a good signature on it by a
key pacman's keyring trusts (signature.package_signature, not pacman-key
--verify, which lets an untrusted key's signature pass); pacman -Qp must
name the package at the database's full version, newer than what is
installed now. Only then does the file go to the staging, where the copy
root made is what the signature is checked on once more: the sha256 came
from the unsigned database, so the copy pacman opens must itself be the
signed file. pacman -U on a local file would not check the signature
itself: pacman.conf's LocalFileSigLevel is Optional. No code from
omarchy-pkgs runs, and its clone is not touched.
"""

from . import pkgcache, staging, switch
from .output import AlreadyInstalled
from .tools import REPO_TOOLS, tools_find, tools_line
from .rules import switch_target_ok
from .signature import package_signature
from .vercmp import newer


def require_tools(run, tools, what):
    """Ends the run, saying what to install, when a tool it needs is
    missing."""
    line = tools_line(tools_find(tools))
    if not line:
        return
    first, rest = line.split(";", 1)
    run.io.err(f"omabump: {what} needs tools that are missing.")
    run.io.err(first)
    run.io.err(f"Install them with:{rest}")
    run.io.exit(1)


def install(run):
    """A repo row's Update: refuses when this machine has no such repo or
    the repo no such package, and ends as nothing_newer does when the
    repo's version is not newer than the installed one. With --switch it
    installs the repo's package over one installed under another name, at
    the same or a newer version, the conflict read from the verified
    package. Returns the full version installed."""
    require_tools(run, REPO_TOOLS, "Update from Omarchy's repo")
    run.io.out("Reading Omarchy's repo database...")
    repo = run.repo
    if not repo.load(run.net, run.net.arch):
        if repo.state == "none":
            run.io.refuse(f"{repo.error}, so there is no package to install {run.label} from")
        run.io.die(repo.error)
    found = repo.lookup(run.pkg)
    if found is None:
        run.io.refuse(f"Omarchy's repo has no {run.pkg} package")
    version, file, sha = found
    run.io.out(f"Omarchy's repo ({repo.server}) has {run.pkg} {version}")
    if run.req.switch:
        if run.installed and not switch_target_ok(run.installed, version):
            run.io.refuse(f"{version} is older than the installed {run.installed_name} {run.installed}; nothing to do")
    elif run.installed and not newer(version, run.installed):
        # The vendor ahead of the repo, which usually catches up soon; or a
        # repo version the last check saw that the repo no longer has.
        said, hint = "the vendor's feed shows", "It usually follows within the hour."
        if run.now.panel_row("versionFrom") == "repo":
            said, hint = "the repo had at the last check", ""
        if run.app.build_allowed:
            hint = (hint + " " if hint else "") + ("Build now (b in the panel) builds it from Omarchy's recipe "
                                                   "meanwhile.")
        run.now.nothing_newer(run.installed, f"Omarchy's repo has {version}", said, hint)
    return _install_file(run, version, file, sha)


def _install_file(run, version, name, sha):
    """Downloads, checks and installs the repo's package file name. With
    --prepare it says each step and stops before the download."""
    pkg, env = run.pkg, run.env
    pkgdest = f"{env.cache_dir}/packages"
    file, sig = f"{pkgdest}/{name}", f"{pkgdest}/{name}.sig"
    # The file name is a single path component of the database entry's
    # characters; only an epoch's ":" is percent-encoded.
    url = f"{run.repo.server}/{name.replace(':', '%3A')}"
    expect = f"{pkg} {version}"
    run.io.out(f"Package: {url}", f"sha256 in the repo's database: {sha}")
    if run.req.prepare:
        run.io.out(f"Would download: {url} to {file}, and its signature {url}.sig to {sig}",
                   f"Would check: sha256sum of {file} is {sha}",
                   f"Would check: gpg --verify {sig} {file} (pacman's keyring) finds a good signature by a key pacman "
                   "trusts",
                   f"Would check: pacman -Qp {file} is {expect}, newer than the installed {run.installed or 'nothing'}",
                   f"Would check: every file in {file} is owned by root, in group root, tty, ftp or games")
        if run.now.replaces_other:
            run.io.out(f"Would check: {pkg} or {run.installed_name} declares a conflict with the other, and show their "
                       "install scripts")
        staging.stage_and_install(run, file, expect, "sha256", sha, sig)
        run.io.prepare_stop("Prepared: stopping before the download.")
    with pkgcache.Leftovers(run.io, env.cache_dir) as files:
        _download_and_install(run, files, url, file, sig, name, expect, version, sha)
        files.done()
    return version


def _download_and_install(run, files, url, file, sig, name, expect, version, sha):
    """The package and its signature into the cache, checked, staged and
    installed. files is the run's Leftovers: a bad download goes, and the
    run says nothing stays."""
    pkg = run.pkg
    if _digest(file) == sha:
        run.io.out(f"Using the download from an earlier run: {file}")
    else:
        pkgcache.rm_f(file)
        if not pkgcache.download(url, file):
            run.io.die(f"could not download {url}")
    # The signature comes fresh each time; a few hundred bytes.
    pkgcache.rm_f(sig)
    if not pkgcache.download(url + ".sig", sig, max_time=30, max_size="8M"):
        run.io.die(f"could not download {url}.sig")
    got = _digest(file)
    if got != sha:
        pkgcache.rm_f(file, sig)
        files.done()
        run.io.die(f"sha256 of the download is {got}, Omarchy's repo database lists {sha}; removed the file, not "
                   "installing")
    run.io.out("sha256 matches.")
    # Before sudo, so a bad file never asks for a password; the staged copy
    # is checked again.
    v = package_signature(sig, file, run.env.pacman_gpg_dir)
    if not v.ok:
        pkgcache.rm_f(file, sig)
        files.done()
        run.io.die(f"the signature of {name} did not verify ({v.error}). Removed the download, not installing")
    run.io.out(f"Signature: good, by {v.signer}")
    line = pkgcache.package_line(file)
    if line is None:
        run.io.die(f"cannot read {file}")
    if line != expect:
        run.io.die(f"the package is '{line}', and Omarchy's repo database names '{expect}'; not installing")
    msg = run.now.why_not(version)
    if msg:
        # omarchy update may have installed the same package meanwhile.
        have = run.now.version()
        if not run.req.switch and run.now.panel_reached(have):
            pkgcache.rm_f(file, sig)
            files.done()
            raise AlreadyInstalled(have)
        run.io.refuse(f"Omarchy's repo package: {msg}; not installing")
    staging.require_root_owners(run, file, line, f"the download stays in {file}")
    run.io.out(f"Package file: {file} ({line})")
    switch.show(run, file)
    staging.stage_and_install(run, file, line, "sha256", sha, sig,
                              hint="if pacman stopped on a dependency, run omarchy update: it updates the rest of "
                                   "the system with Omarchy's repo")
    run.sudo.forget()
    now = run.now.package(pkg)
    if now is None:
        run.io.die(f"pacman -Q {pkg} finds nothing after the install")
    if now != expect:
        run.io.die(f"pacman -Q says '{now}', expected '{expect}'")
    run.io.out(f"Installed {now}.")
    pkgcache.clean_after_install(run.io, file, sig)


def _digest(path):
    try:
        return pkgcache.file_digest("sha256", path)
    except OSError:
        return ""
