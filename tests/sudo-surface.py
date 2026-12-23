"""The places Omabump runs something as root, for tests/test_sudo_surface.py.

  python3 -I tests/sudo-surface.py pycalls <python file or package directory>...
      a directory's modules are all those under it, subpackages included;
      one line per privileged call of lib/omabump: file, enclosing function,
      command shape and line, tab-separated. The line is for the reader; the
      first three fields are the call's identity. Each command a function
      of privileged.py runs as root, each call into privileged elsewhere,
      and, prefixed OUTSIDE:, each line of code that breaks the rules below
  python3 -I tests/sudo-surface.py launchers <script>...
      the same OUTSIDE lines for the Python a launcher in bin/ hands
      python3 -I -c, the program read as a module of its own
  python3 -I tests/sudo-surface.py inventory <markdown file>
      the rows of the inventory tables in that file: file, function,
      command shape, guard, tab-separated.

This reader catches mistakes in how the code is written, not intent: it
holds lib/omabump to a few rules a reviewer can see at a glance, and
tests/verify-review has a model read procs.py and the privileged modules
whole. Python cannot be closed off by a deny list, and code running as you
is out of scope (docs/sudo-surface.md), so no rule here follows a value
through variables or chases a way around itself.

  - Only procs.py starts a process, and names no way to root itself: no
    string of its code (its docstrings aside) has a word of ROOT_WORDS, and
    another module uses only what PROCS_API lists of it. A new function
    there is one more way to start a command, whose callers this reader
    would not read. procs.py and privileged.py are the package's own two: a
    module of that name in a subpackage is held to the rules. Another module imports only the
    standard modules of IMPORTS and its own package's, reads none of os's
    spawning functions (SPAWN_ATTR), uses no eval, exec, compile or
    __import__, and imports procs and privileged as themselves, calling
    their functions as written (procs.run(...), never r = procs.run).
  - At each procs.run, procs.start, procs.fg or procs.become the argv is written at the
    call: a list (or a choice of two with `if`), with lists and constants
    added to it, whose first word, the program, is a literal or a
    module-level constant (a path counts when its file name is one): a
    name bound once in the module, by NAME = value or an import of one. The
    program is one of ALLOWED, or timeout followed by one, and its known
    words pass the program's rule; sudo and the other ROOT_WORDS run only
    in privileged.py, where each command is an inventory row.
  - A function that hands its *args to a command is a wrapper of WRAPPERS,
    with its program; each call of it, found by its name, passes words the
    program's rule reads as if they were written at the procs call. Any
    x.run(...) is Mise.run's, unless x is a module with a function run.
"""

import ast
import collections
import glob
import os
import re
import sys

ROOT_WORDS = {"sudo", "sudo-rs", "sudoedit", "doas", "pkexec", "run0", "su", "systemd-run"}
ROOT_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(ROOT_WORDS)) + r")(?![\w-])")
MAKEPKG_FLAGS = {"--printsrcinfo", "--packagelist", "--nosign", "-fC"}
PY_SPAWNERS = {"run", "start", "fg", "become"}
# What else of procs.py another module may use: none starts a command, and
# a new name is one more for a reviewer to vouch for here.
PROCS_API = PY_SPAWNERS | {"DEVNULL", "Result", "Signalled", "base_env", "collect", "die_of", "ending", "flush",
                           "go_on", "ignore_signals", "interrupted", "signals_held", "stop", "stop_all",
                           "stop_on_signals", "tool_env"}
# The standard modules a module of lib/omabump may import: a new one is
# one more for a reviewer to vouch for here.
IMPORTS = {
    "base64", "binascii", "collections", "contextlib", "dataclasses", "datetime", "decimal", "errno", "fcntl",
    "fnmatch", "grp", "hashlib", "json", "os", "pwd", "re", "secrets", "shutil", "signal", "stat", "string", "sys", "time",
    "traceback", "typing", "unicodedata",
    "omabump",  # the package, as a launcher imports it
}
# os's ways to start a process, and the modules that do (procs.subprocess),
# read as an attribute of anything, by getattr, or imported by name.
SPAWN_ATTR = re.compile(r"_?exec[lv]p?e?|_?spawn[lv]p?e?|posix_spawnp?|system|popen|fork|forkpty|startfile|"
                        r"subprocess|pty")
SPAWN_BUILTINS = {"eval", "exec", "compile", "__import__"}
# Outside privileged.py a command runs only when its program is one of
# these, and passes the program's own rule (RULES). Each runs as you; why
# it is here is the comment beside it. A shell or an interpreter never is
# (SHELL_OR_INTERPRETER): it runs whatever code it is handed.
ALLOWED = {
    "7z",                       # reads a self-updating AppImage's version (installed.py)
    "bsdtar",                   # lists and reads package archives
    "curl",                     # every download: feeds, the repo database, packages
    "git",                      # the omarchy-pkgs clone and the plugin's own self-update
    "gpg", "gpgconf",           # package and recipe signatures, in a keyring of their own
    "makepkg",                  # reads and builds a recipe as you; never -s, -i or -r, anywhere (rule)
    "mise",                     # lists the CLI tools, installs one (MISE_SUBCOMMANDS, rule)
    "notify-send",              # the desktop notification
    "omabump-check",            # this plugin's own checker (bin/)
    "omabump-install",          # only `omabump-install --help`, whether a new release starts (rule)
    "omarchy",                  # only `omarchy plugin validate` (rule)
    "omarchy-plugin-validate",  # Omarchy's plugin validator
    "omarchy-shell",            # `rescanPlugins` after a self-update and `setBarWidget` to save a rollback skip
    "pacman",                   # queries only, -Q... and -T (rule): as you, pacman changes nothing anyway
    "pacman-conf",              # pacman's own paths
    "sync-upstream",            # omarchy-pkgs' bin/sync-upstream at the pinned commit, Build now
}
SHELL_OR_INTERPRETER = re.compile(
    r"((ba|da|z|k|mk|c|tc|fi|y|a|o?k)?sh|busybox|(python|pypy|perl|ruby|node|deno|bun|php|lua|tclsh|awk|gawk|"
    r"guile|julia|Rscript|pwsh|java|gdb|vim?|nvim|emacs)[0-9.]*(-[0-9.]+)?)")
assert not any(SHELL_OR_INTERPRETER.fullmatch(p) for p in ALLOWED)
# timeout's options: those that take a value, and those that do not.
TIMEOUT_VALUE = {"-k": "duration", "--kill-after": "duration", "-s": "signal", "--signal": "signal"}
TIMEOUT_FLAGS = {"--foreground", "--preserve-status", "-v", "--verbose"}
DURATION = re.compile(r"[0-9]+(\.[0-9]+)?[smhd]?")
SIGNAL = re.compile(r"[A-Z0-9]+")
# mise's subcommands lib/omabump runs: the reads, and the installer's
# install and up of a tool; settings and config only as `... ls`. Never
# exec, x, run, tasks or any other that runs a command it is given.
MISE_SUBCOMMANDS = {"ls", "outdated", "latest", "current", "where", "version", "--version", "settings", "config",
                    "install", "up"}
# git's subcommands lib/omabump runs: none runs a command it is given
# (never submodule, rebase, bisect, filter-branch, difftool, or an alias).
# config only to read.
GIT_SUBCOMMANDS = {"add", "cat-file", "checkout", "clean", "config", "diff", "fetch", "init", "log", "ls-tree",
                   "merge", "merge-base", "remote", "reset", "rev-parse", "show", "status",
                   "verify-tag"}
# The only settings git is given with -c, whole and exactly: a setting can
# name a program (gpg.program, core.sshCommand, credential.helper, an
# alias), and one that chooses who verifies a signature can pass any.
GIT_SETTINGS = {
    "core.hooksPath=/dev/null", "core.fsmonitor=false", "protocol.allow=never", "protocol.https.allow=always",
    "gc.auto=0", "maintenance.auto=false",
    "gpg.program=/bin/false", "gpg.openpgp.program=/bin/false", "gpg.x509.program=/bin/false",
    "gpg.ssh.program=/usr/bin/ssh-keygen", "gpg.minTrustLevel=fully",
}
# The one whose value may be unknown here: a file of keys, which git hands
# to gpg.ssh.program and never runs.
GIT_DATA_SETTING = "gpg.ssh.allowedSignersFile="
GIT_CONFIG_READS = {"--get", "--get-all", "--get-regexp", "-l", "--list"}
# Options of those subcommands that run a command or a driver.
GIT_RUNS = re.compile(r"--(upload-pack|receive-pack|exec|ext-diff|textconv|config-env)\b|--config\b|-u$|-x$")
# The functions that hand their *args to a command, as module file and
# function, with the program: each call of one, by its name (an attribute
# call of a method's name anywhere, but procs's), is read as that command.
WRAPPERS = {
    ("pkgs.py", "Clone.git"): "git",
    ("release_tag.py", "repo_git"): "git",
    ("route_self.py", "self_git"): "git",
    ("route_self.py", "_held_git"): "git",
    ("mise.py", "Mise.run"): "mise",
    ("route_mise.py", "_mise"): "mise",
    ("route_build.py", "mkpkg_read"): "makepkg",
    ("notify.py", "Notifications._announce"): "notify-send",
}
assert len({qual.rsplit(".", 1)[-1] for _, qual in WRAPPERS}) == len(WRAPPERS), "a name can mean one wrapper only"
# The OUTSIDE lines of lib/omabump that stand, as file, function and line,
# each with why: tests/test_sudo_surface.py fails on any other, and on one
# of these the code no longer has; tests/verify-review does not count them.
EXCEPTIONS = {
    ("lib/omabump/feeds.py", "feed_version", "OUTSIDE: bash runs the code it is handed: bash -c {feed.command}"):
        "a `command` feed is a command line you wrote in your own apps.json; it runs as you, as your shell would",
    ("lib/omabump/tools.py", "_python_old",
     "OUTSIDE: python3 runs the code it is handed: python3 -c import sys; sys.exit(sys.version_info < (3, 11))"):
        "asks the python3 the launcher would use for its version, with a constant program that runs nothing else",
}
# An argv's words beyond those written at the call: a wrapper's *args (its
# callers' words, read at each call) and a list this reader does not read.
CALLER, REST = "{*args}", "{*...}"


class Module:
    """A module by its path in the package (name): "pkgs.py" for one of the
    package itself, "sub/pkgs.py" for a subpackage's."""

    def __init__(self, path, src, name=None):
        self.path, self.name = path, name or path.rsplit("/", 1)[-1]
        self.tree = ast.parse(src, path)
        self.parents = {c: n for n in ast.walk(self.tree) for c in ast.iter_child_nodes(n)}
        self.project = {self.name: self}
        # How often each module-level name is bound, in any block at module
        # level (if, for, with, try), by any form; a global statement or a
        # walrus anywhere counts twice. A constant is a name bound once, by
        # NAME = value or by an import.
        self.binds = collections.Counter()
        todo = list(self.tree.body)
        while todo:
            n = todo.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self.binds[n.name] += 1
                continue
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                self.binds.update((a.asname or a.name).split(".")[0] for a in n.names)
            elif isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
                self.binds[n.id] += 1
            elif isinstance(n, ast.ExceptHandler) and n.name:
                self.binds[n.name] += 1
            elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name or isinstance(n, ast.MatchMapping) and n.rest:
                self.binds[getattr(n, "name", None) or n.rest] += 1
            todo += ast.iter_child_nodes(n)
        for n in ast.walk(self.tree):
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                self.binds.update(n.names * 2)
            elif isinstance(n, ast.NamedExpr):
                self.binds[n.target.id] += 2
        self.consts = {n.targets[0].id: n.value for n in self.tree.body if isinstance(n, ast.Assign)
                       and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                       and self.binds[n.targets[0].id] == 1}

    def local(self, node):
        """Whether a Name is a parameter or local of a function around it."""
        fn = self.enclosing(node)
        while fn is not None:
            a = fn.args
            if node.id in {p.arg for p in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if p} or any(
                    isinstance(n, ast.Name) and n.id == node.id and not isinstance(n.ctx, ast.Load)
                    for n in ast.walk(fn)):
                return True
            fn = self.enclosing(fn)
        return False

    def relative(self, level, module):
        """The name in the package, without .py, of what a relative import
        reads: ("pkgs" for from .pkgs, "pkgs" for from ..pkgs in sub/x.py)."""
        at = self.name.split("/")[:-1]
        at = at[:max(len(at) - (level - 1), 0)]
        return "/".join(at + module.split("."))

    def modules(self):
        """The module-level names bound once, to a module, as the module's
        name in the package: {"rb": "route_build"} for from . import
        route_build as rb."""
        out = {}
        for n in self.tree.body:
            if isinstance(n, ast.Import) or isinstance(n, ast.ImportFrom) and n.level and not n.module:
                for a in n.names:
                    name = a.asname or a.name.split(".")[0]
                    if self.binds[name] == 1:
                        out[name] = (self.relative(n.level, a.name) if isinstance(n, ast.ImportFrom)
                                     else (a.name if a.asname else name).rsplit(".", 1)[-1])
        return out

    def enclosing(self, node):
        p = self.parents.get(node)
        while p is not None and not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
            p = self.parents.get(p)
        return p

    def cls(self, node):
        p = self.parents.get(node)
        while p is not None and not isinstance(p, ast.ClassDef):
            p = self.parents.get(p)
        return p.name if p is not None else None

    def qualname(self, node):
        names, p = [], self.parents.get(node)
        while p is not None:
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(p.name)
            p = self.parents.get(p)
        return ".".join(reversed(names)) or "(top level)"

    def const(self, node):
        """The value node of a module-level constant a Name reads, here or
        imported by name from a module of the package (from .pkgs import
        GIT_SAFE); None for any other name, a function's own among them."""
        name = node.id
        if self.local(node) or self.binds[name] != 1:
            return None
        if name in self.consts:
            return self.consts[name]
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.level and node.module:
                other = self.project.get(self.relative(node.level, node.module) + ".py")
                for a in node.names:
                    if (a.asname or a.name) == name and other is not None and a.name in other.consts:
                        return other.consts[a.name]
        return None

    def word(self, e):
        """The text of a word known at the call: a constant, a module-level
        constant, str() of one, an f-string of constants; else None."""
        if isinstance(e, ast.Name) and isinstance(self.const(e), ast.Constant):
            e = self.const(e)
        if isinstance(e, ast.Constant) and isinstance(e.value, (str, int, float)) and not isinstance(e.value, bool):
            return str(e.value)
        if isinstance(e, ast.JoinedStr) and all(isinstance(p, ast.Constant) for p in e.values):
            return "".join(p.value for p in e.values)
        if isinstance(e, ast.Call) and ast.unparse(e.func) == "str" and len(e.args) == 1:
            return self.word(e.args[0])
        return None

    def program(self, e):
        """The program a word names: a known word's file name, or a path's
        whose file name is written (f"{dir}/bin/x", os.path.join(dir, "x"))."""
        w = self.word(e)
        if w is None and isinstance(e, ast.JoinedStr) and isinstance(e.values[-1], ast.Constant) \
                and "/" in e.values[-1].value:
            w = e.values[-1].value
        if w is None and isinstance(e, ast.Call) and ast.unparse(e.func) == "os.path.join" and e.args:
            w = self.word(e.args[-1])
        return None if w is None else w.rsplit("/", 1)[-1]

    def words(self, e, fn):
        """An argv expression as a list of word nodes, CALLER for fn's
        *args and REST for a list it does not read; None when it is not a
        list written at the call."""
        vararg = fn.args.vararg.arg if fn is not None and fn.args.vararg else None
        if isinstance(e, ast.BinOp) and isinstance(e.op, ast.Add):
            left, right = self.words(e.left, fn), self.words(e.right, fn)
            return None if left is None else left + (right if right is not None else [REST])
        if isinstance(e, ast.Call) and ast.unparse(e.func) == "list" and len(e.args) == 1:
            e = e.args[0]
        if isinstance(e, ast.Name):
            if e.id == vararg:
                return [CALLER]
            value = self.const(e)
            return self.words(value, None) if isinstance(value, (ast.List, ast.Tuple)) else None
        if not isinstance(e, (ast.List, ast.Tuple)):
            return None
        out = []
        for elt in e.elts:
            if isinstance(elt, ast.Starred):
                out += self.words(elt.value, fn) or [REST]
            else:
                out.append(elt)
        return out


def shape(items):
    """An argv as words: constants as they are, the rest as {expr}."""
    return " ".join(i if isinstance(i, str) else i.value if isinstance(i, ast.Constant) and isinstance(i.value, str)
                    else "{" + ast.unparse(i) + "}" for i in items)


# --- the programs' rules ----------------------------------------------------------
#
# Each takes the module and the argv's items (word nodes, CALLER, REST) and
# says why lib/omabump may not run it as you, or None. CALLER ends what a
# rule reads: the rest is each caller's, read at its call.


def _w(m, items, i):
    return None if i >= len(items) or items[i] in (CALLER, REST) else m.word(items[i])


def rule_pacman(m, items):
    op = _w(m, items, 1) or ""
    return None if op.startswith("-Q") or op == "-T" else "pacman other than a query (-Q... or -T)"


def rule_makepkg(m, items):
    skip = False
    for i, item in enumerate(items[1:], 1):
        if skip and item in (CALLER, REST):
            return "makepkg with a --config or -p this reader cannot know"
        if item == CALLER:
            continue
        word = _w(m, items, i)
        if skip:
            # A value known at the call, or a path whose file name is
            # written there (f"{run.env.cache_dir}/makepkg.conf"); never
            # a variable.
            if m.program(item) is None:
                return "makepkg with a --config or -p this reader cannot know"
            skip = False
        elif word is None:
            return "makepkg with an argument this reader cannot know"
        elif word in ("--config", "-p"):
            skip = True
        elif word not in MAKEPKG_FLAGS:
            return f"makepkg {word}"
    return None


def rule_mise(m, items):
    if items[1:2] == [CALLER]:
        return None
    sub = _w(m, items, 1)
    if sub not in MISE_SUBCOMMANDS:
        return "mise with a subcommand other than those it runs (MISE_SUBCOMMANDS)"
    if sub in ("settings", "config") and _w(m, items, 2) != "ls":
        return f"mise {sub} other than ls"
    return None


def rule_installer(m, items):
    return None if len(items) == 2 and _w(m, items, 1) == "--help" else "omabump-install other than --help"


def rule_omarchy(m, items):
    return None if [_w(m, items, 1), _w(m, items, 2)] == ["plugin", "validate"] else "omarchy other than plugin validate"


def rule_omarchy_shell(m, items):
    if _w(m, items, 1) == "shell" and _w(m, items, 2) == "rescanPlugins" and len(items) == 3:
        return None
    if (_w(m, items, 1) == "shell" and _w(m, items, 2) == "setBarWidget"
            and _w(m, items, 4) == "skippedVersions" and _w(m, items, 6) == "{}" and len(items) == 7
            and CALLER not in items and REST not in items):
        return None
    return "omarchy-shell other than shell rescanPlugins or shell setBarWidget ... skippedVersions"


def _git_runs(m, e):
    """Whether a word known at the call, or an f-string's constant start,
    is an option of git that runs a command."""
    heads = [m.word(e)] + ([e.values[0].value] if isinstance(e, ast.JoinedStr) and e.values
                           and isinstance(e.values[0], ast.Constant) else [])
    return any(h is not None and GIT_RUNS.match(h) for h in heads)


def _git_setting_ok(m, e):
    """Whether the word after git's -c is one of GIT_SETTINGS, or
    GIT_DATA_SETTING with a value (an f-string's constant start)."""
    word = m.word(e)
    if word is None and isinstance(e, ast.JoinedStr) and isinstance(e.values[0], ast.Constant):
        return e.values[0].value.startswith(GIT_DATA_SETTING)
    return word is not None and (word in GIT_SETTINGS or word.startswith(GIT_DATA_SETTING))


def rule_git(m, items):
    caller = CALLER in items
    if caller:
        # A wrapper's own words after its callers' are read here: none
        # unknown, none that runs a command.
        after = items[items.index(CALLER) + 1:]
        if REST in after:
            return "git with arguments this reader cannot know"
        if any(e != CALLER and _git_runs(m, e) for e in after):
            return "git with an option that runs a command"
        items = items[:items.index(CALLER)]
    # Before the subcommand only -C (any directory), --no-pager and -c with
    # a setting of GIT_SETTINGS.
    i = 1
    while i < len(items):
        word = _w(m, items, i)
        if word == "-C" and i + 1 < len(items) and items[i + 1] != REST:
            i += 2
        elif word == "-c" and i + 1 < len(items) and items[i + 1] not in (CALLER, REST):
            if not _git_setting_ok(m, items[i + 1]):
                return "git -c with a setting other than those it is given (GIT_SETTINGS)"
            i += 2
        elif word == "--no-pager":
            i += 1
        elif word is None or word.startswith("-"):
            return "git with an option before its subcommand this reader does not allow"
        else:
            break
    if i >= len(items):
        # The subcommand is each caller's, read at its call; a wrapper's own
        # words after it would be read as the subcommand's, unread here.
        if caller and any(e != CALLER for e in after):
            return "git with words of its own after its callers' subcommand"
        return None
    sub, rest = _w(m, items, i), items[i + 1:]
    if sub not in GIT_SUBCOMMANDS:
        return "git with a subcommand other than those it runs (GIT_SUBCOMMANDS)"
    if sub == "config" and not any(m.word(e) in GIT_CONFIG_READS for e in rest if e != REST):
        return "git config other than a read"
    if REST in rest:
        return "git with arguments this reader cannot know"
    return "git with an option that runs a command" if any(_git_runs(m, e) for e in rest) else None


RULES = {"pacman": rule_pacman, "makepkg": rule_makepkg, "mise": rule_mise, "omarchy": rule_omarchy,
         "omarchy-shell": rule_omarchy_shell, "omabump-install": rule_installer, "git": rule_git}


def judge(m, items, is_priv):
    """("row", "") for privileged.py's own root command, ("ok", "") for an
    allowed program that passes its rule, else ("outside", why)."""
    prog = m.program(items[0]) if items and items[0] not in (CALLER, REST) else None
    if prog is None:
        return "outside", "a program that is neither a literal nor a module-level constant"
    if prog in ROOT_WORDS:
        return ("row", "") if is_priv else ("outside", "")
    if prog == "timeout":
        i = 1
        while i < len(items) and (_w(m, items, i) or "").startswith("-"):
            opt = _w(m, items, i)
            pattern = DURATION if TIMEOUT_VALUE.get(opt) == "duration" else SIGNAL
            if opt in TIMEOUT_FLAGS:
                i += 1
            elif opt in TIMEOUT_VALUE and pattern.fullmatch(_w(m, items, i + 1) or ""):
                i += 2
            else:
                return "outside", "a timeout option this reader does not know"
        if not DURATION.fullmatch(_w(m, items, i) or ""):
            return "outside", "timeout without a duration this reader can read"
        return judge(m, items[i + 1:], is_priv)
    if SHELL_OR_INTERPRETER.fullmatch(prog):
        return "outside", f"{prog} runs the code it is handed"
    if prog not in ALLOWED:
        return "outside", f"{prog} is no program lib/omabump runs (ALLOWED)"
    if any(ROOT_RE.search(_w(m, items, i) or "") for i in range(1, len(items))):
        return "outside", f"{prog} with an argument that names root"
    why = RULES[prog](m, items) if prog in RULES else None
    if why:
        return "outside", why
    return "ok", ""


# --- a module ---------------------------------------------------------------------


def spawn_rule(m):
    """Where a module other than procs.py touches a way to start processes
    or code, as (node, what)."""
    out = []
    for node in ast.walk(m.tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[0] not in IMPORTS for a in node.names):
                out.append((node, "imports a module this reader has not vouched for (IMPORTS)"))
        elif isinstance(node, ast.ImportFrom) and not node.level:
            if (node.module or "").split(".")[0] not in IMPORTS:
                out.append((node, "imports from a module this reader has not vouched for (IMPORTS)"))
            elif any(a.name == "*" or SPAWN_ATTR.fullmatch(a.name) for a in node.names):
                out.append((node, "imports a way to start processes by name"))
        elif isinstance(node, ast.Attribute) and SPAWN_ATTR.fullmatch(node.attr) or (
                isinstance(node, ast.Call) and ast.unparse(node.func) == "getattr" and len(node.args) > 1
                and isinstance(node.args[1], ast.Constant) and SPAWN_ATTR.fullmatch(str(node.args[1].value))):
            out.append((node, "reads a way to start processes"))
        elif isinstance(node, ast.Name) and node.id in SPAWN_BUILTINS:
            out.append((node, f"uses {node.id}"))
    return out


def docstrings(tree):
    """The nodes of the module's docstrings, its classes' and functions'."""
    return {n.body[0].value for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}


def pycalls(m):
    """The privileged calls and OUTSIDE lines of one module (see above)."""
    found = []
    is_priv, is_procs = m.name == "privileged.py", m.name == "procs.py"

    def outside(node, text, where=None):
        found.append((m.path, where or m.qualname(node), "OUTSIDE: " + text, getattr(node, "lineno", 0)))

    defined = {f"{m.qualname(n)}.{n.name}".removeprefix("(top level).") for n in ast.walk(m.tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for (file, qual) in WRAPPERS:
        if file == m.name and qual not in defined:
            outside(m.tree, f"WRAPPERS lists {qual}, which this module does not have", qual)
    # The wrappers by the name they are called by; a module's function of
    # that name (procs.run, subprocess.run) is none.
    wrappers = {qual.rsplit(".", 1)[-1]: (file, qual, prog) for (file, qual), prog in WRAPPERS.items()}
    modules = m.modules()

    def wrapper_named(node):
        """The wrapper a name reads: a function by its name, or as an
        attribute of its module (route_build.mkpkg_read, rb.mkpkg_read) or
        of anything not a module; a method as an attribute of anything but
        a module that has a function of that name (procs.run,
        subprocess.run), and of self only in its own class."""
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and "." not in wrappers.get(node.id, "..")[1]:
            return wrappers[node.id]
        if not (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and node.attr in wrappers):
            return None
        w, v = wrappers[node.attr], node.value
        mod = modules.get(v.id) if isinstance(v, ast.Name) and not m.local(v) else None
        if mod is not None:
            if mod == w[0].removesuffix(".py") and "." not in w[1]:
                return w
            other = m.project.get(mod + ".py")
            if other is None or any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == node.attr
                                    for n in other.tree.body):
                return None
            return w
        if isinstance(v, ast.Name) and v.id == "self" and "." in w[1] and m.cls(node) != w[1].split(".")[0]:
            return None
        return w
    said = docstrings(m.tree) if is_procs else ()
    for node in ast.walk(m.tree):
        if is_procs and isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and node not in said:
            text = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
            if ROOT_RE.search(text):
                outside(node, f"procs.py names a way to root: {ast.unparse(node)}")
        # procs and privileged as themselves, their commands called as
        # written: else a call goes unread.
        if isinstance(node, ast.ImportFrom) and (
                (node.module or "").rsplit(".", 1)[-1] in ("procs", "privileged")
                or any(a.name in ("procs", "privileged") and a.asname not in (None, a.name) for a in node.names)) \
                or isinstance(node, ast.Import) and any(a.name.rsplit(".", 1)[-1] in ("procs", "privileged")
                                                        for a in node.names):
            outside(node, "procs and privileged are imported as themselves: " + ast.unparse(node))
        if isinstance(node, ast.ImportFrom) and any(a.asname not in (None, a.name) and a.name in wrappers
                                                    for a in node.names):
            outside(node, "a wrapper imported under another name, whose calls go unread: " + ast.unparse(node))
        if isinstance(node, ast.Attribute) and node.attr in ("procs", "privileged"):
            outside(node, f"{node.attr} read other than by its own name: " + ast.unparse(node))
        # A wrapper only called by its name, which is how its calls are found.
        call = m.parents.get(node)
        if wrapper_named(node) and not (isinstance(call, ast.Call) and call.func is node):
            outside(node, f"a wrapper used other than by calling it: {ast.unparse(call or node)}")
        if isinstance(node, ast.Name) and node.id in ("procs", "privileged") and not is_procs:
            parent = m.parents.get(node)
            grand = m.parents.get(parent)
            called = isinstance(parent, ast.Attribute) and isinstance(grand, ast.Call) and grand.func is parent
            if node.id == "privileged" and called and not is_priv:
                found.append((m.path, m.qualname(grand), ast.unparse(grand), grand.lineno))
            elif not called and (node.id == "privileged" or not isinstance(parent, ast.Attribute)
                                 or parent.attr in PY_SPAWNERS):
                outside(node, f"{node.id} used other than by calling it: " + ast.unparse(parent or node))
            elif node.id == "procs" and parent.attr not in PROCS_API:
                outside(node, "a function of procs this reader has not vouched for (PROCS_API): "
                        + ast.unparse(grand if called else parent))
        if not isinstance(node, ast.Call) or is_procs:
            continue
        f, fn = node.func, m.enclosing(node)
        receiver = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else None
        if receiver == "procs" and f.attr in PY_SPAWNERS:
            if any(k.arg is None for k in node.keywords):
                outside(node, "a command with **keywords, whose env= this reader cannot read: " + ast.unparse(node))
            env = next((k.value for k in node.keywords if k.arg == "env"), None)
            if env is not None and not is_priv and any(isinstance(n, ast.Constant) and isinstance(n.value, str)
                                                       and ROOT_RE.search(n.value) for n in ast.walk(env)):
                outside(node, "an env= that names root: " + ast.unparse(node))
            argv = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "argv"), None)
            argvs = [m.words(e, fn) for e in ([argv.body, argv.orelse] if isinstance(argv, ast.IfExp) else [argv])]
            shown = None
        elif wrapper_named(f):
            file, qual, prog = wrapper_named(f)
            target = m.project.get(file)
            defs = [n for n in ast.walk(target.tree) if isinstance(n, ast.FunctionDef)
                    and f"{target.qualname(n)}.{n.name}".removeprefix("(top level).") == qual] if target else []
            if not defs:
                outside(node, f"a call of {qual}, whose {file} this reader did not read: " + ast.unparse(node))
                continue
            fixed = len(defs[0].args.posonlyargs + defs[0].args.args) - ("." in qual)
            if any(isinstance(a, ast.Starred) for a in node.args[:fixed]):
                outside(node, f"a call of {qual} whose arguments this reader cannot place: " + ast.unparse(node))
                continue
            argvs = [[ast.Constant(prog)] + m.words(ast.List(elts=node.args[fixed:]), fn)]
            shown = ast.unparse(node)
        else:
            continue
        for items in argvs:
            if not items or items[0] in (CALLER, REST):
                outside(node, "a command whose argv is not written at the call: " + ast.unparse(node))
                continue
            if CALLER in items and WRAPPERS.get((m.name, m.qualname(node))) != m.program(items[0]):
                outside(node, f"a function that hands its *args to {shape(items[:1])}, not in WRAPPERS with it: "
                        + (shown or shape(items)))
                continue
            kind, why = judge(m, items, is_priv)
            if kind == "row":
                found.append((m.path, m.qualname(node), shape(items), node.lineno))
            elif kind == "outside":
                outside(node, f"{why}: {shown or shape(items)}" if why else shown or shape(items))
    if not is_procs:
        for node, what in spawn_rule(m):
            outside(node, f"only procs.py starts processes; this {what}: " + ast.unparse(node))
    found = [(p, fn, "EXCEPTED: " + text.removeprefix("OUTSIDE: ") if EXCEPTIONS.get((p, fn, text), "").strip()
              else text, line) for p, fn, text, line in found]
    return sorted(set(found), key=lambda r: (r[3], r[2]))


# --- the launchers ----------------------------------------------------------------

# A program read whole: one single-quoted word, nothing joined to it (a
# '...'"..." goes on in a part not read, so it is no match, and its line
# names python).
LAUNCHER_PROGRAM = re.compile(r"python3 -I -c '([^']*)'(?=[ \t\n;&|)]|$)")
LAUNCHER_SHEBANG = "#!/bin/bash"
# The lines a launcher may have but its comments, the program among them.
LAUNCHER_LINES = [re.compile(p) for p in (
    r"set -euo pipefail",
    r'here=\$\(dirname "\$\(readlink -f "\$0"\)"\)',
    r'command -v python3 >/dev/null 2>&1 \|\| \{ echo "[^"`$\\]*" >&2; exit [0-9]+; \}',
    r'exec \x00 "\$\{here%/\*\}/lib" "\$@"',
)]


def launchers(path, src):
    """The OUTSIDE lines of a launcher: its first line, any line but a
    comment and those of LAUNCHER_LINES, and the Python it hands python3
    -I -c, read as a module of its own (line numbers its own), where a
    privileged call is one too; one line when there is no such program."""
    if "\x00" in src:
        return [(path, "(top level)", "OUTSIDE: a NUL in a launcher", 0)]
    if src.split("\n", 1)[0] != LAUNCHER_SHEBANG:
        return [(path, "(top level)", f"OUTSIDE: a launcher not run by {LAUNCHER_SHEBANG}: "
                 + src.split("\n", 1)[0], 1)]
    matches = [m for m in LAUNCHER_PROGRAM.finditer(src)
               if not src[src.rfind("\n", 0, m.start()) + 1:m.start()].lstrip().startswith("#")]
    if not matches:
        return [(path, "(top level)", "OUTSIDE: no python3 -I -c program this reader can find", 0)]
    found = []
    # Each program as one NUL; a line's number counts the program's lines.
    rest, at = "", 0
    for m in matches:
        rest += src[at:m.start()] + "\x00"
        at = m.end()
    rest += src[at:]
    eaten = [m.group(0).count("\n") for m in matches]
    n = 1
    for line in rest.split("\n"):
        if line.strip() and not line.startswith("#") and not any(p.fullmatch(line) for p in LAUNCHER_LINES):
            found.append((path, "(top level)", "OUTSIDE: a launcher line this reader does not allow: "
                          + line.replace("\x00", "<program>"), n))
        k = line.count("\x00")
        n += 1 + sum(eaten[:k])
        eaten = eaten[k:]
    for m in matches:
        try:
            rows = pycalls(Module(path, m.group(1), name="launcher.py"))
        except SyntaxError as e:
            rows = [(path, "(top level)", f"OUTSIDE: a program this reader cannot parse: {e.msg}", e.lineno or 0)]
        found += [row if row[2].startswith("OUTSIDE: ") else (*row[:2], "OUTSIDE: a launcher's own: " + row[2], row[3])
                  for row in rows]
    return found


def inventory(md):
    rows = []
    for line in md.splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]]
        if len(cells) != 4:
            continue
        f, fn, cmd, guard = (c.replace("\\|", "|") for c in cells)
        rows.append((f.strip("`"), fn.strip("`"), cmd[1:-1] if cmd.startswith("`") and cmd.endswith("`") else cmd,
                     guard))
    return rows


def package_modules(args):
    """(path, name in its package) of each module of args: a file's name is
    its own; a directory is a package, and its modules are every .py under
    it, by their path in it."""
    out = []
    for path in args:
        if not os.path.isdir(path):
            out.append((path, os.path.basename(path)))
            continue
        found = sorted(glob.glob("**/*.py", root_dir=path, recursive=True, include_hidden=True))
        if not found:
            sys.exit(f"sudo-surface.py: no Python module in {path}")
        out += [(os.path.join(path, name), name) for name in found]
    return out


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    out = []
    if mode == "pycalls":
        modules = []
        for path, name in package_modules(args):
            with open(path, encoding="utf-8") as f:
                modules.append(Module(path, f.read(), name))
        project = {m.name: m for m in modules}
        for m in modules:
            m.project = project
        for m in modules:
            out += pycalls(m)
    elif mode == "launchers":
        for path in args:
            try:
                with open(path, encoding="utf-8") as f:
                    out += launchers(path, f.read())
            except (OSError, UnicodeDecodeError) as e:
                out.append((path, "(top level)", f"OUTSIDE: a launcher this reader cannot read: {e}", 0))
    elif mode == "inventory":
        with open(args[0], encoding="utf-8") as f:
            out = inventory(f.read())
    else:
        sys.exit(f"sudo-surface.py: no mode '{mode}'")
    for row in out:
        print("\t".join(str(c) for c in row))


if __name__ == "__main__":
    main()
