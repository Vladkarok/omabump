"""What is installed for the app while the installer runs, asked at the
moment, and what the panel showed for it: the one guard the staging asks
before sudo and again before pacman (guard), and how a run ends when
something else got there first (AlreadyInstalled) or the route is behind
the panel (nothing_newer).
"""

from . import procs, state
from .apps import string_versions
from .installed import Installed
from .output import AlreadyInstalled
from .row import Stored
from .rules import row_newer
from .text import term_safe
from .vercmp import newer


def asked(env, name):
    """"<name> <full version>" of name as pacman has it installed, asked
    now, by its path; None when it is not. Only the exact name counts."""
    r = procs.run([f"{env.tool_dir}/pacman", "-Q", "--", name], capture_err=False, env=procs.tool_env())
    return r.line if r.rc == 0 and r.line.split(" ", 1)[0] == name else None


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
        """asked, of name; None for no name."""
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

    def guard(self, full, after, before=None):
        """The one rule for what pacman has now, asked once the package is
        in hand and again right before pacman. Returns when full may be
        installed. When pacman has what this install would leave (the
        package at full, or newer since the run started; on a
        replacement, the other name gone too), something else got there
        first: AlreadyInstalled. When what the run
        started with changed meanwhile to something else, or why_not
        refuses full, the run refuses with why and after. before runs
        before either end (the staged copy removed)."""
        name = self.installed_name or self.pkg
        was = f"{name} {self.installed}" if self.installed else None
        now = self.package(name)
        if now is None and self.replaces_other:
            # The old name gone: what took its place, if anything.
            now = self.package(self.pkg)
        have = now.split(" ", 1)[1] if now and now.startswith(f"{self.pkg} ") else None
        # Newer counts only when it came meanwhile: an Update pressed on
        # something newer already is refused below, as before.
        done = have is not None and (have == full or (now != was and not newer(full, have)))
        if not done:
            if now != was:
                why = f"{was or 'nothing'} changed to {now or 'nothing'} while this run worked"
            else:
                why = self.why_not(full)
            if why is None:
                return
        if before is not None:
            before()
        if done:
            raise AlreadyInstalled(have)
        end = after() if callable(after) else after
        self.io.refuse(f"{why}; {end}")

    def panel(self):
        """This app's row in the last check's status.json, read now
        (row.Stored), with nothing in it when there is none."""
        status = state.status_load(self.env.status_file)
        return Stored.read(status.row(self.pkg) if status is not None else {})

    def panel_newest(self, row=None):
        """The version the panel's row (row, else read now) offers this
        action, and where it is from ("repo", "feed"...): Omarchy's repo's
        when Update installs from there, even with the vendor ahead, else
        the row's latest."""
        row = self.panel() if row is None else row
        if self.action != "Build now" and row.installable and row.repo_version:
            return row.repo_version, "repo"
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
