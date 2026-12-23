"""What is installed for the app while the installer runs, asked at the
moment, and what the panel showed for it: what the staging's guard asks
(staging.guard), and how a run ends when the route is behind the panel
(nothing_newer).
"""

from . import procs, state
from .apps import string_versions
from .installed import Installed
from .output import AlreadyInstalled
from .row import Stored
from .rules import row_newer
from .text import term_safe


class QueryError(Exception):
    """pacman did not say whether a package is installed: a database it
    cannot read, say, for which it fails as for a package that is not
    there. One line, terminal-safe."""


def asked(env, name):
    """"<name> <full version>" of name as pacman has it installed, asked
    now, by its path; None when pacman says that it is not (or names
    another package that provides it: only the exact name counts).
    QueryError when it says neither."""
    r = procs.run([f"{env.tool_dir}/pacman", "-Q", "--", name], env=procs.tool_env())
    if r.rc == 0:
        got, _, version = r.line.partition(" ")
        if got and version and len(version.split()) == 1:
            return r.line if got == name else None
    elif r.rc == 1 and f"error: package '{name}' was not found" in r.etext.split("\n"):
        return None
    said = " ".join(term_safe(r.eline or r.line).split())
    raise QueryError(f"cannot tell whether {name} is installed: pacman -Q failed (exit {r.rc})" +
                     (f": {said}" if said else ""))


class AskedNow(Installed):
    """installed_from as the installer reads it: pacman asked per name, at
    the moment, never a listing kept from earlier in the run."""

    def pacman_line(self, name):
        return asked(self.env, name)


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

    def package(self, name):
        """asked, of name; None for no name. Its QueryError ends the run
        (install.main, or Update all's route: Run._attempt), in the guard
        with the staged copies removed (staging.guard)."""
        return asked(self.env, name) if name else None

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

    def panel(self):
        """This app's row in the last check's status.json, read now
        (row.Stored), with nothing in it when there is none."""
        status = state.status_load(self.env.status_file)
        return Stored.read(status.row(self.pkg) if status is not None else {})

    def panel_newest(self, row=None):
        """The version the panel's row (row, else read now) offers this
        action, and where it is from ("repo", "feed"...): the one Update
        installs, even with the vendor ahead, else the row's latest, which
        is Build now's too."""
        row = self.panel() if row is None else row
        if self.action != "Build now" and row.update_version:
            return row.update_version, row.update_from
        return row.latest, row.version_from

    def panel_reached(self, have):
        """True when the version installed now has reached the one the
        panel offers (panel_newest), or the panel shows none; sets shown to
        it. mise rows compare as strings: they have reached it at the same
        version, at one that moved since the check, or when the row offered
        no update."""
        row = self.panel()
        newest, frm = self.panel_newest(row)
        self.shown = term_safe(newest)
        if not self.shown:
            return True
        if string_versions(self.source):
            return have == self.shown or have != term_safe(row.installed) or not row.update
        return not row_newer(self.shown, have, "repo" if frm == "repo" else "feed")

    def nothing_newer(self, have, what, said, hint=""):
        """The route reaches nothing newer than have, yet Update was
        pressed: the panel showed a newer one. When what is installed has
        reached it, nothing is left to do; else the route is behind the
        panel, and the run fails saying so."""
        if self.panel_reached(have):
            raise AlreadyInstalled(have)
        self.io.refuse(f"{what}, not the {self.shown} {said}; {self.action} cannot install it yet." +
                       (f" {hint}" if hint else ""))
