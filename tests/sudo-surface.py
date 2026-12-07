"""The places a bash script runs something as root, for tests/sudo-surface.sh.

  python3 -I tests/sudo-surface.py calls <script>...
      one line per privileged call: file, enclosing function, command shape
      and line, tab-separated. The line is for the reader; the first three
      fields are the call's identity.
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
