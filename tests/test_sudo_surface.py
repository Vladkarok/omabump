"""The sudo-surface part of tests/run: every place Omabump runs something
as root, against the reviewed inventory in docs/sudo-surface.md.

tests/sudo-surface.py reads lib/omabump with Python's parser
(privileged.py's commands and every call of them; any other way to root,
any process started but through procs.py, and any command whose program
is not one lib/omabump may run, fails outright, but for the reader's
EXCEPTIONS): a call is its file, its enclosing
function and its command as written (no line numbers), and a call the code
makes that the inventory does not list fails, named, as does a row whose
call is gone.
Change a sudo call and its row together, guard included. bin/ holds only
the launchers, which name no way to root, and whose Python starts no
process.

Then tests/verify-review, with codex and agy stubs on PATH: each reviewer
its own files, both runs both, and a bash-era commit gets the review of
its time."""

import collections
import glob
import os
import re
import runpy
import shutil
import signal
import subprocess
import sys

from tap import ROOT, Checks, processes, run, scratch, stop_midway

READER = os.path.join(ROOT, "tests", "sudo-surface.py")
# The OUTSIDE lines of lib/omabump that stand, each with why; the reader
# prints them EXCEPTED, so that tests/verify-review does not count them.
EXCEPTIONS = runpy.run_path(READER)["EXCEPTIONS"]

# A module that runs commands every way it can. Outside procs.py no module
# touches a process-spawning API at all (subprocess, os's exec, spawn,
# fork, system and popen, pty, asyncio's subprocesses, multiprocessing,
# ctypes, importlib, __import__, getattr by a name it cannot read, under
# any alias) nor imports a module the reader has not vouched for (enum,
# logging), so every command is a call of procs.run, fg or become. Such a
# command runs only when its program is one tests/sudo-surface.py allows
# (ALLOWED) and passes that program's rule, read after a wrapper's *args
# are replaced by what each caller passes: each other one, and each way to
# root but a call of one of privileged's functions, is OUTSIDE, which fails
# whatever the inventory says. Among them: python3.13 -c behind timeout,
# bash -lc, sh -ec, env -S, argvs held in variables and parameters (a
# caller's list read in the caller), a git alias naming sudo through two
# wrappers' *args, and procs itself aliased or reached by getattr.
FIXTURE = '''\
import asyncio
import os
import shutil
import subprocess
import importlib.util
import multiprocessing
import ctypes
import enum
import logging.config
import string
import sys as s2
import dataclasses
import fcntl
import sys
import typing
import gc
import timeit

from . import check, privileged, procs
from .privileged import unstage
from . import privileged as p
from .procs import fg
from . import evil
from sys import path as p2
from . import procs as pr
from os import system, path
from os import *
from asyncio import create_subprocess_exec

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
    procs.become(["bash", "-lc", "sudo id"], {})
    procs.run(["sh", "-ec", "true"])
    procs.run(["env", "-S", "sudo id"])
    procs.run(["timeout", "--weird", "60", "git"])
    procs.run(["timeout", x, "git"])
    procs.run(["nohup", "git", "status"])
    procs.run(["pacman", "-U", "--", x])
    procs.run(["mise", "exec", "--", "sudo", "id"])
    procs.run(["omarchy", "pkg", "install", x])
    procs.run(["git", "-c", "alias.x=!sudo id", "x"])
    procs.fg(**x)
    r = procs.run
    r(["sudo", "id"])
    q = procs
    q.run(["sudo", "id"])
    getattr(procs, "fg")(["sudo", "id"])
    procs.run(["git", "status"], **x)
    check.procs.run(["sudo", "id"])
    getattr(check, "privileged").forget()
    privileged.unstage(x)
    f = privileged.forget


def b():
    a(["run0", "id"])


def spawns(x):
    subprocess.run(["sudo", "id"])
    sp = subprocess
    sp.run(["sudo", "id"])
    getattr(subprocess, "run")(["sudo", "id"])
    o = os
    o.system("sudo id")
    getattr(os, "system")("sudo id")
    getattr(os, "sys" + "tem")("sudo id")
    g = getattr
    os.execvp("sudo", ["sudo", "id"])
    os.posix_spawnp("sudo", ["sudo", "id"], {})
    os.fork()
    shutil.os.popen("sudo id")
    asyncio.create_subprocess_exec("git", "status")
    asyncio.get_running_loop().subprocess_exec(x, "sudo", "id")
    __import__("subprocess").run(["sudo", "id"])
    importlib.import_module("subprocess")
    x.modules["subprocess"].run(["sudo", "id"])
    multiprocessing.Process(target=x).start()
    ctypes.CDLL(None).system(b"sudo id")
    eval("1")
    vars(os)["system"]("sudo id")
    os.__dict__["system"]("sudo id")
    len.__self__.exec("1")
    timeit.timeit("1")
    x.f_globals["os"]
    gc.get_referents(os)[0]["system"]("sudo id")
    help(os)
    dict(x.inspect.getmembers(os))["system"]("sudo id")
    enum.bltns.getattr(os, x)("sudo id")
    string.Formatter().get_field("0.system", (os,), {})[0]("sudo id")
    logging.config.dictConfig(x)
    typing.types.FunctionType(x, {})()
    (i for i in ()).gi_code
    os._execvpe("sudo", ["sudo", "id"])
    sys.path.insert(0, x)
    procs.run(["git", "-c", x, "status"])
    v = "'alias.status=!sudo id'"
    e = {"GIT_CONFIG_PARAMETERS": v}
    procs.run(["git", "status"], env=e)
    s2.path.insert(0, x)
    procs.run(["git", f"--config-env=alias.x={x}", "x"])
    opts = ["-c", x] if x else []
    procs.run(["git", *opts, "status"])
    dataclasses._FuncBuilder({})
    procs.run(["git", "fetch", "--upload-pack", x, "origin"])
    procs.run(["git", "submodule", "foreach", "id"])
    procs.run(["git", "log", "-c", x])
    up = "--upload-pack=id"
    procs.run(["git", "fetch", up, "origin"])
    fcntl.ioctl(0, 0x5412, b"s")
    procs.run(["git", "status"], env={**os.environ, "GIT_CONFIG_PARAMETERS": "'alias.status=!sudo id'"})


def mk2(*args):
    return procs.run(["makepkg", "--config", "c", *args])


def by_another_name():
    w = mk2
    w("-si")


def alias_and_name():
    gitw("status")
    g = gitw
    g("-c", "alias.x=!sudo id", "x")


def gitw(*args):
    return procs.run(["git", *args])


def held(*args):
    return gitw("-C", "/x", *args)


def via_alias():
    held("-c", "alias.x=!sudo id", "x")
    held("status")


def gitp(*args):
    return procs.run(["git", *args])


def via_param(v):
    gitp("-c", v)


def caller_of_param():
    via_param("alias.y=!doas id")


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
(top level)	OUTSIDE: only procs.py starts processes; this imports a module this reader has not vouched for (IMPORTS): import asyncio
(top level)	OUTSIDE: only procs.py starts processes; this imports a module that starts processes: import subprocess
(top level)	OUTSIDE: only procs.py starts processes; this imports a module that starts processes: import importlib.util
(top level)	OUTSIDE: only procs.py starts processes; this imports a module that starts processes: import multiprocessing
(top level)	OUTSIDE: only procs.py starts processes; this imports a module that starts processes: import ctypes
(top level)	OUTSIDE: only procs.py starts processes; this imports a module this reader has not vouched for (IMPORTS): import enum
(top level)	OUTSIDE: only procs.py starts processes; this imports a module this reader has not vouched for (IMPORTS): import logging.config
(top level)	OUTSIDE: only procs.py starts processes; this imports a module that starts processes: import gc
(top level)	OUTSIDE: only procs.py starts processes; this imports a module that starts processes: import timeit
(top level)	OUTSIDE: from .privileged import unstage
(top level)	OUTSIDE: from . import privileged as p
(top level)	OUTSIDE: procs imported other than as its module: from .procs import fg
(top level)	OUTSIDE: only procs.py starts processes; this imports a module its package does not have: from . import evil
(top level)	OUTSIDE: only procs.py starts processes; this imports sys.path, where imports come from: from sys import path as p2
(top level)	OUTSIDE: procs imported other than as its module: from . import procs as pr
(top level)	OUTSIDE: only procs.py starts processes; this imports a way to start processes by name: from os import system, path
(top level)	OUTSIDE: only procs.py starts processes; this imports a way to start processes by name: from os import *
(top level)	OUTSIDE: only procs.py starts processes; this imports a way to start processes by name: from asyncio import create_subprocess_exec
a	OUTSIDE: sudo id
a	OUTSIDE: /usr/bin/doas id
a	OUTSIDE: {shutil.which('su')} -c id
a	OUTSIDE: {'sudo' if x else 'true'} id
a	OUTSIDE: a command word this reader cannot follow: {os.environ['X']} id
a	OUTSIDE: run0 id
a	OUTSIDE: python3.13 runs the code it is handed: timeout 60 python3.13 -c import os; os.system('sudo id')
a	OUTSIDE: bash runs the code it is handed: bash -lc sudo id
a	OUTSIDE: sh runs the code it is handed: sh -ec true
a	OUTSIDE: env is no program lib/omabump runs (ALLOWED): env -S sudo id
a	OUTSIDE: a timeout option this reader does not know: timeout --weird 60 git
a	OUTSIDE: timeout without a duration this reader can read: timeout {x} git
a	OUTSIDE: nohup is no program lib/omabump runs (ALLOWED): nohup git status
a	OUTSIDE: pacman other than a query (-Q...): pacman -U -- {x}
a	OUTSIDE: mise with an argument that names root: mise exec -- sudo id
a	OUTSIDE: omarchy other than plugin validate: omarchy pkg install {x}
a	OUTSIDE: git with an argument that names root: git -c alias.x=!sudo id x
a	OUTSIDE: a command with no argv this reader can see: procs.fg(**x)
a	OUTSIDE: a way to run commands used as a value: r = procs.run
a	OUTSIDE: procs used as a value: q = procs
a	OUTSIDE: procs used as a value: getattr(procs, 'fg')
a	OUTSIDE: a command this reader cannot follow: procs.run(['git', 'status'], **x)
a	OUTSIDE: only procs.py starts processes; this reads procs other than by its own name: check.procs
a	OUTSIDE: only procs.py starts processes; this getattr of a way to start processes: getattr(check, 'privileged')
a	privileged.unstage(x)
a	OUTSIDE: privileged used as a value: privileged.forget
spawns	OUTSIDE: only procs.py starts processes; this uses subprocess: subprocess.run
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: subprocess
spawns	OUTSIDE: only procs.py starts processes; this uses subprocess: subprocess
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: getattr(subprocess, 'run')
spawns	OUTSIDE: only procs.py starts processes; this uses subprocess: getattr(subprocess, 'run')
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: os
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: o.system
spawns	OUTSIDE: only procs.py starts processes; this getattr of a way to start processes: getattr(os, 'system')
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: getattr(os, 'system')
spawns	OUTSIDE: only procs.py starts processes; this getattr with a name this reader cannot read: getattr(os, 'sys' + 'tem')
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: getattr(os, 'sys' + 'tem')
spawns	OUTSIDE: only procs.py starts processes; this getattr with a name this reader cannot read: getattr
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os.execvp
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os.posix_spawnp
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os.fork
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: shutil.os
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: shutil.os.popen
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: asyncio.create_subprocess_exec
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: asyncio.get_running_loop().subprocess_exec
spawns	OUTSIDE: only procs.py starts processes; this uses __import__: __import__('subprocess')
spawns	OUTSIDE: only procs.py starts processes; this uses importlib: importlib.import_module
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: x.modules
spawns	OUTSIDE: only procs.py starts processes; this uses multiprocessing: multiprocessing.Process
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: ctypes.CDLL(None).system
spawns	OUTSIDE: only procs.py starts processes; this uses ctypes: ctypes.CDLL
spawns	OUTSIDE: only procs.py starts processes; this uses eval: eval('1')
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: vars(os)
spawns	OUTSIDE: only procs.py starts processes; this uses vars: vars(os)
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os.__dict__
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: len.__self__
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: len.__self__.exec
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: timeit.timeit
spawns	OUTSIDE: only procs.py starts processes; this uses timeit: timeit.timeit
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: x.f_globals
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: gc.get_referents
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: gc.get_referents(os)
spawns	OUTSIDE: only procs.py starts processes; this uses gc: gc.get_referents
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: help(os)
spawns	OUTSIDE: only procs.py starts processes; this uses help: help(os)
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: x.inspect
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: x.inspect.getmembers
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: x.inspect.getmembers(os)
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: enum.bltns
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: enum.bltns.getattr(os, x)
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: string.Formatter
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: string.Formatter().get_field
spawns	OUTSIDE: only procs.py starts processes; this uses a module as a value: os
spawns	OUTSIDE: only procs.py starts processes; this reads a module this reader has not vouched for (IMPORTS): typing.types
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: typing.types.FunctionType
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: (i for i in ()).gi_code
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os._execvpe
spawns	OUTSIDE: only procs.py starts processes; this reads sys.path, where imports come from: sys.path
spawns	OUTSIDE: git with an option before its subcommand this reader does not allow: git -c {x} status
spawns	OUTSIDE: an env= that names root: procs.run(['git', 'status'], env=e)
spawns	OUTSIDE: only procs.py starts processes; this reads sys.path, where imports come from: s2.path
spawns	OUTSIDE: git with an option before its subcommand this reader does not allow: git {f'--config-env=alias.x={x}'} x
spawns	OUTSIDE: git with an option before its subcommand this reader does not allow: git {*opts} status
spawns	OUTSIDE: only procs.py starts processes; this reads a module's private name: dataclasses._FuncBuilder
spawns	OUTSIDE: git with an option that runs a command: git fetch --upload-pack {x} origin
spawns	OUTSIDE: git with a subcommand other than those it runs (GIT_SUBCOMMANDS): git submodule foreach id
spawns	OUTSIDE: git with an option that runs a command: git fetch {up} origin
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: fcntl.ioctl
spawns	OUTSIDE: an env= that names root: procs.run(['git', 'status'], env={**os.environ, 'GIT_CONFIG_PARAMETERS': "'alias.status=!sudo id'"})
mk2	OUTSIDE: makepkg with an argument this reader cannot know: makepkg --config c {*args}
by_another_name	OUTSIDE: a wrapper with *args used as a value: w = mk2
alias_and_name	OUTSIDE: a wrapper with *args used as a value: g = gitw
gitw	OUTSIDE: git with an argument that names root: git {*args}
gitp	OUTSIDE: git with an argument that names root: git {*args}
mk	OUTSIDE: makepkg -s: makepkg --config c {*args}
mk	OUTSIDE: makepkg with an argument this reader cannot know: makepkg --config c {*args}
g	OUTSIDE: git with an argument that names root: {y} {cmd}
runner	OUTSIDE: {y} id
M.run	OUTSIDE: mise with a subcommand other than those it runs (MISE_SUBCOMMANDS): mise {*args}
M.run	OUTSIDE: mise with an argument that names root: mise {*args}
K2.m	privileged.make_run_dir('/x')'''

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
        # The modules of its package the fixture imports, there but not read.
        for name in ("procs", "privileged", "check"):
            write(os.path.join(self.dir, "py", f"{name}.py"), "")
        write(os.path.join(self.dir, "py", "fixture.py"), FIXTURE)
        r = surface("pycalls", os.path.join(self.dir, "py", "fixture.py"))
        self.same("sudo surface: the Python reader finds every way the fixture reaches root, and a call of privileged as one",
                  FOUND, "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        # A wrapper's first word from a caller in another module is read
        # there, not as the wrapper's local of the same name.
        write(os.path.join(self.dir, "py", "wrap.py"),
              'from . import procs\n\n\ndef wrap(*args):\n    prog = "git"\n    return procs.run([*args])\n')
        write(os.path.join(self.dir, "py", "use.py"),
              'from . import wrap\n\nprog = "bash"\n\n\ndef use():\n    wrap.wrap(prog, "-c", "true")\n')
        r = surface("pycalls", os.path.join(self.dir, "py", "wrap.py"), os.path.join(self.dir, "py", "use.py"))
        self.same("sudo surface: a wrapper's first word is read in the caller's module",
                  "wrap\tOUTSIDE: bash runs the code it is handed: {*args}",
                  "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        launcher = ("#!/bin/bash\n# as python3 -I -c 'see --help' in a comment\npython3 -c \"import os\"\n"
                    "exec python3 -I -c 'import sys\nimport subprocess\nfrom omabump import privileged\n"
                    "privileged.forget()' \"${here%/*}/lib\" \"$@\"\nset -euo pipefail\n")
        write(os.path.join(self.dir, "bin", "spawns"), launcher)
        write(os.path.join(self.dir, "bin", "none"), "#!/bin/bash\nexec python3 -m omabump.check\n")
        # A program that goes on in a part joined to it is not read whole.
        write(os.path.join(self.dir, "bin", "joined"), "#!/bin/bash\nexec python3 -I -c 'import sys'\"import os\"\n")
        # Run by another interpreter than bash, as root among them.
        write(os.path.join(self.dir, "bin", "rootsh"), "#!/usr/bin/env -S sudo bash\nset -euo pipefail\n")
        r = surface("launchers", *(os.path.join(self.dir, "bin", n) for n in ("spawns", "none", "joined", "rootsh")))
        self.same("sudo surface: a launcher's python3 -c program is held to the same rule, a privileged call in it "
                  "fails, so does a line the launchers do not have, and a launcher with no program",
                  "(top level)\tOUTSIDE: a launcher line this reader does not allow: python3 -c \"import os\"\t3\n"
                  "(top level)\tOUTSIDE: only procs.py starts processes; this imports a module that starts processes: "
                  "import subprocess\t2\n"
                  "(top level)\tOUTSIDE: a launcher's own: privileged.forget()\t4\n"
                  "(top level)\tOUTSIDE: no python3 -I -c program this reader can find\t0\n"
                  "(top level)\tOUTSIDE: no python3 -I -c program this reader can find\t0\n"
                  "(top level)\tOUTSIDE: a launcher not run by #!/bin/bash: #!/usr/bin/env -S sudo bash\t1",
                  "\n".join("\t".join(line.split("\t")[1:]) for line in r.out.split("\n")))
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
        r = surface("launchers", *sorted(glob.glob("bin/*", root_dir=ROOT)), cwd=ROOT)
        self.same("sudo surface: the Python each launcher hands python3 starts no process", "0|", f"{r.rc}|{r.out}")

        modules = sorted(glob.glob("lib/omabump/*.py", root_dir=ROOT))
        r = surface("pycalls", *modules, cwd=ROOT)
        self.check("sudo surface: every module in lib/omabump parses", r.rc == 0, r.err)
        found = [line.split("\t") for line in r.out.split("\n") if line]
        outside = [row for row in found if len(row) > 2 and row[2].startswith("OUTSIDE: ")]
        excepted = [row for row in found if len(row) > 2 and row[2].startswith("EXCEPTED: ")]
        self.check("sudo surface: lib/omabump runs nothing as root but through privileged.py, starts no process "
                   "but through procs.py, and no program but those it may run (tests/sudo-surface.py ALLOWED)",
                   not outside, "\n".join("\t".join(row[:4]) for row in outside))
        self.same("sudo surface: each exception says why it stands", [],
                  sorted(key for key, why in EXCEPTIONS.items() if not why.strip()))
        self.same("sudo surface: each exception still names a call lib/omabump makes", [],
                  sorted(set(EXCEPTIONS) - {(row[0], row[1], "OUTSIDE: " + row[2].removeprefix("EXCEPTED: "))
                                            for row in excepted}))
        calls = [row for row in found if not (len(row) > 2 and row[2].startswith(("OUTSIDE: ", "EXCEPTED: ")))]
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
    and a lib/omabump with one privileged command, one caller and a
    procs.py, so that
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
        write(os.path.join(lib, "procs.py"), "import subprocess\n\n\ndef fg(argv):\n    return subprocess.call(argv)\n")
        # An exception the sudo-surface part accepts: reviewed as one, not as reaching root.
        write(os.path.join(lib, "feeds.py"),
              'from . import procs\n\n\ndef feed_version(feed):\n    procs.run(["bash", "-c", feed.command])\n')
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
        self.check("verify-review: names the modules that reach root, procs.py and an accepted exception's, "
                   "and no other", "lib/omabump/feeds.py lib/omabump/privileged.py lib/omabump/procs.py "
                   "lib/omabump/staging.py; log in" in r.err, r.err)

        # A module that reaches root outside privileged.py is reviewed too,
        # and named on its own, in the prompt as well.
        write(os.path.join(self.repo, "lib", "omabump", "bad.py"),
              'from . import procs\n\n\ndef b():\n    procs.fg(["sudo", "id"])\n')
        # So is a launcher with a line the part fails on.
        write(os.path.join(self.repo, "bin", "omabump-x"), "#!/bin/bash\npython3 -c 'import os'\n", 0o755)
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "--no-verify", "-m", "outside", cwd=self.repo)
        prompt = os.path.join(self.dir, "prompt")
        r = self.review(env={"VR_PROMPT": prompt})
        self.check("verify-review: a module reaching root outside privileged.py is reviewed, and a launcher the part "
                   "fails on", "bin/omabump-x lib/omabump/bad.py lib/omabump/feeds.py lib/omabump/privileged.py "
                   "lib/omabump/procs.py "
                   "lib/omabump/staging.py; log in" in r.err, r.err)
        self.check("verify-review: and named as such", "  lib/omabump/bad.py: sudo id" in r.err.split("\n"), r.err)
        self.check("verify-review: the launcher too", "  bin/omabump-x: no python3 -I -c program this reader can find"
                   in r.err.split("\n"), r.err)
        self.check("verify-review: an accepted exception is in the prompt as one",
                   "- lib/omabump/feeds.py: bash runs the code it is handed: bash -c {feed.command}"
                   in read(prompt).split("\n"), read(prompt))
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
