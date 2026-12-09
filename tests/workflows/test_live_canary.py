"""The live-canary part of tests/run: the reporting half of
.github/scripts/live-canary (which failures are news, the issue body, the
step output, the previous run's state, the pin repair) against results and
a gh of its own, so nothing reaches the network. The checks themselves run
only against the real world, in the workflow."""

import os
import re
import signal
import tempfile

from tap import ROOT, Checks, run, scratch, stop_midway

SCRIPT = os.path.join(ROOT, ".github", "scripts", "live-canary")
RUN_URL = "https://github.com/o/r/actions/runs/7"
# gh: run list prints $LC/runs; run download writes $LC/artifact/failing
# into --dir, or fails when there is none. Every call goes to $LC/gh.log.
GH_STUB = r"""#!/bin/bash
printf '%s\n' "$*" >>"$LC/gh.log"
case "$1 $2" in
  "run list") [[ -f $LC/runs ]] || exit 1; cat "$LC/runs" ;;
  "run download")
    [[ -f $LC/artifact/failing ]] || { echo "no artifact matches" >&2; exit 1; }
    while (( $# )); do [[ $1 == --dir ]] && cp "$LC/artifact/failing" "$2/failing"; shift; done ;;
  *) exit 1 ;;
esac
"""
C40, P40 = "c" * 40, "a" * 40


def fence_of(text):
    """The first line of text that is only backticks, three or more."""
    return next((line for line in text.split("\n") if re.fullmatch(r"`{3,}", line)), None)


def mention_inside(text, fence):
    """The first line naming @vladkarok comes after exactly one fence line."""
    n = 0
    for line in text.split("\n"):
        if line == fence:
            n += 1
        if "@vladkarok" in line:
            return n == 1
    return True


class LiveCanary(Checks):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="live-canary.", dir=scratch())
        self.now = os.path.join(self.dir, "now")
        os.makedirs(self.now)
        os.makedirs(os.path.join(self.dir, "bin"))

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def read(self, name):
        """A file as $(cat FILE 2>/dev/null) holds it."""
        try:
            with open(self.path(name)) as f:
                return f.read().rstrip("\n")
        except FileNotFoundError:
            return ""

    def lc(self, *args, env=None, merge=True):
        return run([SCRIPT, *args], env=env, timeout=60, merge=merge)

    def set(self, check, outcome, *log):
        """That check's result in now/."""
        self.write(os.path.join(self.now, f"{check}.outcome"), outcome + "\n")
        self.write(os.path.join(self.now, f"{check}.log"), "".join(f"{line}\n" for line in log))

    def drop(self, check, *what):
        for ext in what:
            os.remove(os.path.join(self.now, f"{check}.{ext}"))

    def green(self):
        self.set("mise", "success", "mise_row: state update")
        self.set("feeds", "success", "ok a 1.0")
        self.set("build", "success", "Built: crush-bin 1-1")

    def report(self, *previous, pin=None, run_url=True):
        """The report against the previous ids: its exit and body, and the
        state and twice files it wrote, in self.state and self.twice."""
        self.write(self.path("previous"), "".join(f"{p}\n" for p in previous or ("",)))
        for name in ("state", "twice"):
            if os.path.exists(self.path(name)):
                os.remove(self.path(name))
        args = ["report", "--now", self.now, "--previous", self.path("previous"), "--state", self.path("state"),
                "--twice", self.path("twice")]
        args += ["--pin", pin] if pin else []
        args += ["--run-url", RUN_URL] if run_url else []
        r = self.lc(*args)
        self.state, self.twice = self.read("state"), self.read("twice")
        return r

    # --- report ------------------------------------------------------------------

    def test_report(self):
        self.green()
        r = self.report()
        self.same("live-canary: every check passed: no body, exit 0", (0, ""), (r.rc, r.out))
        self.same("live-canary: and nothing failing is remembered", "", self.state)
        self.check("live-canary: the state file is written all the same", os.path.isfile(self.path("state")))

        r = self.report("mise", "feed:a")
        self.same("live-canary: a pass after failures closes: exit 0", 0, r.rc)

        self.set("mise", "failure", "mise: 2026.12.2", "FAIL mise: mise_backend_error: mise ls --backend failed",
                 "FAIL mise: crush is not in mise_safe_json", "END mise")
        r = self.report()
        self.same("live-canary: a check failing for the first time is no news", 4, r.rc)
        self.same("live-canary: its id is remembered, once", "mise", self.state)
        self.check("live-canary: the body says it failed in this run only", "**Failed in this run only**" in r.out, r.out)
        self.refuse("live-canary: and not that it failed twice", "and the scheduled run before it" in r.out, r.out)
        self.check("live-canary: the body names the run", f"[this run]({RUN_URL})" in r.out, r.out)
        self.check("live-canary: the body starts with its marker", r.out.split("\n")[0] == "<!-- live-canary -->", r.out)
        self.check("live-canary: the failing check has a section", "### `mise`" in r.out.split("\n"), r.out)
        self.check("live-canary: with its FAIL lines",
                   "FAIL mise: mise_backend_error: mise ls --backend failed" in r.out.split("\n"), r.out)
        self.refuse("live-canary: a passing check has none", "### `feeds`" in r.out, r.out)

        r = self.report("mise")
        self.same("live-canary: the same check failing in two runs in a row is news", 3, r.rc)
        self.check("live-canary: the body says so",
                   "**Failed in this run and the scheduled run before it:** `mise`." in r.out, r.out)
        r = self.report("build", "feed:a")
        self.same("live-canary: another check failing before is no news", 4, r.rc)

        # Feeds count one by one: another feed failing each week is a
        # network, not a feed that broke.
        self.set("mise", "success")
        self.set("feeds", "failure", "ok a 1.0", "retry b in 30s: could not fetch",
                 'FAIL feed:b: {"type":"json"}: could not fetch https://b (curl exit 22)',
                 'FAIL feed:c: {"type":"regex"}: feed returned no version', "END feeds")
        r = self.report("feed:a")
        self.same("live-canary: feeds failing that did not fail before: no news", 4, r.rc)
        self.same("live-canary: each failing feed is remembered", "feed:b\nfeed:c", self.state)
        r = self.report("feed:c", "feed:x")
        self.same("live-canary: a feed failing twice in a row is news", 3, r.rc)
        self.same("live-canary: --twice holds only the ids that failed twice", "feed:c", self.twice)
        self.check("live-canary: it is named as failing twice",
                   "**Failed in this run and the scheduled run before it:** `feed:c`." in r.out, r.out)
        self.check("live-canary: the other as failing once",
                   "(once is not news, a network error can do that): `feed:b`." in r.out, r.out)
        # Stopped half way (the step's time limit): the feeds it reached, and
        # the check itself.
        self.set("feeds", "failure", "FAIL feed:b: could not fetch", "retry c in 30s: could not fetch")
        r = self.report()
        self.same("live-canary: a check stopped half way counts as failed beside its FAIL lines",
                  (4, "feed:b\nfeeds"), (r.rc, self.state))

        # A check that failed without saying what: the job died before the
        # check ran, or the check stopped half way.
        self.set("feeds", "success")
        self.set("build", "failure", "Running: bin/omabump-install --build crush-bin", "Killed")
        r = self.report()
        self.same("live-canary: a failure with no FAIL line counts as the check's", (4, "build"), (r.rc, self.state))
        self.set("build", "")
        self.drop("build", "log")
        r = self.report("build")
        self.same("live-canary: a job that ended before its check counts as failed, twice is news", (3, "build"),
                  (r.rc, self.state))
        self.check("live-canary: the body says there is no log",
                   "No log: the job ended before the check ran (outcome: none)." in r.out, r.out)
        self.drop("build", "outcome")
        r = self.report()
        self.same("live-canary: no outcome file at all is a failure too", (4, "build"), (r.rc, self.state))

        # A passing check's FAIL lines do not count: the outcome decides.
        self.green()
        self.set("feeds", "success", "FAIL feed:z: printed by a check that passed")
        r = self.report("feed:z")
        self.same("live-canary: FAIL lines of a passing check are not failures", (0, ""), (r.rc, self.state))

        # Ids are read only in their own shape: no line of a log, nor of the
        # state file, gets into the body's id lists or the state as anything
        # else.
        self.set("feeds", "failure", "FAIL feed:a`@someone: x", "FAIL Feed:B: x", "END feeds")
        r = self.report("feed:a`@someone")
        self.same("live-canary: lines with odd ids are not ids: the check's name counts", (4, "feeds"),
                  (r.rc, self.state))
        self.green()

        # The logs are text: a fence or a mention in one stays inside the
        # block.
        self.set("build", "failure", "FAIL build: the run did not reach the staging", "```", "@vladkarok see ````",
                 "END build")
        r = self.report("build")
        fence = fence_of(r.out)
        self.same("live-canary: the log's fence is one longer than its longest run of backticks", "`````", fence)
        self.same("live-canary: and closes the block", 2, r.out.split("\n").count(fence))
        self.check("live-canary: the mention is inside it", mention_inside(r.out, fence), r.out)
        self.green()

        # Logs of any size: the body stays below GitHub's 65536 characters.
        for c in ("mise", "feeds", "build"):
            self.set(c, "failure", *(f"FAIL {c}: line {i} {'0' * 100}" for i in range(1, 3001)), f"END {c}")
        r = self.report("mise", "feeds", "build")
        self.same("live-canary: huge logs, still news", 3, r.rc)
        self.check("live-canary: the body stays under 65536 characters", len(r.out) < 65536, len(r.out))
        self.check("live-canary: each log keeps its FAIL lines' start", "FAIL build: line 1 " in r.out)
        self.check("live-canary: and its end", "FAIL build: line 3000 " in r.out)
        self.green()

        self.same("live-canary: report with a --now that is no directory is a usage error", 2,
                  self.lc("report", "--now", self.path("none")).rc)
        self.same("live-canary: an unknown command is a usage error", 2, self.lc("nonsense").rc)

    # --- output: the log as a step output --------------------------------------------

    def test_output(self):
        self.write(self.path("small.log"), "first\nsecond\n")
        out = self.lc("output", self.path("small.log"), merge=False).out
        delim = out.split("\n")[0].removeprefix("log<<")
        self.check("live-canary output: a random delimiter", re.fullmatch(r"live-canary-[0-9a-f]{32}", delim), delim)
        self.same("live-canary output: a small log whole, between the delimiters",
                  f"log<<{delim}\nfirst\nsecond\n{delim}", out)
        self.write(self.path("big.log"), "".join(f"line {i:04d} {'0' * 40}\n" for i in range(1, 2001)))
        out = self.lc("output", self.path("big.log"), merge=False).out
        self.check("live-canary output: a big one cut to about 30000 bytes", len(out.encode()) + 1 <= 30200,
                   len(out.encode()))
        lines = out.split("\n")
        self.same("live-canary output: from a line start, to its end", "line |line 2000", f"{lines[1][:5]}|{lines[-2][:9]}")
        out = self.lc("output", self.path("missing.log"), merge=False).out
        self.same("live-canary output: no log, an empty output", 2, len(out.split("\n")))

    # --- previous: the last scheduled run's state, through gh -------------------------

    def test_previous(self):
        self.write(self.path("bin/gh"), GH_STUB)
        os.chmod(self.path("bin/gh"), 0o755)
        env = {"LC": self.dir, "PATH": f"{self.path('bin')}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "o/r",
               "GITHUB_RUN_ID": "9"}
        self.write(self.path("runs"), "9\n8\n7\n")
        self.write(self.path("artifact/failing"), "mise\nfeed:b\nnot an id\n")
        r = self.lc("previous", env=env, merge=False)
        self.same("live-canary previous: the ids of the run before this one", (0, "mise\nfeed:b"), (r.rc, r.out))
        calls = self.read("gh.log").split("\n")
        self.check("live-canary previous: asks only scheduled, completed runs of this workflow",
                   "run list --repo o/r --workflow live-canary.yml --event schedule --status completed --limit 10 "
                   "--json databaseId --jq .[].databaseId" in calls, calls)
        self.check("live-canary previous: downloads run 8's state, not this run's",
                   any(c.startswith("run download 8 --repo o/r --name live-canary-state --dir ") for c in calls), calls)
        os.remove(self.path("artifact/failing"))
        r = self.lc("previous", env=env, merge=False)
        self.same("live-canary previous: a run without the state: nothing failed before", (0, ""), (r.rc, r.out))
        self.write(self.path("runs"), "9\n")
        r = self.lc("previous", env=env, merge=False)
        self.same("live-canary previous: no earlier run: nothing failed before", (0, ""), (r.rc, r.out))
        os.remove(self.path("runs"))
        r = self.lc("previous", env=env, merge=False)
        self.same("live-canary previous: gh failing: nothing failed before", (0, ""), (r.rc, r.out))

    def test_previous_stopped(self):
        """TERM while the earlier run's state downloads: the download
        directory goes, as it would have with a shell's EXIT trap."""
        tmp, mark = self.path("tmp"), self.path("downloading")
        os.makedirs(tmp)
        self.write(self.path("bin/gh"), '#!/bin/bash\ncase "$1 $2" in\n  "run list") printf "9\\n8\\n" ;;\n'
                   f'  "run download") echo $$ >"{mark}"; exec sleep 60 ;;\nesac\n')
        os.chmod(self.path("bin/gh"), 0o755)
        env = {"PATH": f"{self.path('bin')}:{os.environ['PATH']}", "GITHUB_REPOSITORY": "o/r", "GITHUB_RUN_ID": "9",
               "TMPDIR": tmp}
        try:
            rc, _ = stop_midway([SCRIPT, "previous"], lambda: os.path.exists(mark), env=env)
        finally:
            # timeout keeps gh in a process group of its own, as bash left it.
            if os.path.exists(mark):
                try:
                    os.kill(int(self.read("downloading")), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass
        self.same("live-canary previous: TERM ends it as a shell has it", 143, rc)
        self.same("live-canary previous: TERM leaves no download directory", [], os.listdir(tmp))

    # --- the checks: their arguments ----------------------------------------------------

    def test_check_arguments(self):
        self.same("live-canary build: a commit that is not 40-hex is a usage error", 2, self.lc("build", "HEAD").rc)
        self.same("live-canary mise: takes no commit", 2, self.lc("mise", "a" * 40).rc)
        self.same("live-canary build: one commit at most", 2, self.lc("build", "a" * 40, "x").rc)

    # --- the pin repair -------------------------------------------------------------------

    def test_report_pin(self):
        # report --pin: build fails twice only at the same pin.
        self.green()
        self.set("build", "failure", "FAIL build: x", "END build")
        self.report(pin=P40, run_url=False)
        self.same("report --pin: a failing build leaves the pin it built in the state", f"build\npin:{P40}", self.state)
        r = self.report("build", f"pin:{P40}", pin=P40, run_url=False)
        self.same("report --pin: build failing twice at the same pin is news", (3, "build"), (r.rc, self.twice))
        r = self.report("build", f"pin:{P40}", pin=C40, run_url=False)
        self.same("report --pin: at a pin that moved since, it failed once", (4, ""), (r.rc, self.twice))
        r = self.report("build", pin=P40, run_url=False)
        self.same("report --pin: a state without the pin (before --pin) counts as another pin", (4, ""),
                  (r.rc, self.twice))
        self.set("feeds", "failure", "FAIL feed:a: x", "END feeds")
        r = self.report("build", "feed:a", f"pin:{P40}", pin=C40, run_url=False)
        self.same("report --pin: other ids repeat as before", (3, "feed:a"), (r.rc, self.twice))
        self.green()
        self.set("mise", "failure", "FAIL mise: x", "END mise")
        self.report(pin=P40, run_url=False)
        self.same("report --pin: no pin in the state while build passes", "mise", self.state)
        self.same("report --pin: takes only a 40-hex commit", 2, self.lc("report", "--now", self.now, "--pin", "HEAD").rc)

    def pin_state(self, event, try_="false"):
        return self.lc("pin-state", "--now", self.now, "--twice", self.path("twice"), "--event", event, "--try", try_)

    def test_pin_state(self):
        self.green()
        self.set("build", "failure", "FAIL build: the run did not reach the staging", "END build")
        self.report("build")
        r = self.pin_state("schedule")
        self.same("pin-state: build failing in two scheduled runs in a row: broken", (0, "broken"), (r.rc, r.out))
        r = self.pin_state("workflow_dispatch")
        self.same("pin-state: a manual run never says broken", (0, ""), (r.rc, r.out))
        self.report()
        r = self.pin_state("schedule")
        self.same("pin-state: build failing once: nothing to do yet", (0, ""), (r.rc, r.out))
        self.set("feeds", "failure", "FAIL feed:a: x", "END feeds")
        self.report("feed:a")
        r = self.pin_state("schedule")
        self.same("pin-state: another check failing twice is not the pin's business", (0, ""), (r.rc, r.out))
        self.green()
        self.set("mise", "failure", "FAIL mise: x", "END mise")
        self.report("mise")
        r = self.pin_state("schedule")
        self.same("pin-state: build passing in a scheduled run: works", (0, "works"), (r.rc, r.out))
        r = self.pin_state("workflow_dispatch")
        self.same("pin-state: a manual run that passes closes nothing", (0, ""), (r.rc, r.out))
        r = self.pin_state("workflow_dispatch", "true")
        self.same("pin-state: a manual run asking for a candidate: try", (0, "try"), (r.rc, r.out))
        r = self.pin_state("schedule", "true")
        self.same("pin-state: --try counts only on a manual run", (0, "works"), (r.rc, r.out))
        self.set("build", "")
        self.drop("build", "log")
        self.report()
        r = self.pin_state("schedule")
        self.same("pin-state: a build job that never ran is no pass", (0, ""), (r.rc, r.out))

    def test_pin_action(self):
        def action(*args):
            return self.lc("pin-action", *args).out

        self.same("pin-action: broken, a candidate that builds: pr", "pr", action("broken", "success", C40, "success"))
        self.same("pin-action: try, a candidate that builds: pr", "pr", action("try", "success", C40, "success"))
        self.same("pin-action: a candidate that fails: candidate-failed", "candidate-failed",
                  action("broken", "success", C40, "failure"))
        self.same("pin-action: a candidate build that never ran: candidate-failed", "candidate-failed",
                  action("broken", "success", C40, ""))
        self.same("pin-action: no candidate old enough: no-candidate", "no-candidate", action("broken", "success", "", ""))
        self.same("pin-action: the candidate job failed: pick-failed", "pick-failed", action("broken", "failure", "", ""))
        self.same("pin-action: a candidate that is not 40-hex: pick-failed", "pick-failed",
                  action("broken", "success", "abc; rm -rf /", "success"))
        self.same("pin-action: works: close", "close", action("works", "skipped", "", ""))
        self.same("pin-action: nothing to do: none", "none", action("", "skipped", "", ""))
        self.same("pin-action: wants four arguments", 2, self.lc("pin-action", "broken", "success").rc)

    def test_pin_note(self):
        r = self.lc("pin-note", "candidate-failed", "--commit", C40, "--date", "2026-12-03T17:59:15Z", "--run-url", RUN_URL)
        self.same("pin-note: a failed candidate, linked, in one line",
                  (0, f"**Pin repair:** the candidate, omarchy-pkgs [`ccccccc`](https://github.com/omacom/omarchy-pkgs/"
                      f"commit/{C40}) (2026-12-03T17:59:15Z), was built too and failed as well, so there is no pull "
                      f"request ([the run]({RUN_URL}))."), (r.rc, r.out))
        self.same("pin-note: a failed candidate needs its date", 2, self.lc("pin-note", "candidate-failed", "--commit", C40).rc)
        r = self.lc("pin-note", "no-candidate")
        self.check("pin-note: no candidate yet", "is old enough to try yet" in r.out, r.out)
        r = self.lc("pin-note", "pick-failed", "--run-url", RUN_URL)
        self.check("pin-note: the pick failed", "no candidate could be picked, so there is no pull request ([the run]"
                   in r.out, r.out)
        self.same("pin-note: no note for a pull request", 2, self.lc("pin-note", "pr").rc)

    def body(self, *args):
        return self.lc("pin-body", "--pin", P40, "--commit", C40, "--date", "2026-12-03T17:59:15Z", "--old",
                       self.path("old"), "--new", self.path("new"), "--run-url", RUN_URL, *args)

    def test_pin_body(self):
        # pin-body: the two builds and the report.
        self.write(self.path("old/build.outcome"), "failure\n")
        self.write(self.path("old/build.log"), "Pin: aaaa\nFAIL build: the run did not reach the staging of a built "
                   "crush-bin package\n```\n@vladkarok look\nEND build\n")
        self.write(self.path("new/build.outcome"), "success\n")
        self.write(self.path("new/build.log"), "Pin: cccc\nBuilt: crush-bin 0.105.0-1 (103M)\nEND build\n")
        report = self.path("report.md")
        self.write(report, "<!-- pin-watch -->\nreport line\n````diff\n+x\n````\n")
        r = self.body("--state", "broken", "--report", report)
        lines = r.out.split("\n")
        self.same("pin-body: made", 0, r.rc)
        self.same("pin-body: starts with the marker the close step looks for", "<!-- pin-repair:broken -->", lines[0])
        self.check("pin-body: says why", "failed in two scheduled runs in a row" in r.out, r.out)
        self.check("pin-body: from the old pin",
                   f"- From [`aaaaaaa`](https://github.com/omacom/omarchy-pkgs/commit/{P40})" in r.out, r.out)
        self.check("pin-body: to the candidate, with its date",
                   f"- To [`ccccccc`](https://github.com/omacom/omarchy-pkgs/commit/{C40}) (2026-12-03T17:59:15Z)"
                   in r.out, r.out)
        self.check("pin-body: the old pin's failure",
                   "FAIL build: the run did not reach the staging of a built crush-bin package" in lines, r.out)
        self.check("pin-body: the candidate's build", "Built: crush-bin 0.105.0-1 (103M)" in lines, r.out)
        self.check("pin-body: the report", "report line" in lines, r.out)
        heads = [lines.index(h) if h in lines else -1 for h in
                 ("### Build at the old pin", "### Build at the candidate", "### Changes between the pins")]
        self.check("pin-body: the sections in order", -1 < heads[0] < heads[1] < heads[2], heads)
        fence = fence_of(r.out)
        self.same("pin-body: a log's fence outlasts its backticks", "````", fence)
        self.check("pin-body: the mention stays inside the block", mention_inside(r.out, fence), r.out)
        self.check("pin-body: says how to run CI", "close and reopen it to run CI" in r.out, r.out)
        r = self.body("--state", "try", "--report", report)
        self.same("pin-body: a run a person asked for has its own marker", "<!-- pin-repair:try -->", r.out.split("\n")[0])
        self.write(self.path("empty.md"), "")
        r = self.body("--state", "broken", "--report", self.path("empty.md"))
        self.check("pin-body: an empty report: nothing worth a look", "Nothing Build now runs changed" in r.out, r.out)
        r = self.body("--state", "broken", "--report", self.path("missing.md"))
        self.check("pin-body: no report: how to make it", f"run `.github/scripts/pin-watch --to {C40}`" in r.out, r.out)
        self.same("pin-body: only for broken or try", 2, self.body("--state", "works", "--report", report).rc)
        r = self.lc("pin-body", "--pin", P40, "--commit", C40, "--date", "2026-12-03", "--old", self.path("old"),
                    "--new", self.path("new"), "--state", "broken", "--report", report)
        self.same("pin-body: a date not as pins.json holds it is refused", 2, r.rc)

        # Big logs and a big report: the body stays below 65536 characters,
        # the report cut at a line, its open block closed, and a line saying
        # so.
        zeros = "0" * 100
        self.write(self.path("old/build.log"), "".join(f"FAIL build: line {i} {zeros}\n" for i in range(1, 3001))
                   + "END build\n")
        self.write(self.path("new/build.log"), "".join(f"line {i} {zeros}\n" for i in range(1, 3001)) + "END build\n")
        self.write(report, "<!-- pin-watch -->\n### Code Build now runs\n\n````diff\n"
                   + "".join(f"+é line {i} {zeros}\n" for i in range(1, 3001)) + "````\n")
        r = self.body("--state", "broken", "--report", report)
        self.check("pin-body: huge logs and report stay under 65536 characters", len(r.out.encode()) + 1 < 65536,
                   len(r.out.encode()))
        self.same("pin-body: the report's open block is closed", "````", r.out.split("\n")[-3])
        self.check("pin-body: and the cut is said", f"(Cut here to fit the pull request: run `.github/scripts/pin-watch "
                   f"--to {C40}` for all of it.)" in r.out, r.out[-500:])
        self.check("pin-body: the old log keeps its first FAIL line", "FAIL build: line 1 " in r.out)

    def test_bump(self):
        # bump: commit and date, nothing else.
        pins = self.path("pins.json")
        self.write(pins, f'{{\n  "omarchyPkgs": {{\n    "commit": "{P40}",\n    "date": "2026-11-27T09:51:01Z",\n'
                   '    "ref": "refs/heads/master"\n  }\n}\n')
        self.lc("bump", pins, C40, "2026-12-03T17:59:15Z")
        self.same("bump: pins.json at the candidate, its date, the ref kept, in the file's own layout",
                  f'{{\n  "omarchyPkgs": {{\n    "commit": "{C40}",\n    "date": "2026-12-03T17:59:15Z",\n'
                  '    "ref": "refs/heads/master"\n  }\n}', self.read("pins.json"))
        self.same("bump: a commit that is not 40-hex is refused", 2, self.lc("bump", pins, "HEAD", "2026-12-03T17:59:15Z").rc)
        self.same("bump: and a date not as pins.json holds it", 2, self.lc("bump", pins, C40, '2026-12-03"').rc)
        self.check("bump: a refused bump leaves the file alone", f'"commit": "{C40}"' in self.read("pins.json"))
        self.write(pins, '{"omarchyPkgs": null}\n')
        self.same("bump: a null omarchyPkgs becomes an object, as jq makes it",
                  (0, f'{{\n  "omarchyPkgs": {{\n    "commit": "{C40}",\n    "date": "2026-12-03T17:59:15Z"\n  }}\n}}'),
                  (self.lc("bump", pins, C40, "2026-12-03T17:59:15Z").rc, self.read("pins.json")))
        self.write(pins, '{"omarchyPkgs": "x"}\n')
        r = self.lc("bump", pins, C40, "2026-12-03T17:59:15Z")
        self.same("bump: an omarchyPkgs that is no object is an error, the file left alone",
                  (1, '{"omarchyPkgs": "x"}'), (r.rc, self.read("pins.json")))
