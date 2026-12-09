---
status: accepted
date: 2026-12-08
---

# Python, standard library only; bash only where it is the job's language

**Context.** Up to 0.4.0, the checker and the installer were bash, and ran jq, vercmp, sed and awk at every step: a full check took 7.1 to 8.3 s and started 1405 processes. `omarchy plugin add` installs the plugin as a git clone, with no step that could install a dependency.

**Decision.** The checker and the installer are Python (`lib/omabump/`): Python 3.11 or newer, standard library only, run as `python3 -I`. The checker moved in 0.4.0 and the installer in 0.5.0. JSON, the repo database and pacman's version comparison are handled in process. The test runner, the contract runner and the lab harness follow the same rule.

Bash stays only where it is the job's language:

- the two launchers in `bin/`, which must run before Python is known to be there;
- the contract stubs (ADR 0007), and the live canary's `sudo` stub;
- the lab's guest scripts, which are short runs of the guest's own tools;
- the live canary's container entry, which installs Python first;
- the `model`, `qml` and `panel` test parts, which `tests/part.sh` runs;
- a user's own `command` feed, a shell command by definition, run with `bash -c`.

The panel builds no shell command: it starts `bin/omabump-check` itself, and a Refresh's wait for a running check is the checker's (`--follow`). The command line Update hands Omarchy's terminal launcher is run by that launcher's own shell, which is Omarchy's interface, not Omabump's code.

**Consequences.** A full check took 3.3 to 3.7 s and started 43 processes at 0.4.0; with the feeds read side by side (ADR 0011) it takes about 0.7 s on the host, median of 20 runs, against 3.1 s one feed after another. No thread or `asyncio`: `procs.collect` waits for several commands under one selector. Under `python3 -I`, the user's site-packages are not on the path, so a third-party package would not load even if it were installed. Don't add dependencies. Don't port the bash pieces listed above to Python, or the Python modules back to bash.
