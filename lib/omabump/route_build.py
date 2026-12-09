"""Build now: Omarchy's recipe, built on this machine, for a release the
vendor has and Omarchy's repo not yet.

The recipe comes from omarchy-pkgs at the commit pins.json names, checked
out detached; omarchy-pkgs' own bin/sync-upstream moves it to the vendor's
newest release, and the diff is shown before anything is built. makepkg
builds it under a configuration Omabump writes (write_download_policy), with
a keyring of the recipe's own keys (signature.recipe_keyring), and the
package goes through the same staging and pacman -U as an Update's.
"""

import contextlib
import os
import re
import shutil

from . import pkgcache, privileged, procs, staging, switch
from .feeds import FeedError, feed_version
from .output import AlreadyInstalled
from .i18n import english
from .pkgs import recipe_blocker_parts
from .rules import row_newer, vendor_ahead
from .settings import load_quiet
from .signature import KeyError_, KeyringNotMade, keyring_drop, recipe_fingerprints, recipe_keyring
from .state import temp_name
from .text import pkg_name_ok, term_safe_bytes, upstream_part, version_ok
from .tools import missing_tools, require_tools
from .vercmp import newer

CURLRC = """proto = "=https"
proto-redir = "=https"
connect-timeout = 15
max-time = 900
max-filesize = 4G
"""

# makepkg sources this as bash. It sources your makepkg configuration in
# makepkg's own order, then replaces DLAGENTS (HTTPS only, bounded) and
# gives a sudo in PACMAN_AUTH -k.
MAKEPKG_CONF = """# Written by omabump-install on every run; edits are lost.
for c in /etc/makepkg.conf /etc/makepkg.conf.d/*.conf; do
  [[ -r $c ]] && source "$c"
done
if [[ -r ${XDG_CONFIG_HOME:-$HOME/.config}/pacman/makepkg.conf ]]; then
  source "${XDG_CONFIG_HOME:-$HOME/.config}/pacman/makepkg.conf"
elif [[ -r $HOME/.makepkg.conf ]]; then
  source "$HOME/.makepkg.conf"
fi
unset c
# makepkg -s asks sudo for build dependencies before the build runs the
# recipe's code: -k, so that this sudo ignores a cached credential and
# caches none of its own for that code to reuse (one you cached before the
# run stays: -k with a command does not remove it). A sudo of yours gets
# -k too; doas, run0 and other values stay as you set them, as does
# makepkg's own choice when there is no sudo. A plain string is one word
# to makepkg, as an array of one is; -k goes right after sudo unless it is
# there already (sudo takes it twice).
if [[ -n ${PACMAN_AUTH-} && $(declare -p PACMAN_AUTH) != "declare -a"* ]]; then
  PACMAN_AUTH=("$PACMAN_AUTH")
fi
if [[ -z ${PACMAN_AUTH[*]-} ]]; then
  if type -p sudo >/dev/null; then PACMAN_AUTH=(sudo -k); fi
elif [[ ${PACMAN_AUTH[0]##*/} == sudo && ${PACMAN_AUTH[1]-} != -k && ${PACMAN_AUTH[1]-} != --reset-timestamp ]]; then
  PACMAN_AUTH=("${PACMAN_AUTH[0]}" -k "${PACMAN_AUTH[@]:1}")
fi
DLAGENTS=('https::/usr/bin/curl -qgb "" --proto =https --proto-redir =https --connect-timeout 15 --max-time 1800 --max-filesize 4G -fLC - --retry 3 --retry-delay 3 -o %o %u'
          'http::/bin/false' 'ftp::/bin/false' 'scp::/bin/false' 'rsync::/bin/false')
"""

_SOURCE_NAME = re.compile(r"[A-Za-z0-9@%+,_~][A-Za-z0-9@%+,._~-]*")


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


def write_download_policy(run):
    """Code from omarchy-pkgs (bin/sync-upstream, the recipe's hook) and
    makepkg download with curl. Two files written on every run, 0600, keep
    those downloads HTTPS only, redirects included, and bounded: the
    .curlrc every plain curl of sync-upstream reads (through CURL_HOME),
    and the makepkg configuration."""
    c = run.env.cache_dir
    for d in (f"{c}/curl", f"{c}/scratch"):
        os.makedirs(d, exist_ok=True)
    for path, text in ((f"{c}/curl/.curlrc", CURLRC), (f"{c}/makepkg.conf", MAKEPKG_CONF)):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(path, 0o600)


def _makepkg_env(keyring):
    """During Build now every makepkg call, the ones that only read the
    recipe too, has the recipe's own keyring for its GnuPG home, never
    yours."""
    return procs.base_env({"GNUPGHOME": keyring})


def mkpkg_read(run, recipe_dir, keyring, *args, quiet=False):
    """makepkg reading the recipe (--packagelist, --printsrcinfo): its
    stdout, or None when it failed."""
    r = procs.run(["makepkg", "--config", f"{run.env.cache_dir}/makepkg.conf", *args], env=_makepkg_env(keyring),
                  cwd=recipe_dir, capture_err=False if quiet else True, pass_err=not quiet)
    return r.text if r.rc == 0 else None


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
    shown(clone.git("checkout", "-q", "-f", "--detach", commit))
    shown(clone.git("clean", "-qfdx", "--", "."))
    try:
        yield
    except BaseException:
        procs.ending()
        raise
    finally:
        if clone.git("checkout", "-q", "-f", "--detach", commit).rc == 0:
            clone.git("clean", "-qfdx", "--", f"pkgbuilds/{run.pkg}")


@contextlib.contextmanager
def _keyring(run, base, fprs):
    """The recipe's own keyring (signature.recipe_keyring) in the cache,
    for the block; it goes after, as it does when making it fails or is
    stopped part way, unless its directory could not be made: one of that
    name may be another run's."""
    os.makedirs(run.env.cache_dir, exist_ok=True)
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
        with _checkout(run, commit):
            if run.pins.follow:
                run.io.out(f"omarchy-pkgs: following master (unpinned), at {commit}")
            else:
                run.io.out(f"omarchy-pkgs pinned at {commit}, checked out detached")
            fprs = _recipe_keys(run, commit)
            with _keyring(run, commit, fprs) as keyring:
                if fprs:
                    run.io.out(f"Signed sources are verified with the recipe's own keys only: {' '.join(fprs)}")
                _sync(run, keyring)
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


def _sync(run, keyring):
    """omarchy-pkgs' sync tool moves the recipe to the vendor's newest
    release, and the diff is shown.

    The first fetched code that runs: omarchy-pkgs' sync tool and the
    recipe's upstream hook, as you, after you asked for Build now. Its
    curl calls read the .curlrc write_download_policy writes, its
    temporary files go under the cache, and the maintainer-only
    release-age bypass never reaches it. Nor does UPSTREAM_GITHUB_TOKEN:
    with it, sync-upstream points CURL_HOME at a .curlrc of its own, which
    would take the limits off every plain curl of the run, and leaves the
    token in a file."""
    pkg, env, clone = run.pkg, run.env, run.clone
    write_download_policy(run)
    sync_env = procs.base_env({"CURL_HOME": f"{env.cache_dir}/curl", "TMPDIR": f"{env.cache_dir}/scratch",
                               "GNUPGHOME": keyring},
                              drop=("BYPASS_MIN_RELEASE_AGE", "MIN_RELEASE_AGE_SECONDS", "UPSTREAM_GITHUB_TOKEN"))
    r = procs.run(["bin/sync-upstream", pkg], timeout=900, kill_after=10, env=sync_env, cwd=env.pkgs_dir,
                  inherit=True)
    if r.rc != 0:
        run.io.die(f"bin/sync-upstream {pkg} failed")
    run.io.out("", f"Build now: building {run.label} on this machine from Omarchy's recipe. The package is not "
               "signed by Omarchy.", f"Changes to Omarchy's {pkg} recipe against omarchy-pkgs {clone.base[:12]}:")
    _show(clone.git("add", "-A", "--", f"pkgbuilds/{pkg}"))
    if _show(clone.git("diff", "--cached", "--quiet", "HEAD", "--", f"pkgbuilds/{pkg}")) == 0:
        run.io.out("(none, the recipe already holds the newest release)")
    else:
        d = clone.git("--no-pager", "diff", "--cached", "--no-color", "HEAD", "--", f"pkgbuilds/{pkg}")
        run.io.write_raw(term_safe_bytes(d.out))
        _show_err(d)
    run.io.out("")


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
    msg = run.now.why_not(target)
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
    if run.req.prepare:
        if run.now.replaces_other:
            srcinfo = mkpkg_read(run, recipe_dir, keyring, "--printsrcinfo", quiet=True)
            script = srcinfo_install(srcinfo or "", want)
            switch.show(run, f"{recipe_dir}/{script}" if script else "", recipe_dir, srcinfo)
        run.io.out("After the build:")
        staging.stage_and_install(run, match, f"{want} {target}", "sha256",
                                  f"the one taken of {match} right after the build")
        # build_recipe puts the clone back; the run ends.
        run.io.out("Prepared: stopping before makepkg builds.")
        return
    # A switch the recipe's conflicts already rule out stops here, not after
    # a build that can take many minutes. The built package is checked again.
    if run.now.replaces_other:
        switch.require_conflict(run, recipe_dir, mkpkg_read(run, recipe_dir, keyring, "--printsrcinfo", quiet=True))
    with pkgcache.Leftovers(run.io, run.env.cache_dir) as left:
        # -s installs missing build dependencies with sudo -k pacman -S
        # --asdeps; without --noconfirm pacman asks for those too. Signed
        # sources are verified against the recipe's own keys alone.
        rc = privileged.makepkg_build(f"{run.env.cache_dir}/makepkg.conf", recipe_dir, _makepkg_env(keyring))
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
        line = pkgcache.package_line(match)
        if line is None:
            run.io.die(f"cannot read {match}")
        if line != f"{want} {target}":
            run.io.die(f"built package is '{line}', expected '{want} {target}'")
        msg = run.now.why_not(target)
        if msg:
            # Something else installed this version or a newer one while
            # makepkg built (omarchy update, from the repo). Once that
            # reached the version the panel showed, the build has nothing
            # left to install and goes with its files.
            have = run.now.version()
            if run.now.panel_reached(have):
                pkgcache.rm_f(*files)
                clean_build_tree(run, recipe_dir, keyring)
                clean_sources(run, recipe_dir, keyring)
                left.done()
                raise AlreadyInstalled(have)
            run.io.die(f"{msg}; not installing")
        # Before sudo stages it, as on the other routes; the staged copy is
        # checked again.
        staging.require_root_owners(run, match, line, f"the package stays in {match}")
        switch.show(run, match)
        staging.stage_and_install(run, match, f"{want} {target}", "sha256", sha)
        # Before makepkg reads the recipe again.
        run.sudo.forget()
        pkgcache.clean_after_install(run.io, *files)
        clean_build_tree(run, recipe_dir, keyring)
        clean_sources(run, recipe_dir, keyring)
        left.done()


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
        used = m.group(2)
        f = used.split("::", 1)[0] if "::" in used else used.rsplit("/", 1)[-1]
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
