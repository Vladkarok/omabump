# How the Python checker differs from the bash one

The checker, `bin/omabump-check`, runs in Python (lib/omabump): a port of the bash checker, `bin/omabump-check-bash`, which stays for one release as the fallback when python3 is older than 3.11 and as the reference here. It must leave the same files, print the same lines and exit the same way. `tests/contract/diff-check` holds it to that: it runs both checkers on each check case's world and diffs status.json byte for byte (all but its times), notified.json, seen.json, check-attempt, stdout, stderr, the scratch files left and the stubs' call log. `--live` does the same on this machine. Where the bash checker has a bug, the port copies it, and the bug is listed here with a proposed fix. Nothing here changes the bash checker.

## On purpose: the same answers, fewer processes

These show up in the call log only, so `diff-check` leaves these calls out when it compares logs.

- vercmp, jq, env, timeout, mktemp, head, sed, awk, find and the rest run in process. A full check on the host started 1405 processes in bash and 43 in Python. `--local` started 305 in bash and 5 in Python.
- pacman's installed packages are read with one `pacman -Q`, a list of every package, where bash asks `pacman -Q -- <name>` for each name. Only exact names count in both. The contract stub's bare `-Q` lists `world/installed`.
- `uname -m` is asked once a run, and only when a feed, a vendor package or the repo needs it.
- git's `http.*` settings (`git config --system/--global --get-regexp`) are read when the omarchy-pkgs clone is first touched. bash reads them every time omabump-common is sourced, a usage error included.
- `date -d` runs only for a time this checker did not write itself. An ISO 8601 time with an offset is read in process.

## Behaviour that differs

- **TERM to the checker's own pid, not its process group.** bash defers its TERM trap while it waits for a command substitution. The run then ends only when the command under `run_killable` ends: up to 120 s for mise, 300 s for git and 30 s for curl. The Python checker stops that command and ends at once, with the same exit (143) and the same status.json. The shell signals the whole group through `timeout`, which `check/signal-term` covers, so the panel never sees this. A user's `kill <pid>` does.
  *Proposal for bash:* none needed for the shell. A `kill <pid>` could be handled by running `mise_run` and friends in the background and `wait`ing, which a trap can interrupt.

## bash bugs the port copies

- **A status.json whose `omarchyPkgs` is not an object stops every check.** `pkgs_commit=$(jq -r '.omarchyPkgs.commit // ""' <<<"$previous")` is a plain assignment under `set -e`. When the field is a string or a list, jq fails ("Cannot index string with string ("commit")"), and the check exits 5 before its traps, writing nothing. The next check reads the same file, so the row data never refreshes until the file is removed. status_ok checks `schemaVersion` and `apps` only. The port prints jq's line and exits 5 too.
  *Proposal:* read it as `(.omarchyPkgs | objects | .commit) // ""`, or have status_ok require an object `omarchyPkgs`.
- **A status.json holding several JSON documents** passes status_load when the last one has the right shape. Every later jq then runs once per document. The port reads such a file the way it reads one document of the right shape. diff-check finds no difference on a file of two equal documents. Documents that differ from each other are not covered.
  *Proposal:* `jq -se 'length == 1 and (.[0] | status_ok)'` in status_load.
- **An indicator entry whose `feed` is not an object** prints `jq: error (at <stdin>:1): Cannot index string with string ("type")` on stderr when its package is in no repo. That comes from `jq -r '.feed.type // ""'` inside `[[ ]]`, where set -e does not apply. The port prints the same line. The row is not affected.
  *Proposal:* `.feed | objects | .type // ""`.

## Known gaps

- The feed `path` of a `json` feed is evaluated by a small jq path reader (`.a.b`, `."a b"`, `.["a"]`, `.[0]`, `.[]`, `?` and `|`). A path with any other jq syntax fails as "the feed path fails on this feed". bash runs it through jq, where some of that syntax works. The shipped apps.json uses `.version` only.
- `date -d` and `find -mmin +1440` are matched to the second only for the times the checkers write and to the minute for the sweep (a day-old file is one modified 1441 minutes ago or earlier).
