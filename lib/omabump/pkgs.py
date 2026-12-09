"""The tools a route needs, the omarchy-pkgs clone (its lock, its fetch and
the recipes read from it with git show), the release-age hold
(seen_since, build_hold), and what a check reads of the recipes
(Recipes)."""

import fcntl
import os
import re
import shutil
import sys
import time

from . import jsonio, procs, state
from .i18n import part, parts_cat

OMARCHY_TOOLS = (("makepkg", "base-devel"), ("git", "git"), ("jq", "jq"), ("python3", "python"),
                 ("bsdtar", "libarchive"), ("vercmp", "pacman"), ("curl", "curl"), ("sudo", "base-devel"))
REPO_TOOLS = (("sudo", "base-devel"), ("curl", "curl"), ("gpg", "gnupg"), ("bsdtar", "libarchive"),
              ("vercmp", "pacman"))
PKGS_URL = "https://github.com/omacom/omarchy-pkgs.git"
GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
            "-c", "protocol.https.allow=always", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]
_AGE = re.compile(r"([0-9]{1,9})([smhd]?)")


# --- tools -----------------------------------------------------------------------


def _python_old():
    """A python3 on PATH older than 3.11."""
    found = shutil.which("python3")
    if found is None:
        return False
    if os.path.realpath(found) == os.path.realpath(sys.executable):
        return sys.version_info < (3, 11)
    r = procs.run([found, "-c", "import sys; sys.exit(sys.version_info < (3, 11))"], capture_err=False)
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


# --- the clone -------------------------------------------------------------------


def tail1(text):
    """`tail -1` of the text, as $(...) keeps it: its last line."""
    if text.endswith("\n"):
        text = text[:-1]
    return text.rsplit("\n", 1)[-1]


class Clone:
    """The omarchy-pkgs clone as a check reads it."""

    def __init__(self, env, pins):
        self.env = env
        self.pins = pins
        self.base = pins.base
        self._http = None
        self._lock_fd = None

    # git ----------------------------------------------------------------------

    def http_settings(self):
        if self._http is None:
            pairs = []
            for scope in ("--system", "--global"):
                r = procs.run(["git", "config", scope, "--get-regexp", r"^http\."], capture_err=False)
                for line in r.text.split("\n"):
                    key, _, value = line.partition(" ")
                    if key:
                        pairs.append((key, value))
            self._http = pairs
        return self._http

    def git(self, *args, cwd_clone=True):
        pairs = self.http_settings()
        env = {"GIT_CONFIG_COUNT": str(len(pairs)), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}
        for i, (k, v) in enumerate(pairs):
            env[f"GIT_CONFIG_KEY_{i}"] = k
            env[f"GIT_CONFIG_VALUE_{i}"] = v
        pre = ["-C", self.env.pkgs_dir] if cwd_clone else []
        return procs.run(["git"] + GIT_SAFE + pre + list(args), timeout=300, kill_after=10,
                         env=procs.base_env(env, drop=("GIT_CONFIG_PARAMETERS",)))

    # the lock -----------------------------------------------------------------

    def take_lock(self, wait=0.0):
        """The clone's lock, waiting up to wait seconds for it. A lock that
        cannot be opened reads as busy, as a failed `exec 8>` makes
        its flock fail."""
        try:
            os.makedirs(self.env.cache_dir, exist_ok=True)
        except OSError:
            pass
        try:
            fd = os.open(self.env.pkgs_lock, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)
        except OSError:
            return False
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() < deadline:
                    time.sleep(0.2)
                    continue
                os.close(fd)
                return False
            except OSError:
                os.close(fd)
                return False
        self._lock_fd = fd
        return True

    def drop_lock(self):
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    # the fetch ----------------------------------------------------------------

    def fetch(self):
        """pkgs_fetch: (commit or None, what it printed on stderr)."""
        err = []
        d = self.env.pkgs_dir
        git_dir = os.path.join(d, ".git")
        if os.path.isdir(git_dir):
            r = self.git("remote", "get-url", "origin")
            if r.line != PKGS_URL:
                err.append(f"the omarchy-pkgs clone's origin is not {PKGS_URL}; making it again\n")
                _remove(d)
        if not os.path.isdir(git_dir):
            _remove(d)
            r = self.git("init", "-q", "--", d, cwd_clone=False)
            err.append(r.text + r.etext)
            ok = r.rc == 0
            if ok:
                r = self.git("remote", "add", "origin", PKGS_URL)
                err.append(r.text + r.etext)
                ok = r.rc == 0
            if not ok:
                _remove(d)
                return None, "".join(err)
        if self.pins.follow:
            r = self.git("fetch", "-q", "--filter=blob:none", "origin", "--",
                         "+refs/heads/master:refs/remotes/origin/master")
            err.append(r.text + r.etext)
            if r.rc != 0:
                return None, "".join(err)
            r = self.git("rev-parse", "--verify", "-q", "refs/remotes/origin/master^{commit}")
            err.append(r.etext)
            if r.rc != 0:
                return None, "".join(err)
            return r.line, "".join(err)
        if not self.base:
            err.append(self.pins.error + "\n")
            return None, "".join(err)
        if self.git("cat-file", "-e", f"{self.base}^{{commit}}").rc != 0:
            r = self.git("fetch", "-q", "--filter=blob:none", "origin", "--", self.base)
            why = (r.text + r.etext).rstrip("\n")
            if r.rc != 0:
                r = self.git("fetch", "-q", "--filter=blob:none", "origin", "--", self.pins.ref)
                why = (r.text + r.etext).rstrip("\n")
            if self.git("cat-file", "-e", f"{self.base}^{{commit}}").rc != 0:
                tail = f": {tail1(why)}" if why else ""
                err.append(f"pinned omarchy-pkgs commit {self.base[:12]} is unreachable{tail}\n")
                return None, "".join(err)
        return self.base, "".join(err)

    # recipes ------------------------------------------------------------------

    def has(self, rev, pkg, path):
        """0 the file is in the recipe, 1 it is not, 2 (with the reason)
        the tree could not be read."""
        r = self.git("ls-tree", rev, "--", f"pkgbuilds/{pkg}/{path}")
        if r.rc != 0:
            return 2, f"could not read the omarchy-pkgs tree at {rev[:12]}"
        words = r.text.split("\n", 1)[0].split()
        return (0 if len(words) > 1 and words[1] == "blob" else 1), ""

    def file(self, rev, pkg, path):
        """(rc, text, reason): rc 0 the file, 1 not in the recipe, 2 not
        read."""
        rc, why = self.has(rev, pkg, path)
        if rc:
            return rc, "", why
        r = self.git("show", f"{rev}:pkgbuilds/{pkg}/{path}")
        if r.rc == 0:
            return 0, r.line, ""
        err = r.eline
        tail = f": {tail1(err)}" if err else ""
        return 2, "", f"could not read pkgbuilds/{pkg}/{path} at {rev[:12]}{tail}"

    def file_bytes(self, rev, pkg, path):
        """file, as the bytes git show prints."""
        rc, why = self.has(rev, pkg, path)
        if rc:
            return rc, b"", why
        r = self.git("show", f"{rev}:pkgbuilds/{pkg}/{path}")
        if r.rc == 0:
            return 0, r.out, ""
        err = r.eline
        tail = f": {tail1(err)}" if err else ""
        return 2, b"", f"could not read pkgbuilds/{pkg}/{path} at {rev[:12]}{tail}"

    def blocker(self, rev, pkg):
        """(key or "", reason): the key of why the recipe cannot follow its
        vendor; reason set when it could not be read."""
        rc, why = self.has(rev, pkg, "PKGBUILD")
        if rc == 1:
            return "build.noRecipe", ""
        if rc:
            return None, why
        rc, meta, why = self.meta(rev, pkg)
        if rc >= 2:
            return None, why
        if meta.get("sync") is False:
            return "build.noWatchSync", ""
        rc, why = self.has(rev, pkg, ".omarchy/upstream.sh")
        if rc == 0:
            return "", ""
        if rc == 2:
            return None, why
        # omarchy-pkgs' own tools ask jq -e .upstream: any value but null
        # and false is a watch.
        if meta.get("upstream") not in (None, False):
            return "", ""
        return "build.noWatch", ""

    def meta(self, rev, pkg):
        """(rc, the recipe's .omarchy/package.json, reason) as file has it;
        {} when there is none, or it is no JSON object."""
        rc, text, why = self.file(rev, pkg, ".omarchy/package.json")
        if rc:
            return rc, {}, why
        try:
            doc = jsonio.loads(text)
        except jsonio.JsonError:
            doc = {}
        return 0, doc if isinstance(doc, dict) else {}, ""

    def release_age(self, rev, pkg):
        """(seconds or None, reason)."""
        rc, meta, why = self.meta(rev, pkg)
        if rc >= 2:
            return None, why
        age = meta.get("min_release_age")
        m = _AGE.fullmatch(str(age)) if isinstance(age, (str, int)) and not isinstance(age, bool) else None
        if not m:
            return 0, ""
        n = int(m.group(1))
        n *= {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
        return n, ""


def _remove(path):
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.unlink(path)
    except OSError:
        pass


# --- the release-age hold -------------------------------------------------------


def seen_since(env, pkg, version, now, run_tmp):
    """When the release version of pkg was first seen (epoch seconds), by
    seen.json; now, recorded there, when it was not."""
    seen = jsonio.read_object(env.seen_file)
    e = seen.get(pkg)
    at = e.get("at") if isinstance(e, dict) and e.get("version") == version else None
    if isinstance(at, int) and not isinstance(at, bool) and 0 <= at < 10 ** 12:
        return at
    seen[pkg] = {"version": version, "at": now}
    state.save_json(seen, env.seen_file, run_tmp or env.state_dir)
    return now


def build_hold(env, pkg, version, age, now, run_tmp):
    """(clause, parts) of a recipe's release-age window, ("", []) once
    it has passed or with none."""
    if age <= 0:
        return "", []
    ends = seen_since(env, pkg, version, now, run_tmp) + age
    if now >= ends:
        return "", []
    hours = (age + 3599) // 3600
    when = time.strftime("%b %-d %H:%M", time.localtime(ends))
    return (f"omarchy-pkgs holds new releases for {hours} h, Build now from {when}",
            [{"key": "build.hold", "args": [str(hours), {"date": ends}]}])


def recipe_blocker_text(key, pkg):
    return {"build.noRecipe": f"No {pkg} recipe in omarchy-pkgs",
            "build.noWatchSync": "Repo recipe has no upstream watch yet (sync: false)",
            "build.noWatch": "Repo recipe has no upstream watch yet"}.get(key, "")


def recipe_blocker_parts(key, pkg):
    if key == "build.noRecipe":
        return part(key, pkg)
    if key in ("build.noWatchSync", "build.noWatch"):
        return part(key)
    return []


# --- what a check reads of the recipes -----------------------------------------------

PKGS_BUSY_NOTE = "The omarchy-pkgs clone is busy with an update; Build now reads its recipe when asked"


class Recipes:
    """The recipes a check reads, for the rows Build now could build: the
    clone fetched once, at the first recipe asked for, under its lock.
    commit is the commit it read (the last check's until then), error and
    note (with their parts) what status.json's omarchyPkgs says of it."""

    def __init__(self, env, pins, commit, run_tmp):
        self.env, self.run_tmp = env, run_tmp
        self.clone = Clone(env, pins)
        self.commit = commit
        self.error = self.note = ""
        self.error_parts, self.note_parts = [], []
        self._state = ""

    def _ready(self):
        if not self._state:
            if not self.clone.take_lock():
                self._state = "busy"
                self.note, self.note_parts = PKGS_BUSY_NOTE, part("note.pkgsBusy")
            else:
                commit, errtext = self.clone.fetch()
                self.commit = commit or ""
                if commit is not None:
                    self._state = "ready"
                    self.clone.base = commit
                else:
                    self._state = "failed"
                    last = tail1(errtext)
                    self.error = f"Could not fetch omarchy-pkgs: {last}"
                    self.error_parts = part("build.pkgsFetchFailed", last)
                self.clone.drop_lock()
        return self._state == "ready"

    def why_not(self, pkg, version, now):
        """(clause, parts): why the recipe cannot build pkg's version at now
        (epoch seconds: a recipe blocker, a release-age hold, the clone or the recipe
        unreadable), ("", []) when it can or the clone is busy."""
        if not self._ready():
            if self._state != "busy":
                return self.error, self.error_parts
            return "", []
        base = self.clone.base
        blocker, why = self.clone.blocker(base, pkg)
        age = None
        if blocker == "":
            age, why = self.clone.release_age(base, pkg)
        if blocker is None or (blocker == "" and age is None):
            return f"Could not read Omarchy's {pkg} recipe: {why}", part("build.recipeUnreadable", pkg, why)
        if blocker:
            return recipe_blocker_text(blocker, pkg), recipe_blocker_parts(blocker, pkg)
        return build_hold(self.env, pkg, version, age, now, self.run_tmp)
