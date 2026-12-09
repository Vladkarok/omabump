"""The places Omabump runs something as root, for tests/test_sudo_surface.py.

  python3 -I tests/sudo-surface.py pycalls <python file>...
      one line per privileged call of lib/omabump: file, enclosing function,
      command shape and line, tab-separated. The line is for the reader; the
      first three fields are the call's identity. Each command a function
      of privileged.py runs as root, each call into privileged elsewhere,
      and, prefixed OUTSIDE:, any other way to root (see pycalls below)
  python3 -I tests/sudo-surface.py inventory <markdown file>
      the rows of the inventory tables in that file: file, function,
      command shape, guard, tab-separated.
"""

import ast
import re
import sys

ROOT_WORDS = {"sudo", "sudo-rs", "sudoedit", "doas", "pkexec", "run0", "su", "systemd-run"}
MAKEPKG_PRIV = re.compile(r"^(-[A-Za-z]*[sir][A-Za-z]*|--syncdeps|--install|--rmdeps)$")
ROOT_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(ROOT_WORDS)) + r")(?![\w-])")


# --- lib/omabump ----------------------------------------------------------------------
#
# Omabump runs a command as root only through lib/omabump/privileged.py, one
# function per command. pycalls reports, per file, as
# file<TAB>function<TAB>shape<TAB>line:
#   - in privileged.py, each command a function runs: its argv's words, an
#     expression as {expr} (the row of the inventory that function needs);
#   - anywhere else, each call into privileged (privileged.make_run_dir(run_dir),
#     as written): every caller is listed, with the guard it keeps;
#   - anywhere else, prefixed OUTSIDE, deny by default: any command but
#     one of a program in ALLOWED that passes its rule (py_judge): a first
#     word this reader cannot follow to a constant (a constant, a path, a
#     variable or a parameter followed to its value, where it is written;
#     for os's exec and spawn functions, and with executable=, the file they
#     run); shell=True or **kwargs to a spawner; one of ROOT_WORDS; a shell
#     or an interpreter (SHELL_OR_INTERPRETER); a wrapper but timeout, read
#     strictly; an argument known whole that names root; and privileged
#     imported by name or used other than by calling one of its functions.
# An OUTSIDE line is a failure whatever the inventory says.

PY_SPAWNERS = {
    ("procs", "run"), ("procs", "fg"),
    ("subprocess", "run"), ("subprocess", "Popen"), ("subprocess", "call"), ("subprocess", "check_call"),
    ("subprocess", "check_output"), ("subprocess", "getoutput"), ("subprocess", "getstatusoutput"),
    ("os", "system"), ("os", "popen"), ("os", "execv"), ("os", "execve"), ("os", "execvp"), ("os", "execvpe"),
    ("os", "execl"), ("os", "execle"), ("os", "execlp"), ("os", "execlpe"), ("os", "spawnv"), ("os", "spawnve"),
    ("os", "spawnvp"), ("os", "spawnvpe"), ("os", "spawnl"), ("os", "spawnle"), ("os", "spawnlp"),
    ("os", "spawnlpe"), ("os", "posix_spawn"),
    ("os", "posix_spawnp"), ("pty", "spawn"), ("asyncio", "create_subprocess_exec"),
    ("asyncio", "create_subprocess_shell"),
}
# Modules that run commands for the others: their own spawning is the one
# every call above goes through, so its argv is the caller's.
PY_SPAWN_MODULES = {"procs.py"}
# os's exec and spawn functions take the file they run apart from its argv:
# where each finds them, (file, argv), or (file, None) for the l forms,
# whose argv is the arguments after the file (less the env of an e form).
OS_FILE_ARGV = {
    "execv": (0, 1), "execve": (0, 1), "execvp": (0, 1), "execvpe": (0, 1),
    "spawnv": (1, 2), "spawnve": (1, 2), "spawnvp": (1, 2), "spawnvpe": (1, 2),
    "posix_spawn": (0, 1), "posix_spawnp": (0, 1),
    "execl": (0, None), "execle": (0, None), "execlp": (0, None), "execlpe": (0, None),
    "spawnl": (1, None), "spawnle": (1, None), "spawnlp": (1, None), "spawnlpe": (1, None),
}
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
                params = [a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs]
                if expr.id in params:
                    found += self.param_values(fn, expr.id, depth + 1)
            if not found:
                # A module-level constant.
                for node in self.tree.body:
                    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == expr.id
                                                            for t in node.targets):
                        found += self.values(node.value, None, depth + 1)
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
    """Whether node imports a module of PY_SPAWNERS under another name, or
    a function of one by name (from subprocess import run)."""
    if isinstance(node, ast.Import):
        return any(a.name.rsplit(".", 1)[-1] in SPAWN_MODULE_NAMES and a.asname not in (None, a.name)
                   for a in node.names)
    if isinstance(node, ast.ImportFrom):
        module = (node.module or "").rsplit(".", 1)[-1]
        if module in SPAWN_MODULE_NAMES:
            return any(a.name == "*" or (module, a.name) in PY_SPAWNERS for a in node.names)
        return any(a.name in SPAWN_MODULE_NAMES and a.asname not in (None, a.name) for a in node.names)
    return False


def py_spawner(call):
    f = call.func
    return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and (f.value.id, f.attr) in PY_SPAWNERS


def py_argvs(pf, call, scope):
    """Each argv a spawning call may run, as pf.words gives them, or None
    where it has none this reader can see. For os's exec and spawn
    functions the first word is the file they run, not argv[0]."""
    at = OS_FILE_ARGV.get(call.func.attr) if call.func.value.id == "os" else None
    if at is None:
        argv = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg in ("args", "argv")),
                                                    None)
        if argv is None:
            return None
        # shell=True: argv[0] is a shell string, read by no one here; and
        # **kwargs or more positional arguments may hold it, or executable.
        shell = next((k.value for k in call.keywords if k.arg == "shell"), None)
        if shell is not None and not (isinstance(shell, ast.Constant) and shell.value is False) \
                or any(k.arg is None for k in call.keywords) \
                or call.func.value.id == "subprocess" and len(call.args) > 1:
            return [UNKNOWN]
        # executable= is what runs; argv[0] is only its name.
        exe = next((k.value for k in call.keywords if k.arg == "executable"), None)
        return [elts if exe is None or elts is UNKNOWN or not elts or isinstance(elts[0], ast.Starred)
                else [exe] + elts[1:] for elts in pf.words(argv, scope)]
    file_at, argv_at = at
    args = call.args
    if len(args) <= max(file_at, argv_at or 0) or any(isinstance(a, ast.Starred)
                                                       for a in args[:max(file_at, argv_at or 0) + 1]):
        return [UNKNOWN]
    file = args[file_at]
    if argv_at is None:
        # Every argument is a word (or the env), so a *rest may be any of them.
        if any(isinstance(a, ast.Starred) for a in args):
            return [UNKNOWN]
        return [[file] + args[file_at + 2:len(args) - call.func.attr.endswith("e")]]
    # argv[0] the reader cannot see may be more than one word: as it is.
    return [elts if elts is UNKNOWN or not elts or isinstance(elts[0], ast.Starred) else [file] + elts[1:]
            for elts in pf.words(args[argv_at], scope)]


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
                    out.append(elts[:i] + [e])
                else:
                    out += expand_varargs(call_pf, project, elts[:i] + passed + elts[i + 1:], call_scope, depth + 1)
            return out or [elts[:i] + elts[i + 1:]]
    return [elts]


def _const(e):
    return e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None


def rule_pacman(pf, argv):
    if not ((_const(argv[1]) if len(argv) > 1 else None) or "").startswith("-Q"):
        return "pacman other than a query (-Q...)"
    return None


def rule_makepkg(pf, argv):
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


def rule_mise(pf, argv):
    words = [_const(e) for e in argv[1:3]]
    if not words:
        return None
    if words[0] not in MISE_SUBCOMMANDS:
        return "mise with a subcommand other than those it runs (MISE_SUBCOMMANDS)"
    if words[0] in ("settings", "config") and (len(words) < 2 or words[1] != "ls"):
        return f"mise {words[0]} other than ls"
    return None


def rule_omarchy(pf, argv):
    if [_const(e) for e in argv[1:3]] != ["plugin", "validate"]:
        return "omarchy other than plugin validate"
    return None


# The rules of the programs in ALLOWED that have one: why an argv of that
# program is no command lib/omabump may run as you, or None.
RULES = {"pacman": rule_pacman, "makepkg": rule_makepkg, "mise": rule_mise, "omarchy": rule_omarchy}


def py_judge(pf, project, argv, scope, is_priv):
    """What lib/omabump running argv (a list of word nodes) is: ("row", ...)
    for privileged.py's own root command (sudo, makepkg -s), ("ok", ...)
    for a program of ALLOWED that passes its rule, else ("outside", why).
    A word this reader cannot follow is an outside one where it decides
    what runs; elsewhere an argument it cannot read is the program's own."""
    if not argv or isinstance(argv[0], ast.Starred):
        return "outside", "a command this reader cannot follow"
    firsts = pf.first_words(argv[0], scope)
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
                    pf, argv[i + 1], scope, DURATION if TIMEOUT_VALUE[opt] == "duration" else SIGNAL):
                i += 2
            else:
                return "outside", "a timeout option this reader does not know"
        if i >= len(argv) or not py_all_match(pf, argv[i], scope, DURATION):
            return "outside", "timeout without a duration this reader can read"
        return py_judge(pf, project, argv[i + 1:], scope, is_priv)
    if SHELL_OR_INTERPRETER.fullmatch(word):
        return "outside", f"{word} runs the code it is handed"
    if word not in ALLOWED:
        return "outside", f"{word} is no program lib/omabump runs (ALLOWED)"
    # Any argument that names root, as a value this reader knows whole (git
    # -c alias.x='!sudo ...').
    for e in argv[1:]:
        if not isinstance(e, ast.Starred) and any(
                v is not None and ROOT_RE.search(v) for v in pf.word_values(e, scope, partial=False)):
            return "outside", f"{word} with an argument that names root"
    rule = RULES.get(word)
    if rule is None:
        return "ok", ""
    for expanded in expand_varargs(pf, project, argv, scope):
        why = rule(pf, expanded)
        if why:
            # privileged.py's makepkg -s is a row of its inventory.
            return ("row", "") if is_priv and word == "makepkg" else ("outside", why)
    return "ok", ""


def py_all_match(pf, word, scope, pattern):
    values = pf.word_values(word, scope, partial=False)
    return all(v is not None and pattern.fullmatch(v) for v in values)


def pycalls(path, src, name=None, project=None):
    """The privileged calls of one Python file of lib/omabump (see above).
    project: every file read, for the callers of a wrapper's *args."""
    base = (name or path).rsplit("/", 1)[-1]
    pf = PyFile(path, src)
    project = [pf] + [p for p in (project or []) if p.path != path]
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
        # A spawner only as module.function: imported under another name, or
        # its functions by name, its calls would go unread.
        if py_spawner_import(node):
            found.append((path, pf.qualname(node), "OUTSIDE: a way to run commands imported other than as its "
                          "module: " + ast.unparse(node), node.lineno))
        # module.function of a spawner other than called as written (run =
        # subprocess.run; partial(subprocess.run, ...)): its calls go unread.
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and (node.value.id, node.attr) in PY_SPAWNERS and base not in PY_SPAWN_MODULES:
            parent = pf.parents.get(node)
            if not (isinstance(parent, ast.Call) and parent.func is node):
                found.append((path, pf.qualname(node), "OUTSIDE: a way to run commands used as a value: "
                              + ast.unparse(parent if parent is not None else node), node.lineno))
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
            kind, why = py_judge(pf, project, elts, scope, is_priv)
            shape = py_shape(elts)
            if kind == "row":
                found.append((path, where, shape, node.lineno))
            elif kind == "outside":
                found.append((path, where, f"OUTSIDE: {why}: {shape}" if why else f"OUTSIDE: {shape}",
                              node.lineno))
    return sorted(set(found), key=lambda r: (r[3], r[2]))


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
