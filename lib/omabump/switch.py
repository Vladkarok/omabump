"""A switch: the app's package installed in place of one installed under
another name (--switch, or an Update the check offered as one). pacman
removes the old package only for a declared conflict, so the conflict is
read first (require_conflict); before pacman asks, the scripts the two
packages run as root are shown (show); after it, the old package must be
gone (confirm_replaced).
"""

import os
import re

from . import procs
from .text import term_safe_bytes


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


def conflicts(run, src, srcinfo=None):
    """0 when one of the two packages declares a conflict with the other
    (by name or by something the other provides), 1 when neither does
    (pacman would keep both), 2 when pacman or makepkg cannot say. src
    is the new package file, or with srcinfo (makepkg --printsrcinfo of
    the recipe, None when it failed) the recipe directory."""
    if os.path.isfile(src):
        r = procs.run([f"{run.env.tool_dir}/pacman", "-Qip", "--", src], timeout=60, kill_after=5,
                      env=procs.tool_env(), pass_err=True)
        if r.rc != 0:
            return 2
        new_c, new_p = qi_names("Conflicts With", r.text), qi_names("Provides", r.text)
    else:
        if srcinfo is None:
            return 2
        arch = run.net.arch
        arch_re = re.escape(arch) if re.fullmatch(r"[a-z0-9_]+", arch) else "[a-z0-9_]*"
        new_c = srcinfo_values(srcinfo, f"conflicts(_{arch_re})?")
        new_p = srcinfo_values(srcinfo, f"provides(_{arch_re})?")
    r = procs.run([f"{run.env.tool_dir}/pacman", "-Qi", "--", run.installed_name], env=procs.tool_env(),
                  pass_err=True)
    if r.rc != 0:
        return 2
    old_c, old_p = qi_names("Conflicts With", r.text), qi_names("Provides", r.text)
    if set([run.installed_name] + old_p) & set(new_c):
        return 0
    if set([run.pkg] + new_p) & set(old_c):
        return 0
    return 1


def require_conflict(run, src, srcinfo=None):
    rc = conflicts(run, src, srcinfo)
    if rc == 2:
        run.io.die(f"cannot read the conflicts {run.pkg} or {run.installed_name} declares; not switching")
    if rc == 1:
        run.io.refuse(f"neither {run.pkg} nor {run.installed_name} declares a conflict with the other, so pacman "
                      "would keep both; not switching")


def show(run, script, recipe_dir=None, srcinfo=None):
    """Before pacman replaces a differently named package: what the new
    package's install script and the old one's remove script will run,
    and where the app keeps its data. script is the package file (with
    no recipe_dir) or, before a build, the recipe's install file ("" for
    none), with the recipe directory and its srcinfo."""
    if not run.now.replaces_other:
        return
    io, pkg, old_name = run.io, run.pkg, run.installed_name
    io.out("")
    require_conflict(run, recipe_dir or script, srcinfo)
    io.out(f"pacman will ask to remove {old_name} for {pkg} (declared conflict); answer y to switch.")
    # A package file (no recipe directory), whatever its name: a vendor's
    # may not end in .pkg.tar, and its bytes are never shown raw.
    if recipe_dir is None:
        listed = procs.run([f"{run.env.tool_dir}/bsdtar", "-tf", script], timeout=60, kill_after=5,
                           pass_err=True, env=procs.tool_env())
        if listed.rc != 0:
            run.io.die(f"cannot read {script} to inspect its install script; not switching")
        if ".INSTALL" in listed.text.split("\n"):
            io.out(f"--- {pkg} install script (.INSTALL), run as root:")
            body = procs.run([f"{run.env.tool_dir}/bsdtar", "-xOf", script, ".INSTALL"], timeout=60, kill_after=5,
                             pass_err=True, env=procs.tool_env())
            if body.rc != 0:
                run.io.die(f"cannot read {pkg}'s install script from {script}; not switching")
            io.write_raw(term_safe_bytes(body.out))
            io.out("---")
        else:
            io.out(f"{pkg} has no install script.")
    elif script and os.path.isfile(script):
        io.out(f"--- {pkg} install script ({script.rsplit('/', 1)[-1]} in the recipe), run as root:")
        io.write_raw(term_safe_bytes(read_bytes(script)))
        io.out("---")
    else:
        io.out(f"{pkg}'s recipe has no install script.")
    run.env.pacman_paths()
    old = f"{run.env.pacman_local_dir}/{old_name}-{run.installed}/install"
    if os.path.isfile(old):
        io.out(f"--- {old_name}'s install script, its remove hooks run as root:")
        io.write_raw(term_safe_bytes(read_bytes(old)))
        io.out("---")
    else:
        io.out(f"{old_name} has no install script.")
    config = run.app.config_dir
    if config:
        io.out(f"{run.label} keeps its settings in {config}. pacman does not touch $HOME; whether {pkg} reads "
               "that directory the same way is up to the app.")
    else:
        io.out(f"pacman does not touch $HOME; whether {pkg} reads {old_name}'s settings is up to the app.")
    io.out("")


def confirm_replaced(run, expect):
    """After pacman installed expect in place of a package installed
    under another name: the old one must be gone. A conflict that names
    a version range lets pacman keep both, which is no switch."""
    if not run.now.replaces_other:
        return
    still = run.now.package(run.installed_name)
    if still:
        run.io.die(f"pacman installed {expect}, but {still} is still installed beside it (its conflict does not "
                   f"cover this version); remove it with: sudo pacman -R {run.installed_name}")
