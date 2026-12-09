"""unittest as TAP, for the Python parts of tests/run.

    python3 -I tests/tap.py <test file>...

Runs the TestCases of each file and prints one TAP line per test, or per
subtest for a test that has them, then the plan, last. A failure's reason
follows its line as "#   " lines. Exits 1 when any test failed.

Checks is the TestCase the parts write their tests with: same, check and
refuse are named assertions that never stop the test, so a scenario runs
to its end and every check of it is one line, as in a bash part.
"""

import importlib.util
import os
import signal
import subprocess
import sys
import time
import traceback
import unittest

# The checkout, for every part.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scratch():
    """The part's scratch directory, which tests/run makes and removes."""
    path = os.environ.get("OMABUMP_TEST_SCRATCH")
    if not path or not os.path.isdir(path):
        raise RuntimeError("OMABUMP_TEST_SCRATCH names no directory: run the part through tests/run")
    return path


class Ran:
    """A finished command: its exit status, and its output as a shell's
    $(...) holds it, trailing line breaks dropped."""

    def __init__(self, rc, out, err):
        self.rc, self.out, self.err = rc, out, err


def run(argv, *, env=None, cwd=None, timeout=60, merge=True, input=None):
    """argv run to its end, with nothing on stdin unless input says, its
    stderr merged into out unless merge is false (then in err)."""
    full = dict(os.environ, **(env or {}))
    r = subprocess.run(argv, env=full, cwd=cwd, timeout=timeout, input=input,
                       stdin=None if input is not None else subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                       text=True, errors="replace")
    return Ran(r.returncode, r.stdout.rstrip("\n"), (r.stderr or "").rstrip("\n"))


def processes(group=None, session=None):
    """The pids of the live processes (zombies are not) in that process
    group or session."""
    found = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", encoding="utf-8") as f:
                # After the name: state, ppid, pgrp, session.
                state, _, pgrp, sid = f.read().rsplit(")", 1)[1].split()[:4]
        except (OSError, ValueError):
            continue
        if state != "Z" and (group is None or int(pgrp) == group) and (session is None or int(sid) == session):
            found.append(int(entry))
    return found


def wait_for(ok, timeout=20):
    """Whether ok() came true within timeout seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if ok():
            return True
        time.sleep(0.05)
    return ok()


def stop_midway(argv, ready, *, env=None, cwd=None, sig=signal.SIGTERM, timeout=30):
    """argv started in a session of its own and sent sig once ready() holds:
    its exit status (a string when it never got that far), and the pids
    left of its process group when it had ended. Those are killed on the
    way out, whatever the test makes of them."""
    proc = subprocess.Popen(argv, env=dict(os.environ, **(env or {})), cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        if not wait_for(lambda: proc.poll() is not None or ready(), timeout):
            return "never got ready", []
        if proc.poll() is not None:
            return f"ended before it was stopped, exit {proc.returncode}", []
        proc.send_signal(sig)
        try:
            rc = proc.wait(timeout)
        except subprocess.TimeoutExpired:
            return f"still running {timeout} s after the signal", []
        return rc, processes(group=proc.pid)
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


class Checks(unittest.TestCase):
    """Named checks, each a subtest: a failing one is a line of its own and
    the test goes on."""

    maxDiff = None

    def same(self, name, want, got):
        with self.subTest(name):
            if got != want:
                self.fail(f"expected {want!r}, got {got!r}")

    def check(self, name, ok, why=""):
        with self.subTest(name):
            if not ok:
                self.fail(why or "not so")

    def refuse(self, name, bad, why=""):
        """The opposite of check: bad must be false."""
        self.check(name, not bad, why or "expected not")


class Tap(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.n = 0
        self.with_subtests = set()

    def line(self, name, ok, why=""):
        self.n += 1
        print(f"{'ok' if ok else 'not ok'} {self.n} - {name}")
        for text in why.rstrip("\n").split("\n") if why else []:
            print(f"#   {text}")
        sys.stdout.flush()

    @staticmethod
    def why(err):
        kind, value, tb = err
        if issubclass(kind, AssertionError):
            return str(value)
        return "".join(traceback.format_exception(kind, value, tb))[-2000:]

    @staticmethod
    def name(test):
        return test.id().removeprefix("__main__.")

    def label(self, subtest):
        """A subtest's line names it by its message, and its test then has
        no line of its own."""
        self.with_subtests.add(subtest.test_case.id())
        msg = subtest._message
        return msg if isinstance(msg, str) else self.name(subtest)

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        self.line(self.label(subtest), err is None, self.why(err) if err else "")

    def addSuccess(self, test):
        super().addSuccess(test)
        if test.id() not in self.with_subtests:
            self.line(self.name(test), True)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.line(self.name(test), False, self.why(err))

    def addError(self, test, err):
        super().addError(test, err)
        self.line(self.name(test), False, self.why(err))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.n += 1
        name = self.label(test) if hasattr(test, "test_case") else self.name(test)
        print(f"ok {self.n} - {name} # SKIP {reason}", flush=True)


def load(path):
    """The module of a test file, its directory importable."""
    here = os.path.dirname(os.path.abspath(path))
    if here not in sys.path:
        sys.path.insert(0, here)
    name = os.path.splitext(os.path.basename(path))[0]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run_suite(suite):
    """The suite as TAP, its plan last (a test's subtests are only known as
    it runs): 0 when every test passed, else 1. tests/py/run's too."""
    result = Tap()
    suite.run(result)
    print(f"1..{result.n}", flush=True)
    return 0 if result.wasSuccessful() else 1


def main(paths):
    if not paths:
        print("usage: tap.py <test file>...", file=sys.stderr)
        return 2
    return run_suite(unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromModule(load(p)) for p in paths))


if __name__ == "__main__":
    # The test files import this module as tap: the one already running.
    sys.modules["tap"] = sys.modules[__name__]
    sys.exit(main(sys.argv[1:]))
