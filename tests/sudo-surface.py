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
SHELLS = {"bash", "sh"}
MAKEPKG_PRIV = re.compile(r"^(-[A-Za-z]*[sir][A-Za-z]*|--syncdeps|--install|--rmdeps)$")
ROOT_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(ROOT_WORDS)) + r")(?![\w-])")
# makepkg in a string: with -s, -i or -r it runs PACMAN_AUTH itself, and a
# string's flags are not read here, so any makepkg in one counts.
MAKEPKG_RE = re.compile(r"(?<![\w-])makepkg(?![\w-])")


# --- lib/omabump ----------------------------------------------------------------------
#
# Omabump runs a command as root only through lib/omabump/privileged.py, one
# function per command. pycalls reports, per file, as
# file<TAB>function<TAB>shape<TAB>line:
#   - in privileged.py, each command a function runs: its argv's words, an
#     expression as {expr} (the row of the inventory that function needs);
#   - anywhere else, each call into privileged (privileged.make_run_dir(run_dir),
#     as written): every caller is listed, with the guard it keeps;
#   - anywhere else, any other way to root, prefixed OUTSIDE: a command
#     whose first word is (or may be) one of ROOT_WORDS, as a constant, a
#     path, a variable or a parameter followed to its value (for os's exec
#     and spawn functions, and with executable=, the file they run);
#     shell=True or **kwargs to a spawner; a wrapper (WRAPPERS) with any
#     word this reader cannot read, or one that names root or makepkg (see
#     py_wrapped); a shell -c string that names one or makepkg; makepkg
#     with -s, -i or -r (or a wrapper's arguments that could hold one);
#     privileged imported by name or used other than by calling one of its
#     functions; a command whose first word this reader cannot follow to a
#     constant.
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
# Commands that run a command given in their own words. Where its words
# start is theirs to parse, so the reader does not: every word after a
# wrapper must be one it can read to a constant, and none may name root,
# makepkg or a shell string that runs root.
WRAPPERS = {"timeout", "env", "nice", "ionice", "chrt", "taskset", "nohup", "setsid", "stdbuf", "unbuffer",
            "flock", "xargs", "time", "watch", "script", "runuser", "prlimit", "unshare", "nsenter", "chroot",
            "bwrap", "firejail", "strace", "ltrace", "busybox", "exec", "command", "builtin", "systemd-inhibit",
            "uwsm", "uwsm-app", "setpriv", "sg", "fakeroot", "dbus-run-session", "xdg-terminal-exec"}
# Wrappers known to exec the words after their options as an argv, never
# handing a string to a shell; behind these alone a path known only by its
# file name (os.path.join(dir, "name")) passes (py_wrapped).
ARGV_WRAPPERS = {"timeout", "nice", "ionice", "chrt", "taskset", "nohup", "setsid", "stdbuf", "prlimit", "time"}
# Programs that run code given to them as a string.
INTERPRETERS = {"python", "python3", "perl", "ruby", "node", "lua", "awk", "gawk", "php", "tclsh", "expect"}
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


def py_wrapped(pf, firsts, words, scope):
    """What a wrapper's words (WRAPPERS) may run that matters here:
    ("unknown", why) for a word the reader cannot read, ("root", why) for
    one that names root or makepkg; None for neither.

    Behind ARGV_WRAPPERS alone, with no shell, interpreter or other
    wrapper among the words, each word is an argv word: one names root or
    makepkg by its file name, and a path known only by its file name passes.
    Anywhere else a word may be split by a shell (sh -c, env -S, watch, sg,
    python -c...): every word must be read whole, and one that names root
    or makepkg anywhere in it counts."""
    values = [[None] if isinstance(e, ast.Starred) else pf.word_values(e, scope) for e in words]
    if any(None in vs for vs in values):
        return "unknown", "a wrapped command this reader cannot follow"
    texts = [w for vs in values for w in vs]
    names = {w.rsplit("/", 1)[-1] for w in texts}
    argv_only = set(firsts) <= ARGV_WRAPPERS and not names & (WRAPPERS | SHELLS | INTERPRETERS)
    for w in texts:
        if w.rsplit("/", 1)[-1] in ROOT_WORDS | {"makepkg"} \
                or not argv_only and (ROOT_RE.search(w) or MAKEPKG_RE.search(w)):
            return "root", f"{w} behind a wrapper"
    if not argv_only and any(None in pf.word_values(e, scope, partial=False) for e in words):
        return "unknown", "a wrapped string this reader cannot follow whole"
    return None


def py_makepkg_flags(pf, elts, scope, path_name):
    """Why makepkg with these words may run sudo itself, or None."""
    skip = False
    for e in elts[1:]:
        if skip:
            skip = False
            continue
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            if e.value in ("--config", "-p"):
                skip = True
            elif MAKEPKG_PRIV.match(e.value):
                return f"makepkg {e.value}"
            continue
        if isinstance(e, ast.Starred):
            # A wrapper's *args: every call of the wrapper in this file must
            # pass constants that are not -s, -i or -r.
            fn = scope
            if fn is not None and fn.args.vararg is not None and isinstance(e.value, ast.Name) \
                    and e.value.id == fn.args.vararg.arg:
                fixed = len(fn.args.posonlyargs + fn.args.args)
                for node in ast.walk(pf.tree):
                    if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) \
                            == fn.name:
                        for a in node.args[fixed:]:
                            if not (isinstance(a, ast.Constant) and isinstance(a.value, str)):
                                return f"makepkg through {fn.name} with {ast.unparse(a)}"
                            if MAKEPKG_PRIV.match(a.value):
                                return f"makepkg {a.value} through {fn.name}"
                continue
            return f"makepkg with arguments this reader cannot know ({ast.unparse(e.value)})"
    return None


def pycalls(path, src, name=None):
    """The privileged calls of one Python file of lib/omabump (see above)."""
    base = (name or path).rsplit("/", 1)[-1]
    pf = PyFile(path, src)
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
            if elts is UNKNOWN or not elts or isinstance(elts[0], ast.Starred):
                found.append((path, where, "OUTSIDE: a command this reader cannot follow: " + ast.unparse(node),
                              node.lineno))
                continue
            firsts = pf.first_words(elts[0], scope)
            shape = py_shape(elts)
            if any(w is None for w in firsts):
                found.append((path, where, "OUTSIDE: a command word this reader cannot follow: " + shape,
                              node.lineno))
                continue
            wrapped = py_wrapped(pf, firsts, elts[1:], scope) if any(w in WRAPPERS for w in firsts) else None
            if wrapped is not None:
                # privileged.py's own root behind a wrapper is a row of the inventory, as it is written.
                kind, why = wrapped
                found.append((path, where, shape if is_priv and kind == "root" else f"OUTSIDE: {why}: {shape}",
                              node.lineno))
                continue
            if is_priv:
                if any(w in ROOT_WORDS for w in firsts) or ("makepkg" in firsts
                                                            and py_makepkg_flags(pf, elts, scope, path)):
                    found.append((path, where, shape, node.lineno))
                continue
            if any(w in ROOT_WORDS for w in firsts):
                found.append((path, where, "OUTSIDE: " + shape, node.lineno))
            elif "makepkg" in firsts:
                why = py_makepkg_flags(pf, elts, scope, path)
                if why:
                    found.append((path, where, f"OUTSIDE: {why}: {shape}", node.lineno))
            elif any(w in SHELLS for w in firsts) and any(
                    isinstance(e, ast.Constant) and e.value == "-c" for e in elts[1:]):
                for e in elts[1:]:
                    if isinstance(e, ast.Constant) and isinstance(e.value, str) and (
                            ROOT_RE.search(e.value) or MAKEPKG_RE.search(e.value)):
                        found.append((path, where, "OUTSIDE: a shell string that runs root: " + shape, node.lineno))
                        break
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
        for path in args:
            with open(path, encoding="utf-8") as f:
                for p, fn, shape, line in pycalls(path, f.read()):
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
