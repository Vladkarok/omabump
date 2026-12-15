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

from . import pkgcache, staging
from .tools import repo_missing, require_tools
from .rules import switch_target_ok
from .signature import package_signature
from .vercmp import newer


def install(run):
    """A repo row's Update: refuses when this machine has no such repo or
    the repo no such package, and ends as nothing_newer does when the
    repo's version is not newer than the installed one. With --switch it
    installs the repo's package over one installed under another name, at
    the same or a newer version, the conflict read from the verified
    package. Returns the full version installed."""
    require_tools(run, repo_missing(), "Update from Omarchy's repo")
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
        # Primary is already current, but an earlier partial split-package
        # transaction may have left a companion package behind.
        companions = _companions(run, repo, file)
        if companions:
            run.io.out(f"{run.pkg} {run.installed} is already current; updating pending companion(s).")
            _install_file(run, companions[0][2], companions[0][3], companions[0][4], companions[1:],
                          primary_override=companions[0])
            return run.installed
        # The vendor ahead of the repo, which usually catches up soon; or a
        # repo version the last check saw that the repo no longer has.
        said, hint = "the vendor's feed shows", "It usually follows within the hour."
        if run.now.panel().version_from == "repo":
            said, hint = "the repo had at the last check", ""
        if run.app.build_allowed:
            hint = (hint + " " if hint else "") + ("Build now (b in the panel) builds it from Omarchy's recipe "
                                                   "meanwhile.")
        run.now.nothing_newer(run.installed, f"Omarchy's repo has {version}", said, hint)
    companions = _companions(run, repo, file)
    return _install_file(run, version, file, sha, companions)


def _companions(run, repo, primary_file):
    """Installed companion packages (apps.json "companions") whose repo
    version is newer than what is installed, to be updated in the same
    pacman -U transaction (split packages with exact version pins such as
    opencode and opencode-desktop)."""
    seen_pkgs = {run.pkg, run.installed_name}
    seen_files = {primary_file}
    out = []
    for comp in run.app.companions:
        if comp in seen_pkgs:
            continue
        seen_pkgs.add(comp)
        line = run.now.package(comp)
        if line is None:
            continue
        have = line.split(" ", 1)[1]
        found = repo.lookup(comp)
        if found is None:
            run.io.refuse(f"Omarchy's repo has no {comp} package, which updates with {run.pkg}")
        c_ver, c_file, c_sha = found
        if not newer(c_ver, have):
            continue
        if c_file in seen_files:
            run.io.refuse(f"Omarchy's repo lists the same file {c_file} for more than one package; not installing")
        seen_files.add(c_file)
        run.io.out(f"Companion {comp}: installed {have}, Omarchy's repo has {c_ver} (updating together)")
        out.append((comp, have, c_ver, c_file, c_sha))
    return out


def _install_file(run, version, name, sha, companions=(), *, primary_override=None):
    """Downloads and checks the repo's package file name (and any
    companions), which staging.stage_and_install installs together. With
    --prepare it says each step and stops before the download."""
    primary = primary_override if primary_override is not None else (run.pkg, run.installed, version, name, sha)
    companion_only = primary_override is not None
    env = run.env
    pkgdest = f"{env.cache_dir}/packages"
    items = []
    for i, (name_pkg, have, ver, fname, fsha) in enumerate((primary, *companions)):
        file, sig = f"{pkgdest}/{fname}", f"{pkgdest}/{fname}.sig"
        # The file name is a single path component of the database entry's
        # characters; only an epoch's ":" is percent-encoded.
        url = f"{run.repo.server}/{fname.replace(':', '%3A')}"
        pkg = staging.Package(file, name_pkg, ver, "sha256", fsha, sig, installed=have,
                              companion=(i > 0 or companion_only))
        items.append((pkg, url, file, sig, fname, fsha, have))
    main_pkg = items[0][0]
    extra_pkgs = tuple(it[0] for it in items[1:])
    for i, (pkg, url, file, sig, fname, fsha, have) in enumerate(items):
        if i == 0 and not companion_only:
            run.io.out(f"Package: {url}", f"sha256 in the repo's database: {fsha}")
        else:
            run.io.out(f"Companion package ({pkg.name}): {url}", f"sha256 in the repo's database: {fsha}")
    if run.req.prepare:
        for i, (pkg, url, file, sig, fname, fsha, have) in enumerate(items):
            run.io.out(f"Would download: {url} to {file}, and its signature {url}.sig to {sig}",
                       f"Would check: sha256sum of {file} is {fsha}",
                       f"Would check: gpg --verify {sig} {file} (pacman's keyring) finds a good signature by a key "
                       "pacman trusts",
                       f"Would check: pacman -Qp {file} is {pkg.name} {pkg.version}, newer than the installed "
                       f"{have or 'nothing'}",
                       f"Would check: every file in {file} is owned by root, in group root, tty, ftp or games")
            if i == 0 and not companion_only and run.now.replaces_other:
                run.io.out(f"Would check: {pkg.name} or {run.installed_name} declares a conflict with the other, and "
                           "show their install scripts")
        staging.would_stage(run, main_pkg, extras=extra_pkgs)
        run.io.prepare_stop("Prepared: stopping before the download.")
    all_files = tuple(p for _, _, file, sig, _, _, _ in items for p in (file, sig))
    with pkgcache.Leftovers(run.io, env.cache_dir) as files:
        for i, (_, url, file, sig, fname, fsha, _) in enumerate(items):
            _download(run, files, url, file, sig, fname, fsha, has_prior=i > 0)
        staging.stage_and_install(run, main_pkg, all_files,
                                  hint="if pacman stopped on a dependency, run omarchy update: it updates the rest of "
                                       "the system with Omarchy's repo",
                                  extras=extra_pkgs)
        files.done()
    return version


def _download(run, files, url, file, sig, name, sha, has_prior=False):
    """The package and its signature into the cache, its sha256 and
    signature checked. files is the run's Leftovers: a bad download goes,
    and when no earlier package stays the run says nothing stays."""
    got = pkgcache.cached_or_download(run.io, url, file, "sha256", sha)
    if got is None:
        run.io.die(f"could not download {url}")
    # The signature comes fresh each time; a few hundred bytes.
    pkgcache.rm_f(sig)
    if not pkgcache.download(url + ".sig", sig, max_time=30, max_size="8M"):
        run.io.die(f"could not download {url}.sig")
    if got != sha:
        pkgcache.rm_f(file, sig)
        if not has_prior:
            files.done()
        run.io.die(f"sha256 of the download is {got}, Omarchy's repo database lists {sha}; removed the file, not "
                   "installing")
    run.io.out("sha256 matches.")
    # Before sudo, so a bad file never asks for a password; the staged copy
    # is checked again.
    v = package_signature(sig, file, run.env)
    if not v.ok:
        pkgcache.rm_f(file, sig)
        if not has_prior:
            files.done()
        run.io.die(f"the signature of {name} did not verify ({v.error}). Removed the download, not installing")
    run.io.out(f"Signature: good, by {v.signer}")


def install_batch(run, specs):
    """Updates multiple same-name repo packages (and any pending companions) in
    a single repo DB read and a single staged pacman -U transaction. Each item
    in specs is (app, installed_ver). Returns [(pkg_name, version), ...] of
    packages installed (empty when every package is already current)."""
    if not specs:
        return []
    require_tools(run, repo_missing(), "Update from Omarchy's repo")
    run.io.out("Reading Omarchy's repo database...")
    repo = run.repo
    if not repo.load(run.net, run.net.arch):
        if repo.state == "none":
            run.io.refuse(f"{repo.error}, so there are no packages to update from Omarchy's repo")
        run.io.die(repo.error)

    seen_pkgs = set()
    seen_files = set()
    # (pkg_name, have, ver, fname, fsha)
    selected = []
    for app, have in specs:
        found = repo.lookup(app.pkg)
        if found is None:
            run.io.out(f"{app.label}: Omarchy's repo has no {app.pkg} package; skipping.")
            continue
        ver, fname, fsha = found
        if have and not newer(ver, have):
            run.io.out(f"{app.label} {have} is already current; skipping.")
        else:
            if app.pkg not in seen_pkgs:
                if fname in seen_files:
                    run.io.refuse(f"Omarchy's repo lists the same file {fname} for more than one package; not installing")
                seen_pkgs.add(app.pkg)
                seen_files.add(fname)
                run.io.out(f"{app.label}: {have or 'nothing'} -> {ver} ({repo.server})")
                selected.append((app.pkg, have, ver, fname, fsha))
        for comp in app.companions:
            if comp in seen_pkgs:
                continue
            line = run.now.package(comp)
            if line is None:
                continue
            c_have = line.split(" ", 1)[1]
            c_found = repo.lookup(comp)
            if c_found is None:
                run.io.refuse(f"Omarchy's repo has no {comp} package, which updates with {app.pkg}")
            c_ver, c_file, c_sha = c_found
            if not newer(c_ver, c_have):
                continue
            if c_file in seen_files:
                run.io.refuse(f"Omarchy's repo lists the same file {c_file} for more than one package; not installing")
            seen_pkgs.add(comp)
            seen_files.add(c_file)
            run.io.out(f"Companion {comp}: {c_have} -> {c_ver} (updating together)")
            selected.append((comp, c_have, c_ver, c_file, c_sha))

    if not selected:
        return []

    env = run.env
    pkgdest = f"{env.cache_dir}/packages"
    items = []
    for name_pkg, have, ver, fname, fsha in selected:
        file, sig = f"{pkgdest}/{fname}", f"{pkgdest}/{fname}.sig"
        url = f"{repo.server}/{fname.replace(':', '%3A')}"
        pkg = staging.Package(file, name_pkg, ver, "sha256", fsha, sig, installed=have, companion=True)
        items.append((pkg, url, file, sig, fname, fsha, have))

    main_pkg = items[0][0]
    extra_pkgs = tuple(it[0] for it in items[1:])
    for pkg, url, _, _, _, fsha, _ in items:
        run.io.out(f"Package ({pkg.name}): {url}", f"sha256 in the repo's database: {fsha}")

    if run.req.prepare:
        for pkg, url, file, sig, _, fsha, have in items:
            run.io.out(f"Would download: {url} to {file}, and its signature {url}.sig to {sig}",
                       f"Would check: sha256sum of {file} is {fsha}",
                       f"Would check: gpg --verify {sig} {file} (pacman's keyring) finds a good signature by a key "
                       "pacman trusts",
                       f"Would check: pacman -Qp {file} is {pkg.name} {pkg.version}, newer than the installed "
                       f"{have or 'nothing'}",
                       f"Would check: every file in {file} is owned by root, in group root, tty, ftp or games")
        staging.would_stage(run, main_pkg, extras=extra_pkgs)
        return [(it[0].name, it[0].version) for it in items]

    all_files = tuple(p for _, _, file, sig, _, _, _ in items for p in (file, sig))
    with pkgcache.Leftovers(run.io, env.cache_dir) as files:
        for i, (_, url, file, sig, fname, fsha, _) in enumerate(items):
            _download(run, files, url, file, sig, fname, fsha, has_prior=i > 0)
        staging.stage_and_install(run, main_pkg, all_files,
                                  hint="if pacman stopped on a dependency, run omarchy update: it updates the rest of "
                                       "the system with Omarchy's repo",
                                  extras=extra_pkgs)
        files.done()
    return [(it[0].name, it[0].version) for it in items]
