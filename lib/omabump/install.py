"""omabump-install: install the newest release of one app. Meant to run in
a visible terminal: makepkg and pacman talk to you, sudo may ask for the
password, and pacman always asks before it installs.

    omabump-install [--prepare] [--switch | --build] <pkg>

Every route runs install knowledge someone else maintains:

  repo        Update: the package Omarchy's repo [omarchy] publishes, signed
              with Omarchy's key: downloaded, its sha256, signature, name
              and version checked, installed with pacman -U (route_repo).
              Build now (--build), for a release the vendor has and the repo
              not yet, on an entry with "build": true while the buildAhead
              setting is on: Omarchy's recipe at the omarchy-pkgs commit
              pins.json names, moved to the vendor's newest release by
              omarchy-pkgs' bin/sync-upstream, built with makepkg
              (route_build).
  vendor-pkg  The Arch package the vendor publishes, at the version the
              app's feed names, its published checksum checked
              (route_vendor).
  mise        mise install <tool>@<version>, the version mise outdated finds
              under the configured request (route_mise).
  self        Omabump itself: its clone fast-forwarded to the release tag
              once you have read the log and answered y (route_self).

An app installed as a copy that updates itself (apps.json "appImage" or
"npmPackage") is refused: it updates itself.

--switch replaces an app installed under another package name with <pkg> at
the same or a newer full version; Update needs a strictly newer one. pacman
asks before it removes the old package, and the scripts the new one runs are
printed first (switch). An Update whose route has nothing newer than what
is installed succeeds when the app has reached the version the panel showed
(something else updated it since the last check) and fails when the route
is behind that version (installed_now.InstalledNow.nothing_newer).

--prepare goes as far as it can without root and without installing: on the
repo route it reads the repo's database and stops before the download; on
the vendor route it downloads and checks the package and stops before sudo;
with --build it fetches, syncs and prepares the recipe (the sync tool, the
recipe's hook and makepkg reading the PKGBUILD run) and stops before makepkg
builds; on Omabump's own row it fetches the release tag and stops before
asking. sudo is never called: the commands are printed instead, and where a
run would end without installing, what it would decide.

A run is a Run: the request (Request), the app's entry and label, what is
installed, and what the routes share: io (output.Output: what the run says
and how it ends), now (installed_now.InstalledNow: what is installed at the
moment, against what the panel showed) and sudo (Sudo: the credential sudo
may have cached). What a run holds that must not outlive it is a with
block where it is taken: the staged copy (staging.StagedCopy), the build
and download files (pkgcache.Leftovers), the omarchy-pkgs clone, its lock
and the recipe's keyring (route_build), Omabump's own merge (route_self),
and sudo's credential (around the whole run, in main). Every command run as
root is privileged's.

Every module the run uses is imported here, before anything is installed:
the self route replaces the plugin's files under the running process.
"""

import dataclasses
import fcntl
import os
import signal
import stat
import sys
import traceback

from . import privileged, procs, rollback, route_build, route_mise, route_repo, route_self, route_vendor, staging
from .apps import MISE, OWN, REPO, SELF_APP, VENDOR, apps_table, route
from .env import PLUGIN_ID, Env
from .feeds import Net
from .installed_now import AskedNow, InstalledNow
from .mise import Mise
from .output import AlreadyInstalled, Output, Stop, one_line
from .pkgs import Clone
from .repo import Repo
from .rules import update_blocked
from .settings import load_pins, load_quiet
from .text import SELF_PKG, app_id_ok

USAGE = "usage: omabump-install [--prepare] [--switch | --build | --rollback | --all] <pkg>..."


@dataclasses.dataclass
class Request:
    """The command line: the package(s) asked for and the options."""
    pkg: str = ""
    pkgs: list = dataclasses.field(default_factory=list)
    prepare: bool = False
    switch: bool = False
    build: bool = False
    rollback: bool = False
    all: bool = False

    @property
    def action(self):
        """The button the run is for, as its messages name it."""
        if self.rollback:
            return "Rollback"
        if self.all:
            return "Update all"
        return "Build now" if self.build else "Update"


def parse_args(argv, io):
    """The Request argv makes; a usage error ends the run with 2."""
    req = Request()
    args = list(argv)
    while args and args[0].startswith("--"):
        a = args.pop(0)
        if a in ("--prepare", "--switch", "--build", "--rollback", "--all"):
            setattr(req, a[2:], True)
        else:
            io.err(USAGE)
            io.exit(2)
    if not args or any(x == "" for x in args):
        io.err(USAGE)
        io.exit(2)
    if not req.all and len(args) > 1:
        io.err(USAGE)
        io.exit(2)
    req.pkg = args[0]
    req.pkgs = list(args)
    return req


class Sudo:
    """The credential sudo may have cached for this terminal during the
    run: staging and pacman -U ask for your password once and leave it
    cached (a call that may do so sets cached first). forget drops it with
    sudo -k once the privileged steps are done, before anything else runs
    (makepkg reading the recipe again, the check after the install with its
    feeds);
    as a with block around the run, it drops it on the way out too."""

    def __init__(self):
        self.cached = False

    def forget(self):
        """sudo -k when a credential may be cached; cached stays set until
        it succeeded, so a sudo -k a signal cut short, or one that failed,
        is run again on the way out."""
        if not self.cached:
            return
        if privileged.forget() == 0:
            self.cached = False
        else:
            try:
                sys.stderr.write("omabump: warning: sudo -k failed; cached sudo credential may still be active\n")
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            procs.ending()
        self.forget()


# Each route's installer; Build now (route_build) is the repo route's too.
INSTALLERS = {OWN: route_self.install, REPO: route_repo.install, VENDOR: route_vendor.install,
              MISE: route_mise.install}


class Run:
    """One run of the installer: its facts, set in this order and read by
    all that follows (the request, the app's entry and label, what is
    installed), and what the routes share."""

    def __init__(self, env, pins):
        self.env, self.pins = env, pins
        self.io = Output()
        self.sudo = Sudo()
        self.req = Request()
        self.app = None
        self.pkg = self.label = self.staged_left = ""
        self.settings = None
        self.net = Net()
        self.repo = Repo(env)
        self.clone = Clone(env, pins)
        self.mise = None
        self.source = self.installed_name = self.installed = ""
        self.route = route("")
        self.now = None
        self.lock_fds = []

    # --- the setup -------------------------------------------------------------

    def find_app(self):
        """The app's entry: Omabump's own row, or the table's, found by its
        pkg, an installed name (z-code-bin finds ZCode), or else a mise
        entry's tool name. Only mise entries are found by a tool, and only
        when no entry installs that name: they run no sudo, and a tool may
        be a name a shipped repo entry installs."""
        pkg = self.req.pkg
        if pkg == SELF_PKG:
            app = SELF_APP
        else:
            table = apps_table(self.env.shipped_apps, self.env.user_apps, self.io.err)
            app = next((a for a in table if a.pkg == pkg), None)
            if app is None:
                app = next((a for a in table if pkg in (a.installed or ())), None)
            if app is None:
                app = next((a for a in table if route(a.source) is MISE and pkg in a.tools), None)
            if app is None:
                self.io.die(f"{pkg} is not in the app table")
        self.app = app
        self.pkg = app.pkg
        # The name becomes a lock file name and reaches pacman and git.
        if not app_id_ok(self.pkg):
            self.io.die(f"'{self.pkg}' is not a package name Omabump accepts")
        # A label may come from your apps.json: shown on one line,
        # terminal-safe.
        self.label = one_line(app.label)
        # The staged copies stopped runs left, one record per app: only a
        # run holding the app's lock reads or writes it.
        self.staged_left = f"{self.env.cache_dir}/staged-left/{self.pkg}"

    def _lock_names(self, names, label_by_pkg=None):
        """Takes exclusive non-blocking locks for names in sorted order so
        overlapping runs or mutual companions cannot deadlock."""
        d = f"{self.env.cache_dir}/locks"
        os.makedirs(d, exist_ok=True)
        self.lock_fds = []
        for name in sorted(set(names)):
            fd = os.open(f"{d}/{name}.lock", os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC, 0o666)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                for held in self.lock_fds:
                    os.close(held)
                self.lock_fds = []
                if label_by_pkg is not None:
                    who = label_by_pkg.get(name, name)
                    self.io.die(f"another update of {who} is already running")
                if name == self.pkg:
                    self.io.die(f"another update of {self.label} is already running")
                self.io.die(f"another update of {self.label} or its companion {name} is already running")
            self.lock_fds.append(fd)

    def take_lock(self):
        """One update per app (and its companions) at a time; locked in
        sorted order so mutual companions cannot deadlock."""
        self._lock_names({self.pkg, *self.app.companions})

    def setup(self, argv):
        """Everything a run does before its route, in this order: the root
        paths, the arguments and the app, the app's lock, the copies
        stopped runs left, what is installed, with each rule refusal asked
        once the run has got far enough for it."""
        msg = self.env.paths_load()
        if msg:
            self.io.err(msg)
            self.io.exit(1)
        self.req = parse_args(argv, self.io)
        self.io.prepare = self.req.prepare
        self.find_app()
        self.settings = load_quiet(self.env.shell_json, lambda line: None)
        self.cache_ok()
        self.take_lock()
        # A copy that updates itself is refused before the staged copies
        # go: one an earlier Update of its package left would then stay for
        # good, with no next Update to remove it, so each is named.
        why = self.refusal_copy()
        if why:
            for rdir, copies in staging.staged_left_groups(self):
                label = copies[0] if len(copies) == 1 else ", ".join(copies)
                bad = staging.staged_copy_unsafe(self, copies[0])
                if bad is not None:
                    self.io.err(f"omabump: a stopped Update of the {self.pkg} package recorded its staged copy in "
                                f"{label}, and no Update of {self.label} will remove it now; but {bad[0]} {bad[1]}, so "
                                "look at it before you remove anything there")
                else:
                    self.io.err(f"omabump: a stopped Update of the {self.pkg} package left its staged copy in {label}, "
                                f"and no Update of {self.label} will remove it now; remove it with: "
                                f"{staging.unstage_cmd(copies, rdir)}")
            self.io.refuse(why)
        # The copies stopped runs left go first, whatever the run does next.
        staging.clear_staged_left(self)
        blocked = update_blocked(self.app, False)
        if blocked:
            self.io.refuse(f"Update of {self.label} is off in Omabump: {one_line(blocked + chr(10))}")
        self.installed_facts()
        self.io.out(f"{self.label}: installed {self.installed or 'nothing'} ({self.installed_name or self.pkg}, "
                    f"{self.source})")
        why = self.refusal_route()
        if why:
            self.io.refuse(why)
        if self.req.switch:
            self.io.out(f"Switching from {self.installed_name} to {self.pkg} at the same or a newer version.")
        # PKGEXT without a compressor: the package is installed seconds
        # after the build, and zstd -22 on a 1.5 GB Electron app takes
        # minutes. pacman -U reads a plain .pkg.tar.
        c = self.env.cache_dir
        os.environ.update(PKGDEST=f"{c}/packages", SRCDEST=f"{c}/sources", BUILDDIR=f"{c}/build", PKGEXT=".pkg.tar")
        for key in ("PKGDEST", "SRCDEST", "BUILDDIR"):
            os.makedirs(os.environ[key], exist_ok=True)

    def cache_ok(self):
        """Makes the cache directory, and refuses when another account
        could change what is built or downloaded in it before root
        installs it: it must be yours, where no other account can put
        another (staging.own_dir), and is made 0700, so no other
        account can reach anything in it."""
        d = self.env.cache_dir
        try:
            os.makedirs(d, mode=0o700, exist_ok=True)
        except OSError:
            pass
        why, real = staging.own_dir(d, os.geteuid())
        if why is None:
            # real: the directory d leads to, through links no other
            # account can point elsewhere.
            try:
                if stat.S_IMODE(os.lstat(real).st_mode) & 0o077:
                    os.chmod(real, 0o700)
                mode = stat.S_IMODE(os.lstat(real).st_mode)
                if mode & 0o077:
                    why = f"is still mode {mode:o} after chmod 0700 (filesystem may ignore permissions)"
            except OSError as e:
                why = f"cannot be made 0700 ({e.strerror})"
        if why:
            self.io.refuse(f"Omabump's cache directory {d} {why}; another account could change what is built or "
                           "downloaded there before it is installed")

    def installed_facts(self):
        """What is installed for the app now: its source, the name it is
        installed under (a package, a mise tool, a self-updating copy's
        path) and the version, both "" when nothing is."""
        source = self.app.source
        self.route = route(source)
        ls = {}
        if self.route.installed == "mise":
            self.mise = Mise(self.env, self.net)
            self.mise.load(False, [])
            ls = self.mise.ls
        got = AskedNow(self.env, ls).of(self.app)
        self.source = source
        self.installed_name, self.installed = got if got is not None else ("", "")
        self.now = InstalledNow(self.env, self.io, self.pkg, source, self.installed_name, self.installed,
                                self.req.switch, self.req.action)

    # --- the rule refusals -----------------------------------------------------
    #
    # What Omabump's own rules refuse from the app's entry, the arguments and
    # what is installed, with no recipe, feed or package to read. The rules
    # that need those (a hold, nothing newer, no published checksum, a mise
    # request) are the routes', where that data is.

    def refusal_copy(self):
        """An app installed as a copy that updates itself: nothing here may
        stage, build or call sudo for it."""
        a = self.app
        if not (a.app_image or a.npm_package):
            return ""
        got = AskedNow(self.env, {}).of(a)
        if got is None or not got[0].startswith("~/"):
            return ""
        how = one_line(a.self_update_text(self.label))
        return f"{self.label} updates itself: {how} (it is installed as {got[0]}, which Omabump does not replace)"

    def refusal_route(self):
        """--switch on a row it does not work for, or with nothing to
        switch; --build on a row Build now may not build, beside --switch,
        or with the buildAhead setting off; a route with no Update (an
        indicator row); Omabump run from a local checkout."""
        req, pkg, label, r = self.req, self.pkg, self.label, self.route
        if req.rollback:
            if req.switch or req.build or req.all:
                return "--rollback does not go with --switch, --build or --all"
            if not r.packaged:
                return f"Rollback works for pacman packages only, not {label}"
            if not self.installed or not self.installed_name:
                return f"{label} is not installed; nothing to roll back"
            return ""
        if req.switch and not r.switch:
            return "--switch works for rows from Omarchy's repo and vendor rows only"
        if req.switch and req.build:
            return ("--switch and --build do not go together: Build now replaces a package installed under another "
                    "name itself, as Update does")
        if req.switch and (not self.installed_name or self.installed_name == pkg):
            return f"{label} is not installed under another name; nothing to switch"
        if req.build and not self.app.build_allowed:
            return (f"Build now is not available for {label}: Omabump does not build its recipe (its apps.json entry "
                    "has no \"build\": true). Update installs it once Omarchy's repo has it")
        if req.build and self.settings.build_ahead is not True:
            return (f"Build now is off. It builds {label} on this machine from Omarchy's own recipe, before Omarchy's "
                    "repo has the release: it takes minutes, runs Omarchy's build recipe as you, and the package is "
                    f"not signed by Omarchy. Turn it on with: omarchy bar set {PLUGIN_ID} buildAhead true --json (or "
                    "in the Omabump panel's settings)")
        if r.no_update:
            return r.no_update.format(label=label)
        if r.own and not self.env.self_git_managed():
            return f"Omabump runs from a local checkout ({self.env.plugin_dir}); update it with git"
        return ""

    # --- the route, and the end ------------------------------------------------

    def install_rollback(self):
        """Rolls back a packaged app (and any installed companions of newer
        version) to the newest signed cached archive strictly older than what
        is installed."""
        cache_dirs = self.env.pacman_cache_dirs()
        cache_index = rollback.scan_cache_dirs(cache_dirs, self.net.arch)
        comp_installed = []
        for comp in self.app.companions:
            if comp and comp != self.installed_name:
                line = self.now.package(comp)
                if line:
                    comp_installed.append((comp, line.split(" ", 1)[1]))
        found = rollback.find_rollback_set(self.installed_name, self.installed, comp_installed, cache_index)
        if found is None:
            self.io.refuse(f"No signed cached previous version of {self.label} ({self.installed_name}) in pacman's cache")
        target_ver, group = found
        items = [(name, inst_ver, target_ver, path, sig) for name, inst_ver, path, sig in group]
        return staging.install_rollback(self, items)

    def install(self):
        """The app's route (Build now with --build, Rollback with --rollback):
        the version it installed, or with --prepare where it stopped."""
        if self.req.rollback:
            return self.install_rollback()
        if self.req.build and self.route.build:
            return route_build.install(self)
        install = INSTALLERS.get(self.route)
        if install is None:
            self.io.die(f"unknown source '{self.source}'")
        return install(self)

    def _select_app(self, app, installed_name, installed):
        """Points this Run's per-app fields at app for single-route helpers."""
        self.app = app
        self.pkg = app.pkg
        self.label = one_line(app.label)
        self.staged_left = f"{self.env.cache_dir}/staged-left/{self.pkg}"
        self.source = app.source
        self.route = route(app.source)
        self.installed_name = installed_name
        self.installed = installed
        self.now = InstalledNow(self.env, self.io, self.pkg, self.source, installed_name, installed,
                                False, "Update")

    def run_all(self, argv):
        """Updates multiple non-quiet apps in one terminal: all same-name
        [omarchy] repo packages (plus companions) in a single staged pacman -U
        transaction, then any package-switching repo apps, vendor-pkg apps,
        and mise tools. Never builds unsigned recipes or updates Omabump itself."""
        msg = self.env.paths_load()
        if msg:
            self.io.err(msg)
            self.io.exit(1)
        self.req = parse_args(argv, self.io)
        if self.req.switch or self.req.build or self.req.rollback:
            self.io.refuse("--all does not go with --switch, --build or --rollback")
        self.io.prepare = self.req.prepare
        self.settings = load_quiet(self.env.shell_json, lambda line: None)
        table = apps_table(self.env.shipped_apps, self.env.user_apps, self.io.err)

        resolved = []
        seen = set()
        for raw_pkg in self.req.pkgs:
            if raw_pkg == SELF_PKG:
                self.io.refuse("Update all skips Omabump itself; update Omabump on its own row")
            app = next((a for a in table if a.pkg == raw_pkg), None)
            if app is None:
                app = next((a for a in table if raw_pkg in (a.installed or ())), None)
            if app is None:
                app = next((a for a in table if route(a.source) is MISE and raw_pkg in a.tools), None)
            if app is None:
                self.io.die(f"{raw_pkg} is not in the app table")
            if not app_id_ok(app.pkg):
                self.io.die(f"'{app.pkg}' is not a package name Omabump accepts")
            if app.pkg in seen:
                continue
            seen.add(app.pkg)
            resolved.append(app)

        self.cache_ok()
        lock_names = set()
        label_by_pkg = {}
        for app in resolved:
            lbl = one_line(app.label)
            lock_names.add(app.pkg)
            label_by_pkg[app.pkg] = lbl
            for comp in app.companions:
                lock_names.add(comp)
                label_by_pkg.setdefault(comp, lbl)
        self._lock_names(lock_names, label_by_pkg)

        c = self.env.cache_dir
        os.environ.update(PKGDEST=f"{c}/packages", SRCDEST=f"{c}/sources", BUILDDIR=f"{c}/build", PKGEXT=".pkg.tar")
        for key in ("PKGDEST", "SRCDEST", "BUILDDIR"):
            os.makedirs(os.environ[key], exist_ok=True)

        need_mise = any(route(a.source).installed == "mise" for a in resolved)
        ls = {}
        if need_mise:
            self.mise = Mise(self.env, self.net)
            self.mise.load(False, [])
            ls = self.mise.ls
        asked = AskedNow(self.env, ls)

        repo_batch = []
        repo_switch = []
        vendor_apps = []
        mise_apps = []
        for app in resolved:
            r = route(app.source)
            got = asked.of(app)
            inst_name, inst_ver = got if got is not None else ("", "")
            self._select_app(app, inst_name, inst_ver)
            if not inst_name or not inst_ver:
                self.io.out(f"Skipping {self.label}: not installed.")
                continue
            why = self.refusal_copy()
            if why:
                self.io.out(f"Skipping {self.label}: {why}")
                continue
            staging.clear_staged_left(self)
            blocked = update_blocked(app, False)
            if blocked:
                self.io.out(f"Skipping {self.label}: Update is off ({one_line(blocked + chr(10))})")
                continue
            if r.no_update:
                self.io.out(f"Skipping {self.label}: no Update route")
                continue
            if r is REPO:
                if inst_name != app.pkg:
                    repo_switch.append((app, inst_name, inst_ver))
                else:
                    repo_batch.append((app, inst_ver))
            elif r is VENDOR:
                vendor_apps.append((app, inst_name, inst_ver))
            elif r is MISE:
                mise_apps.append((app, inst_name, inst_ver))

        updated_restart = []
        updated_count = 0

        try:
            if repo_batch:
                first_app, first_ver = repo_batch[0]
                self._select_app(first_app, first_app.pkg, first_ver)
                try:
                    done = route_repo.install_batch(self, repo_batch)
                except AlreadyInstalled as e:
                    # Only raised for a single-package batch when something else
                    # installed it meanwhile; keep going for remaining routes.
                    self.io.out(f"{self.label} {e.have} is already installed; skipping.")
                    done = []
                updated_count += len(done)
                by_pkg = {a.pkg: one_line(a.label) for a, _ in repo_batch}
                for pkg_name, _ in done:
                    lbl = by_pkg.get(pkg_name)
                    if lbl and lbl not in updated_restart:
                        updated_restart.append(lbl)

            for app, inst_name, inst_ver in repo_switch + vendor_apps + mise_apps:
                if self.sudo.cached:
                    self.io.die(
                        "sudo -k did not clear the cached credential; stopping before the next route"
                    )
                self._select_app(app, inst_name, inst_ver)
                self.io.out(f"\n--- {self.label} ---")
                try:
                    ver = self.install()
                    updated_count += 1
                    if self.route.restart and self.label not in updated_restart:
                        updated_restart.append(self.label)
                    if not self.req.prepare:
                        self.io.out(f"Updated {self.label} to {ver}.")
                except AlreadyInstalled as e:
                    self.io.out(f"{self.label} {e.have} is already installed; skipping.")
                except Stop as e:
                    if self.req.prepare and e.code == 0:
                        # prepare_stop() called procs.ending(); restore signals
                        # so --prepare --all stays cancellable across routes.
                        procs.stop_on_signals()
                        continue
                    raise
        except BaseException:
            if updated_count > 0 and not self.req.prepare:
                self.sudo.forget()
                self.check_again()
                if updated_restart:
                    self.io.out(f"Restart {', '.join(updated_restart)} to use the new versions.")
            raise

        if self.req.prepare:
            self.io.prepare_stop("Prepared: stopping before installing.")
        if updated_count == 0:
            self.io.out("Everything is already up to date; nothing to do.")
        self.check_again()
        if updated_restart:
            self.io.out(f"Restart {', '.join(updated_restart)} to use the new versions.")

    def check_again(self):
        """A full check, so the panel's row shows what is installed now.
        --wait: a check already running may have read the version from
        before the install, so this one runs after it. Skipped if sudo -k
        failed so post-install checks never run with a cached credential."""
        if self.sudo.cached:
            self.io.err("omabump: warning: skipping post-install check because sudo -k did not clear the cached credential")
            return
        procs.fg([f"{self.env.plugin_dir}/bin/omabump-check", "--no-notify", "--wait"])

    def installed_new(self, version):
        """The run installed version: a check again, and what to do next."""
        self.io.prepare_stop()
        self.check_again()
        if not self.route.restart:
            return
        if self.installed:
            self.io.out(f"Restart {self.label} to use {version}.")
        else:
            self.io.out(f"{self.label} {version} is installed.")

    def already_installed(self, have):
        """Something else installed have: the version the panel showed
        (nothing_newer), or the one the route was installing
        (InstalledNow.guard). Says so and checks again, so the row clears,
        and the run succeeds."""
        msg = f"{self.label} {have} is already installed; nothing to do."
        self.io.prepare_stop(f"Would say: {msg}",
                             f"Would run: {self.env.plugin_dir}/bin/omabump-check --no-notify --wait (the panel's "
                             "refresh)")
        self.io.out(msg)
        self.check_again()


def _signal_under(exc):
    """The signal a run was ending on when exc was raised in its cleanup,
    or None."""
    while exc is not None:
        if isinstance(exc, procs.Signalled):
            return exc.signum
        exc = exc.__context__
    return None


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="surrogateescape", line_buffering=True)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    env = Env()
    # sudo may cache a credential in this run: pacman, pacman-conf, gpg and
    # bsdtar by their path, never PATH (env.tool_dir).
    env.tools_by_path = True
    pins = load_pins(env.shipped_pins, env.user_pins, lambda line: sys.stderr.write(line + "\n"))
    run = Run(env, pins)
    procs.stop_on_signals()
    rc, signum = 0, None
    try:
        # Every with block the run is in has cleaned up when the run gets
        # past this one, however it ended; sudo's credential goes last.
        try:
            with run.sudo:
                if "--all" in argv:
                    run.run_all(argv)
                    all_mode = True
                else:
                    all_mode = False
                    run.setup(argv)
                    version = run.install()
        except AlreadyInstalled as e:
            run.already_installed(e.have)
        else:
            if not all_mode:
                run.installed_new(version)
    except Stop as e:
        rc = e.code
    except procs.Signalled as e:
        # The process dies of the signal, as bash does once its EXIT trap
        # has run: the caller sees the command killed by it.
        signum = e.signum
    except Exception as e:
        rc = 1
        # A cleanup that failed while the run was ending on a signal (the
        # terminal gone, say) still ends it by that signal.
        signum = _signal_under(e)
        try:
            traceback.print_exc()
        except OSError:
            pass
    if signum is not None:
        procs.die_of(signum)
    return rc
