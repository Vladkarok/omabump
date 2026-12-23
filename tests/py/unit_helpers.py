"""Helpers the checker's unit tests share: scratch directories, files,
programs faked on PATH, git for the repositories a test makes, and a Net
whose curl answers from a table."""

import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from omabump import apps, feeds, procs, repo
from omabump.row import MiseNewest, Newest, RepoReading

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
def signals_armed():
    """The installer's signals armed in this process, as install.main arms
    them, and put back as they were."""
    old = [(s, signal.getsignal(s)) for s in procs._SIGNALS]
    procs.stop_on_signals()
    try:
        yield
    finally:
        procs._armed = procs._in_ending = procs._int_survived = False
        procs._held_ending = None
        for sig, handler in old:
            signal.signal(sig, handler)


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


def ssh_key(path):
    """A new Ed25519 key at path, with no passphrase; its public half, as
    "<type> <key>"."""
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", path], check=True,
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    with open(path + ".pub") as f:
        return " ".join(f.read().split()[:2])


class ServedNet(feeds.Net):
    """A Net whose curl answers from served, by the last argument (the
    URL): a str or bytes body (exit 0), or an int (curl's exit, no body).
    Each call's arguments go to calls, as one string."""

    def __init__(self, served=None, arch="x86_64", api_left=None):
        super().__init__(arch)
        self.served = served if served is not None else {}
        self.calls = []
        self.sizes = []
        self.prefetched = []
        if api_left is not None:
            self._api_left = api_left

    def prefetch(self, requests, max_time=30):
        """Downloads nothing: each fetch answers from served as it comes.
        The requests go to prefetched, as (args joined, max_size)."""
        self.prefetched += [(" ".join(args), max_size) for args, max_size in requests]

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


class FakeHere:
    """row.Here with its answers given: every tool there but missing, the
    repo route's and Build now's lacks as given, Omabump in its own clone
    unless not, and the packages pacman says came from a synced repo (sync)
    or none (aur)."""

    def __init__(self, arch="x86_64", missing=(), repo_tools=(), build_tools=(), own_clone=True,
                 sync=(), aur=(), rollback=None):
        self.arch, self.missing, self.own = arch, missing, own_clone
        self._repo_tools, self._build_tools, self.sync, self.aur = list(repo_tools), list(build_tools), sync, aur
        self._rollback = dict(rollback or {})

    def has(self, tool):
        return tool not in self.missing

    def has_7z(self):
        return self.has("7z")

    def repo_tools(self):
        return self._repo_tools

    def build_tools(self):
        return self._build_tools

    def own_clone(self):
        return self.own

    def from_sync_repo(self, name):
        return name in self.sync

    def from_aur(self, name):
        return name in self.aur

    def rollback_version(self, name, installed, companions=()):
        return self._rollback.get(name, "")


class Given:
    """row.Readings with what the network said given, as a check reads it:
    the feed's newest version (latest), or with feed_error the last known
    one, stale; mise's answer (a dict as Mise.row makes it); Omarchy's repo
    ("ready" with repo_version, "none" or "failed", whose error is
    repo_error); and why the recipe cannot build (recipe, a note's parts),
    noting each row it is asked for (recipe_asked)."""

    def __init__(self, here=None, latest="", feed_error="", tag="", mise=None, repo_state="ready", repo_version="",
                 repo_error="", recipe=()):
        self.here = here or FakeHere()
        # The rows whose recipe was asked for, by pkg.
        self.recipe_asked = []
        self.latest, self.feed_error, self.tag, self.mise_answer = latest, feed_error, tag, mise
        self.repo_state, self.repo_version, self.recipe_why = repo_state, repo_version, list(recipe)
        self.repo_error = repo_error if repo_state == "failed" else ""

    def mise(self, row, stored):
        m = self.mise_answer
        return MiseNewest(m["latest"], m["from"], feed_error=m["feed_error"],
                          note_parts=m["note_parts"], route_ok=m["route_ok"], mise_update=m["mise_update"],
                          unchecked=m["unchecked"])

    def newest(self, row, stored):
        if self.feed_error:
            return Newest(self.latest, "feed", stale=True, feed_error=self.feed_error)
        return Newest(self.latest, "feed", feed_read=True, feed_tag=self.tag)

    def repo(self, row, stored):
        version = self.repo_version if self.repo_state == "ready" else ""
        why = []
        if self.repo_state == "none":
            why = repo.no_repo()
        elif self.repo_state == "ready" and not version:
            why = repo.repo_has_no(row.pkg)
        return RepoReading(row.latest, version, self.repo_state == "failed", why, row.stale, row.feed_error)

    def recipe(self, row, stored):
        self.recipe_asked.append(row.pkg)
        return self.recipe_why
