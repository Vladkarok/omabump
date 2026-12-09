"""Update on a vendor-pkg row: the Arch package the vendor publishes, at the
version the app's feed names.

pacman would download a URL itself, but it checks remote files against
RemoteFileSigLevel, which defaults to Required, and vendors do not sign
these packages. So curl fetches the file over HTTPS, its digest must match
the one the vendor publishes (vendor_checksum), pacman -Qp reads its name
and version, and pacman -U installs the local file. A package without a
published digest is not installed.
"""

import base64
import binascii
import os
import re

from . import pkgcache, privileged, procs, staging, switch
from .apps import per_arch
from .feeds import FeedError, feed_version
from .rules import row_newer, switch_target_ok
from .text import full_version_ok, upstream_part

_B64 = re.compile(r"[A-Za-z0-9+/]+=*")
_HEX = {"sha256": re.compile(r"[0-9a-f]{64}"), "sha512": re.compile(r"[0-9a-f]{128}")}


class ChecksumError(Exception):
    """Why the vendor's checksum for the package is not known."""


def vendor_pkg_url(app, version, arch):
    """The vendor package URL for this machine's architecture, {version}
    filled in, or "" when the vendor builds none for it."""
    url = per_arch(app.vendor_pkg, arch)
    if not url.startswith("https://"):
        return ""
    return url.replace("{version}", version)


def _feed_sha512(body, url, name):
    """files[].sha512 next to the file's url in a feed document, as
    electron-updater's latest.yml and Z.ai's manifest list them: the exact
    url wins, else an entry whose url is the bare file name."""
    u = exact = byname = ""
    for line in body.split("\n"):
        if line.endswith("\r"):
            line = line[:-1]
        f = line.split()
        if re.match(r"[ \t\n\v\f\r]*-[ \t\n\v\f\r]+url:", line):
            u = f[-1] if f else ""
            continue
        if re.match(r"[ \t\n\v\f\r]+sha512:", line) and u != "":
            v = f[1] if len(f) > 1 else ""
            if u == url:
                exact = v
                break
            if u == name and byname == "":
                byname = v
            u = ""
    return exact or byname


def vendor_checksum(app, url, version, feed_body, net):
    """(algorithm, hex digest) of the vendor package at url, from where the
    app's "checksum" says, or ChecksumError:
      "feed"                     files[].sha512 (base64) in the feed's own
                                 document, beside the file's url
      {"url": ..., "algo": ...}  a sha256sum/sha512sum style list at that
                                 HTTPS URL ({version} and per-arch keys)"""
    name = url.rsplit("/", 1)[-1]
    c = app.checksum
    if c is None or (not c.is_list and c.word == ""):
        raise ChecksumError("apps.json names no checksum source for the vendor package")
    if c.word == "feed":
        algo = "sha512"
        b64 = _feed_sha512(feed_body, url, name)
        if not _B64.fullmatch(b64):
            raise ChecksumError(f"the feed lists no sha512 for {name}")
        try:
            hexd = base64.b64decode(b64).hex()
        except (binascii.Error, ValueError):
            hexd = ""
    elif c.is_list:
        algo = c.algo
        if algo not in ("sha256", "sha512"):
            raise ChecksumError(f"checksum algo '{algo}' is not sha256 or sha512")
        sums_url = per_arch(c.url, net.arch).replace("{version}", version)
        if not sums_url.startswith("https://"):
            raise ChecksumError(f"no https checksum url for {net.arch}")
        rc, body = net.get(sums_url)
        if rc != 0:
            raise ChecksumError(f"could not fetch {sums_url} (curl exit {rc})")
        hexd = ""
        for line in body.split("\n"):
            if line.endswith("\r"):
                line = line[:-1]
            f = line.split()
            fname = f[1] if len(f) > 1 else ""
            if fname.startswith("*"):
                fname = fname[1:]
            if fname == name:
                hexd = f[0].lower()
                break
    else:
        raise ChecksumError(f"unknown checksum source '{c.word}'")
    if not _HEX[algo].fullmatch(hexd):
        raise ChecksumError(f"no well-formed {algo} for {name}")
    return algo, hexd


def install(run):
    """The vendor's package at the feed's version; the full version
    installed."""
    pkg, net = run.pkg, run.net
    body = []
    try:
        latest = feed_version(run.app, net, body_out=body)
    except FeedError as e:
        run.io.err(str(e).rstrip("\n"))
        run.io.die("the feed has no version")
    run.io.out(f"Feed: {latest}")
    # An Update the feed has nothing newer for downloads nothing: the
    # package's URL and its checksum cannot fail it.
    if not run.req.switch and run.installed and not row_newer(latest, run.installed, "feed"):
        run.now.nothing_newer(run.installed, f"the vendor's feed gives {latest} now", "it gave at the last check")
    url = vendor_pkg_url(run.app, latest, net.arch)
    if not url:
        run.io.refuse(f"the vendor publishes no https {pkg} package for {net.arch}")
    run.io.out(f"Vendor package: {url}")
    name = url.rsplit("/", 1)[-1]
    staging.pkg_file_ok(run, name)
    try:
        algo, want = vendor_checksum(run.app, url, latest, (body[0] + "\n") if body else "", net)
    except ChecksumError as e:
        run.io.err(str(e))
        run.io.refuse(f"no published checksum for {name}; not downloading")
    run.io.out(f"Published {algo}: {want}")
    if run.req.switch and run.installed and not switch_target_ok(run.installed, latest):
        run.io.refuse(f"{latest} is older than the installed {run.installed_name} {run.installed}; nothing to do")
    file = f"{run.env.cache_dir}/packages/{name}"
    with pkgcache.Leftovers(run.io, run.env.cache_dir) as files:
        ver = _download_and_install(run, files, url, file, latest, algo, want)
        files.done()
    run.io.prepare_stop("Prepared: stopping before sudo.")
    return ver


def _download_and_install(run, files, url, file, latest, algo, want):
    """The package at url into file, its digest, name and version checked,
    staged and installed; the full version installed. With --prepare it
    stops before sudo. files: the Leftovers block it downloads in."""
    pkg = run.pkg
    got = pkgcache.cached_or_download(run.io, url, file, algo, want)
    if got is None:
        run.io.die(f"could not download {url}")
    if got != want:
        pkgcache.rm_f(file)
        files.done()
        run.io.die(f"{algo} of the download is {got}, the vendor publishes {want}; removed the file, not installing")
    run.io.out(f"{algo} matches.")
    line = pkgcache.package_line(run.env, file)
    if line is None:
        run.io.die(f"cannot read {file}")
    got_name, _, ver = line.partition(" ")
    if " " not in line:
        ver = line
    if got_name != pkg:
        run.io.die(f"the vendor package is '{got_name}', expected '{pkg}'")
    if not full_version_ok(ver):
        run.io.die(f"the vendor package has an odd version '{ver}'")
    if upstream_part(ver) != latest:
        run.io.die(f"the vendor package is {ver}, expected {latest}")
    # The feed knows no epoch or pkgrel; the file does.
    msg = run.now.why_not(ver)
    if msg:
        run.io.refuse(f"vendor package: {msg}; not installing")
    # Before sudo, and under --prepare too; the staged copy is checked again.
    staging.require_root_owners(run, file, line, f"the download stays in {file}")
    run.io.out(f"Package file: {file} ({line})")
    if run.req.prepare:
        switch.show(run, file)
        staging.stage_and_install(run, file, line, algo, want)
        drop_orphan_link(run)
        return ver
    # A switch the package's conflicts rule out stops here, before sudo;
    # its scripts are shown from the staged copy.
    if run.now.replaces_other:
        switch.require_conflict(run, file)
    # The credential staging cached is needed once more, for the orphan
    # link, and goes however this ends (sudo -k before the Leftovers
    # message, or anything else).
    try:
        staging.stage_and_install(run, file, line, algo, want)
        now = run.now.package(pkg)
        if now is None:
            run.io.die(f"pacman -Q {pkg} finds nothing after the install")
        if now != f"{pkg} {ver}":
            run.io.die(f"pacman -Q says '{now}', expected '{pkg} {ver}'")
        run.io.out(f"Installed {now}.")
        drop_orphan_link(run)
    finally:
        run.sudo.forget()
    pkgcache.clean_after_install(run.io, file)
    return ver


def drop_orphan_link(run):
    """A vendor package's install script can link <bin>/<pkg> to its
    binary without the package owning the link (ZCode's post_install
    runs ln -sf /opt/ZCode/zcode /usr/bin/zcode). pacman then refuses
    the same-named repository or AUR package that ships that path, and
    with it the whole yay -Sua. The link goes when pacman says no
    package owns it and the package just installed owns its target."""
    link = f"{run.env.bin_dir}/{run.pkg}"
    if not os.path.islink(link):
        return
    r = procs.run([f"{run.env.tool_dir}/pacman", "-Qqo", "--", link], env=procs.tool_env())
    if r.rc == 0:
        return
    # Only pacman saying no package owns it counts: any other failure
    # (a database it cannot read) leaves the link alone.
    if "No package owns" not in r.text + r.etext:
        return
    target = os.path.realpath(link)
    r = procs.run([f"{run.env.tool_dir}/pacman", "-Qqo", "--", target], capture_err=False, env=procs.tool_env())
    if r.line != run.pkg:
        return
    if run.req.prepare:
        run.io.out(f"Would run: sudo rm -f -- {link} (a link to {target} that no package owns)")
        return
    run.sudo.cached = True
    if privileged.remove_orphan_link(link) == 0:
        run.io.out(f"Removed {link}, a link to {target} that no package owns: pacman would refuse a {run.pkg} "
                   "package that ships it.")
    else:
        run.io.err(f"omabump: could not remove {link}, a link to {target} that no package owns; pacman refuses a "
                   f"{run.pkg} package that ships it until you remove it with: sudo rm -f -- {link}")
