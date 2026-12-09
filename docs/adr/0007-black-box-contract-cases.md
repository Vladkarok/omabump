---
status: accepted
date: 2026-12-08
---

# Black-box contract cases are the outward spec, with paths.json as the one seam

**Context.** The bash checker and installer were going to be rewritten in Python. The tests had to hold both to the same behaviour without naming either one's functions, and without root, the network or the host's real tools.

**Decision.** `tests/contract` runs `bin/omabump-check` and `bin/omabump-install` as commands, in a scratch home. Stubs on `PATH` stand in for pacman, sudo, curl, gpg, git, mise and the other tools, and no other host program can be reached. A case is data (`case.json`: `world`, `run`, `expect`). It checks only what can be seen from outside: the exit code, the output, status.json, the stubs' call log and the files left behind.

Root's paths move into the scratch directory through a `paths.json` in the plugin directory, never through an environment variable. Anyone who can write that file can already rewrite the code, so it adds no new risk. An environment variable could be set by any process that starts the installer, and would let it move root's writes (docs/sudo-surface.md).

**Consequences.** A case survives any internal rewrite. That is how the Python port was held to the bash one, sudo call for sudo call. Don't add test hooks or environment seams to the plugin. The stubs stay bash: they start in about 7 ms against 12 to 18 ms for Python, and a run makes about 3400 calls. A case asserts the contract, not incidental calls. A case that pins down a bug is a bug report.
