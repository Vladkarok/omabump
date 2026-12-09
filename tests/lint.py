"""The lint part of tests/run: every bash script of the checkout parses
(bash -n) and passes shellcheck, with the checkout's .shellcheckrc. CI's
lint job runs the same shellcheck, pinned, on the same list
(tests/run --bash-files).
"""

import concurrent.futures
import os
import shutil
import subprocess

from tap import ROOT, Checks

# A tracked file is bash when its first line names bash or sh, or says
# shellcheck's shell=bash (a file another one sources).
BASH_FIRST_LINES = (b"#!/bin/bash", b"#!/usr/bin/env bash", b"#!/bin/sh", b"# shellcheck shell=bash")


def bash_files(root=ROOT):
    """The checkout's bash scripts, as paths relative to it."""
    # safe.directory: CI's container runs as root on a checkout its runner
    # user owns.
    listed = subprocess.run(["git", "-c", f"safe.directory={root}", "-C", root, "ls-files", "-z"],
                            stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
    found = []
    for name in listed.decode().split("\0"):
        path = os.path.join(root, name)
        if not name or os.path.islink(path) or not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            first = f.readline()
        if first.startswith(BASH_FIRST_LINES):
            found.append(name)
    return found


def run(argv):
    r = subprocess.run(argv, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")
    return r.returncode, (r.stdout + r.stderr).strip()


class Lint(Checks):
    def test_bash(self):
        files = bash_files()
        self.check("the checkout has bash scripts to lint", files)
        for f in files:
            rc, out = run(["bash", "-n", f])
            self.check(f"bash -n {f}", rc == 0, out)
        if not shutil.which("shellcheck"):
            # CI's lint job runs shellcheck in its own container.
            print("SKIP - shellcheck: not installed")
            return
        with concurrent.futures.ThreadPoolExecutor() as pool:
            results = list(pool.map(lambda f: run(["shellcheck", f]), files))
        for f, (rc, out) in zip(files, results):
            self.check(f"shellcheck {f}", rc == 0, out[:600])
