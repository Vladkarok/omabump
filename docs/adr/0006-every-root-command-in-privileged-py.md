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

**Amended 2026-12-09: the reader catches mistakes, the reviewer intent.** The reader had grown into a deny list of Python's escapes (frame attributes, `string.Formatter`, `typing.get_type_hints`, `getattr` by a computed name) and a data-flow follower that chased argv words through variables, parameters and callers' `*args`; 23 of 262 commits touched it, each closing one more way around it. Python cannot be closed off that way, and code running as you is out of scope. So `tests/sudo-surface.py` now holds the code to rules about how it is written: the inventory diff, the import allowlist, only `procs.py` starts a process, and at each `procs.run`, `fg` or `become` call the program is a literal or a module-level constant, with each program's argument rules read where the words are written. A function that hands its `*args` to a command is listed in `WRAPPERS` with its program, and its calls are read by name. Code that does not fit is changed to fit, not read harder. Intent, and what a value held in a variable can be, are the reviewer's: `tests/verify-review` hands `procs.py` and the privileged modules to a model whole. Don't add evasion cases to the reader or its fixture; add a rule only for a mistake someone could make writing ordinary code.
