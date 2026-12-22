"""What the installer says, and how a run ends.

A run ends by raising: Stop with its exit status (exit, die, refuse, and
--prepare's prepare_stop), AlreadyInstalled when something else installed
the version meanwhile, procs.Signalled on TERM, INT or HUP. Each is a
BaseException, so that no `except Exception` on the way catches it, and
every with block it passes cleans up what it holds (install.main says how
each ends the process).
"""

import sys

from . import procs
from .text import term_safe


class Stop(BaseException):
    """Ends the run with an exit status, as bash's exit does."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code

    @property
    def cancelled(self):
        """The status is a stopped command's (128 and HUP, INT, QUIT or
        TERM): mise's, say, when Ctrl-C ended it."""
        return self.code in (129, 130, 131, 143)


class Declined(Stop):
    """A Stop because sudo or pacman did not do what the run asked of it:
    you answered n, gave no password, or it failed (their exit status is
    the same). Update all, which goes on past a route that fails, stops at
    this one: it does not ask again for what you may just have refused."""


class AlreadyInstalled(BaseException):
    """The version the panel showed is installed already (something else
    updated the app since the last check): once the run has cleaned up,
    it says so, refreshes the panel and exits 0. have is that version."""

    def __init__(self, have):
        super().__init__(have)
        self.have = have


def one_line(text):
    """Text from a file of yours shown on one line: terminal-safe, tabs
    and line breaks as blanks, no blank at the end."""
    return term_safe(text).replace("\t", " ").replace("\n", " ").rstrip(" ")


class Output:
    """The run's lines on stdout and stderr, and its ends. With prepare
    (--prepare), refuse and prepare_stop say what a run would do and end
    with 0 instead.

    A line the terminal can no longer take (EIO once it has hung up) is
    lost, as bash's echo loses it, and the run goes on: on its way out it
    still has records to write and copies to remove."""

    def __init__(self, prepare=False):
        self.prepare = prepare

    def out(self, *lines):
        for line in lines:
            try:
                sys.stdout.write(line + "\n")
            except OSError:
                pass

    def err(self, line):
        try:
            sys.stderr.write(line + "\n")
        except OSError:
            pass

    def write_raw(self, data):
        """Bytes to stdout as they are (made terminal-safe by the caller)."""
        try:
            sys.stdout.flush()
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        except OSError:
            pass

    def exit(self, code):
        """Ends the run with code; from here a signal no longer changes
        that (procs.ending)."""
        procs.ending()
        raise Stop(code)

    def die(self, msg):
        self.err(f"omabump: {msg}")
        self.exit(1)

    def declined(self, msg):
        """die, when sudo or pacman was asked and did not do it (Declined)."""
        self.err(f"omabump: {msg}")
        procs.ending()
        raise Declined(1)

    def prepare_stop(self, *lines):
        """Where --prepare stops: prints what the run would do or say from
        here and ends with 0. A real run goes on past it."""
        if not self.prepare:
            return
        self.out(*lines)
        self.exit(0)

    def refuse(self, msg):
        """Ends a run that cannot install, or with --prepare says what it
        would refuse."""
        self.prepare_stop(f"Would refuse: {msg}")
        self.die(msg)
