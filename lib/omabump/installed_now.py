"""What is installed for the app while the installer runs, asked at the
moment, and what the panel showed for it: the version guards every route
keeps before it installs, and how a run ends when something else got
there first (AlreadyInstalled) or the route is behind the panel
(nothing_newer).
"""

from . import procs, state
from .apps import string_versions
from .installed import Installed
from .output import AlreadyInstalled
from .rules import row_newer
from .text import term_safe
from .vercmp import newer


class AskedNow(Installed):
    """installed_from as the installer reads it: pacman asked per name, at
    the moment, never a listing kept from earlier in the run."""

    def pacman_line(self, name):
        r = procs.run(["pacman", "-Q", "--", name], capture_err=False)
        if r.rc != 0:
            return None
        line = r.text.rstrip("\n")
        return line if line.split(" ", 1)[0] == name else None


def _field(row, name):
    """A field of a status.json row on one line, terminal-safe; true or
    false for a flag; "" for anything else."""
    v = row.get(name)
    if isinstance(v, bool):
        return "true" if v else "false"
    if not isinstance(v, str):
        return ""
    return term_safe(v.split("\n", 1)[0])


class InstalledNow:
    """The app's package as pacman has it now, against what the run started
    with (installed_name at installed) and the row the panel shows. switch
    and action are the request's (--switch; "Update" or "Build now")."""

    def __init__(self, env, io, pkg, source, installed_name, installed, switch=False, action="Update"):
        self.env, self.io = env, io
        self.pkg, self.source = pkg, source
        self.installed_name, self.installed = installed_name, installed
        self.switch, self.action = switch, action
        # The panel's version, as panel_reached last read it.
        self.shown = ""

    def package(self, *names):
        """"<name> <full version>" of the first of names pacman has
        installed, asked now; None when none is. Only exact names count."""
        for name in names:
            if not name:
                continue
            r = procs.run(["pacman", "-Q", "--", name], capture_err=False)
            if r.rc != 0:
                continue
            line = r.text.rstrip("\n")
            if line.split(" ", 1)[0] == name:
                return line
        return None

    @property
    def replaces_other(self):
        """The install replaces a package installed under another name:
        --switch, or an Update the check offered as one."""
        return self.installed_name != "" and self.installed_name != self.pkg

    def version(self):
        """The full version installed now under the installed name, else
        the one the run started with."""
        now = self.package(self.installed_name)
        return now.split(" ", 1)[1] if now else self.installed

    def why_not(self, full):
        """Why the full version cannot be installed over what pacman has
        now (Update needs it newer, --switch at least as new), or None. A
        run that replaces a package installed under another name reads both
        names: something else may have put the package in meanwhile."""
        now = self.package(self.installed_name)
        if now:
            have = now.split(" ", 1)[1]
            if self.switch and newer(have, full):
                return f"{full} is older than the installed {now}"
            if not self.switch and not newer(full, have):
                return f"{full} is not newer than the installed {now}"
        if self.replaces_other:
            other = self.package(self.pkg)
            if other and not newer(full, other.split(" ", 1)[1]):
                return f"{self.pkg} is installed now, at {other.split(' ', 1)[1]}, which {full} is not newer than"
        return None

    def check(self, full, after):
        """why_not, once the package is in hand: ends the run when what is
        installed has moved (moved)."""
        why = self.why_not(full)
        if why is not None:
            self.moved(why, after)

    def moved(self, why, after):
        """Ends a run whose version why_not refused: installed meanwhile
        at what the panel showed, nothing is left to do; else it dies with
        why and after."""
        have = self.version()
        if not self.switch and self.panel_reached(have):
            raise AlreadyInstalled(have)
        self.io.die(f"{why}; {after}")

    def panel(self):
        """This app's row in the last check's status.json, read now; {}
        when there is none."""
        status = state.status_load(self.env.status_file)
        return status.row(self.pkg) if status is not None else {}

    def panel_row(self, name):
        """One field of the panel's row, as _field reads it."""
        return _field(self.panel(), name)

    def panel_reached(self, have):
        """True when the version installed now has reached the one the
        panel shows for this app (the row's latest from the last check), or
        the panel shows none; sets shown to it. mise rows compare as
        strings: they have reached it at the same version, at one that
        moved since the check, or when the row offered no update."""
        row = self.panel()
        self.shown = _field(row, "latest")
        if not self.shown:
            return True
        if string_versions(self.source):
            return (have == self.shown or have != _field(row, "installed")
                    or _field(row, "updateAvailable") != "true")
        frm = "repo" if _field(row, "versionFrom") == "repo" else "feed"
        return not row_newer(self.shown, have, frm)

    def nothing_newer(self, have, what, said, hint=""):
        """The route reaches nothing newer than have, yet Update was
        pressed: the panel showed a newer one. When what is installed has
        reached it, nothing is left to do; else the route is behind the
        panel, and the run fails saying so."""
        if self.panel_reached(have):
            raise AlreadyInstalled(have)
        self.io.refuse(f"{what}, not the {self.shown} {said}; {self.action} cannot install it yet." +
                       (f" {hint}" if hint else ""))
