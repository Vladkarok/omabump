"""Build now: Omarchy's recipe, built on this machine, for a release the
vendor has and Omarchy's repo not yet.

The recipe comes from omarchy-pkgs at the commit pins.json names, checked
out detached; omarchy-pkgs' own bin/sync-upstream moves it to the vendor's
newest release, and the diff is shown before anything is built. The
build dependencies missing from the system are installed first, in a step
of their own that is shown (build_deps, privileged.install_build_deps), so
makepkg runs without -s: no process that runs the recipe's code calls sudo.
makepkg builds it under a configuration Omabump writes afresh before each
makepkg call (write_makepkg_conf), with a keyring of the recipe's own keys
(signature.recipe_keyring), and the package goes through the same staging
and pacman -U as an Update's.
"""

import contextlib
import os
import re
import shutil

from . import pkgcache, pkgs, privileged, procs, staging, switch
from .feeds import FeedError, feed_version
from .output import AlreadyInstalled
from .i18n import english
from .pkgs import recipe_blocker_parts
from .rules import row_newer, vendor_ahead
from .settings import load_quiet
from .signature import (KeyError_, KeyringNotMade, keyring_drop, recipe_fingerprints, recipe_keyring,
                        srcinfo_fingerprints)
from .state import temp_name
from .text import pkg_name_ok, term_safe, term_safe_bytes, upstream_part, version_ok
from .tools import missing_tools, require_tools
from .vercmp import newer

CURLRC = """proto = "=https"
proto-redir = "=https"
connect-timeout = 15
max-time = 900
max-filesize = 4G
"""

# makepkg sources this as bash. It sources your makepkg configuration in
# makepkg's own order, then pins pacman, takes away its way to root and
# replaces DLAGENTS (HTTPS only, bounded).
MAKEPKG_CONF = """# Written by omabump-install before each makepkg call; edits are lost.
for c in /etc/makepkg.conf /etc/makepkg.conf.d/*.conf; do
  [[ -r $c ]] && source "$c"
done
if [[ -r ${XDG_CONFIG_HOME:-$HOME/.config}/pacman/makepkg.conf ]]; then
  source "${XDG_CONFIG_HOME:-$HOME/.config}/pacman/makepkg.conf"
elif [[ -r $HOME/.makepkg.conf ]]; then
  source "$HOME/.makepkg.conf"
fi
unset c
# Omabump installs the build dependencies before makepkg runs and never
# passes -s, -i or -r: makepkg has nothing to run as root. pacman is the
# system's own (for -T, the check that they are there), and PACMAN_AUTH
# fails, so that nothing makepkg runs can reach sudo through it.
PACMAN=/usr/bin/pacman
PACMAN_AUTH=(/usr/bin/false)
DLAGENTS=('https::/usr/bin/curl -qgb "" --proto =https --proto-redir =https --connect-timeout 15 --max-time 1800 --max-filesize 4G -fLC - --retry 3 --retry-delay 3 -o %o %u'
          'http::/bin/false' 'ftp::/bin/false' 'scp::/bin/false' 'rsync::/bin/false')
"""

_SOURCE_NAME = re.compile(r"[A-Za-z0-9@%+,_~][A-Za-z0-9@%+,._~-]*")
# A dependency as pacman -T and -S take it: a package name, then maybe a
# version constraint.
# Upper case too, as in sonames (libX11.so, libFLAC.so=12-64); never a
# leading -, which pacman would read as an option.
_DEP = re.compile(r"([A-Za-z0-9@_+][A-Za-z0-9@._+-]*)((<|<=|=|>=|>)[A-Za-z0-9._+:~-]+)?")
# A function named check in the recipe: makepkg runs it, and wants its
# checkdepends, only when there is one.
_CHECK_FUNC = re.compile(r"(?:^|[;&|{}()\s])(?:function[ \t]+check\b|check[ \t]*\([ \t]*\))", re.M)
# Shell this reader cannot follow: control flow, which may skip or repeat
# an assignment, and code that defines what it runs at run time.
_SHELL_FLOW = re.compile(r"(?:^|[;&|\s(])(?:if|case|for|while|until|select|eval|source|\.)(?=\s)|&&|\|\|", re.M)
_BUILDENV_START = re.compile(r"[ \t]*BUILDENV[ \t]*(\+?)=[ \t]*\(")
# What makepkg reads from your environment that would choose its pacman,
# the way to root, its configuration or the recipe file: none of it
# reaches a makepkg of Build now.
MAKEPKG_ENV_DROP = ("PACMAN", "PACMAN_AUTH", "PACMAN_OPTS", "MAKEPKG_CONF", "BUILDFILE", "BUILDSCRIPT")


def install(run):
    """Build now on a repo row. The rule refusals already refused an entry
    Build now may not build and a run with the buildAhead setting off. The
    vendor's newest release is read again (its feed, else the one the panel
    showed) and, when known, must be ahead of what is installed and of the
    repo's package: once the repo has it, Update installs its signed
    package. A repo whose database cannot be read may have it already,
    signed: refused once the vendor is known to be ahead of what is
    installed, or not known at all. A machine without the repo builds."""
    require_tools(run, missing_tools(), "building Omarchy's recipe")
    pkg, label, installed, repo = run.pkg, run.label, run.installed, run.repo
    try:
        vendor = feed_version(run.app, run.net)
    except FeedError:
        vendor = run.now.panel().vendor_version
    if not version_ok(vendor):
        vendor = ""
    run.io.out(f"The vendor's newest release: {vendor or 'not known'}")
    rv = ""
    if repo.load(run.net, run.net.arch) and repo.lookup(pkg):
        rv = repo.lookup(pkg)[0]
        run.io.out(f"Omarchy's repo ({repo.server}) has {pkg} {rv}")
    # The repo has something newer: Update installs it, signed. Build now
    # only when the vendor is known to be ahead of that too.
    if rv and newer(rv, installed) and not vendor_ahead(installed, rv, vendor):
        if not vendor:
            run.io.refuse(f"Omarchy's repo has {pkg} {rv}, newer than the installed {installed or 'nothing'}, and the "
                          "vendor's newest release is not known; use Update instead, which installs its signed package")
        run.io.refuse(f"Omarchy's repo has {pkg} {rv}, the vendor's newest release; use Update instead, which installs "
                      "its signed package")
    # Without a vendor's version, the recipe's sync says what the newest
    # is, and check_target whether it is newer than what is installed.
    if vendor and installed and not vendor_ahead(installed, rv, vendor):
        run.now.nothing_newer(installed, f"the vendor's feed gives {vendor} now", "it gave at the last check")
    if repo.state == "failed":
        have = f"{label} {vendor}" if vendor else f"{label}'s newest release"
        if repo.error.startswith("pacman-conf"):
            run.io.refuse(f"{repo.error}, so Omabump cannot tell whether Omarchy's repo already has {have}, signed; "
                          "fix that (pacman.conf and what it includes must be readable as you), then try Build now "
                          "again")
        run.io.refuse(f"{repo.error}, so Omabump cannot tell whether Omarchy's repo already has {have}, signed; try "
                      "Build now again once the repo answers")
    return build_recipe(run, rv)


def _write_fresh(path, text):
    """text in a file made anew at path, 0600: what was there (a file, a
    link) goes first, and O_EXCL with O_NOFOLLOW makes the file this
    process's own, never one that was there."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)


def write_makepkg_conf(run):
    """The makepkg configuration (MAKEPKG_CONF), written afresh right
    before each makepkg call: what code from omarchy-pkgs that ran before
    (bin/sync-upstream, the recipe's hook, makepkg reading the recipe) may
    have left at its path is not what makepkg reads."""
    c = run.env.cache_dir
    os.makedirs(c, mode=0o700, exist_ok=True)
    _write_fresh(f"{c}/makepkg.conf", MAKEPKG_CONF)


def write_download_policy(run):
    """Code from omarchy-pkgs (bin/sync-upstream, the recipe's hook) and
    makepkg download with curl. Two files, 0600, keep those downloads
    HTTPS only, redirects included, and bounded: the .curlrc every plain
    curl of sync-upstream reads (through CURL_HOME), written before it
    runs, and the makepkg configuration, written again before each makepkg
    call (write_makepkg_conf)."""
    c = run.env.cache_dir
    for d in (f"{c}/curl", f"{c}/scratch"):
        os.makedirs(d, exist_ok=True)
    _write_fresh(f"{c}/curl/.curlrc", CURLRC)
    write_makepkg_conf(run)


def _makepkg_env(keyring):
    """During Build now every makepkg call, the ones that only read the
    recipe too, has the recipe's own keyring for its GnuPG home, never
    yours, and none of MAKEPKG_ENV_DROP: the configuration Omabump wrote
    decides which pacman makepkg runs, and that it runs none as root."""
    return procs.base_env({"GNUPGHOME": keyring}, drop=MAKEPKG_ENV_DROP)


def mkpkg_read(run, recipe_dir, keyring, *args, quiet=False):
    """makepkg reading the recipe (--packagelist, --printsrcinfo), under
    the configuration written just before: its stdout, or None when it
    failed."""
    write_makepkg_conf(run)
    r = procs.run(["makepkg", "--config", f"{run.env.cache_dir}/makepkg.conf", *args], env=_makepkg_env(keyring),
                  cwd=recipe_dir, capture_err=False if quiet else True, pass_err=not quiet)
    return r.text if r.rc == 0 else None


def makepkg_build(run, recipe_dir, keyring):
    """makepkg -fC under the configuration written just before: no -s, so
    makepkg only checks (pacman -T) that the build dependencies
    install_build_deps installed are there, and runs nothing as root.
    --nosign, whatever your BUILDENV says: GNUPGHOME is the recipe's own
    keyring, which has no key of yours to sign with, and makepkg would
    refuse to start (exit 16)."""
    write_makepkg_conf(run)
    return procs.fg(["makepkg", "--config", f"{run.env.cache_dir}/makepkg.conf", "--nosign", "-fC"],
                    env=_makepkg_env(keyring), cwd=recipe_dir, stop_on_signal=True)


def _source_file(entry):
    """The file name makepkg keeps a source= entry's download under."""
    return entry.split("::", 1)[0] if "::" in entry else entry.rsplit("/", 1)[-1]


# makepkg's checksum arrays, as hashlib names them (cksums are no digest).
_SUMS = {"md5sums": "md5", "sha1sums": "sha1", "sha224sums": "sha224", "sha256sums": "sha256", "sha384sums": "sha384",
         "sha512sums": "sha512", "b2sums": "blake2b"}


def srcinfo_downloads(srcinfo):
    """The files the recipe downloads, as --printsrcinfo lists them: (file
    name, [(algorithm, digest)]), without the digests that are SKIP."""
    fields = {}
    for line in srcinfo.split("\n"):
        m = re.fullmatch(r"\t([a-z0-9]+)(_[a-z0-9_]+)? = (.*)", line)
        if m:
            fields.setdefault((m.group(1), m.group(2)), []).append(m.group(3))
    out = []
    for (name, arch), entries in fields.items():
        if name != "source":
            continue
        for i, entry in enumerate(entries):
            if "://" not in entry:
                continue
            sums = [(algo, fields[key, arch][i].lower()) for key, algo in _SUMS.items()
                    if i < len(fields.get((key, arch), [])) and fields[key, arch][i] != "SKIP"]
            out.append((_source_file(entry), sums))
    return out


def drop_stale_sources(run, srcinfo):
    """Before makepkg runs: what an earlier run that failed left in SRCDEST
    under the name of a source (or its .part partial download) goes, unless
    it has the recipe's checksum. makepkg takes a file that is there for the
    download and never fetches it again, and resumes a .part file, so a stale
    one (a release published again, a download cut short, a name without the
    version) would fail every retry. A source without a checksum (SKIP)
    cannot be told from a stale one."""
    srcdest = os.environ["SRCDEST"]
    for name, sums in srcinfo_downloads(srcinfo):
        if not _SOURCE_NAME.fullmatch(name):
            continue
        part = f"{srcdest}/{name}.part"
        if os.path.isfile(part) and not os.path.islink(part):
            try:
                os.unlink(part)
            except OSError as e:
                run.io.err(f"omabump: could not remove {part}, left by an earlier run: {e.strerror}")
            else:
                run.io.out(f"Removed partial download {name}.part, left by an earlier run: makepkg downloads it "
                           "again.")
        path = f"{srcdest}/{name}"
        if not os.path.isfile(path):
            continue
        if sums and all(pkgcache.digest_or_empty(algo, path) == want for algo, want in sums):
            continue
        try:
            os.unlink(path)
        except OSError as e:
            run.io.err(f"omabump: could not remove {path}, left by an earlier run: {e.strerror}")
            continue
        run.io.out(f"Removed {name}, left by an earlier run and not known to be the recipe's: makepkg downloads it "
                   "again.")


def makepkg_conf_files():
    """The makepkg configuration files MAKEPKG_CONF sources, in its order:
    the system's, its makepkg.conf.d, then yours."""
    files = ["/etc/makepkg.conf"]
    try:
        files += sorted(f"/etc/makepkg.conf.d/{n}" for n in os.listdir("/etc/makepkg.conf.d") if n.endswith(".conf"))
    except OSError:
        pass
    home = os.environ.get("HOME", "")
    mine = f"{os.environ.get('XDG_CONFIG_HOME') or home + '/.config'}/pacman/makepkg.conf"
    if os.access(mine, os.R_OK):
        files.append(mine)
    elif os.access(f"{home}/.makepkg.conf", os.R_OK):
        files.append(f"{home}/.makepkg.conf")
    return files


def buildenv(texts):
    """BUILDENV as those makepkg configuration texts leave it, read as
    plain assignments (= starts it again, += adds); None when one sets it
    in a form this does not read (an expansion, an element, a command)."""
    value = []
    for text in texts:
        if "BUILDENV" in text and _SHELL_FLOW.search(_uncommented(text)):
            return None
        on = False
        for line in text.split("\n"):
            if not on:
                if line.lstrip().startswith("#") or "BUILDENV" not in line:
                    continue
                m = _BUILDENV_START.match(line)
                if not m:
                    return None
                on = True
                if not m.group(1):
                    value = []
                line = line[m.end():]
            line = line.split("#", 1)[0]
            if ")" in line:
                line, rest = line.split(")", 1)
                if rest.strip():
                    return None
                on = False
            for word in line.split():
                word = word.replace('"', "").replace("'", "")
                if not re.fullmatch(r"!?[a-z]+", word):
                    return None
                value.append(word)
        if on:
            return None
    return value


def _uncommented(text):
    """text without its comment lines (a # that starts a line's words)."""
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("#"))


def runs_check(recipe_text, conf_texts):
    """Whether makepkg -fC runs the recipe's check(), and so wants its
    checkdepends, as makepkg decides it: a check function there, and
    BUILDENV's last word of check and !check not !check. A configuration
    this cannot read (control flow, an expansion), a recipe that names
    BUILDENV itself, or one that may define check() at run time (eval,
    source) counts as checks on, makepkg's default: a check dependency
    installed that was not needed costs less than a build makepkg refuses."""
    plain = _uncommented(recipe_text)
    if not _CHECK_FUNC.search(plain) and not re.search(r"(?:^|[;&|\s(])(?:eval|source|\.)(?=\s)", plain, re.M):
        return False
    # makepkg decides after sourcing the recipe, which may set BUILDENV.
    if "BUILDENV" in recipe_text:
        return True
    env = buildenv(conf_texts)
    if env is None:
        return True
    last = next((w for w in reversed(env) if w in ("check", "!check")), "check")
    return last == "check"


def _runs_check(run, recipe_dir):
    """runs_check on the synced recipe and the makepkg configuration files
    makepkg will read."""
    texts = []
    for path in makepkg_conf_files():
        try:
            with open(path, "rb") as f:
                texts.append(f.read().decode("utf-8", "surrogateescape"))
        except OSError:
            continue
    try:
        with open(f"{recipe_dir}/PKGBUILD", "rb") as f:
            recipe = f.read().decode("utf-8", "surrogateescape")
    except OSError:
        return True
    return runs_check(recipe, texts)


def srcinfo_deps(srcinfo, arch, checks=True):
    """The dependencies makepkg -s would install for the build, as
    --printsrcinfo lists them in the pkgbase section: depends, makedepends
    and, when the build runs the recipe's checks, checkdepends, each also
    of this architecture, constraints kept; a package section's own
    depends are the package's, not the build's."""
    arch_re = re.escape(arch) if re.fullmatch(r"[a-z0-9_]+", arch) else "[a-z0-9_]*"
    kinds = "depends|makedepends|checkdepends" if checks else "depends|makedepends"
    key = re.compile(rf"\t({kinds})(_{arch_re})? = (.*)")
    out, base = [], False
    for line in srcinfo.split("\n"):
        if line.startswith("pkgbase = "):
            base = True
        elif line.startswith("pkgname = "):
            base = False
        elif base:
            m = key.fullmatch(line)
            if m and m.group(3) not in out:
                out.append(m.group(3))
    return out


def build_deps(run, srcinfo, checks=True):
    """The build dependencies missing from this system (pacman -T, as
    you), each one a name, or a name and a version constraint, that _DEP
    takes; the run refuses a recipe that names another, or when pacman
    cannot say. checkdepends only when the build runs the checks (checks,
    runs_check), as makepkg -s would."""
    if srcinfo is None:
        run.io.refuse(f"makepkg --printsrcinfo failed on the {run.pkg} recipe; not building")
    deps = srcinfo_deps(srcinfo, run.net.arch, checks)
    odd = [d for d in deps if not _DEP.fullmatch(d)]
    if odd:
        run.io.refuse(f"the {run.pkg} recipe names a build dependency Omabump does not hand pacman: "
                      f"{term_safe(odd[0])}; not building")
    if not deps:
        return []
    r = procs.run([f"{run.env.tool_dir}/pacman", "-T", "--", *deps], env=procs.tool_env(), capture_err=False)
    if r.rc == 0:
        return []
    missing = [d for d in r.text.split("\n") if d]
    if r.rc != 127 or not missing or any(d not in deps for d in missing):
        run.io.die(f"pacman -T could not say which build dependencies are missing (exit {r.rc})")
    # An already-explicitly-installed package (or one providing a virtual/soname
    # alias) listed by pacman -T because the recipe wants a newer version would
    # have its Install Reason overwritten to --asdeps if upgraded here.
    ei = procs.run([f"{run.env.tool_dir}/pacman", "-Qei"], env=procs.tool_env(), capture_err=False)
    if ei.rc != 0:
        # Empty explicit set exits 1 with empty stdout; any other error fails safe.
        if ei.rc != 1 or ei.text.strip():
            run.io.die(f"pacman -Qei could not read explicitly installed packages (exit {ei.rc})")
        explicit_map = {}
    else:
        explicit_map = {}
        cur = ""
        for line in ei.text.split("\n"):
            if line.startswith("Name"):
                cur = line.partition(":")[2].strip()
                if cur:
                    explicit_map[cur] = cur
            elif line.startswith("Provides") and cur:
                val = line.partition(":")[2].strip()
                if val and val != "None":
                    for tok in val.split():
                        prov = re.split(r"[<>=]", tok, maxsplit=1)[0]
                        if prov and prov not in explicit_map:
                            explicit_map[prov] = cur
    for dep in missing:
        base = re.split(r"[<>=]", dep, maxsplit=1)[0]
        owner = explicit_map.get(base)
        if owner:
            run.io.refuse(f"{owner} is explicitly installed and older than the recipe requires ({dep}); upgrade it "
                          f"first with: sudo pacman -S {owner}")
    return missing


def install_deps(run, missing):
    """The missing build dependencies installed with pacman -S --asdeps
    --needed, from your repos, as a step of its own, shown before it runs:
    pacman asks, and the run stops when it does not install them. With
    --prepare it says what it would run."""
    # Quoted for a shell: a version constraint's < or > would redirect.
    cmd = "sudo -k pacman -S --asdeps --needed -- " + " ".join(staging.shell_quote(d) for d in missing)
    if run.req.prepare:
        run.io.out(f"Would run: {cmd} (the build dependencies missing from this system; pacman asks before it "
                   "installs)")
        return
    run.io.out(f"Build dependencies missing from this system: {' '.join(missing)}",
               f"Installing them from your repos before makepkg builds, as makepkg -s would: {cmd}")
    if privileged.install_build_deps(missing) != 0:
        run.io.die("pacman did not install the build dependencies (you answered no, or it failed above); not "
                   "building")


@contextlib.contextmanager
def _clone_lock(run):
    """The omarchy-pkgs clone's lock, waited for up to ten minutes, for the
    block."""
    run.io.out("Waiting for the omarchy-pkgs clone...")
    if not run.clone.take_lock(600):
        run.io.die("the omarchy-pkgs clone stayed locked")
    try:
        yield
    except BaseException:
        procs.ending()
        raise
    finally:
        run.clone.drop_lock()


def _drop_index(clone):
    """Removes the clone's index, so the checkout after it has git make it
    again from the commit: code that ran in the clone could mark a file
    there skip-worktree or assume-unchanged, and checkout -f leaves such a
    file as it found it. False when it is there and cannot be removed."""
    git_dir = os.path.join(clone.env.pkgs_dir, ".git")
    if pkgs.clone_config_why_not(git_dir) is not None:
        # Not a clone git runs in (a .git that is a link among them): the
        # git call after this refuses, and nothing is removed through it.
        return True
    try:
        os.unlink(os.path.join(git_dir, "index"))
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


@contextlib.contextmanager
def _checkout(run, commit):
    """The clone's work tree detached at commit, cleaned, for the block;
    after it, however it ends, Omarchy's recipe goes back the way the
    commit has it (a failure there is not the run's)."""
    clone = run.clone
    clone.base = commit

    def shown(r):
        if r.out or r.err:
            procs.flush()
            os.write(2, r.out + r.err)
        if r.rc != 0:
            run.io.die(f"could not check out omarchy-pkgs {commit[:12]}")
    if not _drop_index(clone):
        run.io.die(f"could not check out omarchy-pkgs {commit[:12]}")
    shown(clone.git("checkout", "-q", "-f", "--detach", commit))
    shown(clone.git("clean", "-qffdx", "--", "."))
    try:
        yield
    except BaseException:
        procs.ending()
        raise
    finally:
        if run.sudo.cached:
            run.sudo.forget()
        if run.sudo.cached:
            run.io.err(f"omabump: sudo -k did not clear the cached credential, so {run.env.pkgs_dir}/pkgbuilds/"
                       f"{run.pkg} stays as built")
        else:
            _drop_index(clone)
            if clone.git("checkout", "-q", "-f", "--detach", commit).rc == 0:
                clone.git("clean", "-qffdx", "--", f"pkgbuilds/{run.pkg}")


@contextlib.contextmanager
def _keyring(run, base, fprs):
    """The recipe's own keyring (signature.recipe_keyring) in the cache,
    for the block; it goes after, as it does when making it fails or is
    stopped part way, unless its directory could not be made: one of that
    name may be another run's."""
    os.makedirs(run.env.cache_dir, mode=0o700, exist_ok=True)
    home = os.path.join(run.env.cache_dir, temp_name("gnupg."))
    try:
        recipe_keyring(run.clone, base, run.pkg, home, fprs)
    except KeyringNotMade as e:
        run.io.refuse(str(e))
    except KeyError_ as e:
        keyring_drop(home)
        run.io.refuse(str(e) or f"could not make the keyring for the {run.pkg} recipe; not building")
    except BaseException:
        procs.ending()
        keyring_drop(home)
        raise
    try:
        yield home
    except BaseException:
        procs.ending()
        raise
    finally:
        if run.sudo.cached:
            run.sudo.forget()
        if run.sudo.cached:
            run.io.err(f"omabump: sudo -k did not clear the cached credential, so the recipe keyring stays in {home}")
        else:
            keyring_drop(home)


def build_recipe(run, repo_version):
    """Omarchy's recipe at the pinned commit, synced to the vendor's newest
    release, built, checked and installed; the full version installed.
    The clone, its lock and the recipe's keyring are the run's while it
    builds, and go back however it ends."""
    pkg, env, clone = run.pkg, run.env, run.clone
    with _clone_lock(run):
        # The wait may have been long: the setting as it is now.
        if load_quiet(env.shell_json, lambda line: None).build_ahead is not True:
            run.io.refuse("Build now was turned off while this run waited; not building")
        commit, errtext = clone.fetch()
        if errtext:
            procs.flush()
            os.write(2, errtext.encode("utf-8", "surrogateescape"))
        if commit is None:
            run.io.die("could not fetch omarchy-pkgs")
        # A commit your pins.json names, not the shipped one: Build now
        # builds it only when it is on omarchy-pkgs' own history (the ref
        # the pin names, as fetched from origin), not a commit that only
        # this clone has, or that GitHub serves from a fork by its id.
        if run.pins.user_commit:
            why = clone.pin_on_origin()
            if why:
                run.io.refuse(f"{why}; not building")
        with _checkout(run, commit):
            if run.pins.follow:
                run.io.out(f"omarchy-pkgs: following master (unpinned), at {commit}")
            else:
                run.io.out(f"omarchy-pkgs pinned at {commit}, checked out detached")
            fprs = _recipe_keys(run, commit)
            with _keyring(run, commit, fprs) as keyring:
                if fprs:
                    run.io.out(f"Signed sources are verified with the recipe's own keys only: {' '.join(fprs)}")
                _sync(run, keyring, fprs)
                recipe_dir = f"{env.pkgs_dir}/pkgbuilds/{pkg}"
                target = check_target(run, recipe_dir, pkg)
                # The recipe may reach less than the vendor's newest (its
                # release-age window, a watch that lags): a release the
                # repo has already is Update's, signed, not one to build
                # here.
                if repo_version and not newer(upstream_part(target), upstream_part(repo_version)):
                    run.io.refuse(f"omarchy-pkgs' recipe reaches {target}, and Omarchy's repo has {repo_version} "
                                  "already; use Update instead, which installs its signed package")
                build_and_install(run, recipe_dir, pkg, target, keyring)
    return target


def _recipe_keys(run, base):
    """The keys the recipe verifies its sources with, from the pinned
    commit, before any of its code runs; the run refuses a recipe it
    cannot read or build."""
    pkg = run.pkg
    blocker, why = run.clone.blocker(base, pkg)
    if blocker is None:
        run.io.err(why)
        run.io.die(f"could not read the {pkg} recipe at {base[:12]}")
    if blocker:
        run.io.refuse(f"{english(recipe_blocker_parts(blocker, pkg))}; wait for the [omarchy] repo")
    rc, text, why = run.clone.file(base, pkg, "PKGBUILD")
    if rc:
        if why:
            run.io.err(why)
        run.io.die(f"could not read the {pkg} recipe at {base[:12]}")
    try:
        return recipe_fingerprints(text)
    except KeyError_ as e:
        run.io.refuse(f"the {pkg} recipe at {base[:12]}: {e}; not building")


def _sync(run, keyring, fprs):
    """omarchy-pkgs' sync tool moves the recipe to the vendor's newest
    release, and the diff is shown.

    The first fetched code that runs: omarchy-pkgs' sync tool and the
    recipe's upstream hook, as you, after you asked for Build now. Its
    curl calls read the .curlrc write_download_policy writes, its
    temporary files go under the cache, and the maintainer-only
    release-age bypass never reaches it. Nor does UPSTREAM_GITHUB_TOKEN:
    with it, sync-upstream points CURL_HOME at a .curlrc of its own, which
    would take the limits off every plain curl of the run, and leaves the
    token in a file. The keys the synced recipe lists must hold every one
    the pinned commit's lists (fprs): a sync that drops one would have
    makepkg take a source that key no longer signs."""
    pkg, env, clone = run.pkg, run.env, run.clone
    write_download_policy(run)
    sync_env = procs.base_env({"CURL_HOME": f"{env.cache_dir}/curl", "TMPDIR": f"{env.cache_dir}/scratch",
                               "GNUPGHOME": keyring},
                              drop=("BYPASS_MIN_RELEASE_AGE", "MIN_RELEASE_AGE_SECONDS", "UPSTREAM_GITHUB_TOKEN"))
    r = procs.run(["bin/sync-upstream", pkg], timeout=900, kill_after=10, env=sync_env, cwd=env.pkgs_dir,
                  inherit=True)
    if r.rc != 0:
        run.io.die(f"bin/sync-upstream {pkg} failed")
    _keys_kept(run, fprs, f"{env.pkgs_dir}/pkgbuilds/{pkg}", keyring)
    run.io.out("", f"Build now: building {run.label} on this machine from Omarchy's recipe. The package is not "
               "signed by Omarchy.", f"Changes to Omarchy's {pkg} recipe against omarchy-pkgs {clone.base[:12]}:")
    # The diff is the review of what the sync changed: a git that cannot
    # show it (the clone's .git refused, git failing) ends the run.
    if _show(clone.git("add", "-A", "--", f"pkgbuilds/{pkg}")) != 0:
        run.io.die(f"could not show the changes to the {pkg} recipe (git add failed); not building")
    rc = _show(clone.git("diff", "--cached", "--quiet", "HEAD", "--", f"pkgbuilds/{pkg}"))
    if rc == 0:
        run.io.out("(none, the recipe already holds the newest release)")
    elif rc == 1:
        d = clone.git("--no-pager", "diff", "--cached", "--no-color", "HEAD", "--", f"pkgbuilds/{pkg}")
        run.io.write_raw(term_safe_bytes(d.out))
        _show_err(d)
        if d.rc != 0:
            run.io.die(f"could not show the changes to the {pkg} recipe (git diff exit {d.rc}); not building")
    else:
        run.io.die(f"could not show the changes to the {pkg} recipe (git diff exit {rc}); not building")
    run.io.out("")


def _keys_kept(run, fprs, recipe_dir, keyring):
    """Refuses a synced recipe whose validpgpkeys lost a key the pinned
    commit's lists, or that cannot be read. The synced keys are the ones
    makepkg --printsrcinfo lists: bash's own reading of the recipe, as the
    build will have it, not a parse of its text."""
    pkg = run.pkg
    srcinfo = mkpkg_read(run, recipe_dir, keyring, "--printsrcinfo", quiet=True)
    if srcinfo is None:
        run.io.refuse(f"makepkg --printsrcinfo failed on the {pkg} recipe after bin/sync-upstream; not building")
    try:
        now = srcinfo_fingerprints(srcinfo)
    except KeyError_ as e:
        run.io.refuse(f"the {pkg} recipe after bin/sync-upstream: {e}; not building")
    lost = [f for f in fprs if f not in now]
    if lost:
        run.io.refuse(f"bin/sync-upstream took {' '.join(lost)} out of the {pkg} recipe's validpgpkeys, which the "
                      f"pinned commit lists; not building")


def _show_err(r):
    if r.err:
        procs.flush()
        os.write(2, r.err)


def _show(r):
    """git's output as a run without capture shows it; its status."""
    if r.out:
        procs.flush()
        os.write(1, r.out)
    _show_err(r)
    return r.rc


def pkgbuild_field(text, name):
    """A plain assignment in PKGBUILD text, the form omarchy-pkgs' own tools
    rewrite: parsed, never sourced."""
    for line in text.split("\n"):
        if line.startswith(name + "="):
            return line[len(name) + 1:].replace('"', "").replace("'", "")
    return ""


def recipe_version(text):
    """(pkgname, full version) of PKGBUILD text, or the reason it cannot be
    read as a str. epoch=0 is no epoch, as makepkg writes it."""
    name, ver = pkgbuild_field(text, "pkgname"), pkgbuild_field(text, "pkgver")
    rel, epoch = pkgbuild_field(text, "pkgrel"), pkgbuild_field(text, "epoch")
    if not pkg_name_ok(name):
        return "unreadable pkgname in the recipe"
    if not version_ok(ver):
        return "unreadable pkgver in the recipe"
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?", rel):
        return "unreadable pkgrel in the recipe"
    if epoch and not re.fullmatch(r"[0-9]+", epoch):
        return "unreadable epoch in the recipe"
    if epoch == "0":
        epoch = ""
    return name, (f"{epoch}:" if epoch else "") + f"{ver}-{rel}"


def check_target(run, recipe_dir, want):
    """The full version the recipe builds: refused unless the recipe
    builds want at a version newer than what is installed right now; an
    Update that finds that version installed ends in nothing_newer."""
    try:
        with open(f"{recipe_dir}/PKGBUILD", "rb") as f:
            text = f.read().decode("utf-8", "surrogateescape")
    except OSError:
        run.io.die("cannot read the recipe version")
    got = recipe_version(text)
    if isinstance(got, str):
        run.io.err(got)
        run.io.die("cannot read the recipe version")
    name, target = got
    if name != want:
        run.io.die(f"recipe builds '{name}', expected '{want}'")
    run.io.out(f"Recipe builds {name} {target}")
    msg = staging.why_not(run.now, staging.row_package(run, "", target))
    if msg is None:
        return target
    # Build now never runs with --switch.
    have = run.now.version()
    # nothing_newer, unless the recipe reaches the version the panel showed
    # and the app has not: then an epoch installed, or a pkgrel above the
    # recipe's, is what stops the build, and why_not's message says.
    if run.now.panel_reached(have) or row_newer(run.now.shown, target, "feed"):
        run.now.nothing_newer(have, f"omarchy-pkgs' recipe reaches {target}", "the vendor's feed shows")
    run.io.refuse(f"{msg}; nothing to do")


def srcinfo_install(srcinfo, want):
    """The install script the recipe gives package want, as makepkg reads
    it: the package's own install= when its package function sets one,
    else the global one; "" for none."""
    sec = ""
    base = own = ""
    for line in srcinfo.split("\n"):
        if line.startswith("pkgbase = "):
            sec = "base"
            continue
        if line.startswith("pkgname = "):
            sec = "own" if line.split(" ")[2:3] == [want] else ""
            continue
        if line.startswith("\tinstall = "):
            v = line[line.index(" = ") + 3:]
            if sec == "base":
                base = v
            elif sec == "own":
                own = v
    return own or base


def build_and_install(run, recipe_dir, want, target, keyring):
    """Builds the recipe (want at target), checks the result and installs
    it."""
    listed = mkpkg_read(run, recipe_dir, keyring, "--packagelist")
    if listed is None:
        run.io.die("makepkg --packagelist failed")
    files = listed.rstrip("\n").split("\n")
    match = ""
    for f in files:
        if f.rsplit("/", 1)[-1].startswith(f"{want}-{target}-"):
            match = f
    if not match:
        run.io.die(f"makepkg would not produce {want} {target}: {' '.join(files)}")
    run.io.out(f"Package file: {match}")
    # The name is known here, from makepkg reading the recipe, and not
    # before: a name Omabump would not stage ends the run now, not after a
    # build that can take many minutes.
    staging.pkg_file_ok(run, match.rsplit("/", 1)[-1])
    srcinfo = mkpkg_read(run, recipe_dir, keyring, "--printsrcinfo", quiet=True)
    missing = build_deps(run, srcinfo, _runs_check(run, recipe_dir))
    if run.req.prepare:
        if run.now.replaces_other:
            script = srcinfo_install(srcinfo or "", want)
            switch.show(run, f"{recipe_dir}/{script}" if script else "", recipe_dir, srcinfo)
        if missing:
            install_deps(run, missing)
        run.io.out("After the build:")
        staging.would_stage(run, [staging.row_package(run, match, target, "sha256",
                                                      f"the one taken of {match} right after the build")])
        # build_recipe puts the clone back; the run ends.
        run.io.out("Prepared: stopping before makepkg builds.")
        return
    # A switch the recipe's conflicts already rule out stops here, not after
    # a build that can take many minutes. The built package is checked again.
    if run.now.replaces_other:
        switch.require_conflict(run, recipe_dir, srcinfo)
    # The build dependencies, in a step of their own; makepkg then builds
    # without -s, and nothing that runs the recipe's code calls sudo.
    if missing:
        install_deps(run, missing)
    with pkgcache.Leftovers(run.io, run.env.cache_dir) as left:
        drop_stale_sources(run, srcinfo)
        # Signed sources are verified against the recipe's own keys alone.
        rc = makepkg_build(run, recipe_dir, keyring)
        if rc != 0:
            run.io.exit(rc)
        if not os.path.isfile(match):
            run.io.die(f"makepkg did not produce {match}")
        # The digest of the file makepkg wrote, before anything else reads
        # it: the staged copy must match it, not only its name and version.
        try:
            sha = pkgcache.file_digest("sha256", match)
        except OSError:
            run.io.die(f"cannot read {match}")
        try:
            staging.stage_and_install(run, [staging.row_package(run, match, target, "sha256", sha)], files)
        except AlreadyInstalled:
            # Something else installed it while makepkg built (omarchy
            # update, from the repo): the build goes with its files.
            _clean_build(run, recipe_dir, keyring)
            raise
        _clean_build(run, recipe_dir, keyring)
        left.done()


def _clean_build(run, recipe_dir, keyring):
    """Once the package is installed: the build tree and the sources go,
    unless sudo -k failed, when makepkg would read the recipe with the
    credential still cached."""
    if run.sudo.cached:
        run.io.err(f"omabump: sudo -k did not drop the cached credential, so makepkg does not read the recipe "
                   f"again: the build tree stays in {os.environ['BUILDDIR']} and the sources in "
                   f"{os.environ['SRCDEST']}")
        return
    clean_build_tree(run, recipe_dir, keyring)
    clean_sources(run, recipe_dir, keyring)


def clean_build_tree(run, recipe_dir, keyring):
    """makepkg builds in $BUILDDIR/<pkgbase>."""
    srcinfo = mkpkg_read(run, recipe_dir, keyring, "--printsrcinfo", quiet=True) or ""
    base = next((line[len("pkgbase = "):] for line in srcinfo.split("\n") if line.startswith("pkgbase = ")), "")
    tree = f"{os.environ['BUILDDIR']}/{base}"
    if not pkg_name_ok(base) or not os.path.isdir(tree):
        return
    shutil.rmtree(tree, ignore_errors=True)
    if not os.path.exists(tree):
        run.io.out(f"Removed the build tree {tree}.")


def clean_sources(run, recipe_dir, keyring):
    """After pacman -U succeeded, or something else installed the version
    built: the sources this recipe downloaded go too, and other files
    downloaded over a week ago. Omarchy installs hold the clone lock, so no
    other build is using them meanwhile."""
    srcdest = os.environ["SRCDEST"]
    srcinfo = mkpkg_read(run, recipe_dir, keyring, "--printsrcinfo", quiet=True) or ""
    n = 0
    for line in srcinfo.split("\n"):
        m = re.fullmatch(r"\tsource(_[a-z0-9_]*)? = (.*)", line)
        if not m:
            continue
        f = _source_file(m.group(2))
        p = f"{srcdest}/{f}"
        if _SOURCE_NAME.fullmatch(f) and os.path.isfile(p):
            try:
                os.unlink(p)
                n += 1
            except OSError:
                pass
    n += pkgcache.remove_old_files(srcdest)
    if n:
        run.io.out(f"Removed {n} downloaded source file(s) from {srcdest}.")
