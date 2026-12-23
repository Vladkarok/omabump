---
status: accepted
date: 2026-10-02
---

# Omabump's own Update fast-forwards to the release tag

**Context.** `omarchy update` does not update plugins. `omarchy plugin update` does, but it installs the repository's HEAD, which can be ahead of the last release. The first version of Omabump's own row (3a2a5fe) ran `omarchy plugin update`. af5824f replaced that before 0.1.1 shipped.

**Decision.** Omabump's own Update (`route_self.py`) first checks that the clone's origin is the project's and that the clone has no local changes or untracked files. It fetches only the tag `v<version>` that the release feed names, verifies the tag's signature (below), and requires that tag's commit to be a fast-forward of the installed one. It prints the log and a diffstat, asks `[y/N]`, fast-forwards, runs `omarchy-plugin-validate` and reloads the shell's plugins. If the merge or the validation fails, or the run is stopped before validation passes, it resets the clone to the installed commit. If something else moved the clone to another commit meanwhile, Update leaves it there and ends.

**Signed tags (added 2026-12-23).** The marketplace review of 0.8.1 found that Update ran both launchers from the fetched release with nothing but GitHub vouching for it: whoever could push a tag could run code as you. A release tag is now an annotated tag signed with an SSH key. `keys/release-signers` lists the public keys that may sign one, and Update checks the tag against the file in the installed commit, before it prints anything of the release, asks, merges or runs it. It reads that file from git's objects, not from the work tree, where a change can be hidden from `git status`. A key that only the fetched release lists does not count. The signed tag must carry the name that was asked for, so an older release's tag cannot be served as a newer one. It must point straight at a commit, and that commit's `manifest.json` must hold Omabump's id and that version. Any failure ends the run, `--prepare` too, and the clone stays where it was.

git's PGP and X.509 backends are set to `/bin/false` for this check, so a key in your own keyring cannot pass it.

**Considered options.** `omarchy plugin update`: rejected because it installs unreleased commits and has no validation or rollback. PGP signatures: rejected because the check would read your keyring and its trust settings, while an SSH signers file is one file in the clone. A signed checksum file as a release asset: rejected because the update is a git fast-forward, and the tag already names every file by its commit.

**Consequences.** The clone always ends at either the installed commit or a released, validated one. A developer checkout (a symlink, or no `.git`) gets no Update. Every release must be a fast-forward of the last one, and the previous release's installer must be able to update to it. `tests/contract/self-switch` tests that step from the last bash release.

Every release tag must be signed, or no Omabump from 0.8.2 on takes it. CI's `release` job runs the same check on the pushed tag as Update does (`lib/omabump/release_tag.py`), through `tests/release-tag.py`. That script only decides whose keys count: it walks the releases forward from v0.8.2, the first with a signers file and the only one checked against its own, and takes the keys of the last one before the tag that passes. A release that fails the check on the way is passed over, so a key it adds is not trusted. A new key must first ship in a release signed with a key already listed, and an install older than that release accepts only the old keys. If every listed key is lost, users must remove the plugin and add it again. A release before this change does not check signatures, so the update from it to the first signed release is still unverified. `omarchy plugin update` checks no signature either.
