"""The sudo-surface part of tests/run: every place Omabump runs something
as root, against the reviewed inventory in docs/sudo-surface.md.

tests/sudo-surface.py reads lib/omabump with Python's parser
(privileged.py's commands and every call of them; any other way to root,
and any command whose program is not one lib/omabump may run, fails
outright, but for EXCEPTIONS below): a call is its file, its enclosing
function and its command as written (no line numbers), and a call the code
makes that the inventory does not list fails, named, as does a row whose
call is gone.
Change a sudo call and its row together, guard included. bin/ holds only
the launchers, which name no way to root.

Then tests/verify-review, with codex and agy stubs on PATH: each reviewer
its own files, both runs both, and a bash-era commit gets the review of
its time."""

import collections
import glob
import os
import re
import shutil
import signal
import subprocess
import sys

from tap import ROOT, Checks, processes, run, scratch, stop_midway

READER = os.path.join(ROOT, "tests", "sudo-surface.py")

# A module that runs commands every way it can. Outside privileged.py a
# command runs only when its program is one tests/sudo-surface.py allows
# (ALLOWED) and passes that program's rule: each other one, and each way to
# root but a call of one of privileged's functions, is OUTSIDE, which fails
# whatever the inventory says. Among them: python3.13 -c behind timeout,
# bash -lc, sh -ec, env -S, argvs held in variables and parameters (a
# caller's list read in the caller), and a wrapper's *args through two
# callers.
FIXTURE = '''\
import os
import shutil
import subprocess

from . import privileged, procs
from .privileged import unstage
from . import privileged as p
import subprocess as sp
from subprocess import run
from .procs import fg
from os import system, path
from os import *
from subprocess import PIPE
from . import procs as pr

K = 10


def a(x):
    procs.run(["git", "-C", x, "status"])
    procs.run(["pacman", "-Q", "--", x])
    procs.run(["timeout", "-k", str(K), "60", os.path.join(x, "bin", "omabump-check"), "--wait"])
    procs.run(["sudo", "id"])
    procs.run(["/usr/bin/doas", "id"])
    procs.run([shutil.which("su"), "-c", "id"])
    procs.run(["sudo" if x else "true", "id"])
    procs.run([os.environ["X"], "id"])
    procs.run(x)
    procs.run(["timeout", "60", "python3.13", "-c", "import os; os.system('sudo id')"])
    os.execvp("bash", ["bash", "-lc", "sudo id"])
    procs.run(["sh", "-ec", "true"])
    procs.run(["env", "-S", "sudo id"])
    procs.run(["timeout", "--weird", "60", "git"])
    procs.run(["timeout", x, "git"])
    procs.run(["nohup", "git", "status"])
    procs.run(["pacman", "-U", "--", x])
    procs.run(["mise", "exec", "--", "sudo", "id"])
    procs.run(["omarchy", "pkg", "install", x])
    procs.run(["git", "-c", "alias.x=!sudo id", "x"])
    os.execvp("sudo", ["git", "id"])
    subprocess.run(["git", "id"], executable="su")
    subprocess.run(["git status"], shell=True)
    kw = {"shell": True}
    subprocess.run(["git"], **kw)
    r = subprocess.run
    r(["sudo", "id"])
    os.system("git status")
    privileged.unstage(x)
    f = privileged.forget


def b():
    a(["run0", "id"])


def mk(*args):
    return procs.run(["makepkg", "--config", "c", *args])


def c(y):
    mk("--packagelist")
    mk("-s")
    mk(y)


def g(cmd):
    y = "git"
    procs.run([y, cmd])


def h():
    y = "sudo"
    g(y)


def runner(cmd):
    y = "git"
    procs.run(cmd)


def caller():
    y = "sudo"
    runner([y, "id"])


class M:
    def run(self, *args):
        return procs.run(["mise"] + list(args))

    def load(self):
        self.run("ls", "--json")


def via(m, *args):
    m.run(*args)


def installs(m):
    via(m, "install", "--", "tool@1")
    via(m, "x", "--", "sudo", "id")


class K2:
    def m(self):
        privileged.make_run_dir("/x")
'''

FOUND = '''\
(top level)\tOUTSIDE: from .privileged import unstage
(top level)\tOUTSIDE: from . import privileged as p
(top level)\tOUTSIDE: a way to run commands imported other than as its module: import subprocess as sp
(top level)\tOUTSIDE: a way to run commands imported other than as its module: from subprocess import run
(top level)\tOUTSIDE: a way to run commands imported other than as its module: from .procs import fg
(top level)\tOUTSIDE: a way to run commands imported other than as its module: from os import system, path
(top level)\tOUTSIDE: a way to run commands imported other than as its module: from os import *
(top level)\tOUTSIDE: a way to run commands imported other than as its module: from . import procs as pr
a\tOUTSIDE: sudo id
a\tOUTSIDE: /usr/bin/doas id
a\tOUTSIDE: {shutil.which('su')} -c id
a\tOUTSIDE: {'sudo' if x else 'true'} id
a\tOUTSIDE: a command word this reader cannot follow: {os.environ['X']} id
a\tOUTSIDE: run0 id
a\tOUTSIDE: python3.13 runs the code it is handed: timeout 60 python3.13 -c import os; os.system('sudo id')
a\tOUTSIDE: bash runs the code it is handed: bash -lc sudo id
a\tOUTSIDE: sh runs the code it is handed: sh -ec true
a\tOUTSIDE: env is no program lib/omabump runs (ALLOWED): env -S sudo id
a\tOUTSIDE: a timeout option this reader does not know: timeout --weird 60 git
a\tOUTSIDE: timeout without a duration this reader can read: timeout {x} git
a\tOUTSIDE: nohup is no program lib/omabump runs (ALLOWED): nohup git status
a\tOUTSIDE: pacman other than a query (-Q...): pacman -U -- {x}
a\tOUTSIDE: mise with an argument that names root: mise exec -- sudo id
a\tOUTSIDE: omarchy other than plugin validate: omarchy pkg install {x}
a\tOUTSIDE: git with an argument that names root: git -c alias.x=!sudo id x
a\tOUTSIDE: sudo id
a\tOUTSIDE: su id
a\tOUTSIDE: a command this reader cannot follow: subprocess.run(['git status'], shell=True)
a\tOUTSIDE: a command this reader cannot follow: subprocess.run(['git'], **kw)
a\tOUTSIDE: a way to run commands used as a value: r = subprocess.run
a\tOUTSIDE: a command this reader cannot follow: os.system('git status')
a\tprivileged.unstage(x)
a\tOUTSIDE: privileged used as a value: privileged.forget
mk\tOUTSIDE: makepkg -s: makepkg --config c {*args}
g\tOUTSIDE: git with an argument that names root: {y} {cmd}
runner\tOUTSIDE: {y} id
M.run\tOUTSIDE: mise with a subcommand other than those it runs (MISE_SUBCOMMANDS): mise {*args}
K2.m\tprivileged.make_run_dir('/x')'''

# The OUTSIDE lines of lib/omabump that stand, each with why: the test fails
# on any other, and on one of these the code no longer has.
EXCEPTIONS = {
    ("lib/omabump/feeds.py", "feed_version", "OUTSIDE: bash runs the code it is handed: bash -c {feed.command}"):
        "a `command` feed is a command line you wrote in your own apps.json; it runs as you, as your shell would",
    ("lib/omabump/tools.py", "_python_old",
     "OUTSIDE: python3 runs the code it is handed: {found} -c import sys; sys.exit(sys.version_info < (3, 11))"):
        "asks the python3 the launcher would use for its version, with a constant program that runs nothing else",
}

# codex and agy as the reviews see them. STUB_CODEX=refuse makes codex
# answer as OpenAI's filter does, STUB_CODEX=hang has it write its pid to
# VR_MARK and never end; VR_PROMPT keeps the prompt it was given.
CODEX = '''\
#!/bin/bash
echo "codex ran" >>"$VR_CALLS"
if [[ ${STUB_CODEX:-} == hang ]]; then echo $$ >"$VR_MARK"; exec sleep 60; fi
[[ -z ${VR_PROMPT:-} ]] || printf '%s\\n' "${@: -1}" >"$VR_PROMPT"
if [[ ${STUB_CODEX:-} == refuse ]]; then echo "This request was flagged for possible cybersecurity risk."; exit 1; fi
while (( $# )); do [[ $1 == -o ]] && { echo "codex findings" >"$2"; shift; }; shift; done
echo "codex log"
'''
AGY = '''\
#!/bin/bash
echo "agy ran" >>"$VR_CALLS"
echo "neon findings"
echo "neon log" >&2
'''


def surface(*args, cwd=None):
    return run([sys.executable, "-I", READER, *args], cwd=cwd, merge=False)


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def read(path):
    try:
        with open(path) as f:
            return f.read().rstrip("\n")
    except OSError:
        return ""


def git(*args, cwd):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@localhost", "-c",
                    "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
                   stdin=subprocess.DEVNULL, check=True, capture_output=True)


class SudoSurface(Checks):
    def setUp(self):
        self.dir = os.path.join(scratch(), "sudo-surface")
        os.makedirs(self.dir, exist_ok=True)

    def test_reader(self):
        write(os.path.join(self.dir, "py", "fixture.py"), FIXTURE)
        r = surface("pycalls", os.path.join(self.dir, "py", "fixture.py"))
        self.same("sudo surface: the Python reader finds every way the fixture reaches root, and a call of privileged as one",
                  FOUND, "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        write(os.path.join(self.dir, "py", "lost.py"), "def f(:\n")
        self.refuse("sudo surface: the Python reader fails on a module it cannot parse",
                    surface("pycalls", os.path.join(self.dir, "py", "lost.py")).rc == 0)

    def test_inventory(self):
        """The inventory's rows, and the code's calls, as
        file<TAB>function<TAB>command."""
        r = surface("inventory", os.path.join(ROOT, "docs", "sudo-surface.md"))
        self.check("sudo surface: docs/sudo-surface.md reads", r.rc == 0, r.err)
        rows = [line.split("\t") for line in r.out.split("\n") if line] if r.rc == 0 else []

        # The launchers only exec python3: no word of theirs names a way to root.
        root_word = re.compile(r"(?<![\w])(sudo|doas|pkexec|run0|su|makepkg)(?![\w])")
        named = []
        for path in sorted(glob.glob(os.path.join(ROOT, "bin", "*"))):
            with open(path, errors="replace") as f:
                if root_word.search(f.read()):
                    named.append(os.path.relpath(path, ROOT))
        self.same("sudo surface: no script in bin/ names sudo, doas, pkexec, run0, su or makepkg", [], named)

        modules = sorted(glob.glob("lib/omabump/*.py", root_dir=ROOT))
        r = surface("pycalls", *modules, cwd=ROOT)
        self.check("sudo surface: every module in lib/omabump parses", r.rc == 0, r.err)
        found = [line.split("\t") for line in r.out.split("\n") if line]
        outside = [row for row in found if len(row) > 2 and row[2].startswith("OUTSIDE: ")]
        excepted = {key for key in EXCEPTIONS if EXCEPTIONS[key].strip()}
        self.check("sudo surface: lib/omabump runs nothing as root but through privileged.py, and no program "
                   "but those it may run (tests/sudo-surface.py ALLOWED)",
                   not [row for row in outside if tuple(row[:3]) not in excepted],
                   "\n".join("\t".join(row[:4]) for row in outside if tuple(row[:3]) not in excepted))
        self.same("sudo surface: each exception still names a call lib/omabump makes", [],
                  sorted(set(excepted) - {tuple(row[:3]) for row in outside}))
        calls = [row for row in found if not (len(row) > 2 and row[2].startswith("OUTSIDE: "))]
        self.check("sudo surface: lib/omabump has privileged commands and calls of them to check",
                   any(row[0] == "lib/omabump/privileged.py" for row in calls)
                   and any("\tprivileged." in "\t".join(row) for row in calls),
                   "the reader found none")

        # Each call the code makes must have a row, once per call: two
        # identical calls in one function need two rows.
        listed = collections.Counter()
        for row in rows:
            file, func, cmd = (row + ["", "", ""])[:3]
            guard = "\t".join(row[3:])
            listed[(file, func, cmd)] += 1
            self.check(f"sudo surface: the row for {file} {func}: {cmd} says its guard", guard.strip(" "),
                       "the guard column is empty")
        for row in calls:
            file, func, cmd, line = (row + ["", "", "", ""])[:4]
            key = (file, func, cmd)
            ok = listed[key] > 0
            if ok:
                listed[key] -= 1
            self.check(f"sudo surface: {file} {func} runs {cmd}, listed in docs/sudo-surface.md", ok,
                       f"not listed (line {line}): add its row, with the guard that makes it safe, and have it reviewed")
        for (file, func, cmd), left in sorted(listed.items()):
            if left > 0:
                self.check(f"sudo surface: docs/sudo-surface.md lists {file} {func}: {cmd}", False,
                           "no such call in lib/omabump, or more rows than calls: update or drop the row")


class VerifyReview(Checks):
    """A repository of its own holding the script, its prompt, the reader
    and a lib/omabump with one privileged command and one caller, so that
    the script's .tests/ is in the scratch directory; codex and agy are
    stubs on PATH."""

    def setUp(self):
        self.dir = os.path.join(scratch(), "verify-review")
        shutil.rmtree(self.dir, ignore_errors=True)
        self.repo = os.path.join(self.dir, "repo")
        self.bin = os.path.join(self.dir, "bin")
        self.calls = os.path.join(self.dir, "calls")
        os.makedirs(os.path.join(self.repo, "tests"))
        for f in ("verify-review", "verify-review.prompt", "sudo-surface.py"):
            shutil.copy2(os.path.join(ROOT, "tests", f), os.path.join(self.repo, "tests", f))
        lib = os.path.join(self.repo, "lib", "omabump")
        write(os.path.join(lib, "privileged.py"), 'from . import procs\n\n\ndef rm(p):\n    procs.fg(["sudo", "rm", "-f", "--", p])\n')
        write(os.path.join(lib, "staging.py"), "from . import privileged\n\n\ndef f(p):\n    privileged.rm(p)\n")
        write(os.path.join(lib, "text.py"), "def g():\n    return 1\n")
        git("init", "-q", cwd=self.repo)
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "--no-verify", "-m", "fixture", cwd=self.repo)
        write(os.path.join(self.bin, "codex"), CODEX, 0o755)
        write(os.path.join(self.bin, "agy"), AGY, 0o755)

    def sha(self):
        return run(["git", "-C", self.repo, "rev-parse", "HEAD"]).out

    def review(self, reviewer="", *, keep=False, script=None, args=(), env=None):
        """A run: its exit status, stdout and stderr, and the stubs it ran;
        the files of earlier runs go first unless keep."""
        if not keep:
            shutil.rmtree(os.path.join(self.repo, ".tests"), ignore_errors=True)
        if os.path.exists(self.calls):
            os.remove(self.calls)
        r = run(["timeout", "60", script or os.path.join(self.repo, "tests", "verify-review"), *args], merge=False,
                env={"PATH": f"{self.bin}:{os.environ['PATH']}", "VR_CALLS": self.calls, "VERIFY_REVIEWER": reviewer,
                     **(env or {})})
        r.ran = " ".join(read(self.calls).split("\n")) if os.path.exists(self.calls) else ""
        return r

    def files(self, repo=None, hidden=False):
        d = os.path.join(repo or self.repo, ".tests", "verify-review")
        names = os.listdir(d) if os.path.isdir(d) else []
        if not hidden:
            names = [n for n in names if n.endswith((".md", ".log")) and not n.startswith(".")]
        return " ".join(sorted(names))

    def test_reviewers(self):
        sha = self.sha()[:12]
        out = os.path.join(self.repo, ".tests", "verify-review", sha)
        r = self.review()
        self.same("verify-review: Codex alone by default, its findings and log in files of its own",
                  f"0|codex ran|{sha}.codex.log {sha}.codex.md", f"{r.rc}|{r.ran}|{self.files()}")
        self.same("verify-review: prints Codex's findings", "# Codex\n\ncodex findings", r.out)
        r = self.review(env={"STUB_CODEX": "refuse"})
        self.same("verify-review: Codex refused by the filter: Neon reviews instead", "0|codex ran agy ran",
                  f"{r.rc}|{r.ran}")
        self.same("verify-review: and Codex's log stays beside Neon's own", "flagged|neon log|neon findings",
                  f"{'flagged' if 'flagged' in read(out + '.codex.log') else ''}|{read(out + '.neon.log')}"
                  f"|{read(out + '.neon.md')}")
        self.check("verify-review: the stand-in is said", "asking Neon instead" in r.err, r.err)
        r = self.review("both")
        self.same("verify-review: both runs both, each to its own files",
                  f"0|codex ran agy ran|{sha}.codex.log {sha}.codex.md {sha}.neon.log {sha}.neon.md",
                  f"{r.rc}|{r.ran}|{self.files()}")
        self.same("verify-review: both prints both findings", "# Codex\n\ncodex findings\n\n# Neon\n\nneon findings", r.out)
        r = self.review("both", env={"STUB_CODEX": "refuse"})
        self.same("verify-review: both, Codex refused: Neon still reviews, and the run fails", "1|codex ran agy ran|# Neon",
                  f"{r.rc}|{r.ran}|{r.out.split(chr(10))[0]}")
        self.check("verify-review: both, Codex refused: says so", "OpenAI's filter refused Codex's review" in r.err, r.err)
        r = self.review("neon")
        self.same("verify-review: neon runs Neon alone", "0|agy ran", f"{r.rc}|{r.ran}")
        r = self.review("other")
        self.same("verify-review: another reviewer is a usage error, nothing run", "1|", f"{r.rc}|{r.ran}")
        self.review("neon")
        r = self.review(keep=True)
        self.same("verify-review: a Codex run keeps Neon's earlier findings for the commit", "0|neon findings",
                  f"{r.rc}|{read(out + '.neon.md')}")
        self.check("verify-review: names the modules that reach root, and no other",
                   "lib/omabump/privileged.py lib/omabump/staging.py; log in" in r.err, r.err)

        # A module that reaches root outside privileged.py is reviewed too,
        # and named on its own, in the prompt as well.
        write(os.path.join(self.repo, "lib", "omabump", "bad.py"),
              'from . import procs\n\n\ndef b():\n    procs.fg(["sudo", "id"])\n')
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "--no-verify", "-m", "outside", cwd=self.repo)
        prompt = os.path.join(self.dir, "prompt")
        r = self.review(env={"VR_PROMPT": prompt})
        self.check("verify-review: a module reaching root outside privileged.py is reviewed",
                   "lib/omabump/bad.py lib/omabump/privileged.py lib/omabump/staging.py; log in" in r.err, r.err)
        self.check("verify-review: and named as such", "  lib/omabump/bad.py: sudo id" in r.err.split("\n"), r.err)
        self.check("verify-review: in the prompt too", "- lib/omabump/bad.py: sudo id" in read(prompt).split("\n"),
                   read(prompt))

    def test_stopped(self):
        """TERM while Codex reviews: the reviewer is stopped and the
        exported tree goes, as bash's EXIT trap took it."""
        mark = os.path.join(self.dir, "reviewing")
        rc, _ = stop_midway([os.path.join(self.repo, "tests", "verify-review")], lambda: os.path.exists(mark),
                            env={"PATH": f"{self.bin}:{os.environ['PATH']}", "VR_CALLS": self.calls,
                                 "STUB_CODEX": "hang", "VR_MARK": mark})
        self.same("verify-review: TERM ends it as a shell has it", 143, rc)
        out = os.path.join(self.repo, ".tests", "verify-review")
        self.same("verify-review: TERM leaves no exported tree", [],
                  [n for n in os.listdir(out) if n.startswith("tree.")] if os.path.isdir(out) else [])
        codex = int(read(mark) or 0)
        running = codex in processes()
        if running:
            os.kill(codex, signal.SIGKILL)
        self.refuse("verify-review: TERM stops the reviewer too", running)

    def test_bash_era(self):
        """A commit from before lib/omabump/privileged.py (0.4.0's bin/) is
        reviewed by the review of its time, d57ca0d's, from a copy of this
        checkout's history; its findings land where this script keeps
        them."""
        tag = run(["git", "-C", ROOT, "rev-parse", "-q", "--verify", "refs/tags/v0.4.0^{commit}"], merge=False)
        old = run(["git", "-C", ROOT, "cat-file", "-e", "d57ca0d"])
        if tag.rc != 0 or old.rc != 0:
            with self.subTest("verify-review of a bash-era commit"):
                self.skipTest("no v0.4.0 or d57ca0d in this checkout")
            return
        tag = tag.out[:12]
        clone = os.path.join(self.dir, "clone")
        subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", ROOT, clone], stdin=subprocess.DEVNULL,
                       check=True, capture_output=True)
        script = os.path.join(clone, "tests", "verify-review")
        os.makedirs(os.path.dirname(script))
        shutil.copy2(os.path.join(ROOT, "tests", "verify-review"), script)
        r = self.review(script=script, args=("v0.4.0",))
        self.same("verify-review: a bash-era commit: Codex reviews, its findings printed",
                  "0|codex ran|# Codex\n\ncodex findings", f"{r.rc}|{r.ran}|{r.out}")
        self.check("verify-review: a bash-era commit: says so",
                   f"{tag} has no lib/omabump/privileged.py: reviewing its bin/ as d57ca0d did" in r.err, r.err)
        self.check("verify-review: a bash-era commit: the review names its bin/", "bin/omabump-install" in r.err, r.err)
        self.same("verify-review: a bash-era commit: its findings and log beside the others, nothing else left",
                  f"{tag}.codex.log {tag}.codex.md", self.files(clone, hidden=True))
