---
status: accepted
date: 2026-12-08
---

# Every root command lives in privileged.py, with its guard at the call site and an inventory test

**Context.** Two marketplace reviews in a row (of 0.3.6 and 0.3.7) each found a path from something the user can write to `sudo`. Every new or changed privileged call needs the same review before it lands, and the bash installer's root calls could only be found by a shell lexer, with command words it could not follow left to check by hand.

**Decision.** Omabump runs a command as root only through `lib/omabump/privileged.py`: one function per command, argv lists only, and no checks inside the module. Each guard stays in its caller, next to what it guards. docs/sudo-surface.md lists every function and every call into it with its guard, and states the threat model. `tests/run sudo-surface` parses the code with Python's `ast` and fails when:

- the code makes a call the list lacks;
- the list has a row for a call the code no longer makes;
- a row's guard is empty;
- the code reaches root any other way: sudo, doas, pkexec, run0 or su anywhere else, or makepkg with `-s`, `-i` or `-r` outside this module.

Before a marketplace Verify, `tests/verify-review` has a second model review those modules.

**Consequences.** A new or changed privileged call needs its row changed in the same commit, and its guard reviewed. Don't move a guard into `privileged.py`, and don't add a helper that runs sudo elsewhere: the test is built to fail on both. Code already running as the user is out of scope (docs/sudo-surface.md, Threat model).
