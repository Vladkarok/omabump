"""What omabump-check and its --local refresh share: the exit that ends a
run with a status, a line on stderr, and the time stamps status.json
holds. It imports nothing of omabump, so check and local both import it
at the top."""

import datetime
import sys


class Exit(BaseException):
    """Ends the run with a status, as bash's exit does."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def err(line):
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


def now_iso(epoch=None):
    t = datetime.datetime.now() if epoch is None else datetime.datetime.fromtimestamp(epoch)
    return t.astimezone().isoformat(timespec="seconds")
