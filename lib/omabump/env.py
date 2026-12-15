"""Where things are: the plugin, its state and cache, the user's files,
and the root paths of paths.json (docs/sudo-surface.md)."""

import errno
import os
import pwd
import stat

from . import jsonio, procs
from .text import root_path_ok, term_safe

PLUGIN_ID = "io.github.vladkarok.omabump"
PATHS_MAX_BYTES = 65536
PATH_KEYS = ("stagingDir", "pacmanLock", "binDir", "pacmanLocalDir", "pacmanDbPath", "pacmanGpgDir", "pacmanCacheDir",
             "toolDir")


def _env(name, default):
    v = os.environ.get(name, "")
    return v if v else default


def _xdg(name, default):
    """Per the XDG Base Directory spec, relative paths in XDG_* are invalid
    and ignored so a terminal cwd cannot split state/locks from the shell."""
    v = os.environ.get(name, "")
    return v if v.startswith("/") else default


def _home():
    h = os.environ.get("HOME", "")
    if h:
        return h
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return ""


class Env:
    """The paths one run works with, from the environment (HOME and the
    XDG directories), and the plugin directory this package sits in."""

    def __init__(self, plugin_dir=None):
        if plugin_dir is None:
            here = os.path.dirname(os.path.realpath(__file__))
            plugin_dir = os.path.dirname(os.path.dirname(here))
        self.plugin_dir = plugin_dir
        self.home = _home()
        config = _xdg("XDG_CONFIG_HOME", self.home + "/.config")
        state = _xdg("XDG_STATE_HOME", self.home + "/.local/state")
        cache = _xdg("XDG_CACHE_HOME", self.home + "/.cache")
        self.shipped_apps = plugin_dir + "/apps.json"
        self.user_apps = config + "/omarchy/omabump/apps.json"
        self.state_dir = state + "/omarchy/plugins/" + PLUGIN_ID
        self.status_file = self.state_dir + "/status.json"
        self.notified_file = self.state_dir + "/notified.json"
        self.seen_file = self.state_dir + "/seen.json"
        self.attempt_file = self.state_dir + "/check-attempt"
        self.run_file = self.state_dir + "/check-run"
        self.cache_dir = cache + "/omabump"
        self.pkgs_dir = self.cache_dir + "/omarchy-pkgs"
        self.pkgs_lock = self.cache_dir + "/omarchy-pkgs.lock"
        self.shipped_pins = plugin_dir + "/pins.json"
        self.user_pins = config + "/omarchy/omabump/pins.json"
        self.shell_json = self.home + "/.config/omarchy/shell.json"
        self.plugins_dir = self.home + "/.config/omarchy/plugins"
        self.i18n_dir = plugin_dir + "/i18n"
        self.language_file = _env("OMARCHY_LANGUAGE_FILE", config + "/omarchy/language")
        self.mise_data_dir = _env("MISE_DATA_DIR", _xdg("XDG_DATA_HOME", self.home + "/.local/share") + "/mise")
        self.gh_config_dir = _env("GH_CONFIG_DIR", config + "/gh")
        # The root paths, as paths_load leaves them.
        self.staging_dir = "/var/cache/omabump"
        self.staging_owner = "0"
        self.pacman_lock = "/var/lib/pacman/db.lck"
        self.bin_dir = "/usr/bin"
        self.pacman_local_dir = "/var/lib/pacman/local"
        self.pacman_db_path = "/var/lib/pacman/"
        self.pacman_gpg_dir = "/etc/pacman.d/gnupg"
        self.pacman_cache_dir = "/var/cache/pacman/pkg"
        # Where pacman, pacman-conf, gpg and bsdtar are run from while a
        # sudo credential may be cached (staging to sudo -k), never PATH.
        # The installer sets tools_by_path; the checker, which runs no sudo,
        # finds pacman-conf on PATH as before.
        self.tool_dir = "/usr/bin"
        self.tools_by_path = False
        self.paths_file = plugin_dir + "/paths.json"
        self.paths_lock_given = False
        self.paths_local_given = False
        self.paths_gpg_given = False
        self.paths_cache_given = False
        self._pacman_paths_read = False
        self._pacman_cache_dirs = None

    # --- paths.json ---------------------------------------------------------

    def paths_load(self):
        """Reads paths.json when there is one, strictly. Returns the
        message for stderr when it cannot be read (the run must stop), else
        None. The file is opened once, without following a link and
        without blocking, and what is read is what that descriptor is."""
        f = self.paths_file
        why, data = _read_paths(f)
        if why is None:
            return None
        entries = []
        if not why:
            why, entries = _paths_entries(data)
            if not why:
                for key, value in entries:
                    if key != "stagingOwner" and (not root_path_ok(value) or (key == "pacmanLock" and value.endswith("/"))):
                        why = f"{key} is not a plain absolute path"
                        break
        if why:
            first = term_safe(why).split("\n", 1)[0]
            return f"omabump: {f}: {first}; not running"
        for key, value in entries:
            if key == "stagingDir":
                self.staging_dir = value[:-1] if value.endswith("/") else value
            elif key == "stagingOwner":
                self.staging_owner = value
            elif key == "pacmanLock":
                self.pacman_lock = value
                self.paths_lock_given = True
            elif key == "binDir":
                self.bin_dir = value[:-1] if value.endswith("/") else value
            elif key == "pacmanLocalDir":
                self.pacman_local_dir = value[:-1] if value.endswith("/") else value
                self.paths_local_given = True
            elif key == "pacmanDbPath":
                self.pacman_db_path = value
            elif key == "pacmanGpgDir":
                self.pacman_gpg_dir = value
                self.paths_gpg_given = True
            elif key == "pacmanCacheDir":
                self.pacman_cache_dir = value[:-1] if value.endswith("/") else value
                self.paths_cache_given = True
            elif key == "toolDir":
                self.tool_dir = value[:-1] if value.endswith("/") else value
        return None

    def pacman_paths(self):
        """pacman_lock and pacman_local_dir in pacman-conf's DBPath, unless
        paths.json named them. Asks pacman-conf once a run."""
        if self._pacman_paths_read:
            return
        self._pacman_paths_read = True
        if self.paths_lock_given and self.paths_local_given:
            return
        if self.tools_by_path:
            r = procs.run([f"{self.tool_dir}/pacman-conf", "DBPath"], timeout=10, kill_after=None,
                          capture_err=False, env=procs.tool_env())
        else:
            r = procs.run(["pacman-conf", "DBPath"], timeout=10, kill_after=None, capture_err=False)
        db = r.text.split("\n", 1)[0]
        if not root_path_ok(db):
            db = self.pacman_db_path
        base = db[:-1] if db.endswith("/") else db
        if not self.paths_lock_given:
            self.pacman_lock = base + "/db.lck"
        if not self.paths_local_given:
            self.pacman_local_dir = base + "/local"

    def gpg_home(self):
        """(pacman's keyring, pacman-conf's answer), as pacman finds it:
        paths.json's pacmanGpgDir when it names one (as pacmanLock and
        pacmanLocalDir win over DBPath), else the GPGDir pacman-conf names,
        held to the rule of a paths.json path, else, when it names none,
        the default /etc/pacman.d/gnupg. An answer that breaks the rule, or
        a pacman-conf that fails, is (None, why): no keyring but pacman's
        is the one to trust. Asked on each call: it is what pacman reads
        now."""
        if self.paths_gpg_given:
            return self.pacman_gpg_dir, ""
        r = procs.run([f"{self.tool_dir}/pacman-conf", "GPGDir"], timeout=10, kill_after=None, capture_err=False,
                      env=procs.tool_env())
        if r.rc != 0:
            return None, f"pacman-conf GPGDir exited {r.rc}"
        first = r.text.split("\n", 1)[0]
        if not first:
            return self.pacman_gpg_dir, ""
        if not root_path_ok(first):
            return None, f"pacman-conf names GPGDir '{term_safe(first)}', not a plain absolute path"
        return first, first

    def self_git_managed(self):
        """Omabump's plugin directory is a git clone of its own, as
        `omarchy plugin add` leaves it, and the one this code runs from; a
        symlink or a copy without .git is a developer checkout."""
        d = os.path.join(self.plugins_dir, PLUGIN_ID)
        if os.path.islink(d) or not os.path.isdir(os.path.join(d, ".git")):
            return False
        return os.path.realpath(d) == os.path.realpath(self.plugin_dir)

    def pacman_cache_dirs(self):
        """Pacman's package cache directories: paths.json's pacmanCacheDir
        when given, else CacheDir from pacman-conf (each held to root_path_ok),
        else /var/cache/pacman/pkg."""
        if self._pacman_cache_dirs is not None:
            return self._pacman_cache_dirs
        if self.paths_cache_given:
            self._pacman_cache_dirs = (self.pacman_cache_dir,)
            return self._pacman_cache_dirs
        if self.tools_by_path:
            r = procs.run([f"{self.tool_dir}/pacman-conf", "CacheDir"], timeout=10, kill_after=None,
                          capture_err=False, env=procs.tool_env())
        else:
            r = procs.run(["pacman-conf", "CacheDir"], timeout=10, kill_after=None, capture_err=False)
        dirs = []
        if r.rc == 0:
            for line in r.text.splitlines():
                d = line.strip()
                if not d or not root_path_ok(d):
                    continue
                d = d[:-1] if len(d) > 1 and d.endswith("/") else d
                if d not in dirs:
                    dirs.append(d)
        self._pacman_cache_dirs = tuple(dirs) if dirs else (self.pacman_cache_dir,)
        return self._pacman_cache_dirs

    def pacman_busy(self):
        self.pacman_paths()
        return os.path.exists(self.pacman_lock)


def _uid(v):
    """A uid from 0 to 4294967294 as JSON gives it, as text; None for
    anything else."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if isinstance(v, float) and not v.is_integer():
        return None
    return str(int(v)) if 0 <= v <= 4294967294 else None


def _read_paths(path):
    """(why, bytes) of paths.json: why None when there is no file, "" when
    it was read. One open, O_NOFOLLOW (a link is no regular file) and
    O_NONBLOCK (a FIFO cannot hang the run), the type and size from fstat
    of that descriptor, and no more than PATHS_MAX_BYTES + 1 bytes read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY)
    except FileNotFoundError:
        return None, b""
    except OSError as e:
        if e.errno == errno.ELOOP:
            return "not a regular file", b""
        return f"cannot be read ({e.strerror})", b""
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "not a regular file", b""
        if st.st_size > PATHS_MAX_BYTES:
            return f"larger than {PATHS_MAX_BYTES} bytes", b""
        chunks, n = [], 0
        while n <= PATHS_MAX_BYTES:
            chunk = os.read(fd, PATHS_MAX_BYTES + 1 - n)
            if not chunk:
                break
            chunks.append(chunk)
            n += len(chunk)
        if n > PATHS_MAX_BYTES:
            return f"larger than {PATHS_MAX_BYTES} bytes", b""
        return "", b"".join(chunks)
    except OSError as e:
        return f"cannot be read ({e.strerror})", b""
    finally:
        os.close(fd)


def _paths_entries(data):
    """paths.json's entries, every one checked before any is taken.
    Returns (why, [(key, value)])."""
    try:
        doc = jsonio.loads(jsonio.decode(data))
    except jsonio.JsonError:
        return "not one JSON object", []
    if not isinstance(doc, dict):
        return "not one JSON object", []
    out = []
    for key, value in doc.items():
        if key in PATH_KEYS:
            if not isinstance(value, str):
                return f"{key} is not a string", []
            if any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value):
                return f"{key} holds a control character", []
            out.append((key, value))
        elif key == "stagingOwner":
            uid = _uid(value)
            if uid is not None:
                out.append((key, uid))
            else:
                return "stagingOwner is not a uid (a whole number from 0 to 4294967294)", []
        else:
            return f"unknown key {jsonio.compact(key)[:80]}", []
    return "", out
