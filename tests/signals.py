"""TERM and HUP as an exception, for the scripts in tests/: their finally
and with blocks then clean up on the way out, as a bash EXIT trap did,
where Python's default would end the process on the spot. INT is
KeyboardInterrupt already. .github/scripts keep a copy of their own, as
they import nothing from here; so does tests/verify-review, which runs
alone."""

import signal

SIGNALS = (signal.SIGTERM, signal.SIGHUP)


class Stopped(BaseException):
    """A BaseException, so that no `except Exception` takes it for a
    failure and goes on."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum

    @property
    def status(self):
        """The exit status of a process the signal ended, as a shell has it."""
        return 128 + self.signum


def _on_signal(signum, frame):
    # A second signal does not cut the clean-up of the first short.
    for sig in SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    raise Stopped(signum)


def stop_on_signals():
    for sig in SIGNALS:
        signal.signal(sig, _on_signal)
