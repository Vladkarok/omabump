"""The runner part of tests/run: tests/run and tests/contract/run themselves,
with parts and cases of their own. A plan that skips, the scratch another
run removes, and TERM in the middle of a part or a contract case: nothing
of the run may go on, and its scratch goes."""

import contextlib
import glob
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from unittest import mock

from tap import ROOT, Checks, processes, scratch, stop_midway

TOP = os.path.join(ROOT, ".tests")


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(module)
    return module


RUN = load("tests_run", os.path.join(ROOT, "tests", "run"))

# A driver that runs a module's main with its globals set first: tests/run
# with parts of the test's own, tests/contract/run with cases of its own.
DRIVER = """\
import importlib.machinery, importlib.util, json, sys
name, path, setting, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4])
loader = importlib.machinery.SourceFileLoader(name, path)
module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
loader.exec_module(module)
for key, value in setting.items():
    setattr(module, key, value)
if name == "tests_run":
    module.PARTS = {k: module.Part(v) for k, v in module.PARTS.items()}
    sys.exit(module.main(args))
sys.argv = [path, *args]
sys.exit(module.main())
"""


def new_dirs(before, pattern):
    return sorted(set(glob.glob(os.path.join(TOP, pattern))) - before)


class Runner(Checks):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="runner.", dir=scratch())

    def part(self, program):
        """A part that is this Python program, through run_part: the tests it
        counted, the failures, and what it printed."""
        count = RUN.Count()
        part_scratch = tempfile.mkdtemp(dir=self.dir)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            RUN.run_part("fake", RUN.Part([sys.executable, "-c", program], timeout=30), count, part_scratch)
        return count.n, count.failed, out.getvalue()

    def test_plans(self):
        self.same("tests/run: a part whose plan skips it all is no failure", (0, 0),
                  self.part("print('SKIP - nothing to run here'); print('1..0 # SKIP')")[:2])
        n, failed, out = self.part("print('1..0')")
        self.same("tests/run: a part that ran nothing and does not say it skipped fails", (1, 1), (n, failed))
        self.check("tests/run: as having run no tests", "fake ran tests" in out, out)
        n, failed, out = self.part("print('ok 1 - a'); print('1..2')")
        self.check("tests/run: a part that reported fewer tests than planned fails",
                   failed == 1 and "fake ran to the end" in out, out)
        n, failed, out = self.part("import sys; print('ok 1 - a'); print('1..1'); sys.exit(3)")
        self.check("tests/run: a part that failed no test but exited non-zero fails",
                   failed == 1 and "fake ended well" in out, out)

    def test_scratch_race(self):
        top = os.path.join(self.dir, "top")
        real = tempfile.mkdtemp
        calls = []

        def removed_first(*args, **kw):
            # Another run, ending, removes the empty top in between.
            calls.append(1)
            if len(calls) == 1:
                os.rmdir(top)
            return real(*args, **kw)

        with mock.patch.object(RUN.tempfile, "mkdtemp", removed_first):
            made = RUN.make_scratch(top)
        self.check("tests/run: a scratch directory is made even when its parent goes in between",
                   os.path.isdir(made) and os.path.dirname(made) == top, (made, calls))

    def test_term_in_a_part(self):
        """TERM to tests/run in the middle of a part: the part's group is
        stopped and its scratch goes."""
        pids = os.path.join(self.dir, "part")
        program = ("import os, subprocess, time\n"
                   "child = subprocess.Popen(['sleep', '60'])\n"
                   f"open({pids!r}, 'w').write(f\"{{os.getpid()}} {{child.pid}} {{os.environ['OMABUMP_TEST_SCRATCH']}}\")\n"
                   "time.sleep(60)\n")
        rc, left = stop_midway([sys.executable, "-I", "-c", DRIVER, "tests_run", os.path.join(ROOT, "tests", "run"),
                                json.dumps({"PARTS": {"slow": [sys.executable, "-c", program]}}), json.dumps(["slow"])],
                               lambda: os.path.exists(pids) and len(open(pids).read().split()) == 3)
        self.same("tests/run: TERM ends it as a shell has it", 143, rc)
        part, child, part_scratch = open(pids).read().split()
        self.same("tests/run: TERM stops the part and what it started", [],
                  [p for p in (int(part), int(child)) if p in processes()] + left)
        self.refuse("tests/run: TERM leaves no scratch of the part", os.path.exists(part_scratch))

    def test_term_in_a_contract_case(self):
        """TERM to tests/contract/run while a case's checker hangs in its own
        session: all of that session is stopped and the case's scratch
        goes, as on Ctrl-C."""
        cases = os.path.join(self.dir, "cases")
        os.makedirs(os.path.join(cases, "check", "hang"))
        with open(os.path.join(ROOT, "tests", "contract", "cases", "check", "signal-term", "case.json")) as f:
            spec = json.load(f)
        del spec["run"]["signal"]  # mise hangs, and nobody stops it
        spec["about"] = "a check whose mise never answers"
        with open(os.path.join(cases, "check", "hang", "case.json"), "w") as f:
            json.dump(spec, f)
        before = set(glob.glob(os.path.join(TOP, "contract.*")))
        session = []

        def hanging():
            # The checker (in a session of its own, its pid in run.pid) and
            # the mise stub it waits for.
            for d in new_dirs(before, "contract.*"):
                for pid_file in glob.glob(os.path.join(d, "**", "run.pid"), recursive=True):
                    with open(pid_file) as f:
                        text = f.read().strip()
                    if text and len(processes(session=int(text))) >= 2:
                        session[:] = [int(text)]
                        return True
            return False

        try:
            rc, left = stop_midway([sys.executable, "-I", "-c", DRIVER, "contract_run",
                                    os.path.join(ROOT, "tests", "contract", "run"), json.dumps({"CASES": cases}),
                                    json.dumps([])], hanging)
            self.same("contract/run: TERM ends it as a shell has it", 143, rc)
            self.same("contract/run: TERM stops all of the checker's session", [],
                      processes(session=session[0]) if session else ["no session seen"])
            self.same("contract/run: and its own group", [], left)
            self.same("contract/run: TERM leaves no case scratch", [], new_dirs(before, "contract.*"))
        finally:
            for pid in processes(session=session[0]) if session else []:
                os.kill(pid, 9)
            for d in new_dirs(before, "contract.*"):
                shutil.rmtree(d, ignore_errors=True)
