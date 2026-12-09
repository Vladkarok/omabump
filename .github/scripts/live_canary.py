"""The live canary's reporting job and pin repair, run through
.github/scripts/live-canary by .github/workflows/live-canary.yml:

  live-canary previous
      the ids that failed in the last completed scheduled run before this
      one, from its live-canary-state artifact (gh; GITHUB_REPOSITORY and
      GITHUB_RUN_ID name the run); nothing when there is none
  live-canary report --now DIR [--previous FILE] [--state FILE] [--twice FILE] [--pin SHA] [--run-url URL]
      DIR holds <check>.outcome (the check step's outcome: success, failure,
      or nothing when the job ended before it) and <check>.log for mise,
      feeds and build. Writes this run's failing ids to --state, those that
      failed in --previous as well to --twice, and prints the issue body.
      With --pin, the omarchy-pkgs commit the build check built, a failing
      build also leaves "pin:SHA" in --state, and counts as failing twice
      only when --previous holds the same line.
      Exits 0 when every check passed (nothing printed), 3 when an id
      failed here and in --previous (news: open or update the issue), 4
      when something failed but nothing twice in a row (the body goes to
      the run's summary only). Anything else is an error.

And the pin repair, which moves the omarchy-pkgs pin once it stops
building (docs/internals.md, "Pinned snapshots"):

  live-canary pin-state --now DIR --twice FILE --event EVENT [--try true|false]
      What this run says of the pin: "broken" when the build check failed
      in this scheduled run and the scheduled run before it, "works" when
      it passed in a scheduled run, "try" when a person asked for a
      candidate (--try true on a manual run), nothing otherwise
  live-canary pin-action STATE PICKED COMMIT OUTCOME
      What the pin job does. STATE is pin-state's, PICKED the candidate
      job's result, COMMIT the candidate it picked (or nothing), OUTCOME
      the candidate build check's outcome. Prints pr, close,
      candidate-failed, no-candidate, pick-failed or none
  live-canary pin-note ACTION [--commit SHA --date DATE] [--run-url URL]
      The line the canary's issue gets for candidate-failed, no-candidate
      or pick-failed
  live-canary pin-body --state STATE --pin OLD --commit NEW --date DATE
          --old DIR --new DIR [--report FILE] [--run-url URL]
      The pull request's body: the build at the old pin and at the
      candidate (each DIR holds build.outcome and build.log, as report
      reads them), then pin-watch's report between the two, cut so the
      whole stays below 65536 characters. Its first line is the marker
      <!-- pin-repair:STATE -->
  live-canary bump FILE COMMIT DATE
      Rewrites omarchyPkgs.commit and .date of pins.json FILE, nothing else

Logs are handled as bytes: their limits are GitHub's, in bytes, and a log
need not be UTF-8.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile

CHECKS = ("mise", "feeds", "build")
# Each check's log gets at most LOG_BYTES of the issue body, so the three
# stay well below GitHub's 65536 characters.
LOG_BYTES = 15000
ID = re.compile(rb"[a-z][a-z0-9:._+@-]*")
FAIL_LINE = re.compile(rb"FAIL ([a-z][a-z0-9:._+@-]*): .*")
HEX40 = re.compile(r"[0-9a-f]{40}")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
PKGS_WEB = "https://github.com/omacom/omarchy-pkgs"
USAGE = ("usage: live-canary mise|feeds|build [COMMIT] | output FILE | previous | report --now DIR [--previous FILE] "
         "[--state FILE] [--twice FILE] [--pin SHA] [--run-url URL] | pin-state | pin-action | pin-note | pin-body | "
         "bump (see live_canary.py)")


class Stopped(BaseException):
    """TERM or HUP, raised so that the temporary directory goes on the way
    out, as with bash's EXIT trap (tests/signals.py's, kept here as the
    script imports nothing)."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


def stop_on_signals():
    def on_signal(signum, frame):
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        raise Stopped(signum)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, on_signal)


class Usage(Exception):
    """A usage error: its text (the usage when empty) on stderr, exit 2."""


def options(args, names):
    """--name VALUE pairs, each name in names, as a dict."""
    out = {}
    while args:
        name = args[0].removeprefix("--")
        if not args[0].startswith("--") or name not in names or len(args) < 2 or not args[1]:
            raise Usage()
        out[name] = args[1]
        args = args[2:]
    return out


def read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def lines(data):
    """The lines of data, as grep and awk read them."""
    out = data.split(b"\n") if data else []
    if out and out[-1] == b"":
        out.pop()
    return out


def first_line(path):
    data = read(path)
    return lines(data)[0].decode(errors="replace") if data and lines(data) else ""


def ids_in(path):
    """The lines of the file that are ids, as text."""
    return [line.decode() for line in lines(read(path) or b"") if ID.fullmatch(line)]


def tail_bytes(data, most):
    """The last most bytes of data, from the start of a line: the whole of
    it when it is no larger."""
    if len(data) <= most:
        return data
    tail = data[-most:]
    cut = tail.find(b"\n")
    return tail[cut + 1:] if cut >= 0 else b""


def fenced(data):
    """data in a fenced block one backtick longer than its longest run of
    them, never shorter than three, so nothing in a log closes it and its
    @mentions stay text (pin-watch's fence)."""
    data = data.rstrip(b"\n")
    longest = max((len(run) for run in re.findall(rb"`+", data)), default=0)
    fence = b"`" * (3 if longest < 3 else longest + 1)
    return fence + b"\n" + data + b"\n" + fence + b"\n"


def ticked(items):
    return ", ".join(f"`{x}`" for x in items)


def commit_link(commit):
    """An omarchy-pkgs commit as a short link."""
    return f"[`{commit[:7]}`]({PKGS_WEB}/commit/{commit})"


# --- the report --------------------------------------------------------------------


def check_ids(check, now):
    """The ids that failed in check of DIR now: none when its outcome is
    success, else the ids of its FAIL lines, and the check's name when there
    are none or the log does not end with "END <check>" (the job died first,
    or the check stopped half way, at a time limit say)."""
    if first_line(os.path.join(now, f"{check}.outcome")) == "success":
        return []
    log = lines(read(os.path.join(now, f"{check}.log")) or b"")
    found = [m.group(1).decode() for m in map(FAIL_LINE.fullmatch, log) if m]
    if not found or not log or log[-1] != f"END {check}".encode():
        found.append(check)
    return sorted(set(found))


def log_block(check, where):
    """The log of check in DIR where for the issue: its FAIL lines first,
    then its end, at most LOG_BYTES together."""
    data = read(os.path.join(where, f"{check}.log"))
    if not data:
        outcome = first_line(os.path.join(where, f"{check}.outcome"))
        return f"No log: the job ended before the check ran (outcome: {outcome or 'none'}). See the run.\n".encode()
    fails = b"".join(line + b"\n" for line in lines(data) if line.startswith(b"FAIL "))[:LOG_BYTES // 2]
    return fenced(fails + b"...\n" + tail_bytes(data, LOG_BYTES // 2))


def report(args):
    o = options(args, ("now", "previous", "state", "twice", "pin", "run-url"))
    now = o.get("now", "")
    if not os.path.isdir(now):
        raise Usage("live-canary: --now names no directory")
    prev = ids_in(o["previous"]) if o.get("previous") else []
    pin = o.get("pin", "")
    if pin and not HEX40.fullmatch(pin):
        raise Usage("live-canary: --pin takes a 40-hex commit")
    failing, twice, once = [], [], []
    for check in CHECKS:
        for i in check_ids(check, now):
            failing.append(i)
            # With --pin, build failed twice only when both runs built that
            # pin: a pin moved in between failing once is no repeat.
            if i in prev and (i != "build" or not pin or f"pin:{pin}" in prev):
                twice.append(i)
            else:
                once.append(i)
    if o.get("state"):
        state = failing + ([f"pin:{pin}"] if pin and check_ids("build", now) else [])
        write(o["state"], "".join(f"{i}\n" for i in state))
    if o.get("twice"):
        write(o["twice"], "".join(f"{i}\n" for i in twice))
    if not failing:
        return 0
    out = ["<!-- live-canary -->\n", "The weekly live canary runs Omabump's own code against the real tools and "
           "services it depends on (`.github/scripts/live-canary`)"]
    out.append(f": [this run]({o['run-url']}).\n" if o.get("run-url") else ".\n")
    if twice:
        out.append(f"\n**Failed in this run and the scheduled run before it:** {ticked(twice)}.\n")
    if once:
        out.append(f"\n**Failed in this run only** (once is not news, a network error can do that): {ticked(once)}.\n")
    body = "".join(out).encode()
    for check in CHECKS:
        if check_ids(check, now):
            body += f"\n### `{check}`\n\n".encode() + log_block(check, now)
    body += b"\nThe next scheduled run updates this issue, and closes it once every check passes.\n"
    sys.stdout.buffer.write(body)
    return 3 if twice else 4


def write(path, text):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def previous(_args):
    repo, run_id = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    if not repo or not run_id:
        print("live-canary: previous needs GITHUB_REPOSITORY and GITHUB_RUN_ID", file=sys.stderr)
        return 1
    listed = subprocess.run(["timeout", "60", "gh", "run", "list", "--repo", repo, "--workflow", "live-canary.yml",
                             "--event", "schedule", "--status", "completed", "--limit", "10", "--json", "databaseId",
                             "--jq", ".[].databaseId"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
    earlier = [i for i in listed.stdout.split("\n") if i and i != run_id] if listed.returncode == 0 else []
    if not earlier or not re.fullmatch(r"[0-9]+", earlier[0]):
        print("live-canary: no earlier scheduled run found", file=sys.stderr)
        return 0
    with tempfile.TemporaryDirectory() as where:
        got = subprocess.run(["timeout", "120", "gh", "run", "download", earlier[0], "--repo", repo, "--name",
                              "live-canary-state", "--dir", where], stdin=subprocess.DEVNULL, stdout=sys.stderr)
        if got.returncode != 0:
            print(f"live-canary: run {earlier[0]} left no live-canary-state; counting nothing as failed before",
                  file=sys.stderr)
            return 0
        for i in ids_in(os.path.join(where, "failing")):
            print(i)
    return 0


# --- the pin repair ----------------------------------------------------------------


def pin_state(args):
    o = options(args, ("now", "twice", "event", "try"))
    if not os.path.isdir(o.get("now", "")):
        raise Usage("live-canary: --now names no directory")
    event = o.get("event", "")
    if event == "workflow_dispatch" and o.get("try", "false") == "true":
        print("try")
    elif event == "schedule":
        if o.get("twice") and "build" in ids_in(o["twice"]):
            print("broken")
        elif first_line(os.path.join(o["now"], "build.outcome")) == "success":
            print("works")
    return 0


def pin_action(args):
    if len(args) != 4:
        raise Usage()
    state, picked, commit, outcome = args
    if state == "works":
        action = "close"
    elif state in ("broken", "try"):
        if picked != "success":
            action = "pick-failed"
        elif not commit:
            action = "no-candidate"
        elif not HEX40.fullmatch(commit):
            action = "pick-failed"
        else:
            action = "pr" if outcome == "success" else "candidate-failed"
    else:
        action = "none"
    print(action)
    return 0


def pin_note(args):
    if not args or not args[0]:
        raise Usage()
    action, o = args[0], options(args[1:], ("commit", "date", "run-url"))
    run = f" ([the run]({o['run-url']}))" if o.get("run-url") else ""
    commit, date = o.get("commit", ""), o.get("date", "")
    if action == "candidate-failed":
        if not HEX40.fullmatch(commit) or not DATE.fullmatch(date):
            raise Usage("live-canary: pin-note needs the candidate's commit and date")
        print(f"**Pin repair:** the candidate, omarchy-pkgs {commit_link(commit)} ({date}), was built too and failed "
              f"as well, so there is no pull request{run}.")
    elif action == "no-candidate":
        print("**Pin repair:** no omarchy-pkgs master commit past the pin is old enough to try yet, so there is no "
              f"pull request{run}. The next scheduled run looks again.")
    elif action == "pick-failed":
        print(f"**Pin repair:** no candidate could be picked, so there is no pull request{run}.")
    else:
        raise Usage(f"live-canary: pin-note: no note for '{action}'")
    return 0


def cut_markdown(data, most, rest):
    """Markdown data cut to at most most bytes, at a line's end. A fenced
    block left open is closed with its own fence, then a line says where to
    get the rest (rest, a command)."""
    out, n, fence = [], 0, None
    for line in lines(data):
        n += len(line) + 1
        if n > most - 200:
            if fence:
                out.append(fence + b"\n")
            out.append(f"\n(Cut here to fit the pull request: run `{rest}` for all of it.)\n".encode())
            break
        out.append(line + b"\n")
        m = re.match(rb"```+", line)
        if fence is None and m:
            fence = m.group(0)
        elif fence is not None and line == fence:
            fence = None
    return b"".join(out)


def pin_body(args):
    o = options(args, ("state", "pin", "commit", "date", "old", "new", "report", "run-url"))
    state, pin, commit, date = (o.get(k, "") for k in ("state", "pin", "commit", "date"))
    if state not in ("broken", "try"):
        raise Usage("live-canary: pin-body --state is broken or try")
    if not (HEX40.fullmatch(pin) and HEX40.fullmatch(commit) and DATE.fullmatch(date)):
        raise Usage("live-canary: pin-body needs 40-hex --pin and --commit, and a --date as pins.json holds it")
    if not (os.path.isdir(o.get("old", "")) and os.path.isdir(o.get("new", ""))):
        raise Usage("live-canary: pin-body --old and --new name directories")
    head = [f"<!-- pin-repair:{state} -->\n"]
    if state == "broken":
        head.append("The live canary's `build` check, Build now of crush-bin at the pinned omarchy-pkgs commit, "
                    "failed in two scheduled runs in a row. ")
    else:
        head.append("A person asked the live canary for a pin candidate. ")
    head.append("The same check passes at the candidate, the newest omarchy-pkgs master commit at least 3 days old, "
                "so this moves the pin there")
    head.append(f" ([the run]({o['run-url']})).\n\n" if o.get("run-url") else ".\n\n")
    head.append(f"- From {commit_link(pin)}\n- To {commit_link(commit)} ({date})\n\n")
    head.append("Read the changes below before merging: Build now runs this code. Nothing merges on its own, and "
                "merging releases nothing: the release commit writes the CHANGELOG line. CI does not start on this "
                "pull request by itself (a workflow opened it); close and reopen it to run CI.\n")
    body = "".join(head).encode()
    body += b"\n### Build at the old pin\n\n" + log_block("build", o["old"])
    body += b"\n### Build at the candidate\n\n" + log_block("build", o["new"])
    body += b"\n### Changes between the pins\n"
    report = read(o["report"]) if o.get("report") else None
    if report is None:
        body += f"The report could not be made: run `.github/scripts/pin-watch --to {commit}`.\n".encode()
    elif not report:
        body += b"Nothing Build now runs changed, and no shipped app's recipe beyond a routine sync.\n"
    else:
        body += cut_markdown(report, 65000 - len(body), f".github/scripts/pin-watch --to {commit}")
    sys.stdout.buffer.write(body)
    return 0


def bump(args):
    if len(args) != 3:
        raise Usage()
    path, commit, date = args
    if not HEX40.fullmatch(commit):
        raise Usage("live-canary: bump takes a 40-hex commit")
    if not DATE.fullmatch(date):
        raise Usage("live-canary: bump takes a date as pins.json holds it")
    with open(path, encoding="utf-8") as f:
        pins = json.load(f)
    # As jq's .omarchyPkgs.commit = ...: null becomes an object, anything
    # else that is no object cannot be edited.
    pins = {} if pins is None else pins
    pkgs = pins.get("omarchyPkgs") if isinstance(pins, dict) else None
    if not isinstance(pins, dict) or not isinstance(pkgs, (dict, type(None))):
        print(f"live-canary: {path} has no omarchyPkgs object to edit", file=sys.stderr)
        return 1
    pins["omarchyPkgs"] = {**(pkgs or {}), "commit": commit, "date": date}
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps(pins, indent=2, ensure_ascii=False) + "\n")
    return 0


COMMANDS = {"previous": previous, "report": report, "pin-state": pin_state, "pin-action": pin_action,
            "pin-note": pin_note, "pin-body": pin_body, "bump": bump}


def main(argv):
    command = COMMANDS.get(argv[0] if argv else "")
    stop_on_signals()
    try:
        if command is None:
            raise Usage()
        return command(argv[1:])
    except Stopped as e:
        return 128 + e.signum
    except Usage as e:
        print(str(e) or USAGE, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
