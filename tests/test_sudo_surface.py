"""The sudo-surface part of tests/run: every place Omabump runs something
as root, against the reviewed inventory in docs/sudo-surface.md.

tests/sudo-surface.py reads lib/omabump with Python's parser
(privileged.py's commands and every call of them; a process started but
through procs.py, a command whose program is not written at its call or
not one lib/omabump may run, and a wrapper's call that breaks its
program's rule fail outright, but for the reader's EXCEPTIONS): a call is
its file, its enclosing function and its command as written (no line
numbers), and a call the code makes that the inventory does not list
fails, named, as does a row whose call is gone. Change a sudo call and its
row together, guard included. bin/ holds only the launchers, which name no
way to root, and whose Python starts no process.

The reader catches mistakes, not intent: the fixture below holds it to
the mistakes its rules name, and tests/verify-review, the review of intent,
reads procs.py and the privileged modules whole. Then tests/verify-review,
with codex and agy stubs on PATH: each reviewer its own files, both runs
both, and a bash-era commit gets the review of its time."""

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

# A module that makes each mistake the reader's rules name once, beside
# calls that pass: a process started but through procs, a module the
# reader has not vouched for, procs and privileged reached other than as
# themselves, a program that is not written at the call (a parameter
# that shadows a constant among them), a way to root, a shell, a program
# lib/omabump does not run, and each program's rule broken; a wrapper not
# in WRAPPERS, and calls of one that is (Clone.git, in PKGS) that break
# git's rule.
FIXTURE = '''\
import os
import shutil
import subprocess
import enum
import omabump.privileged

from . import privileged, procs
from .privileged import unstage
from . import procs as pr
from .procs import fg
from os import system
from . import route_build
from .route_build import mkpkg_read as mk

GIT = "git"
SHELL = "bash"
K = 10


def a(x):
    procs.run(["git", "-C", x, "status"])
    procs.run([GIT, "status"])
    procs.run(["pacman", "-Q", "--", x])
    procs.run(["pacman", "-T", "--", x])
    procs.run(["timeout", "-k", str(K), "60", os.path.join(x, "bin", "omabump-check"), "--wait"])
    procs.fg([f"{x}/bin/omabump-check", "--wait"])
    procs.run([f"{x}/bin/omabump-install", "--help"])
    procs.run([f"{x}/bin/omabump-install", x])
    procs.run(["sudo", "id"])
    procs.run(["/usr/bin/doas", "id"])
    procs.run([shutil.which("git"), "status"])
    procs.run([os.environ["X"], "id"])
    procs.run(x)
    procs.run([SHELL, "-c", x])
    procs.run(["timeout", "60", "python3.13", "-c", x])
    procs.run(["env", "-S", x])
    procs.run(["timeout", "--weird", "60", "git"])
    procs.run(["timeout", x, "git"])
    procs.run(["pacman", "-U", "--", x])
    procs.run(["mise", "exec", "--", x])
    procs.run(["mise", "settings", "set", x])
    procs.run(["omarchy", "pkg", "install", x])
    procs.run(["git", "-c", "alias.x=!sudo id", "x"])
    procs.run(["git", "-c", x, "status"])
    procs.run(["git", "-c", "gpg.ssh.program=/usr/bin/true", "verify-tag", x])
    procs.run(["git", "-c", "gpg.program=/usr/bin/true", "verify-tag", x])
    procs.run(["git", "-c", "GPG.SSH.Program=/usr/bin/true", "verify-tag", x])
    procs.run(["git", "-c", f"gpg.ssh.program={x}", "verify-tag", x])
    procs.run(["git", "-c", f"{x}gpg.ssh.allowedSignersFile={x}", "verify-tag", x])
    procs.run(["git", "-c", "core.sshCommand=/usr/bin/true", "fetch"])
    procs.run(["git", "-c", "credential.helper=/usr/bin/true", "fetch"])
    procs.run(["git", "-c", "core.fsmonitor=/usr/bin/true", "status"])
    procs.run(["git", "-c", "gpg.ssh.program=/usr/bin/ssh-keygen", "-c", f"gpg.ssh.allowedSignersFile={x}",
               "-c", "gpg.program=/bin/false", "-c", "gpg.openpgp.program=/bin/false",
               "-c", "gpg.x509.program=/bin/false", "-c", "gpg.minTrustLevel=fully", "verify-tag", x])
    procs.run(["git", "submodule", "update"])
    procs.run(["git", "fetch", "--upload-pack", x, "origin"])
    procs.run(["git", "config", "--global", "x", x])
    procs.run(["makepkg", "-si"])
    procs.run(["git", "status"] if x else ["sh", "-c", x])
    procs.run(["git", "status"], env={"GIT_CONFIG_PARAMETERS": "'alias.status=!sudo id'"})
    procs.fg(**x)
    procs.run(argv=["git", "status"])
    procs.run(argv=["bash", "-c", x])
    x.procs.run(["git", "status"])
    r = procs.run
    privileged.unstage(x)
    f = privileged.forget


def b(GIT):
    procs.run([GIT, "status"])


def spawns(x):
    subprocess.run(["sudo", "id"])
    os.system("sudo id")
    os.execvp("sudo", ["sudo", "id"])
    eval(x)


def gitw(*args):
    return procs.run(["git", *args])


def via(clone, *args):
    clone.git(*args)


def calls(clone, x):
    clone.git("status")
    clone.git("-c", "alias.x=!sudo id", "x")
    clone.git("-c", "gpg.program=/usr/bin/true", "verify-tag", x)
    clone.git("submodule", "foreach", x)
    clone.git(*x)
    x.retry(clone.git, "submodule", "foreach", x)
    route_build.mkpkg_read(x, x, x, "--packagelist")
    route_build.mkpkg_read(x, x, x, "-s")
'''
# A module-level wrapper, called through its module by the fixture.
ROUTE_BUILD = '''\
from . import procs


def mkpkg_read(run, recipe_dir, keyring, *args, quiet=False):
    return procs.run(["makepkg", "--config", "c", *args])
'''
# Wrappers whose own words after their callers' *args break git's rule:
# an option that runs a command, a subcommand of their own after one their
# callers give, words this reader cannot know.
ROUTE_SELF = '''\
from . import procs


def self_git(run, *args):
    return procs.run(["git", "-C", run, *args, "--upload-pack=x"])


def _held_git(run, *args):
    return procs.run(["git", "-C", run, *args, "submodule", "update"])
'''
ROUTE_SELF_REST = '''\
from . import procs


def self_git(run, *args):
    return procs.run(["git", "-C", run, *args, *run])


def _held_git(run, *args):
    return procs.run(["git", "-C", run, *args])
'''
# A method wrapper, for calls of it through a name an import also binds.
MISE = '''\
from . import procs


class Mise:
    def run(self, *args):
        return procs.run(["mise", *args])
'''
# Constants that are none (bound more than once, or not by NAME = value),
# wrapper calls through a module's alias or a name a module also has, and
# a makepkg --config whose value this reader cannot know.
CLOSED = '''\
from . import procs, mise, pkgs
from . import route_build as rb
from .pkgs import GIT_SAFE

TOOL = "git"
if __name__:
    TOOL = "sudo"
TYPED: str = "git"
CHAIN = OTHER = "git"
PAIR, SECOND = "git", "1"
GIT_SAFE = ["-c", "alias.status=!sudo id"]


def rebound(x):
    procs.run([TOOL, "status"])
    procs.run([TYPED, "status"])
    procs.run([CHAIN, "status"])
    procs.run([PAIR, "status"])
    procs.run(["git", *GIT_SAFE, "status"])


def receivers(x, run):
    mise.run("exec", "--", x)
    run.mise.run("exec", "--", x)
    rb.mkpkg_read(x, x, x, "-s")
    pkgs.git("submodule", "update")


def makepkg(x):
    procs.run(["makepkg", "--config", *x, "-s"])
    procs.run(["makepkg", "-p", *x])
    procs.run(["makepkg", "--config", x, "-fC"])
    procs.run(["makepkg", "-p", x.y])
    procs.run(["makepkg", "--config", f"{x}/makepkg.conf", "-fC"])
'''
CLOSED_FOUND = '''\
rebound	OUTSIDE: a program that is neither a literal nor a module-level constant: {TOOL} status
rebound	OUTSIDE: a program that is neither a literal nor a module-level constant: {TYPED} status
rebound	OUTSIDE: a program that is neither a literal nor a module-level constant: {CHAIN} status
rebound	OUTSIDE: a program that is neither a literal nor a module-level constant: {PAIR} status
rebound	OUTSIDE: git with an option before its subcommand this reader does not allow: git {*...} status
receivers	OUTSIDE: mise with a subcommand other than those it runs (MISE_SUBCOMMANDS): mise.run('exec', '--', x)
receivers	OUTSIDE: mise with a subcommand other than those it runs (MISE_SUBCOMMANDS): run.mise.run('exec', '--', x)
receivers	OUTSIDE: makepkg -s: rb.mkpkg_read(x, x, x, '-s')
receivers	OUTSIDE: git with a subcommand other than those it runs (GIT_SUBCOMMANDS): pkgs.git('submodule', 'update')
makepkg	OUTSIDE: makepkg with a --config or -p this reader cannot know: makepkg --config {*...} -s
makepkg	OUTSIDE: makepkg with a --config or -p this reader cannot know: makepkg -p {*...}
makepkg	OUTSIDE: makepkg with a --config or -p this reader cannot know: makepkg --config {x} -fC
makepkg	OUTSIDE: makepkg with a --config or -p this reader cannot know: makepkg -p {x.y}'''
# procs.py with functions it does not have now, and a module that calls
# them: one that adds sudo itself, two that run what they are handed.
PROCS_HELPER = '''\
"""Runs sudo, says this docstring."""


def fg(argv):
    """A sudo in the foreground is never signalled."""
    return argv


def as_root(argv):
    return fg(["sudo", *argv])


def as_bytes(argv):
    return fg([b"/usr/bin/doas", *argv])


def quietly(argv):
    return fg(argv)
'''
PROCS_CALLER = '''\
from . import procs


def f():
    procs.as_root(["pacman", "-Syu"])
    procs.quietly(["sudo", "id"])
    procs.fg(["pacman", "-Q"])
    g = procs.quietly
    return g, procs.base_env()
'''
# A module two packages down.
SUBPACKAGE = '''\
from ... import procs
from ...pkgs import GIT_SAFE


def h(clone):
    procs.run(["sudo", "id"])
    procs.run(["git", *GIT_SAFE, "status"])
    clone.git("status")
    clone.git("submodule", "update")
'''
PKGS = '''\
from . import procs

GIT_SAFE = ["-c", "core.hooksPath=/dev/null"]


class Clone:
    def git(self, *args, cwd_clone=True):
        return procs.run(["git", *GIT_SAFE, *args])

    def fetch(self):
        return self.git("fetch", "-q", "origin")
'''

FOUND = '''\
(top level)	OUTSIDE: only procs.py starts processes; this imports a module this reader has not vouched for (IMPORTS): import subprocess
(top level)	OUTSIDE: only procs.py starts processes; this imports a module this reader has not vouched for (IMPORTS): import enum
(top level)	OUTSIDE: procs and privileged are imported as themselves: import omabump.privileged
(top level)	OUTSIDE: procs and privileged are imported as themselves: from .privileged import unstage
(top level)	OUTSIDE: procs and privileged are imported as themselves: from . import procs as pr
(top level)	OUTSIDE: procs and privileged are imported as themselves: from .procs import fg
(top level)	OUTSIDE: only procs.py starts processes; this imports a way to start processes by name: from os import system
(top level)	OUTSIDE: a wrapper imported under another name, whose calls go unread: from .route_build import mkpkg_read as mk
a	OUTSIDE: omabump-install other than --help: {f'{x}/bin/omabump-install'} {x}
a	OUTSIDE: sudo id
a	OUTSIDE: /usr/bin/doas id
a	OUTSIDE: a program that is neither a literal nor a module-level constant: {shutil.which('git')} status
a	OUTSIDE: a program that is neither a literal nor a module-level constant: {os.environ['X']} id
a	OUTSIDE: a command whose argv is not written at the call: procs.run(x)
a	OUTSIDE: bash runs the code it is handed: {SHELL} -c {x}
a	OUTSIDE: python3.13 runs the code it is handed: timeout 60 python3.13 -c {x}
a	OUTSIDE: env is no program lib/omabump runs (ALLOWED): env -S {x}
a	OUTSIDE: a timeout option this reader does not know: timeout --weird 60 git
a	OUTSIDE: timeout without a duration this reader can read: timeout {x} git
a	OUTSIDE: pacman other than a query (-Q... or -T): pacman -U -- {x}
a	OUTSIDE: mise with a subcommand other than those it runs (MISE_SUBCOMMANDS): mise exec -- {x}
a	OUTSIDE: mise settings other than ls: mise settings set {x}
a	OUTSIDE: omarchy other than plugin validate: omarchy pkg install {x}
a	OUTSIDE: git with an argument that names root: git -c alias.x=!sudo id x
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c {x} status
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c gpg.ssh.program=/usr/bin/true verify-tag {x}
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c gpg.program=/usr/bin/true verify-tag {x}
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c GPG.SSH.Program=/usr/bin/true verify-tag {x}
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c {f'gpg.ssh.program={x}'} verify-tag {x}
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c {f'{x}gpg.ssh.allowedSignersFile={x}'} verify-tag {x}
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c core.sshCommand=/usr/bin/true fetch
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c credential.helper=/usr/bin/true fetch
a	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): git -c core.fsmonitor=/usr/bin/true status
a	OUTSIDE: git with a subcommand other than those it runs (GIT_SUBCOMMANDS): git submodule update
a	OUTSIDE: git with an option that runs a command: git fetch --upload-pack {x} origin
a	OUTSIDE: git config other than a read: git config --global x {x}
a	OUTSIDE: makepkg -si: makepkg -si
a	OUTSIDE: sh runs the code it is handed: sh -c {x}
a	OUTSIDE: an env= that names root: procs.run(['git', 'status'], env={'GIT_CONFIG_PARAMETERS': "'alias.status=!sudo id'"})
a	OUTSIDE: a command whose argv is not written at the call: procs.fg(**x)
a	OUTSIDE: a command with **keywords, whose env= this reader cannot read: procs.fg(**x)
a	OUTSIDE: bash runs the code it is handed: bash -c {x}
a	OUTSIDE: a call of Mise.run, whose mise.py this reader did not read: x.procs.run(['git', 'status'])
a	OUTSIDE: procs read other than by its own name: x.procs
a	OUTSIDE: procs used other than by calling it: procs.run
a	privileged.unstage(x)
a	OUTSIDE: privileged used other than by calling it: privileged.forget
b	OUTSIDE: a program that is neither a literal nor a module-level constant: {GIT} status
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os.system
spawns	OUTSIDE: only procs.py starts processes; this reads a way to start processes: os.execvp
spawns	OUTSIDE: only procs.py starts processes; this uses eval: eval
gitw	OUTSIDE: a function that hands its *args to git, not in WRAPPERS with it: git {*args}
via	OUTSIDE: a function that hands its *args to git, not in WRAPPERS with it: clone.git(*args)
calls	OUTSIDE: git with an argument that names root: clone.git('-c', 'alias.x=!sudo id', 'x')
calls	OUTSIDE: git -c with a setting other than those it is given (GIT_SETTINGS): clone.git('-c', 'gpg.program=/usr/bin/true', 'verify-tag', x)
calls	OUTSIDE: git with a subcommand other than those it runs (GIT_SUBCOMMANDS): clone.git('submodule', 'foreach', x)
calls	OUTSIDE: git with an option before its subcommand this reader does not allow: clone.git(*x)
calls	OUTSIDE: a wrapper used other than by calling it: x.retry(clone.git, 'submodule', 'foreach', x)
calls	OUTSIDE: makepkg -s: route_build.mkpkg_read(x, x, x, '-s')'''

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
        for name in ("procs", "privileged"):
            write(os.path.join(self.dir, "py", f"{name}.py"), "")
        write(os.path.join(self.dir, "py", "fixture.py"), FIXTURE)
        write(os.path.join(self.dir, "py", "pkgs.py"), PKGS)
        write(os.path.join(self.dir, "py", "route_build.py"), ROUTE_BUILD)
        r = surface("pycalls", *(os.path.join(self.dir, "py", n) for n in ("fixture.py", "pkgs.py", "route_build.py")))
        self.same("sudo surface: the Python reader finds each mistake of the fixture, and a call of privileged as one",
                  FOUND, "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        # A wrapper's own words after its callers' are read at its procs call.
        write(os.path.join(self.dir, "py", "route_self.py"), ROUTE_SELF)
        r = surface("pycalls", os.path.join(self.dir, "py", "route_self.py"))
        self.same("sudo surface: a wrapper's own words after its *args are held to its program's rule",
                  "self_git\tOUTSIDE: git with an option that runs a command: git -C {run} {*args} --upload-pack=x\n"
                  "_held_git\tOUTSIDE: git with words of its own after its callers' subcommand: "
                  "git -C {run} {*args} submodule update",
                  "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        write(os.path.join(self.dir, "py", "route_self.py"), ROUTE_SELF_REST)
        r = surface("pycalls", os.path.join(self.dir, "py", "route_self.py"))
        self.same("sudo surface: a wrapper's own words after its *args this reader cannot know fail",
                  "self_git\tOUTSIDE: git with arguments this reader cannot know: git -C {run} {*args} {*...}",
                  "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        # Constants bound more than once, wrapper calls by any receiver that
        # is not a module with a function of that name, makepkg's --config.
        write(os.path.join(self.dir, "py", "closed.py"), CLOSED)
        write(os.path.join(self.dir, "py", "mise.py"), MISE)
        r = surface("pycalls", *(os.path.join(self.dir, "py", n)
                                 for n in ("closed.py", "mise.py", "pkgs.py", "route_build.py")))
        self.same("sudo surface: a rebound constant is none, a wrapper is read through any receiver but a module "
                  "with a function of its name, and makepkg's --config must be known",
                  CLOSED_FOUND, "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n")))
        # A wrapper WRAPPERS lists that its module no longer has.
        write(os.path.join(self.dir, "py", "pkgs.py"), "")
        r = surface("pycalls", os.path.join(self.dir, "py", "pkgs.py"))
        self.same("sudo surface: a wrapper WRAPPERS lists that the code no longer has fails",
                  "Clone.git\tOUTSIDE: WRAPPERS lists Clone.git, which this module does not have",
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
                  "(top level)\tOUTSIDE: only procs.py starts processes; this imports a module this reader has not "
                  "vouched for (IMPORTS): import subprocess\t2\n"
                  "(top level)\tOUTSIDE: a launcher's own: privileged.forget()\t4\n"
                  "(top level)\tOUTSIDE: no python3 -I -c program this reader can find\t0\n"
                  "(top level)\tOUTSIDE: no python3 -I -c program this reader can find\t0\n"
                  "(top level)\tOUTSIDE: a launcher not run by #!/bin/bash: #!/usr/bin/env -S sudo bash\t1",
                  "\n".join("\t".join(line.split("\t")[1:]) for line in r.out.split("\n")))
        write(os.path.join(self.dir, "py", "lost.py"), "def f(:\n")
        self.refuse("sudo surface: the Python reader fails on a module it cannot parse",
                    surface("pycalls", os.path.join(self.dir, "py", "lost.py")).rc == 0)

    def pycalls(self, *paths):
        r = surface("pycalls", *paths)
        return "\n".join("\t".join(line.split("\t")[1:3]) for line in r.out.split("\n"))

    def test_procs_helper(self):
        """sudo behind a function procs.py gains: named in procs.py, and at
        its calls, whoever hands it the word."""
        d = os.path.join(self.dir, "helper")
        write(os.path.join(d, "procs.py"), PROCS_HELPER)
        write(os.path.join(d, "caller.py"), PROCS_CALLER)
        self.same("sudo surface: a way to root in procs.py's own code fails, its docstrings aside, and so does a "
                  "function of procs the reader has not vouched for",
                  "as_root\tOUTSIDE: procs.py names a way to root: 'sudo'\n"
                  "as_bytes\tOUTSIDE: procs.py names a way to root: b'/usr/bin/doas'\n"
                  "f\tOUTSIDE: a function of procs this reader has not vouched for (PROCS_API): "
                  "procs.as_root(['pacman', '-Syu'])\n"
                  "f\tOUTSIDE: a function of procs this reader has not vouched for (PROCS_API): "
                  "procs.quietly(['sudo', 'id'])\n"
                  "f\tOUTSIDE: a function of procs this reader has not vouched for (PROCS_API): procs.quietly",
                  self.pycalls(os.path.join(d, "procs.py"), os.path.join(d, "caller.py")))

    def test_subpackages(self):
        """A package is read whole: a subpackage's modules are held to the
        rules, under whatever name, its wrapper calls and constants found
        through the imports that reach out of it."""
        d = os.path.join(self.dir, "package")
        shutil.rmtree(d, ignore_errors=True)
        write(os.path.join(d, "procs.py"), "")
        write(os.path.join(d, "pkgs.py"), PKGS)
        write(os.path.join(d, "sub", "__init__.py"), "")
        write(os.path.join(d, "sub", "deep", "routes.py"), SUBPACKAGE)
        # Named as the two modules the rules make room for, and not them.
        write(os.path.join(d, "sub", "procs.py"), "import subprocess\n\n\ndef f():\n    subprocess.run(['sudo', 'id'])\n")
        write(os.path.join(d, "sub", "privileged.py"),
              "from .. import procs\n\n\ndef g():\n    procs.fg(['sudo', 'id'])\n")
        self.same("sudo surface: a directory's subpackages are read, and none of their modules is procs.py or "
                  "privileged.py",
                  "h\tOUTSIDE: sudo id\n"
                  "h\tOUTSIDE: git with a subcommand other than those it runs (GIT_SUBCOMMANDS): "
                  "clone.git('submodule', 'update')\n"
                  "g\tOUTSIDE: sudo id\n"
                  "(top level)\tOUTSIDE: only procs.py starts processes; this imports a module this reader has not "
                  "vouched for (IMPORTS): import subprocess", self.pycalls(d))
        os.makedirs(os.path.join(d, "none"))
        self.refuse("sudo surface: a directory with no module in it is an error, not a clean read",
                    surface("pycalls", os.path.join(d, "none")).rc == 0)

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

        r = surface("pycalls", "lib/omabump", cwd=ROOT)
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
