"""Update from Omarchy's repo [omarchy]: the package omarchy update would
install from it, now.

The repo's database is read again here, never taken from status.json, and
it is not signed (pacman.conf has DatabaseOptional), so it only names the
file and its sha256: every claim is checked on the file itself. curl
fetches the package and its .sig over HTTPS into the packages cache; its
sha256 must be the database's; gpg must find a good signature on it by a
key pacman's keyring trusts (repo_fetch, through
signature.package_signature, not pacman-key --verify, which lets an
untrusted key's signature pass); pacman -Qp must name the package at the
database's full version, newer than what is installed now. Only then does
the file go to the staging, where the copy root made is what the signature
is checked on once more: the sha256 came from the unsigned database, so the
copy pacman opens must itself be the signed file. pacman -U on a local file
would not check the signature itself: pacman.conf's LocalFileSigLevel is
Optional. No code from omarchy-pkgs runs, and its clone is not touched.

Update is Update all's selection (_select) for one app: the package and its
installed companions that the repo has newer. All go in with one pacman -U.
Update ends at the first that fails; Update all leaves out the apps that
need it.

Each package installed so is recorded for Rollback (rollback.py): its
version, file name and sha256. install_rollback goes back to an older one
through the same staging, from pacman's own cache or downloaded again.
"""

import dataclasses
import os

from . import pkgcache, procs, repo_fetch, rollback, staging, state
from .installed_now import QueryError
from .output import AlreadyInstalled, Declined, Stop
from .tools import repo_missing, require_tools
from .rules import switch_target_ok
from .vercmp import newer

HINT = ("if pacman stopped on a dependency, run omarchy update: it updates the rest of the system with Omarchy's "
        "repo")


def install(run):
    """A repo row's Update: refuses when this machine has no such repo or
    the repo no such package, and ends as nothing_newer does when the repo
    has nothing newer than what is installed, companions included. With
    --switch it installs the repo's package over one installed under
    another name, at the same or a newer version, the conflict read from
    the verified package. Returns the full version of the row's package,
    which stays as it is when only a companion was behind (an earlier
    partial split-package transaction can leave one)."""
    _load(run, f"there is no package to install {run.label} from")
    repo = run.repo
    found = repo.lookup(run.pkg)
    if found is None:
        run.io.refuse(f"Omarchy's repo has no {run.pkg} package")
    version = found[0]
    run.io.out(f"Omarchy's repo ({repo.server}) has {run.pkg} {version}")
    if run.req.switch and run.installed and not switch_target_ok(run.installed, version):
        run.io.refuse(f"{version} is older than the installed {run.installed_name} {run.installed}; nothing to do")
    wanted, why = _select(run, run.app, staging.row_package(run, "", version))
    if why:
        run.io.refuse(why)
    for p in (w.package for w in wanted):
        if p.companion:
            run.io.out(f"Companion {p.name}: installed {p.installed}, Omarchy's repo has {p.version} (updating "
                       "together)")
    if not wanted:
        # The vendor ahead of the repo, which usually catches up soon; or a
        # repo version the last check saw that the repo no longer has.
        if run.now.panel_newest()[1] == "repo":
            said, hint = "the repo had at the last check", ""
        else:
            said, hint = "the vendor's feed shows", "It usually follows within the hour."
            if run.app.build_allowed:
                hint += " Build now (b in the panel) builds it from Omarchy's recipe meanwhile."
        run.now.nothing_newer(run.installed, f"Omarchy's repo has {version}", said, hint)
    alone = not any(w.package.row for w in wanted)
    if alone:
        run.io.out(f"{run.pkg} {run.installed} is already current; updating pending companion(s).")
    _remember(run, _install(run, wanted, hint=HINT))
    return run.installed if alone else version


def _load(run, so):
    """Reads the repo's database, or ends the run; so: what follows from
    this machine having no such repo."""
    require_tools(run, repo_missing(), "Update from Omarchy's repo")
    run.io.out("Reading Omarchy's repo database...")
    if not run.repo.load(run.net, run.net.arch):
        if run.repo.state == "none":
            run.io.refuse(f"{run.repo.error}, so {so}")
        run.io.die(run.repo.error)


def companions(run, app, *own):
    """(name, version installed now) of each companion app declares, ""
    for one that is not installed; own: the names that are the app's."""
    return [(c, (run.now.package(c) or "").partition(" ")[2]) for c in dict.fromkeys(app.companions)
            if c and c not in own]


def _select(run, app, own, taken=()):
    """What the repo has to install for app and its installed companions:
    (repo_fetch.Wanted of each, ""), those already current left out, or
    ([], why) when one of them cannot be had, for they are split packages
    of one build and go together. own is the app's own package as the plan
    takes it, its version and file still to come. taken: (file name,
    package) pairs other apps have."""
    files = dict(taken)
    out = []
    for p in (own, *(staging.Package("", name, "", installed=have, companion=True)
                     for name, have in companions(run, app, own.name, own.replaces) if have)):
        found = run.repo.lookup(p.name)
        if found is None:
            return [], f"Omarchy's repo has no {p.name} package" + (f", which updates with {app.pkg}" if p.companion
                                                                    else "")
        version, file, sha = found
        if files.setdefault(file, p.name) != p.name:
            return [], f"Omarchy's repo lists the same file {file} for more than one package"
        if p.installed and p.change != staging.SWITCH and not newer(version, p.installed):
            continue
        out.append(repo_fetch.on_server(run, dataclasses.replace(p, version=version), run.repo.server, file, sha))
    return out, ""


def _install(run, wanted, keep=(), hint=""):
    """Gets the packages wanted and installs them, all or none, in one
    pacman -U (staging.stage_and_install, which has keep and hint). With
    --prepare and something to download it says each step and stops before
    the download; with nothing to, the staging says the rest, from the files
    themselves. Returns the packages installed."""
    wanted = repo_fetch.announce(run, wanted)
    downloads = [w for w in wanted if w.url]
    if run.req.prepare and downloads:
        repo_fetch.would_install(run, wanted)
        run.io.prepare_stop("Prepared: stopping before the download.")
    with pkgcache.Leftovers(run.io, run.env.cache_dir) as files:
        if not downloads:
            # Nothing of this run's in the cache to speak of.
            files.done()
        for w in downloads:
            # The first one bad and removed, nothing of the run's stays.
            repo_fetch.fetch(run, w, files.done if w is downloads[0] else None)
        plan = [w.package for w in wanted]
        staging.stage_and_install(run, [*plan, *keep], tuple(f for w in downloads for f in w.files), hint=hint)
        files.done()
    return plan


def _remember(run, installed):
    """Records each package installed (staging.Package), now that pacman has
    it, for a later Rollback. A record that cannot be written costs only
    that."""
    for p in installed:
        path = rollback.record_file(run.env.state_dir, p.name)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            doc = rollback.record_with(rollback.record_read(run.env.state_dir, p.name, run.net.arch),
                                       rollback.Entry(p.version, p.file_name, p.digest))
            saved = state.save_json(doc, path, run.env.state_dir)
        except OSError:
            saved = False
        if not saved:
            run.io.err(f"omabump: warning: could not record {p.line} in {path}; a later Rollback may not find it")


# --- Rollback ---------------------------------------------------------------------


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
            r = run.net.fetch(["-sSIL", "-o", "/dev/null", "-w", "%{http_code}", repo_fetch.file_url(server, it.file)])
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
    older. keep: the companions left as they are, as (name, version), ""
    for one not installed (staging.kept).
    Returns version."""
    require_tools(run, repo_missing(), "Rollback")
    run.io.out(f"Rolling back {run.label} from {run.installed} to {version}.")
    missing = [it for it in items if not it.path]
    server = _rollback_server(run, missing) if missing else ""
    wanted = []
    for it in items:
        p = staging.Package(it.path, it.name, version, sig=it.sig, installed=it.installed, change=staging.DOWNGRADE,
                            companion=it is not items[0])
        wanted.append(repo_fetch.Wanted(p) if it.path else
                      repo_fetch.on_server(run, p, server, it.file, it.sha256, repo_fetch.ROLLBACK_RECORD))
    plan = _install(run, wanted, [staging.kept(name, ver) for name, ver in keep])
    run.io.prepare_stop("Prepared: stopping before sudo.")
    for p in plan:
        run.io.out(f"Rolled back {p.name} to {p.version}.")
    return version


# --- Update all -------------------------------------------------------------------


class _Batch:
    """The packages Update all installs from the repo in one pacman -U, and
    which app needs which: an app and its installed companions are split
    packages of one build, so when one cannot be had, all of them stay."""

    def __init__(self, specs, outcome):
        self.outcome = outcome
        # {package name: repo_fetch.Wanted}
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
    for app, have in specs:
        try:
            wanted, why = _select(run, app, staging.Package("", app.pkg, "", installed=have),
                                  [(w.package.file_name, name) for name, w in batch.packages.items()])
        except QueryError as e:
            wanted, why = [], str(e)
        if why:
            run.io.err(f"omabump: {why}; not updating {app.label}")
            batch.outcome[app.pkg] = "failed"
        elif not wanted:
            run.io.out(f"{app.label} {have} is already current; skipping.")
            batch.outcome[app.pkg] = "current"
        if not wanted:
            del batch.needs[app.pkg]
            continue
        for w in wanted:
            p = w.package
            batch.needs[app.pkg].add(p.name)
            if p.name not in batch.packages:
                label = f"Companion {p.name}" if p.companion else app.label
                run.io.out(f"{label}: {p.installed or 'nothing'} -> {p.version} ({run.repo.server})")
            # A companion that is a row of this run too is that row's own.
            if p.name not in batch.packages or not p.companion:
                batch.packages[p.name] = w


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
    _load(run, "there are no packages to update from Omarchy's repo")
    batch = _Batch(specs, outcome)
    _batch_select(run, specs, batch)
    if not batch.packages:
        return []

    wanted = repo_fetch.announce(run, list(batch.packages.values()))
    if run.req.prepare:
        repo_fetch.would_install(run, wanted)
        for n in batch.needs:
            outcome.setdefault(n, "current")
        return [(w.package.name, w.package.version) for w in wanted]

    labels = {app.pkg: app.label for app, _ in specs}

    def already(name, have):
        procs.go_on()
        run.io.out(f"{labels.get(name, name)} {have} is already installed; skipping.")
        batch.current(name)
        for pkg_name, names in batch.needs.items():
            if not names:
                outcome.setdefault(pkg_name, "current")

    with pkgcache.Leftovers(run.io, run.env.cache_dir) as files:
        for w in wanted:
            p = w.package
            if p.name not in batch.packages:
                continue
            # The checks before sudo too, here, where one that fails leaves
            # out its own package alone; stage_and_install asks them again.
            try:
                repo_fetch.fetch(run, w)
                staging.check_package(run, p)
            except AlreadyInstalled as e:
                pkgcache.rm_f(*w.files)
                already(p.name, e.have)
            except Declined:
                raise
            except Stop as e:
                if e.cancelled:
                    raise
                procs.go_on()
                batch.drop(p.name)
        chosen = [w for w in wanted if w.package.name in batch.packages]
        plan = [w.package for w in chosen]
        left = [w.package.file_name for w in wanted if w not in chosen and os.path.isfile(w.package.file)]
        if plan:
            try:
                staging.stage_and_install(run, plan, tuple(f for w in chosen for f in w.files), hint=HINT)
            except AlreadyInstalled as e:
                # Only for a single package: installed while sudo asked.
                already(plan[0].name, e.have)
                plan = []
        files.done()
    if left:
        run.io.err(f"omabump: the downloads not installed stay in {run.env.cache_dir}/packages for a retry: "
                   f"{', '.join(left)}")
    for pkg_name in batch.needs:
        outcome.setdefault(pkg_name, "updated")
    _remember(run, plan)
    return [(p.name, p.version) for p in plan]
