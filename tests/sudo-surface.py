"""The places Omabump runs something as root, for tests/test_sudo_surface.py.

  python3 -I tests/sudo-surface.py pycalls <python file>...
      one line per privileged call of lib/omabump: file, enclosing function,
      command shape and line, tab-separated. The line is for the reader; the
      first three fields are the call's identity. Each command a function
      of privileged.py runs as root, each call into privileged elsewhere,
      and, prefixed OUTSIDE:, any other way to root (see pycalls below)
  python3 -I tests/sudo-surface.py launchers <script>...
      the same OUTSIDE lines for the Python a launcher in bin/ hands
      python3 -I -c, the program read as a module of its own
  python3 -I tests/sudo-surface.py inventory <markdown file>
      the rows of the inventory tables in that file: file, function,
      command shape, guard, tab-separated.
"""

import ast
import os
import re
import sys

ROOT_WORDS = {"sudo", "sudo-rs", "sudoedit", "doas", "pkexec", "run0", "su", "systemd-run"}
MAKEPKG_PRIV = re.compile(r"^(-[A-Za-z]*[sir][A-Za-z]*|--syncdeps|--install|--rmdeps)$")
ROOT_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(ROOT_WORDS)) + r")(?![\w-])")


# --- lib/omabump ----------------------------------------------------------------------
#
# Omabump runs a command as root only through lib/omabump/privileged.py, one
# function per command, and starts any process only through
# lib/omabump/procs.py. pycalls reports, per file, as
# file<TAB>function<TAB>shape<TAB>line:
#   - in privileged.py, each command a function runs: its argv's words, an
#     expression as {expr} (the row of the inventory that function needs);
#   - anywhere else, each call into privileged (privileged.make_run_dir(run_dir),
#     as written): every caller is listed, with the guard it keeps;
#   - anywhere else, prefixed OUTSIDE, deny by default: in any module but
#     procs.py, any touch of a process-spawning API (spawn_api_uses), so
#     that every command runs through a call of procs.run, fg or become;
#     and for each such call, any command but one of a program in ALLOWED
#     that passes its rule (py_judge), read after a wrapper's *args are
#     replaced by what its callers pass: a first word this reader cannot
#     follow to a constant (a constant, a path, a variable or a parameter
#     followed to its value, where it is written); one of ROOT_WORDS; a
#     shell or an interpreter (SHELL_OR_INTERPRETER); a wrapper but
#     timeout, read strictly; an argument known whole that names root;
#     procs or privileged imported by name or used other than by calling
#     one of its functions.
# An OUTSIDE line is a failure whatever the inventory says, but for one of
# EXCEPTIONS, which is printed EXCEPTED instead. procs.py itself is read by
# its reviewers, not here: its argv is its caller's.

# The calls that start a command, as module.function: procs's own.
PY_SPAWNERS = {("procs", "run"), ("procs", "fg"), ("procs", "become")}
# Modules that run commands for the others: their own spawning is the one
# every call above goes through, so its argv is the caller's.
PY_SPAWN_MODULES = {"procs.py"}
# The structural rule (spawn_api_uses), deny by default: outside
# PY_SPAWN_MODULES a module imports (absolutely; its package's own modules
# are each read) only the modules of IMPORTS, each read for what it hands
# out by name or text (the attributes below). Python has more ways to run a
# command or code than any list of them names; a module that is on no list
# is one more for a reviewer to vouch for here.
IMPORTS = {
    "base64", "binascii", "collections", "contextlib", "dataclasses", "datetime", "decimal", "fcntl", "fnmatch",
    "hashlib", "json", "os", "re", "secrets", "shutil", "signal", "stat", "string", "sys", "time", "traceback",
    "typing", "unicodedata",
    "omabump",  # the package, as a launcher imports it
}
# Outside PY_SPAWN_MODULES no module imports one of these, nor reads it as another module's attribute
# (shutil.os, asyncio.subprocess): each starts processes, loads code by
# name, or hands out the modules and functions that do.
SPAWN_MODULES = {"subprocess", "_posixsubprocess", "posix", "pty", "multiprocessing", "concurrent", "ctypes",
                 "_ctypes", "cffi", "importlib", "runpy", "code", "builtins", "webbrowser", "inspect",
                 # These start a process of their own: platform's file,
                 # pydoc's pager, uuid's getnode, ensurepip's and venv's pip,
                 # distutils.spawn.
                 "platform", "pydoc", "uuid", "ensurepip", "venv", "distutils", "setuptools",
                 # These run code given as text, a name or bytes: timeit,
                 # the debuggers and profilers, trace, doctest, pickle and
                 # its kin, pkgutil.resolve_name.
                 "timeit", "pdb", "bdb", "cProfile", "profile", "trace", "doctest", "pickle", "_pickle", "shelve",
                 "marshal", "copyreg", "pkgutil", "zipimport",
                 # gc hands out any object's referents: os's namespace.
                 "gc"}
# Read as an attribute of anything, or named in an import (from os import
# system), these start a process or reach a module or name past this
# reader: os's exec, spawn, fork, system and popen, asyncio's
# subprocesses, sys.modules, a builtin's exec and eval (len.__self__.exec),
# fcntl.ioctl (TIOCSTI types into the terminal),
# a frame's namespaces, and the dunders that hand one out.
SPAWN_ATTR = re.compile(
    r"_?exec[lv]?p?e?|eval|_?spawn[lv]p?e?f?|meta_path|path_hooks|path_importer_cache|posix_spawnp?|system|popen|fork|forkpty|startfile|"
    r"create_subprocess_(exec|shell)|subprocess_(exec|shell)|ProcessPoolExecutor|modules|"
    r"attrgetter|methodcaller|getattr_static|getmembers|getmembers_static|get_referents|get_referrers|_getframe|f_builtins|f_globals|f_locals|f_back|"
    r"gi_frame|cr_frame|ag_frame|tb_frame|bltns|ioctl|gi_code|cr_code|ag_code|f_code|CodeType|FunctionType|LambdaType|"
    # string's and typing's lookups of a name or code given as text.
    r"Formatter|get_field|get_value|vformat|get_type_hints|ForwardRef|_eval_type|evaluate_forward_ref|"
    r"__(dict|globals|builtins|import|getattribute|subclasses|loader|spec|code|closure|self|func|"
    r"reduce|reduce_ex|class_getitem)__")
# Their names, as a variable or an attribute (code, inspect, platform, uuid,
# profile and trace are a variable's names too often: their import is what
# fails).
SPAWN_MODULE_WORDS = SPAWN_MODULES - {"code", "inspect", "platform", "uuid", "profile", "trace"}
# Attributes that are modules of their own: os and sys reach every other.
MODULE_ATTRS = SPAWN_MODULE_WORDS | {"os", "sys", "inspect"}
# A standard module an allowed one hands out as an attribute (typing.types,
# dataclasses.inspect) is one IMPORTS has not vouched for either.
OTHER_MODULES = set(sys.stdlib_module_names) - IMPORTS
# The private names of an allowed module a module may read (os._exit);
# any other (dataclasses._FuncBuilder) is unvouched for.
PRIVATE_OK = {"_exit"}
# procs and privileged read only as their bare names (pycalls): as another
# module's attribute (check.procs.run) or by getattr their calls go unread.
READ_MODULES = {"procs", "privileged"}
# Builtins that run code given as text, look a name up by a string, or
# start a process (help's pager):
# never outside procs.py. getattr only with a constant name (spawn_api_uses).
SPAWN_BUILTINS = {"__import__", "eval", "exec", "compile", "__builtins__", "vars", "globals", "locals",
                  "breakpoint", "help"}
# Deny by default: outside privileged.py, a command runs only when its
# program (the basename of its first word, after timeout) is one of these,
# and passes the program's own rule (py_rules). Each is run as you; why it
# is here is the comment beside it. A shell or an interpreter never is
# (SHELL_OR_INTERPRETER): it runs whatever code it is handed.
ALLOWED = {
    "7z",                       # reads a self-updating AppImage's version (installed.py)
    "bsdtar",                   # lists and reads package archives
    "curl",                     # every download: feeds, the repo database, packages
    "git",                      # the omarchy-pkgs clone and the plugin's own self-update
    "gpg", "gpgconf",           # package and recipe signatures, in a keyring of their own
    "makepkg",                  # reads a recipe (--packagelist, --printsrcinfo); never -s, -i or -r (rule)
    "mise",                     # lists the CLI tools, installs one (MISE_SUBCOMMANDS, rule)
    "notify-send",              # the desktop notification
    "omabump-check",            # this plugin's own checker (bin/)
    "omarchy",                  # only `omarchy plugin validate` (rule)
    "omarchy-plugin-validate",  # Omarchy's plugin validator
    "omarchy-shell",            # `omarchy-shell shell rescanPlugins` after a self-update
    "pacman",                   # queries only, -Q... (rule): as you, pacman changes nothing anyway
    "pacman-conf",              # pacman's own paths
    "sync-upstream",            # omarchy-pkgs' bin/sync-upstream at the pinned commit, Build now
}
SHELL_OR_INTERPRETER = re.compile(
    r"((ba|da|z|k|mk|c|tc|fi|y|a|o?k)?sh|busybox|toybox|(python|pypy|perl|ruby|irb|node|nodejs|deno|bun|php|"
    r"lua|luajit|tclsh|wish|expect|awk|gawk|mawk|nawk|guile|racket|julia|R|Rscript|pwsh|osascript|"
    r"java|jshell|scala|groovy|elixir|erl|escript|swift|dotnet|ghci|runghc|sbcl|clisp|gdb|vim?|nvim|emacs)"
    r"[0-9.]*(-[0-9.]+)?)")
assert not any(SHELL_OR_INTERPRETER.fullmatch(p) for p in ALLOWED)
# timeout's options: those that take a value (as the next word), and those
# that do not. Any other option word fails: where the command starts is
# then this reader's guess.
TIMEOUT_VALUE = {"-k": "duration", "--kill-after": "duration", "-s": "signal", "--signal": "signal"}
TIMEOUT_FLAGS = {"--foreground", "--preserve-status", "-v", "--verbose"}
DURATION = re.compile(r"[0-9]+(\.[0-9]+)?[smhd]?")
SIGNAL = re.compile(r"[A-Z0-9]+")
# mise's subcommands lib/omabump runs, as the first word after mise: the
# reads, and the installer's install and up of a tool (as you, in your mise
# directories); settings and config only as `settings ls` and `config ls`.
# Never exec, x, run, tasks or any other that runs a command it is given.
MISE_SUBCOMMANDS = {"ls", "outdated", "latest", "current", "where", "version", "--version", "settings", "config",
                    "install", "up"}
# The OUTSIDE lines of lib/omabump that stand, as file, function and line,
# each with why: tests/test_sudo_surface.py fails on any other, and on one
# of these the code no longer has; tests/verify-review does not count them.
EXCEPTIONS = {
    ("lib/omabump/feeds.py", "feed_version", "OUTSIDE: bash runs the code it is handed: bash -c {feed.command}"):
        "a `command` feed is a command line you wrote in your own apps.json; it runs as you, as your shell would",
    ("lib/omabump/tools.py", "_python_old",
     "OUTSIDE: python3 runs the code it is handed: {found} -c import sys; sys.exit(sys.version_info < (3, 11))"):
        "asks the python3 the launcher would use for its version, with a constant program that runs nothing else",
}

# git's subcommands lib/omabump runs, as the first word after git's own
# options: none runs a command it is given (never submodule, rebase,
# bisect, filter-branch, difftool, or an alias). config only to read.
GIT_SUBCOMMANDS = {"add", "cat-file", "checkout", "clean", "config", "diff", "fetch", "init", "log", "ls-tree",
                   "merge", "merge-base", "remote", "reset", "rev-parse", "show", "status"}
GIT_CONFIG_READS = {"--get", "--get-all", "--get-regexp", "-l", "--list"}
# Options of those subcommands that run a command or a driver.
GIT_RUNS = re.compile(r"--(upload-pack|receive-pack|exec|ext-diff|textconv|config-env)\b|--config\b|-u$|-x$")
# Modules whose calls are commands (PY_SPAWNERS), never a wrapper's *args.
SPAWN_MODULE_NAMES = {m for m, _ in PY_SPAWNERS}
UNKNOWN = object()


class PyFile:
    def __init__(self, path, src):
        self.path = path
        self.tree = ast.parse(src, path)
        self.parents = {}
        for node in ast.walk(self.tree):
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
        self.project = [self]  # every file read (pycalls)
        self.funcs = {}  # name -> [FunctionDef]
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.funcs.setdefault(node.name, []).append(node)

    def enclosing(self, node):
        """The innermost function around node, or None."""
        p = self.parents.get(node)
        while p is not None and not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef)):
            p = self.parents.get(p)
        return p

    def qualname(self, node):
        names = []
        p = self.parents.get(node)
        while p is not None:
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(p.name)
            p = self.parents.get(p)
        return ".".join(reversed(names)) or "(top level)"

    # --- the words a command's argv may start with -------------------------------

    def values(self, expr, scope, depth=0):
        """The values expr may have, as AST nodes: names followed to what
        is assigned to them in their function, a parameter to what its
        callers in this file pass. UNKNOWN where this reader stops."""
        if depth > 6:
            return [UNKNOWN]
        if expr in self.parents:
            # Followed where it is written: a caller's list reached through
            # a parameter names the caller's variables.
            scope = self.enclosing(expr)
        if isinstance(expr, ast.Name):
            fn = scope
            found = []
            if fn is not None:
                for node in ast.walk(fn):
                    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expr.id
                                                            for t in node.targets):
                        found += self.values(node.value, fn, depth + 1)
                    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and isinstance(node.target, ast.Name) \
                            and node.target.id == expr.id and node.value is not None:
                        found += self.values(node.value, fn, depth + 1)
                    elif isinstance(node, ast.For) and isinstance(node.target, ast.Name) \
                            and node.target.id == expr.id and isinstance(node.iter, (ast.Tuple, ast.List)):
                        for elt in node.iter.elts:
                            found += self.values(elt, fn, depth + 1)
                params = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
                if expr.id in params:
                    found += self.param_values(fn, expr.id, depth + 1)
            if not found:
                # A module-level constant.
                for node in self.tree.body:
                    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expr.id
                                                            for t in node.targets):
                        found += self.values(node.value, None, depth + 1)
            if not found:
                # A constant of another module of the package, imported by
                # name (from .pkgs import GIT_SAFE): as that module has it.
                for node in self.tree.body:
                    if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
                        for a in node.names:
                            if (a.asname or a.name) == expr.id:
                                for other in self.project:
                                    if other.path.rsplit("/", 1)[-1] == node.module + ".py":
                                        found += other.values(ast.Name(id=a.name), None, depth + 1)
            return found or [UNKNOWN]
        if isinstance(expr, ast.IfExp):
            return self.values(expr.body, scope, depth + 1) + self.values(expr.orelse, scope, depth + 1)
        if isinstance(expr, ast.BoolOp):
            return [v for e in expr.values for v in self.values(e, scope, depth + 1)]
        return [expr]

    def param_values(self, fn, name, depth):
        args = fn.args.posonlyargs + fn.args.args
        pos = next((i for i, a in enumerate(args) if a.arg == name), None)
        # A method called on its object: the object is not passed.
        if pos is not None and args and args[0].arg in ("self", "cls"):
            pos -= 1
        found = []
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.Call):
                continue
            callee = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
            if callee != fn.name:
                continue
            scope = self.enclosing(node)
            for kw in node.keywords:
                if kw.arg == name:
                    found += self.values(kw.value, scope, depth)
            if pos is not None and 0 <= pos < len(node.args) and not any(
                    isinstance(a, ast.Starred) for a in node.args[:pos + 1]):
                found += self.values(node.args[pos], scope, depth)
        return found or [UNKNOWN]

    def words(self, argv, scope, depth=0):
        """Each argv argv may be, as a list of word nodes (a Starred for
        what this reader cannot split), or UNKNOWN."""
        out = []
        for v in self.values(argv, scope, depth):
            if v is UNKNOWN:
                out.append(UNKNOWN)
            elif isinstance(v, (ast.List, ast.Tuple)):
                out.append(list(v.elts))
            elif isinstance(v, ast.BinOp) and isinstance(v.op, ast.Add):
                for left in self.words(v.left, scope, depth + 1):
                    for right in self.words(v.right, scope, depth + 1):
                        out.append(UNKNOWN if left is UNKNOWN else left + ([ast.Starred(value=v.right)]
                                                                         if right is UNKNOWN else right))
            elif isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "list" and v.args:
                out.append([ast.Starred(value=v.args[0])])
            else:
                out.append(UNKNOWN)
        return out

    def word_values(self, word, scope, depth=0, partial=True):
        """What a word may be, as text: a constant (a number as it prints),
        an f-string of constants, str() or shutil.which() of one; with
        partial, also a path of which only the tail is known (an f-string
        ending in /name, os.path.join(..., "name")) as that tail. None
        where unknown."""
        out = []
        for v in self.values(word, scope, depth):
            if isinstance(v, ast.Constant) and isinstance(v.value, (str, int, float)) \
                    and not isinstance(v.value, bool):
                out.append(str(v.value))
            elif isinstance(v, ast.JoinedStr) and all(isinstance(p, ast.Constant) for p in v.values):
                out.append("".join(p.value for p in v.values))
            elif partial and isinstance(v, ast.JoinedStr) and v.values \
                    and isinstance(v.values[-1], ast.Constant) and "/" in v.values[-1].value:
                out.append(v.values[-1].value)
            elif isinstance(v, ast.Call) and len(v.args) == 1 and not v.keywords \
                    and ast.unparse(v.func) in ("str", "shutil.which"):
                # values() may have found this call in a caller: its own scope.
                inner = self.word_values(v.args[0], self.enclosing(v), depth + 1, partial)
                out += [None] if None in inner else inner
            elif partial and isinstance(v, ast.Call) and ast.unparse(v.func) == "os.path.join" and v.args \
                    and isinstance(v.args[-1], ast.Constant) and isinstance(v.args[-1].value, str):
                out.append("/" + v.args[-1].value)
            else:
                out.append(None)
        return out

    def first_words(self, word, scope):
        """What the command word may be: the basename of each of its
        word_values; None where unknown."""
        return [None if w is None else w.rsplit("/", 1)[-1] for w in self.word_values(word, scope)]


def py_shape(elts):
    """An argv as words: constants as they are, the rest as {expr}."""
    out = []
    for e in elts:
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            out.append(e.value)
        elif isinstance(e, ast.Starred):
            out.append("{*" + ast.unparse(e.value) + "}")
        else:
            out.append("{" + ast.unparse(e) + "}")
    return " ".join(out)


def py_spawner_import(node):
    """Whether node imports procs under another name, or a function of it
    by name (from .procs import run)."""
    if isinstance(node, ast.Import):
        return any(a.name.rsplit(".", 1)[-1] in SPAWN_MODULE_NAMES and a.asname not in (None, a.name)
                   for a in node.names)
    if isinstance(node, ast.ImportFrom):
        module = (node.module or "").rsplit(".", 1)[-1]
        if module in SPAWN_MODULE_NAMES:
            return True
        return any(a.name in SPAWN_MODULE_NAMES and a.asname not in (None, a.name) for a in node.names)
    return False


def package_has(pf, node):
    """Whether a relative import names modules of pf's own package (one
    level up only): files beside pf, as the import would find them."""
    if node.level != 1:
        return False
    here = os.path.dirname(os.path.abspath(pf.path))
    names = [node.module] if node.module else [a.name for a in node.names]
    return all(os.path.isfile(os.path.join(here, *n.split(".")) + ".py") for n in names)


def spawn_api_uses(pf, launcher=False):
    """The structural rule, for a module other than procs.py: each place
    it touches a process-spawning API, as (node, what), whatever name it
    goes by. Imports of SPAWN_MODULES, or of any module not in IMPORTS, and of a SPAWN_ATTR or MODULE_ATTRS
    name from any module, or * from any; any attribute read so named (an
    alias of os is still read as alias.system); a SPAWN_MODULE_WORDS
    name (sp = subprocess) and the SPAWN_BUILTINS; and
    getattr with a name that is not a constant, or one so named; a module
    imported under its name read as another of the standard library's
    (typing.types), or used as a value (m = typing; m.types)."""
    out = []
    modules = {(a.asname or a.name).split(".")[0] for node in ast.walk(pf.tree) if isinstance(node, ast.Import)
               for a in node.names}
    sys_names = {a.asname or a.name for node in ast.walk(pf.tree) if isinstance(node, ast.Import)
                 for a in node.names if a.name == "sys"}
    for node in ast.walk(pf.tree):
        if isinstance(node, ast.Name) and node.id in modules and not isinstance(node.ctx, ast.Store):
            parent = pf.parents.get(node)
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                out.append((node, "uses a module as a value"))
        if isinstance(node, ast.Import):
            if any(set(a.name.split(".")) & SPAWN_MODULES for a in node.names):
                out.append((node, "imports a module that starts processes"))
            elif any(a.name.split(".")[0] not in IMPORTS for a in node.names):
                out.append((node, "imports a module this reader has not vouched for (IMPORTS)"))
        elif isinstance(node, ast.ImportFrom):
            if set((node.module or "").split(".")) & SPAWN_MODULES:
                out.append((node, "imports from a module that starts processes"))
            elif any(a.name == "*" or SPAWN_ATTR.fullmatch(a.name) or a.name in MODULE_ATTRS for a in node.names):
                out.append((node, "imports a way to start processes by name"))
            elif not node.level and (node.module or "").split(".")[0] not in IMPORTS:
                out.append((node, "imports from a module this reader has not vouched for (IMPORTS)"))
            elif not node.level and any(a.name in OTHER_MODULES for a in node.names):
                out.append((node, "imports a module this reader has not vouched for (IMPORTS) from another"))
            elif (node.module or "") == "sys" and any(a.name == "path" for a in node.names):
                out.append((node, "imports sys.path, where imports come from"))
            elif not node.level and any(a.name.startswith("_") and a.name not in PRIVATE_OK for a in node.names):
                out.append((node, "imports a module's private name"))
            elif node.level and not package_has(pf, node):
                out.append((node, "imports a module its package does not have"))
        elif isinstance(node, ast.Attribute):
            if SPAWN_ATTR.fullmatch(node.attr) or node.attr in MODULE_ATTRS:
                out.append((node, "reads a way to start processes"))
            elif node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id in sys_names \
                    and not launcher:
                out.append((node, "reads sys.path, where imports come from"))
            elif node.attr.startswith("_") and not node.attr.startswith("__") and node.attr not in PRIVATE_OK \
                    and isinstance(node.value, ast.Name) and node.value.id in modules:
                out.append((node, "reads a module's private name"))
            elif node.attr in OTHER_MODULES and isinstance(node.value, ast.Name) and node.value.id in modules:
                out.append((node, "reads a module this reader has not vouched for (IMPORTS)"))
            elif node.attr in READ_MODULES:
                out.append((node, f"reads {node.attr} other than by its own name"))
        elif isinstance(node, ast.Name):
            if node.id in SPAWN_BUILTINS or node.id in SPAWN_MODULE_WORDS:
                out.append((node, f"uses {node.id}"))
            elif node.id == "getattr":
                parent = pf.parents.get(node)
                name = parent.args[1] if isinstance(parent, ast.Call) and parent.func is node \
                    and len(parent.args) > 1 else None
                if not (isinstance(name, ast.Constant) and isinstance(name.value, str)):
                    out.append((node, "getattr with a name this reader cannot read"))
                elif SPAWN_ATTR.fullmatch(name.value) or name.value in MODULE_ATTRS | READ_MODULES:
                    out.append((node, "getattr of a way to start processes"))
    return out


def py_spawner(call):
    f = call.func
    return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and (f.value.id, f.attr) in PY_SPAWNERS


def py_argvs(pf, call, scope):
    """Each argv a call of procs may run, as pf.words gives them, or None
    where it has none this reader can see. **kwargs may hold the argv: a
    command this reader cannot follow. env= and cwd= are not read: they
    are the caller's, and its reviewers'."""
    argv = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "argv"), None)
    if argv is None:
        return None
    if any(k.arg is None for k in call.keywords):
        return [UNKNOWN]
    return pf.words(argv, scope)


def env_names_root(pf, project, call, scope):
    """Whether a procs call's env= holds a text that names root
    (GIT_CONFIG_PARAMETERS="'alias.x=!sudo id'"): its constants, and those
    of what each name in it is assigned or passed, followed as far as this
    reader follows a word. The rest of env= is its reviewers'."""
    env = next((k.value for k in call.keywords if k.arg == "env"), None)
    return env is not None and names_root(pf, project, env, scope, 0)


def names_root(pf, project, expr, scope, depth):
    owner, at = written_in(pf, project, expr, scope)
    for n in ast.walk(expr):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and ROOT_RE.search(n.value):
            return True
        if isinstance(n, ast.Name) and depth < 5:
            for v in owner.values(n, at):
                if v is not UNKNOWN and v is not n and names_root(owner, project, v, at, depth + 1):
                    return True
    return False


def vararg_calls(project, fn):
    """What each call of fn (a function or method with *args) passes as its
    *args, in every file read: (its file, the function around the call, a
    list of argument nodes), the list None for a call whose *args this
    reader cannot place (a *rest before them). A method's calls are any
    obj.name(...) but a module's of PY_SPAWNERS."""
    method = bool(fn.args.args) and fn.args.args[0].arg in ("self", "cls")
    fixed = len(fn.args.posonlyargs + fn.args.args) - method
    out = []
    for pf in project:
        for node in ast.walk(pf.tree):
            if not isinstance(node, ast.Call):
                continue
            f = node.func
            if method:
                if not (isinstance(f, ast.Attribute) and f.attr == fn.name) or (
                        isinstance(f.value, ast.Name) and f.value.id in SPAWN_MODULE_NAMES):
                    continue
            elif not (isinstance(f, ast.Name) and f.id == fn.name
                      or isinstance(f, ast.Attribute) and f.attr == fn.name
                      and not (isinstance(f.value, ast.Name) and f.value.id in SPAWN_MODULE_NAMES)):
                continue
            passed = None if any(isinstance(a, ast.Starred) for a in node.args[:fixed]) else node.args[fixed:]
            out.append((pf, pf.enclosing(node), passed))
    return out


def expand_varargs(pf, project, elts, scope, depth=0):
    """elts with the *args of the function around it (scope), as written
    in it (pf), replaced by what each of its calls passes, and so on up a
    caller that passes its own *args on: one argv per call. Any other
    *rest stays as it is, for the program's rule to judge."""
    for i, e in enumerate(elts):
        if isinstance(e, ast.Starred) and scope is not None and scope.args.vararg is not None \
                and isinstance(e.value, ast.Name) and e.value.id == scope.args.vararg.arg \
                and pf.enclosing(e.value) is scope:
            out = []
            for call_pf, call_scope, passed in vararg_calls(project, scope):
                if passed is None or depth >= 5:
                    out.append(elts)
                else:
                    out += expand_varargs(call_pf, project, elts[:i] + passed + elts[i + 1:], call_scope, depth + 1)
            # No call found (a wrapper reached by another name): its *args
            # stay unknown, for the rules to fail closed on.
            return out or [elts]
    return [elts]


def _const(e):
    return e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None


def rule_pacman(pf, argv, read=None):
    if not ((_const(argv[1]) if len(argv) > 1 else None) or "").startswith("-Q"):
        return "pacman other than a query (-Q...)"
    return None


def rule_makepkg(pf, argv, read=None):
    skip = False
    for e in argv[1:]:
        if skip:
            skip = False
            continue
        word = _const(e)
        if word is None:
            return "makepkg with an argument this reader cannot know"
        if word in ("--config", "-p"):
            skip = True
        elif MAKEPKG_PRIV.match(word):
            return f"makepkg {word}"
    return None


def rule_mise(pf, argv, read=None):
    words = [_const(e) for e in argv[1:3]]
    if not words:
        return None
    if words[0] not in MISE_SUBCOMMANDS:
        return "mise with a subcommand other than those it runs (MISE_SUBCOMMANDS)"
    if words[0] in ("settings", "config") and (len(words) < 2 or words[1] != "ls"):
        return f"mise {words[0]} other than ls"
    return None


def rule_git(pf, argv, read=None):
    # Before the subcommand only -C (any directory), --no-pager and -c with
    # a value this reader knows whole: -c and --config-env set any git
    # configuration, an alias, a hook or an ssh command among them.
    i = 1
    while i < len(argv):
        word = _const(argv[i])
        if word == "-C" and i + 1 < len(argv):
            i += 2
        elif word == "-c" and i + 1 < len(argv) and _const(argv[i + 1]) is not None:
            i += 2
        elif word == "--no-pager":
            i += 1
        elif word is None or word.startswith("-"):
            return "git with an option before its subcommand this reader does not allow"
        else:
            break
    if i >= len(argv):
        return None
    if argv[i] and _const(argv[i]) not in GIT_SUBCOMMANDS:
        return "git with a subcommand other than those it runs (GIT_SUBCOMMANDS)"
    rest = argv[i + 1:]
    if _const(argv[i]) == "config" and not any(_const(e) in GIT_CONFIG_READS for e in rest):
        return "git config other than a read"
    for e in rest:
        if isinstance(e, ast.Starred):
            return "git with arguments this reader cannot know"
        # Every value this reader can read (a variable, a parameter, a
        # constant of another module), and an f-string's constant start.
        heads = [v for v in (read(e) if read else [_const(e)]) if v is not None]
        if isinstance(e, ast.JoinedStr) and e.values and isinstance(e.values[0], ast.Constant):
            heads.append(e.values[0].value)
        if any(GIT_RUNS.match(h) for h in heads):
            return "git with an option that runs a command"
    return None


def rule_omarchy(pf, argv, read=None):
    if [_const(e) for e in argv[1:3]] != ["plugin", "validate"]:
        return "omarchy other than plugin validate"
    return None


# The rules of the programs in ALLOWED that have one: why an argv of that
# program is no command lib/omabump may run as you, or None.
RULES = {"pacman": rule_pacman, "makepkg": rule_makepkg, "mise": rule_mise, "omarchy": rule_omarchy,
         "git": rule_git}


def py_judge(pf, project, argv, scope, is_priv):
    """What lib/omabump running argv (a list of word nodes, a wrapper's
    *args already replaced by what its callers pass) is: ("row", ...)
    for privileged.py's own root command (sudo, makepkg -s), ("ok", ...)
    for a program of ALLOWED that passes its rule, else ("outside", why).
    A word this reader cannot follow is an outside one where it decides
    what runs; elsewhere an argument it cannot read is the program's own."""
    if not argv or isinstance(argv[0], ast.Starred):
        return "outside", "a command this reader cannot follow"
    owner, at = written_in(pf, project, argv[0], scope)
    firsts = owner.first_words(argv[0], at)
    if None in firsts:
        return "outside", "a command word this reader cannot follow"
    verdicts = [py_program(pf, project, w, argv, scope, is_priv) for w in firsts]
    return next((v for v in verdicts if v[0] == "outside"), None) or next(
        (v for v in verdicts if v[0] == "row"), verdicts[0])


def py_program(pf, project, word, argv, scope, is_priv):
    if word in ROOT_WORDS:
        return ("row", "") if is_priv else ("outside", "")
    if word == "timeout":
        i = 1
        while i < len(argv) and (_const(argv[i]) or "").startswith("-"):
            opt = _const(argv[i])
            if opt in TIMEOUT_FLAGS:
                i += 1
            elif opt in TIMEOUT_VALUE and i + 1 < len(argv) and py_all_match(
                    pf, project, argv[i + 1], scope, DURATION if TIMEOUT_VALUE[opt] == "duration" else SIGNAL):
                i += 2
            else:
                return "outside", "a timeout option this reader does not know"
        if i >= len(argv) or not py_all_match(pf, project, argv[i], scope, DURATION):
            return "outside", "timeout without a duration this reader can read"
        return py_judge(pf, project, argv[i + 1:], scope, is_priv)
    if SHELL_OR_INTERPRETER.fullmatch(word):
        return "outside", f"{word} runs the code it is handed"
    if word not in ALLOWED:
        return "outside", f"{word} is no program lib/omabump runs (ALLOWED)"
    # Any argument that names root, as a value this reader knows whole (git
    # -c alias.x='!sudo ...'), read where it is written: a caller's, for a
    # word that came in through *args; a *list's words as this reader
    # follows them.
    for e in argv[1:]:
        if any(v is not None and ROOT_RE.search(v) for v in arg_values(pf, project, e, scope)):
            return "outside", f"{word} with an argument that names root"
    rule = RULES.get(word)
    read = lambda e: arg_values(pf, project, e, scope)  # noqa: E731
    why = next((w for a in flats(pf, project, argv, scope) if (w := rule(pf, a, read))), None) if rule else None
    if why:
        # privileged.py's makepkg -s is a row of its inventory.
        return ("row", "") if is_priv and word == "makepkg" else ("outside", why)
    return "ok", ""


def flats(pf, project, argv, scope, depth=0):
    """Each argv argv may be with every *list this reader can read as its
    words (GIT_SAFE; [] or ["-C", d]), for a rule to read each; any other
    *rest stays as it is."""
    outs = [[]]
    for e in argv:
        alts = [[e]]
        if isinstance(e, ast.Starred) and depth < 5:
            owner, at = written_in(pf, project, e, scope)
            ws = owner.words(e.value, at)
            if ws and UNKNOWN not in ws and len(ws) <= 8:
                expanded = [x for w in ws for x in flats(owner, project, w, at, depth + 1)]
                # Past 64 argvs, the *list stays as it is: a rule fails
                # closed on it rather than reading only some of them.
                if len(outs) * len(expanded) <= 64:
                    alts = expanded
        outs = [o + a for o in outs for a in alts]
    return outs


def written_in(pf, project, e, scope):
    """The file and function a word is written in, (PyFile, function): a
    caller's, in any file, for one that came in through *args; pf and
    scope for one this reader made (a Starred of its own)."""
    written = e.value if isinstance(e, ast.Starred) else e
    owner = next((p for p in project if written in p.parents), pf)
    return owner, owner.enclosing(written) if written in owner.parents else scope


def arg_values(pf, project, e, scope):
    """What an argument may be, as text (None where unknown), read in the
    file and function where it is written."""
    owner, scope = written_in(pf, project, e, scope)
    if not isinstance(e, ast.Starred):
        return owner.word_values(e, scope, partial=False)
    out = []
    for elts in owner.words(e.value, scope):
        if elts is UNKNOWN:
            out.append(None)
        else:
            for w in elts:
                out += [None] if isinstance(w, ast.Starred) else owner.word_values(w, scope, partial=False)
    return out


def py_all_match(pf, project, word, scope, pattern):
    owner, at = written_in(pf, project, word, scope)
    values = owner.word_values(word, at, partial=False)
    return all(v is not None and pattern.fullmatch(v) for v in values)


def pycalls(path, src, name=None, project=None, launcher=False):
    """The privileged calls of one Python file of lib/omabump (see above).
    project: every file read, for the callers of a wrapper's *args."""
    base = (name or path).rsplit("/", 1)[-1]
    pf = PyFile(path, src)
    project = [pf] + [p for p in (project or []) if p.path != path]
    for p in project:
        p.project = project
    found = []
    is_priv = base == "privileged.py"
    for node in ast.walk(pf.tree):
        # privileged by name: from .privileged import x, import ...privileged as p.
        if isinstance(node, ast.ImportFrom) and node.module and node.module.rsplit(".", 1)[-1] == "privileged":
            found.append((path, pf.qualname(node), "OUTSIDE: " + ast.unparse(node), node.lineno))
        if isinstance(node, ast.ImportFrom) and any(a.name == "privileged" and a.asname not in (None, "privileged")
                                                    for a in node.names):
            found.append((path, pf.qualname(node), "OUTSIDE: " + ast.unparse(node), node.lineno))
        if isinstance(node, ast.Import) and any(a.name.rsplit(".", 1)[-1] == "privileged" for a in node.names):
            found.append((path, pf.qualname(node), "OUTSIDE: " + ast.unparse(node), node.lineno))
        # procs only as procs.function: imported under another name, or its
        # functions by name, its calls would go unread.
        if py_spawner_import(node):
            found.append((path, pf.qualname(node), "OUTSIDE: procs imported other than as its module: "
                          + ast.unparse(node), node.lineno))
        # procs, or procs.function, other than called as written (r =
        # procs.run; partial(procs.run, ...); getattr(procs, "run")): its
        # calls go unread.
        if base not in PY_SPAWN_MODULES and isinstance(node, ast.Name) and node.id in SPAWN_MODULE_NAMES:
            parent = pf.parents.get(node)
            grand = pf.parents.get(parent)
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                found.append((path, pf.qualname(node), "OUTSIDE: procs used as a value: "
                              + ast.unparse(parent if parent is not None else node), node.lineno))
            elif (node.id, parent.attr) in PY_SPAWNERS and not (isinstance(grand, ast.Call) and grand.func is parent):
                found.append((path, pf.qualname(node), "OUTSIDE: a way to run commands used as a value: "
                              + ast.unparse(grand if grand is not None else parent), node.lineno))
        if not is_priv and isinstance(node, ast.Name) and node.id == "privileged":
            parent = pf.parents.get(node)
            grand = pf.parents.get(parent)
            if isinstance(parent, ast.Attribute) and isinstance(grand, ast.Call) and grand.func is parent:
                found.append((path, pf.qualname(grand), ast.unparse(grand), grand.lineno))
            else:
                found.append((path, pf.qualname(node), "OUTSIDE: privileged used as a value: "
                              + ast.unparse(parent if parent is not None else node), node.lineno))
        if not isinstance(node, ast.Call) or not py_spawner(node) or base in PY_SPAWN_MODULES:
            continue
        scope = pf.enclosing(node)
        where = pf.qualname(node)
        if not is_priv and env_names_root(pf, project, node, scope):
            found.append((path, where, "OUTSIDE: an env= that names root: " + ast.unparse(node), node.lineno))
        argvs = py_argvs(pf, node, scope)
        if argvs is None:
            found.append((path, where, "OUTSIDE: a command with no argv this reader can see: " + ast.unparse(node),
                          node.lineno))
            continue
        for elts in argvs:
            if elts is UNKNOWN:
                found.append((path, where, "OUTSIDE: a command this reader cannot follow: " + ast.unparse(node),
                              node.lineno))
                continue
            # The call as written is its identity; each argv its callers make
            # of it is judged.
            shape = py_shape(elts)
            for expanded in expand_varargs(pf, project, elts, scope):
                kind, why = py_judge(pf, project, expanded, scope, is_priv)
                if kind == "row":
                    found.append((path, where, shape, node.lineno))
                elif kind == "outside":
                    found.append((path, where, f"OUTSIDE: {why}: {shape}" if why else f"OUTSIDE: {shape}",
                                  node.lineno))
    # A wrapper's *args are read through its calls by name: one used as a
    # value (g = gitw) is called by another, unread.
    wrappers = {fn.name for p in project for fns in p.funcs.values() for fn in fns
                if fn.args.vararg is not None and any(isinstance(n, ast.Starred) and isinstance(n.value, ast.Name)
                                                      and n.value.id == fn.args.vararg.arg for n in ast.walk(fn))}
    for node in ast.walk(pf.tree):
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        parent = pf.parents.get(node)
        # (A module of that name, read as module.name, is no value.)
        if name in wrappers and not isinstance(getattr(node, "ctx", None), ast.Store) \
                and not (isinstance(parent, ast.Call) and parent.func is node) \
                and not (isinstance(parent, ast.Attribute) and parent.value is node):
            found.append((path, pf.qualname(node), "OUTSIDE: a wrapper with *args used as a value: "
                          + ast.unparse(parent if parent is not None else node), node.lineno))
    if base not in PY_SPAWN_MODULES:
        for node, what in spawn_api_uses(pf, launcher=launcher):
            parent = pf.parents.get(node)
            shown = parent if isinstance(node, ast.Name) and isinstance(parent, (ast.Call, ast.Attribute)) \
                else node
            found.append((path, pf.qualname(node), f"OUTSIDE: only procs.py starts processes; this {what}: "
                          + ast.unparse(shown), node.lineno))
    found = [(p, fn, "EXCEPTED: " + shape.removeprefix("OUTSIDE: ") if EXCEPTIONS.get((p, fn, shape), "").strip()
              else shape, line) for p, fn, shape, line in found]
    return sorted(set(found), key=lambda r: (r[3], r[2]))


# A program read whole: one single-quoted word, nothing joined to it (a
# '...'"..." goes on in a part not read, so it is no match, and its line
# names python).
LAUNCHER_PROGRAM = re.compile(r"python3 -I -c '([^']*)'(?=[ \t\n;&|)]|$)")


LAUNCHER_SHEBANG = "#!/bin/bash"
# The lines a launcher may have but its comments, the program (PROGRAM)
# among them: what it is is these and the program it hands python3.
LAUNCHER_LINES = [re.compile(p) for p in (
    r"set -euo pipefail",
    r'here=\$\(dirname "\$\(readlink -f "\$0"\)"\)',
    r'command -v python3 >/dev/null 2>&1 \|\| \{ echo "[^"`$\\]*" >&2; exit [0-9]+; \}',
    r'exec \x00 "\$\{here%/\*\}/lib" "\$@"',
)]


def launchers(path, src):
    """The OUTSIDE lines of the Python a launcher hands python3 -I -c, each
    program read as a module of its own (line numbers its own), where a
    privileged call is one too; one line when it hands python3 none this
    reader can find, and one for each line but a comment and those of
    LAUNCHER_LINES."""
    if "\x00" in src:
        return [(path, "(top level)", "OUTSIDE: a NUL in a launcher", 0)]
    # The interpreter of the whole launcher: bash, as written.
    if src.split("\n", 1)[0] != LAUNCHER_SHEBANG:
        return [(path, "(top level)", f"OUTSIDE: a launcher not run by {LAUNCHER_SHEBANG}: "
                 + src.split("\n", 1)[0], 1)]
    # The programs, but one in a comment.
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
            rows = pycalls(path, m.group(1), name="launcher.py", launcher=True)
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
        f, fn, shape, guard = (c.replace("\\|", "|") for c in cells)
        rows.append((f.strip("`"), fn.strip("`"), shape[1:-1] if shape.startswith("`") and shape.endswith("`") else shape, guard))
    return rows


def main():
    mode, args = sys.argv[1], sys.argv[2:]
    out = []
    if mode == "pycalls":
        sources = {}
        for path in args:
            with open(path, encoding="utf-8") as f:
                sources[path] = f.read()
        project = [PyFile(path, src) for path, src in sources.items()]
        for path, src in sources.items():
            for p, fn, shape, line in pycalls(path, src, project=project):
                out.append(f"{p}\t{fn}\t{shape}\t{line}")
    elif mode == "launchers":
        for path in args:
            try:
                with open(path, encoding="utf-8") as f:
                    rows = launchers(path, f.read())
            except (OSError, UnicodeDecodeError) as e:
                rows = [(path, "(top level)", f"OUTSIDE: a launcher this reader cannot read: {e}", 0)]
            for p, fn, shape, line in rows:
                out.append(f"{p}\t{fn}\t{shape}\t{line}")
    elif mode == "inventory":
        with open(args[0], encoding="utf-8") as f:
            for row in inventory(f.read()):
                out.append("\t".join(row))
    else:
        sys.exit(f"sudo-surface.py: no mode '{mode}'")
    for o in out:
        print(o)


if __name__ == "__main__":
    main()
