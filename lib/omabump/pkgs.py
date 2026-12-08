"""The tools a route needs, the omarchy-pkgs clone (its lock, its fetch and
the recipes read from it with git show), and the release-age hold
(seen_since, build_hold_*), as omabump-common has them."""

import fcntl
import os
import re
import shutil
import sys
import time

from . import jqlike, procs, state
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
                    key, value = jqlike_read2(line)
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
        cannot be opened reads as busy, as bash's failed `exec 8>` makes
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
            if jqlike.subst(r.text) != PKGS_URL:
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
            return jqlike.subst(r.text), "".join(err)
        if not self.base:
            err.append(self.pins.error + "\n")
            return None, "".join(err)
        if self.git("cat-file", "-e", f"{self.base}^{{commit}}").rc != 0:
            r = self.git("fetch", "-q", "--filter=blob:none", "origin", "--", self.base)
            why = jqlike.subst(r.text + r.etext)
            if r.rc != 0:
                r = self.git("fetch", "-q", "--filter=blob:none", "origin", "--", self.pins.ref)
                why = jqlike.subst(r.text + r.etext)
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
            return 0, jqlike.subst(r.text), ""
        err = jqlike.subst(r.etext)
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
        err = jqlike.subst(r.etext)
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
        rc, meta, why = self.file(rev, pkg, ".omarchy/package.json")
        if rc == 1:
            meta = "{}"
        elif rc:
            return None, why
        if jq_e(meta, lambda d: jqlike.index(d, "sync") is False):
            return "build.noWatchSync", ""
        rc, why = self.has(rev, pkg, ".omarchy/upstream.sh")
        if rc == 0:
            return "", ""
        if rc == 2:
            return None, why
        if jq_e(meta, lambda d: jqlike.truthy(jqlike.index(d, "upstream"))):
            return "", ""
        return "build.noWatch", ""

    def release_age(self, rev, pkg):
        """(seconds or None, reason)."""
        rc, meta, why = self.file(rev, pkg, ".omarchy/package.json")
        if rc >= 2:
            return None, why
        age = ""
        try:
            out = []
            for d in jqlike.loads_all(meta):
                v = jqlike.index(d, "min_release_age")
                if jqlike.truthy(v):
                    out.append(jqlike.tostring(v))
            age = "\n".join(out)
        except jqlike.JqError:
            age = ""
        m = _AGE.fullmatch(age)
        if not m:
            return 0, ""
        n = int(m.group(1))
        n *= {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]
        return n, ""


def jqlike_read2(line):
    """`read -r key value` with the default IFS."""
    from .text import bash_read
    return bash_read(line, 2)


def jq_e(text, test):
    """`jq -e FILTER <<<text` for a filter of one output per document:
    true when every document parsed and was indexable and the last
    output is truthy."""
    try:
        docs = jqlike.loads_all(text)
        if not docs:
            return False
        last = None
        for d in docs:
            last = test(d)
        return jqlike.truthy(last)
    except jqlike.JqError:
        return False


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
    seen = {}
    try:
        if os.path.getsize(env.seen_file) > 0:
            docs = jqlike.loads_all(jqlike.read_file(env.seen_file) or "")
            if len(docs) == 1 and isinstance(docs[0], dict):
                seen = docs[0]
    except (OSError, jqlike.JqError):
        seen = {}
    e = seen.get(pkg)
    at = ""
    if isinstance(e, dict) and e.get("version") == version and "at" in e:
        at = jqlike.raw(e.get("at"))
    if re.fullmatch(r"[0-9]{1,12}", at):
        return int(at)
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
