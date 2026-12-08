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
printed first. An Update whose route has nothing newer than what is
installed succeeds when the app has reached the version the panel showed
(something else updated it since the last check) and fails when the route is
behind that version (nothing_newer).

--prepare goes as far as it can without root and without installing: on the
repo route it reads the repo's database and stops before the download; on
the vendor route it downloads and checks the package and stops before sudo;
with --build it fetches, syncs and prepares the recipe (the sync tool, the
recipe's hook and makepkg reading the PKGBUILD run) and stops before makepkg
builds; on the self row it fetches the release tag and stops before asking.
sudo is never called: the commands are printed instead, and where a run
would end without installing, what it would decide.

The run's facts live on Run, set in this order and read by all that follows:
the arguments, the app's entry and label, what is installed. Every command
run as root is privileged's; staging the package pacman installs is
staging's. Every module the run uses is imported here, before anything is
installed: the self route replaces the plugin's files under the running
process.
"""

import fcntl
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback

from . import jqlike, privileged, procs, staging, state
from .apps import SELF_APP, app_label, apps_table, build_allowed, route, self_update_text, string_versions
from .env import PLUGIN_ID, Env
from .feeds import Net
from .installed import Installed
from .mise import Mise
from .pkgs import Clone
from .repo import Repo
from .rules import row_newer, update_blocked
from .settings import load_pins, load_quiet
from .signature import keyring_drop
from .text import SELF_PKG, app_id_ok, term_safe, term_safe_bytes
from .vercmp import newer

USAGE = "usage: omabump-install [--prepare] [--switch | --build] <pkg>"


class Stop(BaseException):
    """Ends the run with an exit status, as bash's exit does."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def one_line(text):
    """Text from a file of yours shown on one line: terminal-safe, tabs
    and line breaks as blanks, no blank at the end."""
    return term_safe(text).replace("\t", " ").replace("\n", " ").rstrip(" ")


def first_line(text):
    return text.split("\n", 1)[0]


class Run:
    """One run of the installer."""

    def __init__(self, env, pins):
        self.env = env
        self.pins = pins
        self.prepare = self.switch = self.build = False
        self.action = "Update"
        self.pkg = self.label = self.staged_left = ""
        self.app = {}
        self.source = self.installed_name = self.installed = ""
        self.target_version = self.shown = ""
        self.repo_version = ""
        self.pacman_hint = ""
        self.settings = None
        self.net = Net()
        self.repo = Repo()
        self.clone = Clone(env, pins)
        self.mise = None
        self.lock_fd = None
        # What on_exit reads: a build or download whose files stay when the
        # run ends (started), the clone to put back (restore_clone), the
        # self route's commit to roll back to (self_before), the staged
        # copy (from the sudo mkdir that makes its directory) and whether
        # sudo is making it or pacman reading it, the recipe's keyring,
        # and whether sudo may hold a credential this run cached.
        self.started = self.restore_clone = False
        self.self_before = ""
        self.staged_copy = ""
        self.staging_running = self.pacman_running = False
        self.build_keyring = ""
        self.sudo_used = False

    # --- what the run says ---------------------------------------------------

    # A line the terminal can no longer take (EIO once it has hung up) is
    # lost, as bash's echo loses it, and the run goes on: on its way out it
    # still has records to write and copies to remove.
    def out(self, *lines):
        for line in lines:
            try:
                sys.stdout.write(line + "\n")
            except OSError:
                pass

    def err(self, line):
        try:
            sys.stderr.write(line + "\n")
        except OSError:
            pass

    def write_raw(self, data):
        """Bytes to stdout as they are (made terminal-safe by the caller)."""
        try:
            sys.stdout.flush()
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        except OSError:
            pass

    def exit(self, code):
        raise Stop(code)

    def die(self, msg):
        self.err(f"omabump: {msg}")
        raise Stop(1)

    def prepare_stop(self, *lines):
        """Where --prepare stops: prints what the run would do or say from
        here and ends with 0. A real run goes on past it."""
        if not self.prepare:
            return
        self.out(*lines)
        raise Stop(0)

    def refuse(self, msg):
        """Ends a run that cannot install, or with --prepare says what it
        would refuse."""
        self.prepare_stop(f"Would refuse: {msg}")
        self.die(msg)

    # --- the setup -------------------------------------------------------------

    def args(self, argv):
        args = list(argv)
        while args and args[0].startswith("--"):
            a = args.pop(0)
            if a == "--prepare":
                self.prepare = True
            elif a == "--switch":
                self.switch = True
            elif a == "--build":
                self.build = True
                self.action = "Build now"
            else:
                self.err(USAGE)
                raise Stop(2)
        if not args or args[0] == "":
            self.err(USAGE)
            raise Stop(2)
        self.pkg = args[0]

    def find_app(self):
        """The app's entry: Omabump's own row, or the table's, found by its
        pkg, or an installed or tool name (z-code-bin finds ZCode)."""
        if self.pkg == SELF_PKG:
            app = dict(SELF_APP)
        else:
            table = apps_table(self.env.shipped_apps, self.env.user_apps, self.err)
            app = next((a for a in table if a.get("pkg") == self.pkg), None)
            if app is None:
                app = next((a for a in table if self.pkg in _other_names(a)), None)
            if app is None:
                self.die(f"{self.pkg} is not in the app table")
        self.app = app
        self.pkg = app.get("pkg")
        # The name becomes a lock file name and reaches pacman and git.
        if not app_id_ok(self.pkg):
            self.die(f"'{self.pkg}' is not a package name Omabump accepts")
        # A label may come from your apps.json: shown on one line,
        # terminal-safe.
        self.label = one_line(app_label(app) + "\n")
        # The staged copies stopped runs left, one record per app: only a
        # run holding the app's lock reads or writes it.
        self.staged_left = f"{self.env.cache_dir}/staged-left/{self.pkg}"

    def take_lock(self):
        """One update per app at a time."""
        d = f"{self.env.cache_dir}/locks"
        os.makedirs(d, exist_ok=True)
        self.lock_fd = os.open(f"{d}/{self.pkg}.lock", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o666)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.die(f"another update of {self.label} is already running")

    def setup(self, argv):
        """Everything a run does before its route, in this order: the root
        paths, the arguments and the app, the app's lock, the copies
        stopped runs left, what is installed, with each rule refusal asked
        once the run has got far enough for it."""
        msg = self.env.paths_load()
        if msg:
            self.err(msg)
            raise Stop(1)
        self.args(argv)
        self.find_app()
        self.settings = load_quiet(self.env.shell_json, lambda line: None)
        self.take_lock()
        # A copy that updates itself is refused before the staged copies
        # go: one an earlier Update of its package left would then stay for
        # good, with no next Update to remove it, so each is named.
        why = self.refusal_copy()
        if why:
            for copy in staging.staged_left_copies(self):
                bad = staging.staged_copy_unsafe(self, copy)
                if bad is not None:
                    self.err(f"omabump: a stopped Update of the {self.pkg} package recorded its staged copy in {copy}, "
                             f"and no Update of {self.label} will remove it now; but {bad[0]} {bad[1]}, so look at it "
                             "before you remove anything there")
                else:
                    self.err(f"omabump: a stopped Update of the {self.pkg} package left its staged copy in {copy}, and "
                             f"no Update of {self.label} will remove it now; remove it with: "
                             f"{staging.unstage_cmd(copy)}")
            self.refuse(why)
        # The copies stopped runs left go first, whatever the run does next.
        staging.clear_staged_left(self)
        blocked = update_blocked(self.app, False)
        if blocked:
            self.refuse(f"Update of {self.label} is off in Omabump: {one_line(blocked + chr(10))}")
        self.installed_facts()
        self.out(f"{self.label}: installed {self.installed or 'nothing'} ({self.installed_name or self.pkg}, "
                 f"{self.source})")
        why = self.refusal_route()
        if why:
            self.refuse(why)
        if self.switch:
            self.out(f"Switching from {self.installed_name} to {self.pkg} at the same or a newer version.")
        # PKGEXT without a compressor: the package is installed seconds
        # after the build, and zstd -22 on a 1.5 GB Electron app takes
        # minutes. pacman -U reads a plain .pkg.tar.
        c = self.env.cache_dir
        os.environ.update(PKGDEST=f"{c}/packages", SRCDEST=f"{c}/sources", BUILDDIR=f"{c}/build", PKGEXT=".pkg.tar")
        for key in ("PKGDEST", "SRCDEST", "BUILDDIR"):
            os.makedirs(os.environ[key], exist_ok=True)

    def installed_facts(self):
        """What is installed for the app now: its source, the name it is
        installed under (a package, a mise tool, a self-updating copy's
        path) and the version, both "" when nothing is."""
        source = self.app.get("source")
        source = source if isinstance(source, str) else ""
        ls = {}
        if source == "mise":
            self.mise = Mise(self.env, self.net)
            self.mise.load(False, [])
            ls = self.mise.ls
        got = AskedNow(self.env, ls).of(self.app)
        self.source = source
        self.installed_name, self.installed = got if got is not None else ("", "")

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
        if not (jqlike.truthy(a.get("appImage")) or jqlike.truthy(a.get("npmPackage"))):
            return ""
        got = AskedNow(self.env, {}).of(a)
        if got is None or not got[0].startswith("~/"):
            return ""
        how = one_line(self_update_text(a, self.label) + "\n")
        return f"{self.label} updates itself: {how} (it is installed as {got[0]}, which Omabump does not replace)"

    def refusal_route(self):
        """--switch on a row it does not work for, or with nothing to
        switch; --build on a row Build now may not build, beside --switch,
        or with the buildAhead setting off; an indicator row; Omabump run
        from a local checkout."""
        pkg, label, source = self.pkg, self.label, self.source
        if self.switch and not route(source, "switch", "yes"):
            return "--switch works for rows from Omarchy's repo and vendor rows only"
        if self.switch and self.build:
            return ("--switch and --build do not go together: Build now replaces a package installed under another "
                    "name itself, as Update does")
        if self.switch and (not self.installed_name or self.installed_name == pkg):
            return f"{label} is not installed under another name; nothing to switch"
        if self.build and not build_allowed(self.app):
            return (f"Build now is not available for {label}: Omabump does not build its recipe (its apps.json entry "
                    "has no \"build\": true). Update installs it once Omarchy's repo has it")
        if self.build and self.settings.build_ahead != "true":
            return (f"Build now is off. It builds {label} on this machine from Omarchy's own recipe, before Omarchy's "
                    "repo has the release: it takes minutes, runs Omarchy's build recipe as you, and the package is "
                    f"not signed by Omarchy. Turn it on with: omarchy bar set {PLUGIN_ID} buildAhead true --json (or "
                    "in the Omabump panel's settings)")
        if source == "indicator":
            return (f"{label} has no Update here: omarchy update updates it when pacman or the AUR has its package, "
                    "else update it the way you installed it")
        if source == "self" and not self.env.self_git_managed():
            return f"Omabump runs from a local checkout ({self.env.plugin_dir}); update it with git"
        return ""

    # --- what is installed, and what the panel showed ---------------------------

    def installed_package(self, *names):
        """"<name> <full version>" of the first of names pacman has
        installed, asked now; None when none is. Only exact names count."""
        for name in names:
            if not name:
                continue
            r = procs.run(["pacman", "-Q", "--", name], capture_err=False)
            if r.rc != 0:
                continue
            line = jqlike.subst(r.text)
            if line.split(" ", 1)[0] == name:
                return line
        return None

    def replaces_other(self):
        """The install replaces a package installed under another name:
        --switch, or an Update the check offered as one."""
        return self.installed_name != "" and self.installed_name != self.pkg

    def installed_now(self):
        """The full version installed now under the installed name, else
        the one the run started with."""
        now = self.installed_package(self.installed_name)
        return now.split(" ", 1)[1] if now else self.installed

    def guard_version(self, full):
        """Why the full version cannot be installed over what pacman has
        now (Update needs it newer, --switch at least as new), or None. A
        run that replaces a package installed under another name reads both
        names: something else may have put the package in meanwhile."""
        now = self.installed_package(self.installed_name)
        if now:
            have = now.split(" ", 1)[1]
            if self.switch and newer(have, full):
                return f"{full} is older than the installed {now}"
            if not self.switch and not newer(full, have):
                return f"{full} is not newer than the installed {now}"
        if self.replaces_other():
            other = self.installed_package(self.pkg)
            if other and not newer(full, other.split(" ", 1)[1]):
                return f"{self.pkg} is installed now, at {other.split(' ', 1)[1]}, which {full} is not newer than"
        return None

    def guard_again(self, full, after, staged=None):
        """guard_version once the package is in hand: ends the run when what
        is installed has moved, removing the staged copy first. Installed
        meanwhile at what the panel showed: nothing is left to do."""
        got = self.guard_version(full)
        if got is None:
            return
        if staged:
            staging.unstage(self, staged)
        have = self.installed_now()
        if not self.switch and self.panel_reached(have):
            self.already_installed(have)
        self.die(f"{got}; {after}")

    def panel_row(self, field):
        """The field of this app's row in the last check's status.json, on
        one line; true or false for a flag; "" when there is none."""
        doc = state.status_load(self.env.status_file)
        if doc is None:
            return ""
        v = state.status_row(doc, self.pkg).get(field)
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif not isinstance(v, str):
            return ""
        return term_safe(first_line(v))

    def panel_reached(self, have):
        """True when the version installed now has reached the one the
        panel shows for this app (the row's latest from the last check), or
        the panel shows none; sets shown to it. mise rows compare as
        strings: they have reached it at the same version, at one that
        moved since the check, or when the row offered no update."""
        self.shown = self.panel_row("latest")
        if not self.shown:
            return True
        frm = "repo" if self.panel_row("versionFrom") == "repo" else "feed"
        if string_versions(self.source):
            return (have == self.shown or have != self.panel_row("installed")
                    or self.panel_row("updateAvailable") != "true")
        return not row_newer(self.shown, have, frm)

    def already_installed(self, have):
        """Ends an Update that has nothing left to install: says so,
        refreshes the panel so the row clears, and exits 0."""
        msg = f"{self.label} {have} is already installed; nothing to do."
        self.prepare_stop(f"Would say: {msg}",
                          f"Would run: {self.env.plugin_dir}/bin/omabump-check --no-notify --wait (the panel's refresh)")
        self.sudo_forget()
        self.out(msg)
        # The check reads the omarchy-pkgs clone: under this run's lock it
        # would find it busy.
        if self.restore_clone:
            self.pkgs_restore()
            self.restore_clone = False
        self.clone.drop_lock()
        self.refresh_panel()
        raise Stop(0)

    def nothing_newer(self, have, what, said, hint=""):
        """The route reaches nothing newer than have, yet Update was
        pressed: the panel showed a newer one. When what is installed has
        reached it, nothing is left to do; else the route is behind the
        panel, and the run fails saying so."""
        if self.panel_reached(have):
            self.already_installed(have)
        self.refuse(f"{what}, not the {self.shown} {said}; {self.action} cannot install it yet." +
                    (f" {hint}" if hint else ""))

    # --- a switch ----------------------------------------------------------------

    def switch_conflicts(self, src, srcinfo=None):
        """0 when one of the two packages declares a conflict with the other
        (by name or by something the other provides), 1 when neither does
        (pacman would keep both), 2 when pacman or makepkg cannot say. src
        is the new package file, or with srcinfo (makepkg --printsrcinfo of
        the recipe, None when it failed) the recipe directory."""
        if os.path.isfile(src):
            r = procs.run(["pacman", "-Qip", "--", src], env=procs.base_env(drop=("COLUMNS",)), pass_err=True)
            if r.rc != 0:
                return 2
            new_c, new_p = qi_names("Conflicts With", r.text), qi_names("Provides", r.text)
        else:
            if srcinfo is None:
                return 2
            arch = self.net.arch
            arch_re = re.escape(arch) if re.fullmatch(r"[a-z0-9_]+", arch) else "[a-z0-9_]*"
            new_c = srcinfo_values(srcinfo, f"conflicts(_{arch_re})?")
            new_p = srcinfo_values(srcinfo, f"provides(_{arch_re})?")
        r = procs.run(["pacman", "-Qi", "--", self.installed_name], env=procs.base_env(drop=("COLUMNS",)),
                      pass_err=True)
        if r.rc != 0:
            return 2
        old_c, old_p = qi_names("Conflicts With", r.text), qi_names("Provides", r.text)
        if set([self.installed_name] + old_p) & set(new_c):
            return 0
        if set([self.pkg] + new_p) & set(old_c):
            return 0
        return 1

    def require_conflict(self, src, srcinfo=None):
        rc = self.switch_conflicts(src, srcinfo)
        if rc == 2:
            self.die(f"cannot read the conflicts {self.pkg} or {self.installed_name} declares; not switching")
        if rc == 1:
            self.refuse(f"neither {self.pkg} nor {self.installed_name} declares a conflict with the other, so pacman "
                        "would keep both; not switching")

    def show_switch(self, script, recipe_dir=None, srcinfo=None):
        """Before pacman replaces a differently named package: what the new
        package's install script and the old one's remove script will run,
        and where the app keeps its data. script is the package file or,
        before a build, the recipe's install file ("" for none), with the
        recipe directory and its srcinfo."""
        if not self.replaces_other():
            return
        pkg, old_name = self.pkg, self.installed_name
        self.out("")
        self.require_conflict(recipe_dir or script, srcinfo)
        self.out(f"pacman will ask to remove {old_name} for {pkg} (declared conflict); answer y to switch.")
        if script.endswith(".pkg.tar") or ".pkg.tar." in script:
            listed = procs.run(["bsdtar", "-tf", script, ".INSTALL"], capture_err=False)
            if listed.rc == 0:
                self.out(f"--- {pkg} install script (.INSTALL), run as root:")
                body = procs.run(["bsdtar", "-xOf", script, ".INSTALL"], pass_err=True)
                self.write_raw(term_safe_bytes(body.out))
                self.out("---")
            else:
                self.out(f"{pkg} has no install script.")
        elif script and os.path.isfile(script):
            self.out(f"--- {pkg} install script ({script.rsplit('/', 1)[-1]} in the recipe), run as root:")
            self.write_raw(term_safe_bytes(read_bytes(script)))
            self.out("---")
        else:
            self.out(f"{pkg}'s recipe has no install script.")
        self.env.pacman_paths()
        old = f"{self.env.pacman_local_dir}/{old_name}-{self.installed}/install"
        if os.path.isfile(old):
            self.out(f"--- {old_name}'s install script, its remove hooks run as root:")
            self.write_raw(term_safe_bytes(read_bytes(old)))
            self.out("---")
        else:
            self.out(f"{old_name} has no install script.")
        config = self.app.get("configDir")
        config = jqlike.subst(jqlike.raw(config)) if jqlike.truthy(config) else ""
        if config:
            self.out(f"{self.label} keeps its settings in {config}. pacman does not touch $HOME; whether {pkg} reads "
                     "that directory the same way is up to the app.")
        else:
            self.out(f"pacman does not touch $HOME; whether {pkg} reads {old_name}'s settings is up to the app.")
        self.out("")

    def confirm_replaced(self, expect):
        """After pacman installed expect in place of a package installed
        under another name: the old one must be gone. A conflict that names
        a version range lets pacman keep both, which is no switch."""
        if not self.replaces_other():
            return
        still = self.installed_package(self.installed_name)
        if still:
            self.die(f"pacman installed {expect}, but {still} is still installed beside it (its conflict does not "
                     f"cover this version); remove it with: sudo pacman -R {self.installed_name}")

    # --- downloads and package files --------------------------------------------

    def download(self, url, dest, max_time=1800, max_size="4G"):
        """curl into dest.part, then dest: HTTPS only, redirects included,
        bounded in time and size (a package's, unless told a signature's),
        its progress on the terminal."""
        part = dest + ".part"
        rc = procs.fg(["curl", "--no-insecure", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout",
                       "15", "--max-time", str(max_time), "--max-filesize", max_size, "-fL", "--retry", "2",
                       "-o", part, url])
        if rc != 0:
            return False
        os.replace(part, dest)
        return True

    def package_line(self, path):
        """pacman -Qp: "<name> <full version>", or None."""
        r = procs.run(["pacman", "-Qp", "--", path], pass_err=True)
        return jqlike.subst(r.text) if r.rc == 0 else None

    def clean_after_install(self, *files):
        """After pacman -U succeeded: the package files go, and any an
        earlier run kept for a retry that no run came back for in a week."""
        pkgdest = os.environ["PKGDEST"]
        for f in files:
            if os.path.isfile(f):
                staging.rm_f(f)
        self.out(f"Removed the installed package file from {pkgdest}.")
        n = staging.remove_old_files(pkgdest)
        if n:
            self.out(f"Removed {n} package file(s) older than a week from {pkgdest}.")

    def drop_orphan_link(self):
        """A vendor package's install script can link <bin>/<pkg> to its
        binary without the package owning the link (ZCode's post_install
        runs ln -sf /opt/ZCode/zcode /usr/bin/zcode). pacman then refuses
        the same-named repository or AUR package that ships that path, and
        with it the whole yay -Sua. The link goes when pacman says no
        package owns it and the package just installed owns its target."""
        link = f"{self.env.bin_dir}/{self.pkg}"
        if not os.path.islink(link):
            return
        r = procs.run(["pacman", "-Qqo", "--", link])
        if r.rc == 0:
            return
        # Only pacman saying no package owns it counts: any other failure
        # (a database it cannot read) leaves the link alone.
        if "No package owns" not in r.text + r.etext:
            return
        target = os.path.realpath(link)
        r = procs.run(["pacman", "-Qqo", "--", target], capture_err=False)
        if jqlike.subst(r.text) != self.pkg:
            return
        if self.prepare:
            self.out(f"Would run: sudo rm -f -- {link} (a link to {target} that no package owns)")
            return
        self.sudo_used = True
        if privileged.remove_orphan_link(link) == 0:
            self.out(f"Removed {link}, a link to {target} that no package owns: pacman would refuse a {self.pkg} "
                     "package that ships it.")
        else:
            self.err(f"omabump: could not remove {link}, a link to {target} that no package owns; pacman refuses a "
                     f"{self.pkg} package that ships it until you remove it with: sudo rm -f -- {link}")

    # --- the clone ---------------------------------------------------------------

    def pkgs_detach(self, path="."):
        """The clone's work tree, detached, at its base, with path cleaned."""
        for args in (("checkout", "-q", "-f", "--detach", self.clone.base), ("clean", "-qfdx", "--", path)):
            r = self.clone.git(*args)
            if r.out or r.err:
                procs._flush()
                os.write(2, r.out + r.err)
            if r.rc != 0:
                return False
        return True

    def pkgs_restore(self):
        """Omarchy's recipe back the way the base has it; never fails."""
        r1 = self.clone.git("checkout", "-q", "-f", "--detach", self.clone.base)
        if r1.rc == 0:
            self.clone.git("clean", "-qfdx", "--", f"pkgbuilds/{self.pkg}")

    # --- sudo's credential, the panel ---------------------------------------------

    def sudo_forget(self):
        """Staging and pacman -U ask sudo for your password once and leave
        the credential cached for the terminal. Once the privileged steps
        are done, before anything else runs (makepkg reading the recipe
        again, the panel's refresh with its feeds), sudo -k drops it."""
        if not self.sudo_used:
            return
        self.sudo_used = False
        privileged.forget()

    def refresh_panel(self):
        """--wait: a check already running may have read the version from
        before the install, so this one runs after it."""
        self.sudo_forget()
        procs.fg([f"{self.env.plugin_dir}/bin/omabump-check", "--no-notify", "--wait"])

    # --- the end of a run -----------------------------------------------------

    def on_exit(self):
        """Whatever ends the run: the recipe's keyring goes; a staged copy
        or its directory still there goes with sudo -n, unless pacman may
        be reading it (a run stopped at pacman's prompt) or sudo -n cannot
        (the terminal is gone, and with it the password sudo kept for it):
        then, and when the run ended while sudo was still making the
        directory or copying the package, the copy is recorded for the
        next Update to remove. The removal and the record come first and
        the message last: with the terminal gone, a failed write would end
        this. The clone is put back, and the self route rolled back."""
        keyring_drop(self.build_keyring)
        left = ""
        copy = self.staged_copy
        if copy and (os.path.exists(copy) or os.path.exists(staging._parent(copy))):
            if self.pacman_running or privileged.unstage_unattended(copy) != 0:
                left = copy
        elif copy and self.staging_running:
            left = copy
        self.sudo_forget()
        later = ""
        if left and staging.record_left(self, left):
            later = f" (the next Update of {self.label} removes it too)"
        if self.restore_clone:
            self.pkgs_restore()
        if self.self_before:
            route_self.self_undo(self, "the update stopped part way")
        cmd = staging.unstage_cmd(left) if left else ""
        if left and self.pacman_running:
            self.err(f"omabump: pacman may still be reading the staged copy, so it stays in {left}; once pacman has "
                     f"ended, remove it with: {cmd}{later}")
        elif left and not os.path.exists(left) and self.staging_running:
            self.err(f"omabump: sudo was still making the staging directory {staging._parent(left)} or copying the "
                     f"package to {left}, so they may appear there; once sudo has ended, remove them with: "
                     f"{cmd}{later}")
        elif left and not os.path.exists(left):
            self.err(f"omabump: the staging directory {staging._parent(left)} stays; remove it with: {cmd}{later}")
        elif left:
            self.err(f"omabump: the staged copy stays in {left}; remove it with: {cmd}{later}")
        if self.started:
            self.err(f"omabump: the build and download files stay in {self.env.cache_dir}/{{build,packages,sources}}")

    # --- the route ------------------------------------------------------------

    def main(self):
        source = self.source
        if source == "self":
            route_self.install(self)
        elif source == "repo":
            # Update takes the repo's signed package and never builds; Build
            # now (--build) builds Omarchy's recipe.
            (route_build.install if self.build else route_repo.install)(self)
        elif source == "vendor-pkg":
            route_vendor.install(self)
        elif source == "mise":
            route_mise.install(self)
        else:
            self.die(f"unknown source '{source}'")
        self.prepare_stop()
        self.refresh_panel()
        if source != "mise":
            if self.installed:
                self.out(f"Restart {self.label} to use {self.target_version}.")
            else:
                self.out(f"{self.label} {self.target_version} is installed.")


class AskedNow(Installed):
    """installed_from as the installer reads it: pacman asked per name, at
    the moment, never a listing kept from earlier in the run."""

    def pacman_line(self, name):
        r = procs.run(["pacman", "-Q", "--", name], capture_err=False)
        if r.rc != 0:
            return None
        line = jqlike.subst(r.text)
        return line if line.split(" ", 1)[0] == name else None


def _other_names(app):
    names = []
    inst = app.get("installed")
    if isinstance(inst, list):
        names += inst
    tool = app.get("tool")
    stack = [tool] if tool is not None else []
    while stack:
        t = stack.pop(0)
        if isinstance(t, list):
            stack = t + stack
        else:
            names.append(t)
    return names


def qi_names(field, info):
    """The names in a pacman -Qi / -Qip field ("Provides", "Conflicts
    With"), version constraints cut off; none for "None"."""
    out = []
    for line in info.split("\n"):
        m = re.match(re.escape(field) + r" *: (.*)", line)
        if not m:
            continue
        for word in m.group(1).split(" "):
            word = re.sub(r"[<>=].*", "", word)
            if word and word != "None":
                out.append(word)
    return out


def srcinfo_values(srcinfo, key_re):
    """The values of a makepkg --printsrcinfo key (a regex), version
    constraints cut off."""
    out = []
    for line in srcinfo.split("\n"):
        m = re.fullmatch(rf"\t{key_re} = (.*)", line)
        if m:
            out.append(re.sub(r"[<>=].*", "", m.group(m.lastindex)))
    return out


def read_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


# Imported here, at the start, not when first used: the self route replaces
# this plugin's files under the running process.
from . import route_build, route_mise, route_repo, route_self, route_vendor  # noqa: E402,F401


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="surrogateescape", line_buffering=True)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    env = Env()
    pins = load_pins(env.shipped_pins, env.user_pins, lambda line: sys.stderr.write(line + "\n"))
    run = Run(env, pins)
    procs.stop_on_signals()
    rc = 0
    signum = None
    try:
        run.setup(argv)
        run.main()
    except Stop as e:
        rc = e.code
    except procs.Signalled as e:
        signum = e.signum
    except Exception:
        rc = 1
        try:
            traceback.print_exc()
        except OSError:
            pass
    # The run's end is set: a second signal while it winds up does not
    # change it.
    procs.ignore_signals()
    try:
        run.on_exit()
    except Stop as e:
        # The self route's rollback ends the run with its own status.
        rc, signum = e.code, None
    except Exception:
        # The terminal may be gone (a HUP): stderr fails too, and the run
        # must still die of its signal.
        try:
            traceback.print_exc()
        except OSError:
            pass
    if signum is not None:
        procs.die_of(signum)
    return rc
