"""Helpers the checker's unit tests share: scratch directories, files,
programs faked on PATH, git for the repositories a test makes, and a Net
whose curl answers from a table."""

import contextlib
import json
import os
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from omabump import apps, feeds, procs

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def write(path, text, mode=None):
    """text (a str, bytes, or any other value as JSON) into path."""
    if not isinstance(text, (str, bytes)):
        text = json.dumps(text)
    with open(path, "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode("utf-8"))
    if mode is not None:
        os.chmod(path, mode)
    return path


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Scratch(unittest.TestCase):
    """A scratch directory of the test's own, self.dir."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.dir = self._dir.name
        self.lines = []

    def tearDown(self):
        self._dir.cleanup()

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def put(self, name, text, mode=None):
        path = self.path(name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        return write(path, text, mode)

    def program(self, name, script):
        """An executable shell script name in the scratch bin directory,
        which bin_path puts first on PATH."""
        os.makedirs(self.path("bin"), exist_ok=True)
        return write(self.path("bin", name), "#!/bin/sh\n" + script, 0o755)

    def bin_path(self):
        return mock.patch.dict(os.environ, {"PATH": self.path("bin") + ":" + os.environ.get("PATH", "/usr/bin:/bin")})


@contextlib.contextmanager
def quiet_stderr():
    """fd 2 into a scratch file: what a command writes there itself."""
    with tempfile.TemporaryFile() as tmp:
        saved = os.dup(2)
        os.dup2(tmp.fileno(), 2)
        try:
            yield
        finally:
            os.dup2(saved, 2)
            os.close(saved)


@contextlib.contextmanager
def tz(name):
    """The local time zone set to name, as TZ= in the environment."""
    try:
        with mock.patch.dict(os.environ, {"TZ": name}):
            time.tzset()
            yield
    finally:
        time.tzset()


def git_env(home):
    """os.environ for a git that reads no config of the caller's."""
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    e.update({"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, "config"), "GIT_CONFIG_GLOBAL": "/dev/null",
              "GIT_CONFIG_NOSYSTEM": "1"})
    return e


def tgit(*args, cwd=None):
    """git, quiet and with a test author, for the repositories the tests
    make; its stdout, stripped."""
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main",
                        "-c", "advice.detachedHead=false", "-c", "protocol.file.allow=always"] + list(args),
                       cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL, check=True, timeout=60)
    return r.stdout.strip()


class ServedNet(feeds.Net):
    """A Net whose curl answers from served, by the last argument (the
    URL): a str or bytes body (exit 0), or an int (curl's exit, no body).
    Each call's arguments go to calls, as one string."""

    def __init__(self, served=None, arch="x86_64", api_left=None):
        super().__init__(arch)
        self.served = served if served is not None else {}
        self.calls = []
        self.sizes = []
        if api_left is not None:
            self._api_left = api_left

    def fetch(self, args, max_time=30, max_size="8M", stdout_file=None):
        self.calls.append(" ".join(args))
        self.sizes.append(max_size)
        got = self.served.get(args[-1], 22)
        if isinstance(got, int):
            return procs.Result(got, b"", b"")
        return procs.Result(0, got if isinstance(got, bytes) else got.encode("utf-8"), b"")


def make_app(entry=None, **fields):
    """An App of the app table from an apps.json entry (a dict, with
    fields over it), as apps_table reads one; an App as it is."""
    if isinstance(entry, apps.App):
        return entry
    return apps.App.from_entry({**(entry or {}), **fields})
