"""The places a script runs something as root, for tests/sudo-surface.sh.

  python3 -I tests/sudo-surface.py calls <script>...
      one line per privileged call: file, enclosing function, command shape
      and line, tab-separated. The line is for the reader; the first three
      fields are the call's identity.
  python3 -I tests/sudo-surface.py pycalls <python file>...
      the same for the Python installer (lib/omabump): each command a
      function of privileged.py runs as root, each call into privileged
      elsewhere, and, prefixed OUTSIDE:, any other way to root (see
      pycalls below)
  python3 -I tests/sudo-surface.py inventory <markdown file>
      the rows of the inventory table in that file: file, function,
      command shape, guard, tab-separated.

A privileged call is, outside comments, quoted text and quoted heredocs:
  - a word that names sudo, doas, pkexec, run0 or su (also by its path, as
    sudo$x, or as an expansion's default, ${SUDO:-sudo}) anywhere as code:
    in command position, after a wrapper such as run_unlocked, env or
    timeout, in an array, after xargs or find -exec, inside $(...) or
    "$(...)"; except looked up by command -v, type, hash or which
  - an assignment of one to a variable (priv=sudo): the whole command
  - a quoted string that holds one and is run by eval, bash -c or sh -c
  - makepkg with -s, -i or -r (or --syncdeps, --install, --rmdeps), which
    run sudo pacman themselves, or with an expansion that could hold one
  - a call of a wrapper function: one whose body passes "$@" (or "$*") to
    sudo (any call), to makepkg (a call with those options) or to another
    wrapper
Not followed: a command word that is only an expansion ("$cmd" args, eval
"$cmd"), whose value this reader cannot know. bin/ runs those only through
run_unlocked and run_killable, whose callers spell the command out.
The shape is the call's words as written, from the privileged word (or the
wrapper's name) to the end of its simple command, redirections included,
joined by single spaces. A function is named by its innermost enclosing
definition, "(top level)" outside any.
"""

import re
import sys

ROOT_WORDS = {"sudo", "doas", "pkexec", "run0", "su"}
LOOKUPS = {"type", "hash", "which"}
STRING_RUNNERS = {"eval"}
SHELLS = {"bash", "sh"}
SEPARATORS = {";", "&", "&&", "|", "||", "|&", ";;", ";&", ";;&", "\n", "(", ")"}
KEYWORDS = {"if", "then", "elif", "else", "fi", "do", "done", "while", "until", "!", "time", "{", "}"}
MAKEPKG_PRIV = re.compile(r"^(-[A-Za-z]*[sir][A-Za-z]*|--syncdeps|--install|--rmdeps)$")
ROOT_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(ROOT_WORDS)) + r")(?![\w-])")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_:.-]*$")


class Word:
    def __init__(self, raw, line, quoted, text):
        self.raw = raw        # as written
        self.line = line
        self.quoted = quoted  # any part of it in quotes
        self.text = text      # with the quotes removed (expansions as written)


class Lexer:
    """Splits bash source into simple commands of words, recursing into
    command substitutions (bare, in double quotes and in unquoted heredocs)
    so that the commands inside them count too."""

    def __init__(self, src):
        self.s = src
        self.i = 0
        self.line = 1
        self.commands = []   # (words, function)
        self.funcs = []      # [name, kind, depth]: kind "{" or "("
        self.heredocs = []   # pending (delimiter, quoted, strip_tabs)
        self.brace_depth = 0
        self.pending_function = None  # a name() seen, its body next
        self.seen_funcs = set()
        self.unclosed = None  # (the missing closing character, its line)
        self.text_spans = []  # (start, end) of each quoted string

    def peek(self, k=0):
        j = self.i + k
        return self.s[j] if j < len(self.s) else ""

    def adv(self, n=1):
        for _ in range(n):
            if self.i < len(self.s):
                if self.s[self.i] == "\n":
                    self.line += 1
                self.i += 1

    def function(self):
        return self.funcs[-1][0] if self.funcs else "(top level)"

    def closing(self, c):
        """Steps past the closing c; notes the first one the source lacks."""
        if self.peek() != c and self.unclosed is None:
            self.unclosed = (c, self.line)
        self.adv()

    # Quoted and expansion parts of a word. Each returns with self.i past it.
    def squote(self):
        a = self.i
        self.adv()
        while self.i < len(self.s) and self.peek() != "'":
            self.adv()
        self.closing("'")
        self.text_spans.append((a, self.i))

    def ansi(self):
        a = self.i
        self.adv(2)
        while self.i < len(self.s) and self.peek() != "'":
            self.adv(2 if self.peek() == "\\" else 1)
        self.closing("'")
        self.text_spans.append((a, self.i))

    def dquote(self):
        a = self.i
        self.adv()
        while self.i < len(self.s) and self.peek() != '"':
            self.dq_char()
        self.closing('"')
        self.text_spans.append((a, self.i))

    def dq_char(self):
        c = self.peek()
        if c == "\\":
            self.adv(2)
        elif c == "$" and self.peek(1) == "(" and self.peek(2) != "(":
            self.adv(2)
            self.code(")")
            self.closing(")")
        elif c == "$" and self.peek(1) == "(":
            self.arith()
        elif c == "$" and self.peek(1) == "{":
            self.param()
        elif c == "`":
            self.adv()
            self.code("`")
            self.closing("`")
        else:
            self.adv()

    def param(self):
        self.adv(2)
        depth = 1
        while self.i < len(self.s) and depth:
            c = self.peek()
            if c == "}":
                depth -= 1
                self.adv()
            elif c == "{":
                depth += 1
                self.adv()
            elif c == "'":
                self.squote()
            elif c == '"':
                self.dquote()
            else:
                self.dq_char()
        if depth:
            self.closing("}")

    def arith(self):
        self.adv(3)
        depth = 2
        while self.i < len(self.s) and depth:
            c = self.peek()
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            self.adv()
        if depth:
            self.closing(")")

    def heredoc_bodies(self):
        pending, self.heredocs = self.heredocs, []
        for delim, quoted, strip in pending:
            while self.i < len(self.s):
                end = self.s.find("\n", self.i)
                end = len(self.s) if end < 0 else end
                body_line = self.s[self.i:end]
                if (body_line.lstrip("\t") if strip else body_line) == delim:
                    self.adv(end - self.i + 1)
                    break
                if quoted:
                    self.adv(end - self.i + 1)
                else:
                    while self.i < len(self.s) and self.peek() != "\n":
                        self.dq_char()
                    self.adv()

    def word(self):
        """One word from self.i; None at a separator."""
        start, line, quoted = self.i, self.line, False
        text = []
        while self.i < len(self.s):
            c = self.peek()
            if c in " \t\n;|()":
                if c == "(" and self.i > start and self.s[self.i - 1] in "<>=":
                    # <(...), >(...) and an array assignment a=(...)
                    if self.s[self.i - 1] == "=":
                        break
                    self.adv()
                    self.code(")")
                    self.closing(")")
                    continue
                break
            if c == "&":
                if self.i > start and self.s[self.i - 1] in "<>":
                    self.adv()
                    continue
                if self.peek(1) == ">":
                    self.adv(2)
                    continue
                break
            if c == "\\":
                text.append(self.peek(1))
                self.adv(2)
                if text[-1] == "\n":
                    text.pop()
                continue
            if c == "'":
                quoted = True
                a = self.i
                self.squote()
                text.append(self.s[a + 1:self.i - 1])
                continue
            if c == "$" and self.peek(1) == "'":
                quoted = True
                a = self.i
                self.ansi()
                text.append(self.s[a + 2:self.i - 1])
                continue
            if c == '"':
                quoted = True
                a = self.i
                self.dquote()
                text.append(self.s[a + 1:self.i - 1])
                continue
            if self.s.startswith("<<<", self.i):
                text.append("<<<")
                self.adv(3)
                continue
            if c == "<" and self.peek(1) == "<":
                self.adv(2)
                strip = self.peek() == "-"
                if strip:
                    self.adv()
                while self.peek() in " \t":
                    self.adv()
                d = self.word()
                if d is not None:
                    self.heredocs.append((d.text, d.quoted or "\\" in d.raw, strip))
                text.append("<<")
                continue
            if c == "$" and self.peek(1) == "(" and self.peek(2) != "(":
                a = self.i
                self.adv(2)
                self.code(")")
                self.closing(")")
                text.append(self.s[a:self.i])
                continue
            if c == "$" and self.peek(1) == "(":
                a = self.i
                self.arith()
                text.append(self.s[a:self.i])
                continue
            if c == "$" and self.peek(1) == "{":
                a = self.i
                self.param()
                text.append(self.s[a:self.i])
                continue
            if c == "`":
                a = self.i
                self.adv()
                self.code("`")
                self.closing("`")
                text.append(self.s[a:self.i])
                continue
            text.append(c)
            self.adv()
        if self.i == start:
            return None
        return Word(self.s[start:self.i], line, quoted, "".join(text))

    def separator(self):
        c = self.peek()
        for op in (";;&", ";;", ";&", "&&", "||", "|&"):
            if self.s.startswith(op, self.i):
                self.adv(len(op))
                return op
        self.adv()
        return c

    def code(self, close):
        """Commands up to the unmatched close (")" or "`") or the end."""
        words, depth, case_pattern = [], 0, False
        while self.i < len(self.s):
            c = self.peek()
            if c in " \t":
                self.adv()
                continue
            if c == "\\" and self.peek(1) == "\n":
                self.adv(2)
                continue
            if c == "#" and (self.i == 0 or self.s[self.i - 1] in " \t\n;|&()"):
                while self.i < len(self.s) and self.peek() != "\n":
                    self.adv()
                continue
            if c == close and close == "`":
                break
            if c == ")" and close == ")" and depth == 0 and not case_pattern:
                break
            if c in "\n;|&()":
                sep = self.separator()
                if sep == "\n" and self.heredocs:
                    self.heredoc_bodies()
                if sep == ")" and case_pattern:
                    case_pattern = False
                    words = []
                    continue
                if sep == "(" and case_pattern:
                    continue
                if sep == "(" and len(words) == 1 and self.peek() == ")" and NAME_RE.match(words[0].text):
                    self.adv()
                    self.pending_function = words[0].text
                    words = []
                    continue
                # The command before the separator belongs to the function
                # around it, before a ( opens or a ) closes one.
                self.end_command(words)
                words = []
                if sep == "(":
                    if self.pending_function:
                        self.funcs.append([self.pending_function, "(", depth + 1])
                        self.seen_funcs.add(self.pending_function)
                        self.pending_function = None
                    depth += 1
                elif sep == ")":
                    if self.funcs and self.funcs[-1][1] == "(" and self.funcs[-1][2] == depth:
                        self.funcs.pop()
                    depth -= 1
                if sep in (";;", ";&", ";;&"):
                    case_pattern = True
                continue
            w = self.word()
            if w is None:
                self.adv()
                continue
            if not words and w.raw == "{" and not w.quoted:
                if self.pending_function:
                    self.funcs.append([self.pending_function, "{", self.brace_depth])
                    self.seen_funcs.add(self.pending_function)
                    self.pending_function = None
                self.brace_depth += 1
                continue
            if not words and w.raw == "}" and not w.quoted:
                self.brace_depth -= 1
                if self.funcs and self.funcs[-1][1] == "{" and self.funcs[-1][2] == self.brace_depth:
                    self.funcs.pop()
                continue
            if words and words[0].raw == "case" and w.raw == "in" and not w.quoted:
                self.end_command(words)
                words = []
                case_pattern = True
                continue
            if case_pattern and w.raw == "esac":
                case_pattern = False
                continue
            if case_pattern:
                continue
            if not words and w.raw == "function":
                # function NAME { or function NAME() {
                n = self.word_after_space()
                if n is not None:
                    self.pending_function = n.text
                    while self.peek() in " \t":
                        self.adv()
                    if self.s.startswith("()", self.i):
                        self.adv(2)
                continue
            words.append(w)
        self.end_command(words)

    def word_after_space(self):
        while self.peek() in " \t":
            self.adv()
        return self.word()

    def end_command(self, words):
        if words:
            self.commands.append((words, self.function()))


ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?\+?=")
ALL_ARGS = {'"$@"', '"${@}"', "$@", "${@}", '"$*"', '"${*}"', "$*", "${*}"}
ROOT_NAME = r"(?:[^\s/]*/)*(?:" + "|".join(sorted(ROOT_WORDS)) + r")"
ROOT_WORD_RE = re.compile(r"^" + ROOT_NAME + r"(?:\$.*)?$")
ROOT_DEFAULT_RE = re.compile(r"\$\{[^}]*[-=+?]" + ROOT_NAME + r"\}")


def strip_prefix(words):
    """The words from the command word on: past assignments and keywords."""
    k = 0
    while k < len(words) and (words[k].raw in KEYWORDS or ASSIGN_RE.match(words[k].raw)):
        k += 1
    return words[k:]


def root_word(w):
    """sudo, "sudo", /usr/bin/sudo, sudo$x, ${SUDO:-sudo}: names a root command."""
    return bool(ROOT_WORD_RE.match(w.text) or ROOT_DEFAULT_RE.search(w.raw))


def is_lookup(cmd):
    """The command only looks its arguments up (command -v sudo)."""
    head = cmd[0].text
    if head in LOOKUPS:
        return True
    if head == "command" and len(cmd) > 1 and cmd[1].text in ("-v", "-V"):
        return True
    return False


def makepkg_privileged(args, in_wrapper):
    """makepkg with these arguments may run sudo pacman: -s, -i or -r, or an
    expansion that could hold one. A wrapper's "$@" is for its call sites to
    decide."""
    skip = False
    for a in args:
        if skip:
            skip = False
        elif a.raw in ("--config", "-p"):
            skip = True
        elif MAKEPKG_PRIV.match(a.text):
            return True
        elif a.raw in ALL_ARGS and in_wrapper:
            continue
        elif re.match(r'^"?\$', a.raw):
            return True
    return False


def wrappers_of(commands):
    """Functions that pass "$@" (or "$*") on to sudo, to makepkg, or to
    another such function, followed to the end: name -> (kind, the makepkg
    arguments the wrappers on the way add)."""
    found = {}
    changed = True
    while changed:
        changed = False
        for words, func in commands:
            if func == "(top level)" or func in found:
                continue
            cmd = strip_prefix(words)
            for k, w in enumerate(cmd):
                rest = cmd[k + 1:]
                if not any(r.raw in ALL_ARGS for r in rest):
                    continue
                kind = None
                if root_word(w):
                    kind = ("sudo", [])
                elif not w.quoted and w.raw == "makepkg":
                    kind = ("makepkg", [r for r in rest if r.raw not in ALL_ARGS])
                elif not w.quoted and w.raw in found and w.raw != func:
                    kind = (found[w.raw][0], found[w.raw][1] + [r for r in rest if r.raw not in ALL_ARGS])
                if kind:
                    found[func] = kind
                    changed = True
                    break
    return found


def calls(path, src):
    lx = Lexer(src)
    lx.code("")
    # A lexer that lost its place would hide the calls after it: it must
    # end at the end, every function closed, having seen every name() that
    # starts a line.
    defined = set(re.findall(r"(?m)^[ \t]*([A-Za-z_][A-Za-z0-9_:.-]*)[ \t]*\(\)[ \t]*[{(]", src))
    # function NAME too, but not inside a quoted string: an awk program
    # defines its functions with the same keyword.
    defined |= {m.group(1) for m in re.finditer(
        r"(?m)^[ \t]*function[ \t]+([A-Za-z_][A-Za-z0-9_:.-]*)[ \t]*(?:\(\))?[ \t]*[{(]", src)
        if not any(a <= m.start(1) < b for a, b in lx.text_spans)}
    missing = defined - lx.seen_funcs
    if lx.i < len(src) or lx.funcs or lx.brace_depth or missing or lx.unclosed:
        sys.exit(f"sudo-surface.py: lost track of {path} near line {lx.line}"
                 + (f" (no closing {lx.unclosed[0]} after line {lx.unclosed[1]})" if lx.unclosed else "")
                 + (f" (function {lx.funcs[-1][0]} not closed)" if lx.funcs else "")
                 + (f" (no body read for {', '.join(sorted(missing))})" if missing else ""))
    wrappers = wrappers_of(lx.commands)
    found = []
    for words, func in lx.commands:
        # A root command kept in a variable: priv=sudo, local s=/usr/bin/sudo.
        if any(ASSIGN_RE.match(x.raw) and root_word(Word(x.raw, x.line, x.quoted, x.text.split("=", 1)[1]))
               for x in words):
            found.append((path, func, " ".join(x.raw for x in words), words[0].line))
            continue
        cmd = strip_prefix(words)
        for k, w in enumerate(cmd):
            shape = " ".join(x.raw for x in cmd[k:])
            if root_word(w):
                if k > 0 and is_lookup(cmd):
                    break
                found.append((path, func, shape, w.line))
                break
            kind = wrappers.get(w.raw) if not w.quoted and w.raw != func else None
            if not w.quoted and (w.raw == "makepkg" or (kind and kind[0] == "makepkg")):
                args = cmd[k + 1:] + (kind[1] if kind else [])
                if makepkg_privileged(args, func in wrappers):
                    found.append((path, func, shape, w.line))
                break
            if kind and kind[0] == "sudo":
                found.append((path, func, shape, w.line))
                break
            # A string that a shell runs: eval '...', bash -c '...', also
            # after a wrapper (run_unlocked bash -c '...', timeout 5 eval ...).
            if w.quoted and ROOT_RE.search(w.text) and any(
                    cmd[j].text in STRING_RUNNERS
                    or (cmd[j].text in SHELLS and any(x.text == "-c" for x in cmd[j + 1:k]))
                    for j in range(k)):
                found.append((path, func, " ".join(x.raw for x in cmd), w.line))
                break
    return found



# --- Python: lib/omabump -------------------------------------------------------------
#
# The Python installer runs a command as root only through
# lib/omabump/privileged.py, one function per command. pycalls reports, per
# file, as file<TAB>function<TAB>shape<TAB>line:
#   - in privileged.py, each command a function runs: its argv's words, an
#     expression as {expr} (the row of the inventory that function needs);
#   - anywhere else, each call into privileged (privileged.make_run_dir(run_dir),
#     as written): every caller is listed, with the guard it keeps;
#   - anywhere else, any other way to root, prefixed OUTSIDE: a command
#     whose first word is (or may be) sudo, doas, pkexec, run0 or su, as a
#     constant, a path, a variable or a parameter followed to its value; a
#     shell -c string that names one; makepkg with -s, -i or -r (or a
#     wrapper's arguments that could hold one); privileged imported by name
#     or used other than by calling one of its functions; a command whose
#     first word this reader cannot follow to a constant.
# An OUTSIDE line is a failure whatever the inventory says.

import ast  # noqa: E402

PY_SPAWNERS = {
    ("procs", "run"), ("procs", "fg"),
    ("subprocess", "run"), ("subprocess", "Popen"), ("subprocess", "call"), ("subprocess", "check_call"),
    ("subprocess", "check_output"), ("subprocess", "getoutput"), ("subprocess", "getstatusoutput"),
    ("os", "system"), ("os", "popen"), ("os", "execv"), ("os", "execve"), ("os", "execvp"), ("os", "execvpe"),
    ("os", "execl"), ("os", "execle"), ("os", "execlp"), ("os", "execlpe"), ("os", "spawnv"), ("os", "spawnve"),
    ("os", "spawnvp"), ("os", "spawnvpe"), ("os", "spawnl"), ("os", "spawnlp"), ("os", "posix_spawn"),
    ("os", "posix_spawnp"), ("pty", "spawn"), ("asyncio", "create_subprocess_exec"),
    ("asyncio", "create_subprocess_shell"),
}
# Modules that run commands for the others: their own spawning is the one
# every call above goes through, so its argv is the caller's.
PY_SPAWN_MODULES = {"procs.py"}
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

    def first_words(self, word, scope):
        """What the command word may be: its basename for a constant, a
        path or an f-string with a constant tail; None where unknown."""
        out = []
        for v in self.values(word, scope):
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                out.append(v.value.rsplit("/", 1)[-1])
            elif isinstance(v, ast.JoinedStr) and v.values and isinstance(v.values[-1], ast.Constant) \
                    and "/" in v.values[-1].value:
                out.append(v.values[-1].value.rsplit("/", 1)[-1])
            elif isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "which" \
                    and v.args and isinstance(v.args[0], ast.Constant):
                out.append(str(v.args[0].value).rsplit("/", 1)[-1])
            else:
                out.append(None)
        return out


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
        argv = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg in ("args", "argv")),
                                                    None)
        where = pf.qualname(node)
        if argv is None:
            found.append((path, where, "OUTSIDE: a command with no argv this reader can see: " + ast.unparse(node),
                          node.lineno))
            continue
        for elts in pf.words(argv, scope):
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
                    if isinstance(e, ast.Constant) and isinstance(e.value, str) and ROOT_RE.search(e.value):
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
    if mode == "calls":
        for path in args:
            with open(path, encoding="utf-8") as f:
                for p, fn, shape, line in calls(path, f.read()):
                    out.append(f"{p}\t{fn}\t{shape}\t{line}")
    elif mode == "pycalls":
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
