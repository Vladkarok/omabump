"""mise: the inventory (mise ls), the tools on the backends Omabump asks
about, and mise outdated (Mise.load), and a mise row (Mise.row).

Every call runs in $HOME with asdf, vfox and every installed plugin
disabled as backends, no release-age cooldown, and mise's versions host
and install counter off (Mise.run).
"""

import os
import re
import shutil

from . import jsonio, procs
from .apps import route
from .feeds import GITHUB_API_RESERVE
from .i18n import part
from .text import SPACE

SAFE_BACKENDS = ("aqua", "github", "gitlab", "forgejo", "npm", "http", "ubi", "pipx", "cargo")
_BACKEND_NAME = re.compile(r"[A-Za-z0-9._:-]+")
_TOOL_NAME = re.compile(r"[A-Za-z0-9._:@/-]+")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_BAD_BACKEND = re.compile(r"^.*invalid value '([a-z0-9_-]*)' for '--backend.*$")
_KEY_PLAIN = re.compile(r"[A-Za-z0-9._-]+")
# mise outdated's last warning when it could not look a tool up, though it
# exits 0 and leaves the tool out of its answer: "Could not check 2 tools
# for updates: npm:@google/gemini-cli@0.20.0, aqua:charmbracelet/crush@0.50.0".
_UNCHECKED = re.compile(r"Could not check [0-9]+ tools?\b(?: for updates)?(?:: (.*))?")
# What follows a tool's name in mise's warnings: its options, its version.
_AFTER_NAME = r"(?:\[[^\]]*\])?(?:@[^\s,]+)?"
_FULL = re.compile(r'^[ \t\r\v\f]*full[ \t\r\v\f]*=[ \t\r\v\f]*"([^"]*)".*$')


def _comma_fields(text):
    """`IFS=, read -ra list <<<text`: the first line split on commas, a
    final empty field dropped."""
    line = text.split("\n", 1)[0]
    fields = line.split(",")
    if fields and fields[-1] == "":
        fields.pop()
    return fields


def err_line(text):
    """mise_err_line: the first line of an error, colours and warnings
    dropped; never empty."""
    for line in text.split("\n"):
        line = _ANSI.sub("", line)
        if "WARN" in line or line.strip(SPACE) == "":
            continue
        return line
    return "no error message"


def active(app, ls):
    """The key a mise row resolves to and its version: the first of its
    tool names mise has installed and active, or None."""
    for t in app.tools:
        entries = ls.get(t)
        if isinstance(entries, dict):
            entries = list(entries.values())
        for e in entries if isinstance(entries, list) else []:
            if isinstance(e, dict) and e.get("active") is True and e.get("installed") is not False:
                return t, _scalar(e.get("version"))
    return None


def _scalar(v):
    """A string or number mise gave, as text; "" for anything else."""
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return ""


def _json(text):
    """mise's JSON answer, None when it is not JSON."""
    try:
        return jsonio.loads(text)
    except jsonio.JsonError:
        return None


def outdated_table(text):
    """mise outdated's answer: each entry's string or number fields without
    control characters, as text; an entry that is no object {"odd": true}.
    None when the answer is not an object (or not JSON)."""
    doc = _json(text)
    if not isinstance(doc, dict):
        return None
    t = {}
    for k, v in doc.items():
        if isinstance(v, dict):
            e = {}
            for fk, fv in v.items():
                s = _scalar(fv) if isinstance(fv, (str, int, float)) and not isinstance(fv, bool) else None
                if s is not None and all(ord(c) >= 32 and ord(c) != 127 for c in s):
                    e[fk] = s
            t[k] = e
        else:
            t[k] = {"odd": True}
    return t


def field(table, key, name):
    e = table.get(key)
    return e.get(name, "") if isinstance(e, dict) else ""


def entry_ok(table, key):
    e = table.get(key) if isinstance(table, dict) else None
    return not (isinstance(e, dict) and e.get("odd") is True)


class Mise:
    """What mise_load fills once a run."""

    def __init__(self, env, net):
        self.env = env
        self.net = net
        self.offline = False
        self.versions_host = False
        self.timeout = 120
        self.user_backends = ""
        self.user_tools = ""
        self.user_host = True
        self.user_github_auth = False
        self.user_gh_tokens = True
        self.unused_tools = ""
        self.ls = {}
        self.safe = {}
        self.outdated = {}
        self.bump = {}
        self.error = ""
        self.bump_error = ""
        self.backend_error = ""
        self.inventory_error = ""
        self.query = []
        self.fetch_failed = {}
        self.held = {}

    # --- running mise ---------------------------------------------------------

    def disabled_backends(self):
        names = ["asdf", "vfox"]
        d = os.path.join(self.env.mise_data_dir, "plugins")
        if os.path.isdir(d):
            try:
                listed = sorted(n for n in os.listdir(d) if not n.startswith("."))
            except OSError:
                listed = []
            names += listed
        for n in _comma_fields(os.environ.get("MISE_DISABLE_BACKENDS", "") + "," + self.user_backends):
            names.append(n.replace(" ", ""))
        out = []
        for n in names:
            if _BACKEND_NAME.fullmatch(n) and not n.startswith(".") and n not in out:
                out.append(n)
        return ",".join(out)

    def disabled_tools(self, unused):
        out = []
        for n in _comma_fields(os.environ.get("MISE_DISABLE_TOOLS", "") + "," + self.user_tools + "," + unused):
            n = n.strip(" ")
            if _TOOL_NAME.fullmatch(n) and not n.startswith(".") and n not in out:
                out.append(n)
        return ",".join(out)

    def run(self, *args, offline=None, inherit=False):
        offline = self.offline if offline is None else offline
        extra = {"MISE_HIDE_UPDATE_WARNING": "1", "MISE_MINIMUM_RELEASE_AGE": "0",
                 "MISE_USE_VERSIONS_HOST_TRACK": "false"}
        if args[0] != "settings":
            host = "true" if self.versions_host and self.user_host else "false"
            unused = "" if args[0] in ("install", "up") else self.unused_tools
            extra["MISE_DISABLE_BACKENDS"] = self.disabled_backends()
            extra["MISE_DISABLE_TOOLS"] = self.disabled_tools(unused)
            extra["MISE_USE_VERSIONS_HOST"] = host
        if args[0] == "outdated":
            # mise tells a lookup that failed from a tool that is current
            # by a warning alone: your quiet or log_level must not hide it.
            extra.update(MISE_QUIET="0", MISE_SILENT="0", MISE_LOG_LEVEL="warn")
        if offline:
            extra["MISE_OFFLINE"] = "1"
        if not os.path.isdir(self.env.home or "/"):
            return procs.Result(1, b"", b"")
        return procs.run(["mise"] + list(args), timeout=self.timeout, kill_after=10,
                         env=procs.base_env(extra), cwd=self.env.home or None, inherit=inherit)

    # --- the loads ------------------------------------------------------------

    def backends_load(self):
        self.user_backends = self.user_tools = ""
        self.user_host, self.user_github_auth, self.user_gh_tokens = True, False, True
        r = self.run("settings", "ls", "--all", "--json")
        d = _json(r.text) if r.rc == 0 else None
        if not isinstance(d, dict):
            return

        def names(v):
            if isinstance(v, list):
                return ",".join(x for x in v if isinstance(x, str))
            return v if isinstance(v, str) and v else ""
        gh = d.get("github")
        self.user_backends = names(d.get("disable_backends"))
        self.user_tools = names(d.get("disable_tools"))
        self.user_host = d.get("use_versions_host") is not False
        if gh is None or isinstance(gh, dict):
            cmd = gh.get("credential_command") if isinstance(gh, dict) else None
            cmd = cmd if isinstance(cmd, str) else ""
            self.user_github_auth = cmd != "" or (isinstance(gh, dict) and gh.get("use_git_credentials") is True)
            self.user_gh_tokens = not (isinstance(gh, dict) and gh.get("gh_cli_tokens") is False)
        else:
            # .github.x? of a non-object is empty, and both fields with it.
            self.user_github_auth = False
            self.user_gh_tokens = False

    def github_token(self):
        e = os.environ
        if e.get("MISE_GITHUB_TOKEN", "") + e.get("GITHUB_API_TOKEN", "") + e.get("GITHUB_TOKEN", "") \
                or self.user_github_auth:
            return True
        if not self.user_gh_tokens:
            return False
        try:
            with open(os.path.join(self.env.gh_config_dir, "hosts.yml"), "rb") as f:
                for line in f.read().decode("utf-8", "surrogateescape").split("\n"):
                    if re.match(r"[ \t\n\r\v\f]*oauth_token:", line):
                        return True
        except OSError:
            pass
        return False

    def inventory(self):
        self.inventory_error = ""
        r = self.run("ls", "--json", offline=True)
        ls = _json(r.text) if r.rc == 0 else None
        if ls is None:
            self.ls = {}
            self.inventory_error = f"mise ls failed: {err_line(r.etext)}"
        else:
            self.ls = ls if isinstance(ls, dict) else {}

    def unused_load(self):
        self.unused_tools = ""
        r = self.run("config", "ls", "--json", offline=True)
        config = _json(r.text) if r.rc == 0 else None
        tools = set()
        items = config if isinstance(config, list) else list(config.values()) if isinstance(config, dict) else []
        for c in items:
            if isinstance(c, dict):
                t = c.get("tools")
                vals = t if isinstance(t, list) else list(t.values()) if isinstance(t, dict) else []
                tools.update(x for x in vals if isinstance(x, str))
        self.unused_tools = ",".join(sorted(t for t in tools if t not in self.ls))

    def backend_ls(self, *backends):
        """`mise ls --json --backend ...` offline, leaving out a backend mise
        no longer has; None on any other failure."""
        left = list(backends)
        while left:
            args = []
            for b in left:
                args += ["--backend", b]
            r = self.run("ls", "--json", *args, offline=True)
            if r.rc == 0:
                return r.text
            bad = ""
            for line in r.etext.split("\n"):
                m = _BAD_BACKEND.match(line)
                if m:
                    bad = m.group(1)
                    break
            rest = [b for b in left if b != bad]
            if not bad or len(rest) == len(left):
                return None
            left = rest
        return None

    def safe_keys(self):
        self.backend_error = ""
        self.safe = {}
        out = self.backend_ls(*SAFE_BACKENDS)
        doc = _json(out) if out is not None else None
        if isinstance(doc, dict):
            self.safe = {k: True for k in doc}
        else:
            self.backend_error = "mise ls --backend failed"

    def select(self, table):
        self.query = []
        keys = set()
        for app in table:
            if route(app.source).installed != "mise":
                continue
            a = active(app, self.ls)
            if a and a[0] in self.safe:
                keys.add(a[0])
        self.query = sorted(keys)
        return True

    def backend_name(self, key):
        """The tool's full name as mise recorded it at install, its backend
        first (npm:@google/gemini-cli for gemini); None without a record."""
        if not (_KEY_PLAIN.fullmatch(key) and not key.startswith(".")):
            return None
        try:
            with open(os.path.join(self.env.mise_data_dir, "installs", key, ".mise.backend.toml"), "rb") as f:
                text = f.read().decode("utf-8", "surrogateescape")
        except OSError:
            return None
        full = ""
        for line in text.split("\n"):
            m = _FULL.match(line)
            if m:
                full = m.group(1)
                break
        return full if ":" in full[:-1] else None

    def names(self, key):
        """The names mise's warnings may give key: itself, and with its
        backend and without, as a bare key goes by its backend's name."""
        out = [key]
        for full in (key, self.backend_name(key)):
            if full and ":" in full:
                out += [full, full.split(":", 1)[1]]
        return list(dict.fromkeys(out))

    def note_fetch_failures(self, errtext, table=None):
        """The asked keys whose versions mise could not fetch, from the
        warnings of a mise outdated that exits 0 all the same, each with
        mise's reason. mise names a tool <backend>:<name>@<version>, older
        ones by its key or its backend's name alone. When mise says that it
        could not check a tool this cannot tell the key of, every asked key
        missing from its answer (table) counts as failed: none of them is
        known to be current."""
        lines = _ANSI.sub("", errtext).split("\n")
        unchecked = [m for m in map(_UNCHECKED.search, lines) if m]
        listed = [t for m in unchecked for t in (m.group(1) or "").split(", ") if t]
        told = set()
        for key in self.query:
            name = "(?:" + "|".join(re.escape(n) for n in self.names(key)) + ")" + _AFTER_NAME
            mine = [t for t in listed if re.fullmatch(name, t)]
            told.update(mine)
            if self.fetch_failed.get(key):
                continue
            why = self._fetch_error(name, lines)
            if why is None and mine:
                why = "mise could not check it for updates"
            if why is not None:
                self.fetch_failed[key] = why
        if unchecked and (not listed or told != set(listed)):
            for key in self.query:
                if key not in (table or {}) and not self.fetch_failed.get(key):
                    self.fetch_failed[key] = unchecked[0].group(0)

    def _fetch_error(self, name, lines):
        """mise's reason in its warning about name (a pattern), or None."""
        for what in ("Error getting latest version for", "Remote versions cannot be fetched for",
                     "Failed to resolve tool version list for"):
            warning = re.compile(f"{what} {name}: (.*)")
            m = next((m for m in map(warning.search, lines) if m), None)
            if m:
                return m.group(1)
        return None

    def github_reserve(self):
        if self.github_token():
            return
        out = self.backend_ls("aqua", "github", "ubi")
        doc = _json(out) if out is not None else None
        keys = sorted(doc) if isinstance(doc, dict) else list(self.query)
        gh = [k for k in self.query if k in keys]
        rest = [k for k in self.query if k not in keys]
        if not gh:
            return
        left = self.net.api_left()
        reserve = GITHUB_API_RESERVE
        if left is not None:
            n, limit = (int(x) for x in left.split(" "))
            can = n - reserve + 1
            if can >= len(gh):
                self.net.api_spend(len(gh))
                return
            why = f"GitHub's API has {n} of its {limit} calls an hour left here, which Omabump leaves to you"
            if can > 0:
                self.net.api_spend(can)
                rest += gh[:can]
                gh = gh[can:]
                why = (f"GitHub's API has {n} of its {limit} calls an hour left here, and Omabump leaves the last "
                       f"{reserve} to you")
        else:
            why = "GitHub's API did not say how many calls it has left here"
        for key in gh:
            self.held[key] = f"{why}, so mise was not asked about {key}"
        self.query = rest

    def load(self, full, table, only=None):
        """mise_load: the inventory, and with full the outdated tables of
        the selected keys; with only, of that key alone (an Update, which
        may spend GitHub's last calls: the reserve is a check's)."""
        self.fetch_failed = {}
        self.held = {}
        if full:
            self.outdated = {}
            self.bump = {}
            self.error = ""
            self.bump_error = ""
            self.query = []
        if shutil.which("mise") is None:
            return
        self.backends_load()
        self.inventory()
        if not full:
            return
        self.unused_load()
        self.safe_keys()
        self.select(table)
        if only is not None:
            self.query = [k for k in self.query if k == only]
        if not self.query:
            return
        if only is None:
            self.github_reserve()
        if not self.query:
            return
        r = self.run("outdated", "--json", "--", *self.query)
        t = outdated_table(r.text) if r.rc == 0 else None
        if t is not None:
            self.outdated = t
        else:
            self.error = f"mise outdated failed: {err_line(r.etext)}"
        self.note_fetch_failures(r.etext, self.outdated)
        if self.error:
            # Every row says that error: --bump's answer would go unread.
            return
        r = self.run("outdated", "--bump", "--json", "--", *self.query)
        t = outdated_table(r.text) if r.rc == 0 else None
        if t is not None:
            self.bump = t
        else:
            self.bump_error = f"mise outdated --bump failed: {err_line(r.etext)}"
        # --bump is asked for the tools the first answer says nothing of:
        # its failure takes no update away that mise outdated just gave.
        failed = dict(self.fetch_failed)
        self.note_fetch_failures(r.etext, self.bump)
        self.fetch_failed = {k: why for k, why in self.fetch_failed.items()
                             if k in failed or not field(self.outdated, k, "latest")}

    # --- a row ----------------------------------------------------------------

    def skip_note(self, key):
        """The note (parts) of a tool the check does not ask about."""
        if self.backend_error:
            return part("note.checkSkippedBackendList")
        if ":" in key:
            return part("note.checkSkippedBackend", key.split(":", 1)[0])
        return part("note.checkSkippedNoBackend")

    def row(self, key, have):
        """mise_row: a dict of latest, from, note_parts, route_ok (mise up
        can install the newest version), mise_update, request (what the
        mise config asks for, on a pinned row: the installer's refusal
        names it), feed_error, unchecked, state."""
        r = {"latest": "", "from": "mise", "note_parts": [], "route_ok": True,
             "mise_update": False, "request": "", "feed_error": "", "unchecked": False}
        if key not in self.safe:
            r["route_ok"] = False
            r["from"] = ""
            r["unchecked"] = True
            r["note_parts"] = self.skip_note(key)
        elif self.held.get(key):
            r["feed_error"] = self.held[key]
        elif self.error:
            r["feed_error"] = self.error
        elif self.fetch_failed.get(key):
            r["feed_error"] = f"mise could not fetch the versions of {key}: {self.fetch_failed[key]}"
        elif not entry_ok(self.outdated, key):
            r["feed_error"] = f"mise outdated gave an entry for {key} that is not an object"
        elif field(self.outdated, key, "latest"):
            r["latest"] = field(self.outdated, key, "latest")
            r["mise_update"] = True
        elif self.bump_error:
            r["feed_error"] = self.bump_error
        elif not entry_ok(self.bump, key):
            r["feed_error"] = f"mise outdated --bump gave an entry for {key} that is not an object"
        else:
            latest = field(self.bump, key, "latest") or field(self.bump, key, "bump")
            if latest and latest != have:
                r["latest"] = latest
                r["route_ok"] = False
                req = field(self.bump, key, "requested")
                r["request"] = req
                if req == "latest":
                    r["note_parts"] = part("note.miseHeld", latest)
                else:
                    r["note_parts"] = part("note.misePinned", req, latest)
            else:
                r["latest"] = have
        if r["unchecked"]:
            r["state"] = "unchecked"
        elif r["feed_error"]:
            r["state"] = "error"
        elif r["mise_update"]:
            r["state"] = "update"
        elif not r["route_ok"]:
            r["state"] = "pinned"
        else:
            r["state"] = "current"
        return r
