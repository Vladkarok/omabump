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

from . import staging
from .apps import build_allowed
from .pkgs import REPO_TOOLS, tools_find, tools_line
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
    run.err(f"omabump: {what} needs tools that are missing.")
    run.err(first)
    run.err(f"Install them with:{rest}")
    run.exit(1)


def install(run):
    """A repo row's Update: refuses when this machine has no such repo or
    the repo no such package, and ends as nothing_newer does when the
    repo's version is not newer than the installed one. With --switch it
    installs the repo's package over one installed under another name, at
    the same or a newer version, the conflict read from the verified
    package."""
    require_tools(run, REPO_TOOLS, "Update from Omarchy's repo")
    run.out("Reading Omarchy's repo database...")
    repo = run.repo
    if not repo.load(run.net, run.net.arch):
        if repo.state == "none":
            run.refuse(f"{repo.error}, so there is no package to install {run.label} from")
        run.die(repo.error)
    found = repo.lookup(run.pkg)
    if found is None:
        run.refuse(f"Omarchy's repo has no {run.pkg} package")
    version, file, sha = found
    run.out(f"Omarchy's repo ({repo.server}) has {run.pkg} {version}")
    if run.switch:
        if run.installed and not switch_target_ok(run.installed, version):
            run.refuse(f"{version} is older than the installed {run.installed_name} {run.installed}; nothing to do")
    elif run.installed and not newer(version, run.installed):
        # The vendor ahead of the repo, which usually catches up soon; or a
        # repo version the last check saw that the repo no longer has.
        said, hint = "the vendor's feed shows", "It usually follows within the hour."
        if run.panel_row("versionFrom") == "repo":
            said, hint = "the repo had at the last check", ""
        if build_allowed(run.app):
            hint = (hint + " " if hint else "") + "Build now (b in the panel) builds it from Omarchy's recipe meanwhile."
        run.nothing_newer(run.installed, f"Omarchy's repo has {version}", said, hint)
    _install_file(run, version, file, sha)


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
    run.out(f"Package: {url}", f"sha256 in the repo's database: {sha}")
    if run.prepare:
        run.out(f"Would download: {url} to {file}, and its signature {url}.sig to {sig}",
                f"Would check: sha256sum of {file} is {sha}",
                f"Would check: gpg --verify {sig} {file} (pacman's keyring) finds a good signature by a key pacman "
                "trusts",
                f"Would check: pacman -Qp {file} is {expect}, newer than the installed {run.installed or 'nothing'}",
                f"Would check: every file in {file} is owned by root, in group root, tty, ftp or games")
        if run.replaces_other():
            run.out(f"Would check: {pkg} or {run.installed_name} declares a conflict with the other, and show their "
                    "install scripts")
        staging.stage_and_install(run, file, expect, "sha256", sha, sig)
        run.prepare_stop("Prepared: stopping before the download.")
    run.started = True
    if _digest(file) == sha:
        run.out(f"Using the download from an earlier run: {file}")
    else:
        _rm(file)
        if not run.download(url, file):
            run.die(f"could not download {url}")
    # The signature comes fresh each time; a few hundred bytes.
    _rm(sig)
    if not run.download(url + ".sig", sig, max_time=30, max_size="8M"):
        run.die(f"could not download {url}.sig")
    got = _digest(file)
    if got != sha:
        _rm(file, sig)
        run.started = False
        run.die(f"sha256 of the download is {got}, Omarchy's repo database lists {sha}; removed the file, not "
                "installing")
    run.out("sha256 matches.")
    # Before sudo, so a bad file never asks for a password; the staged copy
    # is checked again.
    v = package_signature(sig, file, env.pacman_gpg_dir)
    if not v.ok:
        _rm(file, sig)
        run.started = False
        run.die(f"the signature of {name} did not verify ({v.error}). Removed the download, not installing")
    run.out(f"Signature: good, by {v.signer}")
    line = run.package_line(file)
    if line is None:
        run.die(f"cannot read {file}")
    if line != expect:
        run.die(f"the package is '{line}', and Omarchy's repo database names '{expect}'; not installing")
    msg = run.guard_version(version)
    if msg:
        # omarchy update may have installed the same package meanwhile.
        have = run.installed_now()
        if not run.switch and run.panel_reached(have):
            _rm(file, sig)
            run.started = False
            run.already_installed(have)
        run.refuse(f"Omarchy's repo package: {msg}; not installing")
    staging.require_root_owners(run, file, line, f"the download stays in {file}")
    run.out(f"Package file: {file} ({line})")
    run.show_switch(file)
    run.pacman_hint = ("if pacman stopped on a dependency, run omarchy update: it updates the rest of the system with "
                       "Omarchy's repo")
    staging.stage_and_install(run, file, line, "sha256", sha, sig)
    run.sudo_forget()
    run.pacman_hint = ""
    now = run.installed_package(pkg)
    if now is None:
        run.die(f"pacman -Q {pkg} finds nothing after the install")
    if now != expect:
        run.die(f"pacman -Q says '{now}', expected '{expect}'")
    run.out(f"Installed {now}.")
    run.clean_after_install(file, sig)
    run.started = False
    run.target_version = version


def _digest(path):
    try:
        return staging.file_digest("sha256", path)
    except OSError:
        return ""


def _rm(*paths):
    staging.rm_f(*paths)
