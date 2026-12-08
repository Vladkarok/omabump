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

# How the Python installer differs from the bash one

`bin/omabump-install-py` runs the installer in Python (`lib/omabump/install.py`, the `route_*.py` modules, `staging.py`, `signature.py` and `privileged.py`). `bin/omabump-install` stays the bash one until the switch.

`tests/contract/diff-install` runs both on every install case and diffs:
- the exit code;
- stdout and stderr;
- the stubs' ordered call log;
- every file left under the scratch home and root file system.

Before the diff it names three things by order of appearance, since they differ between two runs:
- commit ids, full or short (a short one of all digits only when it starts a commit seen or one of the world's clones): a fixture commit of the plugin's own clone holds the scratch paths of its `paths.json`;
- a temporary keyring's random name;
- a staging run directory's random name.

A case that differs on purpose lists the diff lines that may differ in its `diffInstall`.

Its last full runs were over 216 install cases, and all of them agreed. `install/self-int-merge` differed in two earlier full runs, out of about ten: the bash flake below.

## On purpose: the same answers, fewer processes

These show up in the call log only. `diff-install` leaves them out when it compares logs.

- **Installed packages:** read with `pacman -Q -- <name>`, once per name and when needed. bash's order of these reads differs.
- **`pacman-conf DBPath`:** asked once, when the lock file or the local database is first needed.
- **`uname -m`:** asked once.
- **git's `http.*` settings** (`git config --system/--global --get-regexp`): read when a clone is first touched.
- **vercmp, jq, mktemp, stat, sed, awk, sha256sum and the like:** they run in process. The staging directory checks use `lstat` and give `stat`'s own words, "regular empty file" and "symbolic link" among them, in any locale (`stage-locale-*`).
- **`makepkg --printsrcinfo`:** Build now's `--prepare` of a switch runs it once and hands the result to both readers. bash runs it twice. See `install/build-switch-prepare` and its `diffInstall`.

## Behaviour that differs

- **No terminal for the self route's `[y/N]`.**
  - bash's `read … </dev/tty` prints the shell's own error, which names the script and a line number: `…/bin/omabump-install: line 1570: /dev/tty: No such device or address`.
  - Python says `omabump: no terminal to ask on (/dev/tty: No such device or address)`.
  - Both read it as no, print "Not updated." and exit 0 (`install/self-no-terminal`, `diffInstall`).
  - *Proposal for bash:* check that `/dev/tty` opens before the `read`, and print the same line.
- **The run directory's random name.** bash takes it from the `mktemp -u` it finds on `PATH` and then checks its form; Python picks it in process (`secrets`). The form is the same, `run.` and 10 letters or digits. The bash test of a `mktemp` that names another directory has no counterpart, since nothing outside the installer names it.
- **An updateBlocked that cannot be read.** In bash it is a `jq` killed on that one read, and the run fails. Python reads apps.json in process: there is no reader to kill, so there is no counterpart.
- **No package after the options** (`omabump-install --prepare`). bash's `${1:?usage}` prints the shell's own error, `…/bin/omabump-install: line 119: 1: usage: …`, and exits 1. Python prints the usage line and exits 2, as both do for an unknown option (`install/usage-no-package`, `diffInstall`). *Proposal for bash:* test `$#` and exit 2 with the plain line.
- **The package file root reads.** bash checks it through `/proc/self/fd` with `readlink`. Python opens it with `O_NONBLOCK` and checks the descriptor with `fstat`. Both have root read only the regular file the run opened, and a FIFO cannot hang either (see docs/sudo-surface.md).

## bash bugs

- **A Ctrl-C during the self route's `git merge` is sometimes lost.**
  - **What happens:** an INT sent to the installer's process group while `self_git_held merge` runs should set `self_stop` through the `trap 'self_stop=1' HUP INT TERM`, and the run should roll back. In two of about ten full contract runs (each time while the machine was busy with other tests), the bash installer went on as if no signal had come: it validated, kept the release and exited 0. Python rolls back every time.
  - **Reproduction:** run alone, or with the self cases only, the case has passed every time so far, under CPU load too. A plain bash with the same trap and a `timeout` child in its own group ran its trap in 30 of 30 runs. The window is therefore somewhere between bash's handling of a signal during `waitchld` and the `(( ! self_stop ))` check after the merge, and has not been pinned down.
  - **Effect:** a Ctrl-C at that moment does not stop the update, and the user is not told so.
  - *Proposal:* check `self_stop` once more after the validation and roll back then too; better, run the merge as a background job and `wait` for it, which a trapped signal interrupts at once, as `run_killable` does.
  - The case asserts the rollback.

- **Build now can remove a keyring it did not make.**
  - **What happens:** the keyring's name comes from `mktemp -u` before `pgp_keyring` makes it, so `build_keyring` is set even when the `mkdir` fails because the name is taken. The run then refuses, and on its way out `pgp_keyring_drop` stops that keyring's gpg-agent and removes it: another run's keyring, while that run's makepkg checks signatures with it.
  - **Effect:** two Build now runs that draw the same six characters; rare.
  - Python keeps the name only once the directory is made (`KeyringNotMade`, unit-tested).
  - *Proposal for bash:* `mktemp -d` the keyring, or set `build_keyring` only after the `mkdir`.

## Port bugs the diff and the cases found, fixed

- **The signature's download** used the package's bounds (1800 s, 4G). It now uses bash's 30 s and 8M (`diff-install`).
- **`shell_quote`**, the quoting of the commands printed for you to paste, differed from bash's `printf %q` in five ways. It now matches, and is unit-tested against bash.
  - With an unprintable character, bash quotes the whole string as one `$'…'`, with `\E` for ESC.
  - Python did not escape `!`, `,`, or `~` after `:` or `=`.
  - Python escaped `#` in places bash does not, and a leading `=`.
  - glibc's printable set, which includes format and private-use characters.
- **Found by `/code-review`:**
  - A command stopped before it had read all of its input (bsdtar, once the repo database's listing passes its size limit or 30 s) killed the run with SIGPIPE, since both mains keep SIGPIPE at its default: no message, no status.json, no cleanup. `procs.run` now ignores SIGPIPE while it feeds a command, and stops feeding one it has stopped (unit-tested).
  - A HUP whose wind-up wrote to the closed terminal exited 1, not by the signal: the write's EIO escaped. A line the terminal cannot take is now lost, as bash's echo loses it, and the run goes on to its cleanup and dies of the signal (unit-tested).
- **A vendor checksum's `"algo": ""` or `0`** was read as sha256. jq's `.algo // "sha256"` keeps it, and the run refuses it as neither sha256 nor sha512; Python now does the same.

## Known gaps

- **INT and HUP before the rollback's `git clean`.** The bash test signals from the installer's own `kill` builtin, between two commands. The contract case's stop point fires as `git clean`'s stub starts, so a signal landing exactly between two commands is not reproduced.
