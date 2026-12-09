"""Where things are: the plugin, its state and cache, the user's files,
and the root paths of paths.json (docs/sudo-surface.md)."""

import os
import stat

from . import jsonio, procs
from .text import root_path_ok, term_safe

PLUGIN_ID = "io.github.vladkarok.omabump"
PATHS_MAX_BYTES = 65536
PATH_KEYS = ("stagingDir", "pacmanLock", "binDir", "pacmanLocalDir", "pacmanDbPath", "pacmanGpgDir")


def _env(name, default):
    v = os.environ.get(name, "")
    return v if v else default


class Env:
    """The paths one run works with, from the environment (HOME and the
    XDG directories), and the plugin directory this package sits in."""

    def __init__(self, plugin_dir=None):
        if plugin_dir is None:
            here = os.path.dirname(os.path.realpath(__file__))
            plugin_dir = os.path.dirname(os.path.dirname(here))
        self.plugin_dir = plugin_dir
        self.home = os.environ.get("HOME", "")
        config = _env("XDG_CONFIG_HOME", self.home + "/.config")
        state = _env("XDG_STATE_HOME", self.home + "/.local/state")
        cache = _env("XDG_CACHE_HOME", self.home + "/.cache")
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
        self.mise_data_dir = _env("MISE_DATA_DIR", _env("XDG_DATA_HOME", self.home + "/.local/share") + "/mise")
        self.gh_config_dir = _env("GH_CONFIG_DIR", config + "/gh")
        # The root paths, as paths_load leaves them.
        self.staging_dir = "/var/cache/omabump"
        self.staging_owner = "0"
        self.pacman_lock = "/var/lib/pacman/db.lck"
        self.bin_dir = "/usr/bin"
        self.pacman_local_dir = "/var/lib/pacman/local"
        self.pacman_db_path = "/var/lib/pacman/"
        self.pacman_gpg_dir = "/etc/pacman.d/gnupg"
        self.paths_file = plugin_dir + "/paths.json"
        self.paths_lock_given = False
        self.paths_local_given = False
        self._pacman_paths_read = False

    # --- paths.json ---------------------------------------------------------

    def paths_load(self):
        """Reads paths.json when there is one, strictly. Returns the
        message for stderr when it cannot be read (the run must stop), else
        None."""
        f = self.paths_file
        try:
            st = os.lstat(f)
        except OSError:
            return None
        why = ""
        entries = []
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            why = "not a regular file"
        elif st.st_size > PATHS_MAX_BYTES:
            why = f"larger than {PATHS_MAX_BYTES} bytes"
        else:
            why, entries = _paths_entries(f)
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
        return None

    def pacman_paths(self):
        """pacman_lock and pacman_local_dir in pacman-conf's DBPath, unless
        paths.json named them. Asks pacman-conf once a run."""
        if self._pacman_paths_read:
            return
        self._pacman_paths_read = True
        if self.paths_lock_given and self.paths_local_given:
            return
        r = procs.run(["pacman-conf", "DBPath"], timeout=10, kill_after=None, capture_err=False)
        db = r.text.split("\n", 1)[0]
        if not root_path_ok(db):
            db = self.pacman_db_path
        base = db[:-1] if db.endswith("/") else db
        if not self.paths_lock_given:
            self.pacman_lock = base + "/db.lck"
        if not self.paths_local_given:
            self.pacman_local_dir = base + "/local"

    def self_git_managed(self):
        """Omabump's plugin directory is a git clone of its own, as
        `omarchy plugin add` leaves it, and the one this code runs from; a
        symlink or a copy without .git is a developer checkout."""
        d = os.path.join(self.plugins_dir, PLUGIN_ID)
        if os.path.islink(d) or not os.path.isdir(os.path.join(d, ".git")):
            return False
        return os.path.realpath(d) == os.path.realpath(self.plugin_dir)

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


def _paths_entries(path):
    """paths.json's entries, every one checked before any is taken.
    Returns (why, [(key, value)])."""
    try:
        doc = jsonio.read(path)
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
