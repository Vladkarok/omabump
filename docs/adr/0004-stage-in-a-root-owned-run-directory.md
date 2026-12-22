---
status: accepted
date: 2026-12-07
---

# Install from a root-owned copy in a run directory of its own

**Context.** The verified package sits in the user's cache, where the user, or any code running as the user, can change it between verification and install. `pacman -U` on a local file does not check its signature (`LocalFileSigLevel = Optional`). The marketplace review of 0.3.6 found that staging by file name in the shared `/var/cache/omabump` let another account replace the copy before pacman read it. The review of 0.3.7 found that `sudo rm` trusted a path read from the user's record file.

**Decision.** Every pacman install, Rollback's included, copies the verified package into `/var/cache/omabump/run.<random>`. Root makes this run directory inside a staging directory that must be owned by root and writable by root alone. Root copies the package from a file descriptor that the run opened as the user and checked to be a regular file. The copy is checked again (digest, the signature on the repo route, name and version, root-owned files) and installed with plain `sudo pacman -U`, which asks before it installs. Cleanup removes only that run's copy, then the run directory if it is empty. A copy that a stopped run recorded is removed only after both directories are checked on disk (0.3.7, 0.3.8).

**Considered options.** `pacman -U` on the file in the user's cache: rejected, because the file can be swapped after verification and pacman would not check its signature. One shared staging directory: rejected, because another account's run could race this one.

A direct `pacman -U` on the files in pacman's `CacheDir`, for Rollback (0.8.0): replaced, because it was a second install path with guards of its own, refused a `CacheDir` behind a symbolic link, and could not take a version that has to be downloaded again.

**Consequences.** An install takes up to five root commands, each with its own guard (ADR 0006). A run stopped during pacman leaves a recorded copy, which the next Update of that app removes. `--prepare` stops before any of this. A rollback copies a package that root already owns once more, which costs seconds on a large app. The staging refuses an older version unless the route asked for a downgrade, and then refuses anything else. Files in pacman's `CacheDir` are never removed.
