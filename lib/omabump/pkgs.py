"""The omarchy-pkgs clone (its lock, its fetch and the recipes read from it
with git show), the release-age hold
(seen_since, build_hold), and what a check reads of the recipes
(Recipes)."""

import fcntl
import os
import re
import shutil
import stat
import time

from . import jsonio, procs, state
from .i18n import english, part
from .text import term_safe

PKGS_URL = "https://github.com/omacom/omarchy-pkgs.git"
# A key of yours git forwards to the clone's calls: http.* only, with no
# control character (a URL subsection may hold a space).
HTTP_KEY = re.compile(r"http\.[^\x00-\x1f\x7f]+")

GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
            "-c", "protocol.https.allow=always", "-c", "gc.auto=0", "-c", "maintenance.auto=false"]
GIT_ENV_DROP = ("GIT_CONFIG_PARAMETERS", "GIT_GRAFT_FILE", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_INDEX_FILE", "GIT_NAMESPACE",
                "GIT_REPLACE_REF_BASE")
_AGE = re.compile(r"([0-9]{1,9})([smhd]?)")
# The clone's own .git/config holds what git init, remote add and a
# blobless fetch write, and nothing else: a key outside these (a filter or
# diff driver, a credential helper, core.pager, core.sshCommand,
# core.fsmonitor, an include) could have git run a command of its choosing.
# Section and key as git compares them (lower case), the subsection as
# written.
CLONE_CONFIG = {
    ("core", None): {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "ignorecase",
                     "precomposeunicode", "symlinks"},
    ("extensions", None): {"objectformat", "refstorage", "partialclone"},
    ("remote", "origin"): {"url", "fetch", "promisor", "partialclonefilter"},
}
_SECTION = re.compile(r'\[([A-Za-z0-9.-]+)(?: +"((?:[^"\\\n]|\\.)*)")?\][ \t]*([#;].*)?')
_KEY = re.compile(r"([A-Za-z][A-Za-z0-9-]*)[ \t]*(=.*)?")


def clone_config_why_not(git_dir):
    """Why the clone's git configuration could have git run a command, or
    None when it holds only CLONE_CONFIG's keys (or there is no clone):
    a .git that is a plain directory, with no commondir (a configuration
    elsewhere), a config read strictly (a line this cannot read, an
    include, a key outside the list), no info/attributes (attributes
    git reads for every path, filters and diff drivers among them), and
    no info/grafts or refs/replace (another parent for a commit, so
    another answer to which commit is on origin's history)."""
    try:
        st = os.lstat(git_dir)
    except FileNotFoundError:
        return None
    except OSError:
        return "git configuration cannot be read"
    if not stat.S_ISDIR(st.st_mode):
        return "git directory is not a directory"
    # Where git would read another configuration from: a commondir (a
    # worktree's), which config does not show.
    if os.path.lexists(os.path.join(git_dir, "commondir")):
        return "git directory has a commondir"
    if os.path.lexists(os.path.join(git_dir, "info", "attributes")):
        return "git configuration has info/attributes"
    # What could make git report another history: grafts, and replace refs
    # (which GIT_NO_REPLACE_OBJECTS turns off as well).
    if os.path.lexists(os.path.join(git_dir, "info", "grafts")):
        return "git directory has info/grafts"
    if os.path.lexists(os.path.join(git_dir, "refs", "replace")) or _packed_replace(git_dir):
        return "git directory has refs/replace"
    try:
        with open(os.path.join(git_dir, "config"), "rb") as f:
            text = f.read(65537).decode("utf-8")
    except FileNotFoundError:
        # git then reads only your own configuration and the system's.
        return None
    except (OSError, UnicodeDecodeError):
        return "git configuration cannot be read"
    if len(text) > 65536:
        return "git configuration is larger than 64 KiB"
    section = None
    for raw in text.split("\n"):
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.endswith("\\"):
            return "git configuration has a line Omabump does not read"
        m = _SECTION.fullmatch(line)
        if m:
            section = (m.group(1).lower(), m.group(2))
            if section not in CLONE_CONFIG:
                return f"git configuration has a [{term_safe(line[1:-1])}] section Omabump does not set"
            continue
        m = _KEY.fullmatch(line)
        if not m or section is None:
            return "git configuration has a line Omabump does not read"
        if m.group(1).lower() not in CLONE_CONFIG[section]:
            return f"git configuration sets {term_safe(section[0])}.{term_safe(m.group(1))}, which Omabump does not set"
    return None


def _packed_replace(git_dir):
    """packed-refs names a ref under refs/replace/ (or cannot be read)."""
    try:
        with open(os.path.join(git_dir, "packed-refs"), "rb") as f:
            for line in f:
                if b" refs/replace/" in line:
                    return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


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
                # NUL-separated records, "key\nvalue": a value may hold a
                # newline, which must not start a key of its own. A key
                # written with no value ("sslVerify" alone) has no newline
                # and means true; handed on empty it would read as false.
                r = procs.run(["git", "config", scope, "--includes", "--null", "--get-regexp", r"^http\."],
                              capture_err=False)
                for rec in r.text.split("\0"):
                    key, nl, value = rec.partition("\n")
                    if HTTP_KEY.fullmatch(key):
                        pairs.append((key, value if nl else "true"))
            self._http = pairs
        return self._http

    def git(self, *args, cwd_clone=True):
        pairs = self.http_settings()
        env = {"GIT_CONFIG_COUNT": str(len(pairs)), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_NO_REPLACE_OBJECTS": "1", "GIT_ALLOW_PROTOCOL": "https", "GIT_TERMINAL_PROMPT": "0"}
        for i, (k, v) in enumerate(pairs):
            env[f"GIT_CONFIG_KEY_{i}"] = k
            env[f"GIT_CONFIG_VALUE_{i}"] = v
        # Nothing of yours names another repository, object store, index
        # or graft file for git to use instead of the clone's.
        env = procs.base_env(env, drop=GIT_ENV_DROP)
        if cwd_clone:
            # The clone's own configuration is held to CLONE_CONFIG before
            # every call: code that ran in it (the sync tool, the recipe's
            # hook) may have written to it.
            why = clone_config_why_not(os.path.join(self.env.pkgs_dir, ".git"))
            if why:
                return procs.Result(128, b"", f"omabump: the omarchy-pkgs clone's {why}; not running git there\n"
                                    .encode("utf-8", "surrogateescape"))
            return procs.run(["git", *GIT_SAFE, "-C", self.env.pkgs_dir, *args], timeout=300, kill_after=10, env=env)
        return procs.run(["git", *GIT_SAFE, *args], timeout=300, kill_after=10, env=env)

    # the lock -----------------------------------------------------------------

    def take_lock(self, wait=0.0):
        """The clone's lock, waiting up to wait seconds for it. A lock that
        cannot be opened reads as busy, as a failed `exec 8>` makes
        its flock fail."""
        try:
            os.makedirs(self.env.cache_dir, mode=0o700, exist_ok=True)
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
            why = clone_config_why_not(git_dir)
            if why:
                err.append(f"the omarchy-pkgs clone's {why}; making it again\n")
                _remove(d)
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

    def pin_on_origin(self):
        """None when the pinned commit (base) is on origin's history: an
        ancestor of the pin's ref as fetched from origin just now, into
        the clone's tracking ref (a branch's refs/remotes/origin/<name>, a
        tag's own ref), with the clone's grafts and replace refs refused
        and turned off (git); else why not. The tracking ref is a file of
        yours, so it is fetched again each time, not trusted for what it
        held. A commit fetched by its id alone may be one that only a fork
        has (GitHub serves those from the parent too), or one this clone
        only has locally."""
        ref = self.pins.ref
        # A branch or a tag: GitHub serves refs/pull/* (a fork's pull
        # request) from the parent repository too.
        if not ref.startswith(("refs/heads/", "refs/tags/")):
            return (f"your pins.json names omarchy-pkgs' {term_safe(ref)}, not a branch or a tag, so the commit "
                    f"{self.base[:12]} it names may be a fork's")
        track = "refs/remotes/origin/" + ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
        r = self.git("fetch", "-q", "--no-tags", "--filter=blob:none", "origin", "--", f"+{ref}:{track}")
        if r.rc != 0:
            why = (r.text + r.etext).rstrip("\n")
            tail = f" ({tail1(why)})" if why else ""
            return (f"omarchy-pkgs' {ref} could not be fetched from origin{tail}, so Omabump cannot tell whether the "
                    f"commit {self.base[:12]} your pins.json names is on it")
        r = self.git("merge-base", "--is-ancestor", self.base, track)
        if r.rc == 0:
            return None
        tail = f" ({tail1(r.eline)})" if r.rc != 1 and r.eline else ""
        return (f"the omarchy-pkgs commit {self.base[:12]} your pins.json names is not on omarchy-pkgs' {ref} as "
                f"fetched from origin{tail}")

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
    """The note (parts) of a recipe's release-age window, [] once it has
    passed or with none."""
    if age <= 0:
        return []
    ends = seen_since(env, pkg, version, now, run_tmp) + age
    if now >= ends:
        return []
    hours = (age + 3599) // 3600
    return [{"key": "build.hold", "args": [str(hours), {"date": ends}]}]


def recipe_blocker_parts(key, pkg):
    """The note (parts) of a recipe blocker (Clone.blocker's key)."""
    if key == "build.noRecipe":
        return part(key, pkg)
    if key in ("build.noWatchSync", "build.noWatch"):
        return part(key)
    return []


# --- what a check reads of the recipes -----------------------------------------------


class Recipes:
    """The recipes a check reads, for the rows Build now could build: the
    clone fetched once, at the first recipe asked for, under its lock.
    commit is the commit it read (the last check's until then), error (in
    English, error_parts' words) and note_parts what status.json's
    omarchyPkgs says of it."""

    def __init__(self, env, pins, commit, run_tmp):
        self.env, self.run_tmp = env, run_tmp
        self.clone = Clone(env, pins)
        self.commit = commit
        self.error = ""
        self.error_parts, self.note_parts = [], []
        self._state = ""

    def _fetched(self):
        """The clone fetched, at the first recipe asked for; the caller
        holds its lock."""
        if not self._state:
            commit, errtext = self.clone.fetch()
            self.commit = commit or ""
            if commit is not None:
                self._state = "ready"
                self.clone.base = commit
            else:
                self._state = "failed"
                self.error_parts = part("build.pkgsFetchFailed", tail1(errtext))
                self.error = english(self.error_parts)
        return self._state == "ready"

    def why_not(self, pkg, version, now):
        """Why the recipe cannot build pkg's version at now (epoch seconds:
        a recipe blocker, a release-age hold, the clone or the recipe
        unreadable), as a note (parts); [] when it can or the clone is
        busy. The clone is read under its lock, taken for each recipe and
        dropped after it, so Build now, which waits for the lock, never
        fetches into it or makes it anew under a read; once another run
        holds it, the clone is busy for the rest of the check."""
        if self._state == "failed":
            return self.error_parts
        if self._state == "busy":
            return []
        if not self.clone.take_lock():
            self._state = "busy"
            self.note_parts = part("note.pkgsBusy")
            return []
        try:
            if not self._fetched():
                return self.error_parts
            return self._why_not(pkg, version, now)
        finally:
            self.clone.drop_lock()

    def _why_not(self, pkg, version, now):
        base = self.clone.base
        blocker, why = self.clone.blocker(base, pkg)
        age = None
        if blocker == "":
            age, why = self.clone.release_age(base, pkg)
        if blocker is None or (blocker == "" and age is None):
            return part("build.recipeUnreadable", pkg, why)
        if blocker:
            return recipe_blocker_parts(blocker, pkg)
        return build_hold(self.env, pkg, version, age, now, self.run_tmp)
