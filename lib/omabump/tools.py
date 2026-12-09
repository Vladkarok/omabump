"""The tools a route needs on this machine: what Update on a repo row
(REPO_TOOLS) and Build now (OMARCHY_TOOLS) lack, and the line and parts
that say so."""

import os
import shutil
import sys

from . import procs
from .i18n import part, parts_cat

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


def tools_line(found):
    missing, pkgs = found
    if not missing:
        return ""
    return f"Missing: {', '.join(missing)}; sudo pacman -S --needed {' '.join(pkgs)}"


def tools_parts(found):
    missing, pkgs = found
    if not missing:
        return []
    return parts_cat(part("note.missing", ", ".join(missing)), part("note.installWith", " ".join(pkgs)))


def missing_tools():
    """(line, parts) of what building a recipe lacks."""
    found = tools_find(OMARCHY_TOOLS, ["python3"] if _python_old() else [])
    return tools_line(found), tools_parts(found)


def repo_missing():
    found = tools_find(REPO_TOOLS)
    return tools_line(found), tools_parts(found)
