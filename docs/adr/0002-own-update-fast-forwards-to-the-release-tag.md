---
status: accepted
date: 2026-10-02
---

# Omabump's own Update fast-forwards to the release tag

**Context.** `omarchy update` does not update plugins. `omarchy plugin update` does, but it installs the repository's HEAD, which can be ahead of the last release. The first version of Omabump's own row (3a2a5fe) ran `omarchy plugin update`. af5824f replaced that before 0.1.1 shipped.

**Decision.** Omabump's own Update (`route_self.py`) first checks that the clone's origin is the project's and that the clone has no local changes or untracked files. It fetches only the tag `v<version>` that the release feed names, and requires that tag's commit to be a fast-forward of the installed one. It prints the log and a diffstat, asks `[y/N]`, fast-forwards, runs `omarchy-plugin-validate` and reloads the shell's plugins. If the merge or the validation fails, or the run is stopped before validation passes, it resets the clone to the installed commit.

**Considered options.** `omarchy plugin update`: rejected because it installs unreleased commits and has no validation or rollback.

**Consequences.** The clone always ends at either the installed commit or a released, validated one. A developer checkout (a symlink, or no `.git`) gets no Update. Every release must be a fast-forward of the last one, and the previous release's installer must be able to update to it. `tests/contract/self-switch` tests that step from the last bash release.
