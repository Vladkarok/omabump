"""The tools a route needs on this machine: what Update on a repo row
(REPO_TOOLS) and Build now (OMARCHY_TOOLS) lack, as a note (parts), and
what the installer says of it (require_tools)."""

import os
import shutil
import sys

from . import procs
from .i18n import english, part, parts_cat

OMARCHY_TOOLS = (("makepkg", "base-devel"), ("git", "git"), ("jq", "jq"), ("python3", "python"),
                 ("bsdtar", "libarchive"), ("vercmp", "pacman"), ("curl", "curl"), ("sudo", "base-devel"))
REPO_TOOLS = (("sudo", "base-devel"), ("curl", "curl"), ("gpg", "gnupg"), ("bsdtar", "libarchive"),
              ("vercmp", "pacman"))


def _python_old():
    """A python3 on PATH older than 3.11."""
    found = shutil.which("python3")
    if found is None:
        return False
    if os.path.realpath(found) == os.path.realpath(sys.executable):
        return sys.version_info < (3, 11)
    # The python3 found on PATH, as the launcher finds it.
    r = procs.run(["python3", "-c", "import sys; sys.exit(sys.version_info < (3, 11))"], capture_err=False)
    return r.rc != 0


def tools_find(tools, extra=()):
    missing = [t for t, _ in tools if shutil.which(t) is None] + list(extra)
    pkgs = []
    for t in missing:
        for name, pkg in tools:
            if t == name and pkg not in pkgs:
                pkgs.append(pkg)
    return missing, pkgs


def tools_parts(found):
    """The note of tools_find's answer: what is missing, and the packages
    that install it; [] for nothing missing."""
    missing, pkgs = found
    if not missing:
        return []
    return parts_cat(part("note.missing", ", ".join(missing)), part("note.installWith", " ".join(pkgs)))


def missing_tools():
    """The note (parts) of what building a recipe lacks, [] for none."""
    return tools_parts(tools_find(OMARCHY_TOOLS, ["python3"] if _python_old() else []))


def repo_missing():
    """The note (parts) of what Update on a repo row lacks, [] for none."""
    return tools_parts(tools_find(REPO_TOOLS))


def require_tools(run, parts, what):
    """Ends the run, saying what to install, when parts (missing_tools'
    or repo_missing's note) says a tool it needs is missing."""
    if not parts:
        return
    run.io.err(f"omabump: {what} needs tools that are missing.")
    run.io.err(english(parts[:1]))
    run.io.err(f"Install them with: {english(parts[1:])}")
    run.io.exit(1)
