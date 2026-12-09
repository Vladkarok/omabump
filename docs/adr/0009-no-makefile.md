---
status: accepted
date: 2026-12-09
---

# No Makefile: tests/run is the one entry

**Context.** Nothing in Omabump is built. The test suite has many parts (contract, py, model, qml, sudo-surface, lint and others), and the lab has its own command.

**Decision.** `tests/run` (Python) is the one way to run the tests. `tests/run --list` names the parts, and `tests/run <part>...` runs some of them, each in a fresh scratch directory. There is no Makefile (fc47e01, docs/internals.md).

**Considered options.** A Makefile: rejected. It would only forward to `tests/run`, adding a second entry to keep in step with the first, and make is in neither Arch's `base` nor CI's container.

**Consequences.** The docs and CI name `tests/run` parts directly. The lab keeps its own entry, `tests/e2e/lab`.
