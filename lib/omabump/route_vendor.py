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

from . import jqlike, staging
from .feeds import FeedError, feed_version, per_arch
from .rules import row_newer, switch_target_ok
from .text import full_version_ok, upstream_part

_B64 = re.compile(r"[A-Za-z0-9+/]+=*")
_HEX = {"sha256": re.compile(r"[0-9a-f]{64}"), "sha512": re.compile(r"[0-9a-f]{128}")}


class ChecksumError(Exception):
    """Why the vendor's checksum for the package is not known."""


def vendor_pkg_url(app, version, arch):
    """The vendor package URL for this machine's architecture, {version}
    filled in, or "" when the vendor builds none for it."""
    url = per_arch(app.get("vendorPkg"), arch)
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
    c = app.get("checksum")
    kind = c if isinstance(c, str) else "@list" if isinstance(c, dict) else ""
    if kind == "feed":
        algo = "sha512"
        b64 = _feed_sha512(feed_body, url, name)
        if not _B64.fullmatch(b64):
            raise ChecksumError(f"the feed lists no sha512 for {name}")
        try:
            hexd = base64.b64decode(b64).hex()
        except (binascii.Error, ValueError):
            hexd = ""
    elif kind == "@list":
        # jq's .algo // "sha256": only null (or no key) and false default.
        algo = jqlike.raw(c["algo"]) if jqlike.truthy(c.get("algo")) else "sha256"
        if algo not in ("sha256", "sha512"):
            raise ChecksumError(f"checksum algo '{algo}' is not sha256 or sha512")
        sums_url = per_arch(c.get("url"), net.arch).replace("{version}", version)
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
    elif kind == "":
        raise ChecksumError("apps.json names no checksum source for the vendor package")
    else:
        raise ChecksumError(f"unknown checksum source '{kind}'")
    if not _HEX[algo].fullmatch(hexd):
        raise ChecksumError(f"no well-formed {algo} for {name}")
    return algo, hexd


def install(run):
    pkg, net = run.pkg, run.net
    body = []
    try:
        latest = feed_version(run.app, net, body_out=body)
    except FeedError as e:
        run.err(str(e).rstrip("\n"))
        run.die("the feed has no version")
    run.out(f"Feed: {latest}")
    # An Update the feed has nothing newer for downloads nothing: the
    # package's URL and its checksum cannot fail it.
    if not run.switch and run.installed and not row_newer(latest, run.installed, "feed"):
        run.nothing_newer(run.installed, f"the vendor's feed gives {latest} now", "it gave at the last check")
    url = vendor_pkg_url(run.app, latest, net.arch)
    if not url:
        run.refuse(f"the vendor publishes no https {pkg} package for {net.arch}")
    run.out(f"Vendor package: {url}")
    name = url.rsplit("/", 1)[-1]
    staging.pkg_file_ok(run, name)
    try:
        algo, want = vendor_checksum(run.app, url, latest, (body[0] + "\n") if body else "", net)
    except ChecksumError as e:
        run.err(str(e))
        run.refuse(f"no published checksum for {name}; not downloading")
    run.out(f"Published {algo}: {want}")
    if run.switch and run.installed and not switch_target_ok(run.installed, latest):
        run.refuse(f"{latest} is older than the installed {run.installed_name} {run.installed}; nothing to do")
    file = f"{run.env.cache_dir}/packages/{name}"
    run.started = True
    if os.path.isfile(file):
        run.out(f"Using the download from an earlier run: {file}")
    elif not run.download(url, file):
        run.die(f"could not download {url}")
    try:
        got = staging.file_digest(algo, file)
    except OSError:
        got = ""
    if got != want:
        staging.rm_f(file)
        run.die(f"{algo} of the download is {got}, the vendor publishes {want}; removed the file, not installing")
    run.out(f"{algo} matches.")
    line = run.package_line(file)
    if line is None:
        run.die(f"cannot read {file}")
    got_name, _, ver = line.partition(" ")
    if " " not in line:
        ver = line
    if got_name != pkg:
        run.die(f"the vendor package is '{got_name}', expected '{pkg}'")
    if not full_version_ok(ver):
        run.die(f"the vendor package has an odd version '{ver}'")
    if upstream_part(ver) != latest:
        run.die(f"the vendor package is {ver}, expected {latest}")
    # The feed knows no epoch or pkgrel; the file does.
    msg = run.guard_version(ver)
    if msg:
        run.refuse(f"vendor package: {msg}; not installing")
    # Before sudo, and under --prepare too; the staged copy is checked again.
    staging.require_root_owners(run, file, line, f"the download stays in {file}")
    run.out(f"Package file: {file} ({line})")
    run.show_switch(file)
    staging.stage_and_install(run, file, line, algo, want)
    if run.prepare:
        run.drop_orphan_link()
        run.started = False
        run.prepare_stop("Prepared: stopping before sudo.")
    now = run.installed_package(pkg)
    if now is None:
        run.die(f"pacman -Q {pkg} finds nothing after the install")
    if now != f"{pkg} {ver}":
        run.die(f"pacman -Q says '{now}', expected '{pkg} {ver}'")
    run.out(f"Installed {now}.")
    run.drop_orphan_link()
    run.sudo_forget()
    run.clean_after_install(file)
    run.started = False
    run.target_version = ver
