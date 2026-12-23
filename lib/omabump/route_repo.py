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

Each package installed so is recorded for Rollback (rollback.py): its
version, file name and sha256. install_rollback goes back to an older one
through the same staging, from pacman's own cache or downloaded again.
"""

import os

from . import pkgcache, procs, rollback, staging, state
from .output import AlreadyInstalled, Declined, Stop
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
        if run.now.panel_newest()[1] == "repo":
            said, hint = "the repo had at the last check", ""
        else:
            said, hint = "the vendor's feed shows", "It usually follows within the hour."
            if run.app.build_allowed:
                hint += " Build now (b in the panel) builds it from Omarchy's recipe meanwhile."
        run.now.nothing_newer(run.installed, f"Omarchy's repo has {version}", said, hint)
    companions = _companions(run, repo, file)
    return _install_file(run, version, file, sha, companions)


def _remember(run, installed):
    """Records each package of installed ((name, version, file, sha256)),
    now that pacman has it, for a later Rollback. A record that cannot be
    written costs only that."""
    for name, *entry in installed:
        path = rollback.record_file(run.env.state_dir, name)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            doc = rollback.record_with(rollback.record_read(run.env.state_dir, name, run.net.arch),
                                       rollback.Entry(*entry))
            saved = state.save_json(doc, path, run.env.state_dir)
        except OSError:
            saved = False
        if not saved:
            run.io.err(f"omabump: warning: could not record {name} {entry[0]} in {path}; a later Rollback may not "
                       "find it")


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
        url = _url(run.repo.server, fname)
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
    _remember(run, [(pkg.name, pkg.version, fname, fsha) for pkg, _, _, _, fname, fsha, _ in items])
    return version


def _download(run, files, url, file, sig, name, sha, has_prior=False, lister="Omarchy's repo database"):
    """The package and its signature into the cache, its sha256 (which
    lister gave) and signature checked. files is the run's Leftovers: a bad
    download goes, and when no earlier package stays the run says nothing
    stays."""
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
        run.io.die(f"sha256 of the download is {got}, {lister} lists {sha}; removed the file, not installing")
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


# --- Rollback ---------------------------------------------------------------------


def _url(server, file):
    """The file's URL on a server of pacman's: file is a single path
    component of the characters repo.entry_ok takes; only an epoch's ":" is
    percent-encoded."""
    return f"{server}/{file.replace(':', '%3A')}"


def _rollback_server(run, items):
    """The first of the servers pacman is configured with that has the file
    of each item, asked with a HEAD request before anything is downloaded.
    Ends the run when each of them says one is gone (404): the repo keeps
    its old packages only so long, and an older version is never taken in
    its place."""
    repo = run.repo
    if repo.server_find() != 0:
        run.io.die(f"{repo.error}, so there is no server to download the previous version from")
    unsure = gone = None
    for server in repo.servers:
        for it in items:
            r = run.net.fetch(["-sSIL", "-o", "/dev/null", "-w", "%{http_code}", _url(server, it.file)])
            if r.rc != 0:
                unsure = unsure or f"could not reach {server} (curl exit {r.rc})"
                break
            if r.line == "200":
                continue
            if r.line == "404":
                gone = gone or it
                break
            unsure = unsure or f"{server} returned HTTP {r.line or 'error'} for {it.file}"
            break
        else:
            return server
    if unsure is None:
        run.io.die(f"{gone.name} {gone.version} is no longer available on the server ({', '.join(repo.servers)}), and "
                   "pacman's cache does not have it; nothing was rolled back")
    run.io.die(f"{unsure}, so the previous version could not be downloaded; nothing was rolled back")


def install_rollback(run, version, items, keep=()):
    """Goes back to version: items (rollback.Item), the row's package first
    and each companion at the same version, in one staged pacman -U.
    Those in pacman's cache are read there, and stay there; the others are
    downloaded, checked as an Update's are but for the sha256, the record's.
    Each file carries a signature pacman trusts, and the staging asks that
    each package is still at the version the run found and that version is
    older. keep: the companions left as they are (staging._guard_kept).
    Returns version."""
    require_tools(run, repo_missing(), "Rollback")
    env, io = run.env, run.io
    io.out(f"Rolling back {run.label} from {run.installed} to {version}.")
    missing = [it for it in items if not it.path]
    server = _rollback_server(run, missing) if missing else ""
    pkgs, downloads = [], []
    for it in items:
        what = "Package" if it is items[0] else f"Companion package ({it.name})"
        file, sig, sha = it.path, it.sig, it.sha256
        if it.path:
            io.out(f"{what}: {file} (pacman's cache)")
            # Pacman's files: a bad one is not this run's to remove. No
            # digest means no regular file, which gpg could wait on.
            sha = pkgcache.digest_or_empty("sha256", file)
            if not sha:
                io.die(f"cannot read {file}; not installing")
            v = package_signature(sig, file, env)
            if not v.ok:
                io.die(f"the signature of {file} did not verify ({v.error}); not installing")
            io.out(f"Signature: good, by {v.signer}")
        else:
            file = f"{env.cache_dir}/packages/{it.file}"
            sig = file + ".sig"
            url = _url(server, it.file)
            io.out(f"{what}: {url}", f"sha256 in Omabump's rollback record: {sha}")
            downloads.append((url, file, sig, it.file, sha))
        pkgs.append(staging.Package(file, it.name, version, "sha256", sha, sig, installed=it.installed,
                                    companion=True, own=it is items[0], downgrade=True))
    if run.req.prepare and downloads:
        for (url, file, sig, _, sha) in downloads:
            io.out(f"Would download: {url} to {file}, and its signature {url}.sig to {sig}",
                   f"Would check: sha256sum of {file} is {sha}",
                   f"Would check: gpg --verify {sig} {file} (pacman's keyring) finds a good signature by a key pacman "
                   "trusts")
        for p in pkgs:
            io.out(f"Would check: pacman -Qp {p.file} is {p.name} {p.version}, older than the installed "
                   f"{p.installed}",
                   f"Would check: every file in {p.file} is owned by root, in group root, tty, ftp or games")
        staging.would_stage(run, pkgs[0], extras=tuple(pkgs[1:]))
        io.prepare_stop("Prepared: stopping before the download.")
    with pkgcache.Leftovers(io, env.cache_dir) as files:
        if not downloads:
            # Nothing of this run's in the cache to speak of.
            files.done()
        for i, (url, file, sig, name, sha) in enumerate(downloads):
            _download(run, files, url, file, sig, name, sha, has_prior=i > 0, lister="Omabump's rollback record")
        staging.stage_and_install(run, pkgs[0], tuple(p for _, file, sig, _, _ in downloads for p in (file, sig)),
                                  extras=tuple(pkgs[1:]), keep=tuple(keep))
        files.done()
    io.prepare_stop("Prepared: stopping before sudo.")
    for p in pkgs:
        io.out(f"Rolled back {p.name} to {p.version}.")
    return version


# --- Update all -------------------------------------------------------------------


class _Batch:
    """The packages Update all installs from the repo in one pacman -U, and
    which app needs which: an app and its installed companions are split
    packages of one build, so when one cannot be had, all of them stay."""

    def __init__(self, specs, outcome):
        self.outcome = outcome
        # {package name: (have, version, file, sha256)}
        self.packages = {}
        self.needs = {}
        for app, _ in specs:
            self.needs[app.pkg] = set()

    def drop(self, name):
        """The package name cannot be installed: nor can any app that needs
        it, nor what those need."""
        out, more = set(), {name}
        while more:
            out |= more
            apps = [p for p, names in self.needs.items() if names & out]
            more = set().union(*(self.needs[p] for p in apps)) - out
            for p in apps:
                self.outcome[p] = "failed"
        for n in out:
            self.packages.pop(n, None)

    def current(self, name):
        """Something else installed the package meanwhile."""
        self.packages.pop(name, None)
        for names in self.needs.values():
            names.discard(name)


def _batch_select(run, specs, batch):
    """What the repo has newer for each app and its installed companions,
    into batch; an app the repo cannot update fails alone."""
    repo = run.repo
    for app, have in specs:
        wanted = [(app.pkg, have, app.label)]
        for comp in app.companions:
            line = run.now.package(comp) if comp != app.pkg else None
            if line is not None:
                wanted.append((comp, line.split(" ", 1)[1], f"Companion {comp}"))
        rows = []
        why = ""
        for name, had, label in wanted:
            found = repo.lookup(name)
            if found is None:
                why = f"Omarchy's repo has no {name} package" + (
                    "" if name == app.pkg else f", which updates with {app.pkg}")
                break
            ver, fname, fsha = found
            if had and not newer(ver, had):
                continue
            if any(p[2] == fname for n, p in batch.packages.items() if n != name):
                why = f"Omarchy's repo lists the same file {fname} for more than one package"
                break
            rows.append((name, had, ver, fname, fsha, label))
        if why:
            run.io.err(f"omabump: {why}; not updating {app.label}")
            batch.outcome[app.pkg] = "failed"
            del batch.needs[app.pkg]
            continue
        if not rows:
            run.io.out(f"{app.label} {have} is already current; skipping.")
            batch.outcome[app.pkg] = "current"
            del batch.needs[app.pkg]
            continue
        for name, had, ver, fname, fsha, label in rows:
            batch.needs[app.pkg].add(name)
            if name not in batch.packages:
                run.io.out(f"{label}: {had or 'nothing'} -> {ver} ({repo.server})")
                batch.packages[name] = (had, ver, fname, fsha)


def install_batch(run, specs, outcome=None):
    """Update all's repo rows: the packages (and any pending companions) in
    a single repo DB read and a single staged pacman -U transaction. Each
    item in specs is (app, installed_ver). A package that cannot be
    downloaded or fails a check is left out, with the apps that need it, and
    the rest go on; a stop, or pacman's or sudo's no, ends it all. outcome,
    when given, gets each app's: {pkg: "updated", "current" or "failed"}; an
    app is not in it while nothing is settled for it. Returns [(pkg_name,
    version), ...] of the packages installed."""
    outcome = {} if outcome is None else outcome
    if not specs:
        return []
    require_tools(run, repo_missing(), "Update from Omarchy's repo")
    run.io.out("Reading Omarchy's repo database...")
    repo, env = run.repo, run.env
    if not repo.load(run.net, run.net.arch):
        if repo.state == "none":
            run.io.refuse(f"{repo.error}, so there are no packages to update from Omarchy's repo")
        run.io.die(repo.error)
    batch = _Batch(specs, outcome)
    _batch_select(run, specs, batch)
    if not batch.packages:
        return []

    pkgdest = f"{env.cache_dir}/packages"
    items = {}
    for name, (have, ver, fname, fsha) in batch.packages.items():
        file = f"{pkgdest}/{fname}"
        url = _url(repo.server, fname)
        items[name] = (staging.Package(file, name, ver, "sha256", fsha, file + ".sig", installed=have, companion=True,
                                       own=name in batch.needs), url, fname)
        run.io.out(f"Package ({name}): {url}", f"sha256 in the repo's database: {fsha}")

    if run.req.prepare:
        for pkg, url, _ in items.values():
            run.io.out(f"Would download: {url} to {pkg.file}, and its signature {url}.sig to {pkg.sig}",
                       f"Would check: sha256sum of {pkg.file} is {pkg.digest}",
                       f"Would check: gpg --verify {pkg.sig} {pkg.file} (pacman's keyring) finds a good signature by a "
                       "key pacman trusts",
                       f"Would check: pacman -Qp {pkg.file} is {pkg.name} {pkg.version}, newer than the installed "
                       f"{pkg.installed or 'nothing'}",
                       f"Would check: every file in {pkg.file} is owned by root, in group root, tty, ftp or games")
        pkgs = [it[0] for it in items.values()]
        staging.would_stage(run, pkgs[0], extras=tuple(pkgs[1:]))
        for n in batch.needs:
            outcome.setdefault(n, "current")
        return [(p.name, p.version) for p in pkgs]

    labels = {app.pkg: app.label for app, _ in specs}

    def already(name, have):
        procs.go_on()
        run.io.out(f"{labels.get(name, name)} {have} is already installed; skipping.")
        batch.current(name)
        for pkg_name, names in batch.needs.items():
            if not names:
                outcome.setdefault(pkg_name, "current")

    with pkgcache.Leftovers(run.io, env.cache_dir) as files:
        for name, (pkg, url, fname) in items.items():
            if name not in batch.packages:
                continue
            # The checks before sudo too, here, where one that fails leaves
            # out its own package alone; stage_and_install asks them again.
            try:
                _download(run, files, url, pkg.file, pkg.sig, fname, pkg.digest, has_prior=True)
                staging.check_package(run, pkg, allow_already=True)
            except AlreadyInstalled as e:
                pkgcache.rm_f(pkg.file, pkg.sig)
                already(name, e.have)
            except Declined:
                raise
            except Stop as e:
                if e.cancelled:
                    raise
                procs.go_on()
                batch.drop(name)
        pkgs = [items[name][0] for name in batch.packages]
        left = [p.file for p, _, _ in items.values() if p not in pkgs and os.path.isfile(p.file)]
        if pkgs:
            try:
                staging.stage_and_install(run, pkgs[0], tuple(f for p in pkgs for f in (p.file, p.sig)),
                                          hint="if pacman stopped on a dependency, run omarchy update: it updates the "
                                               "rest of the system with Omarchy's repo",
                                          extras=tuple(pkgs[1:]))
            except AlreadyInstalled as e:
                # Only for a single package: installed while sudo asked.
                already(pkgs[0].name, e.have)
                pkgs = []
        files.done()
    if left:
        run.io.err(f"omabump: the downloads not installed stay in {pkgdest} for a retry: "
                   f"{', '.join(f.rsplit('/', 1)[-1] for f in left)}")
    for pkg_name in batch.needs:
        outcome.setdefault(pkg_name, "updated")
    _remember(run, [(p.name, p.version, items[p.name][2], p.digest) for p in pkgs])
    return [(p.name, p.version) for p in pkgs]
