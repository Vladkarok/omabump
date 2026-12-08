# What the contract cases cover

This file maps each test group (`# --- ...`) of `tests/check.sh` and `tests/install.sh` to the contract cases that cover the same behaviour from outside. It also says what is left. "Covered" means the cases pin the user-visible result: exit code, the lines that matter, `status.json`, the sudo calls in order, and the files left behind. It does not mean every assertion of the bash group has a counterpart. Some of what is left needs a seam the black box does not have: a terminal, a signal sent mid-run, a hung child, or a bash function called directly. Some of it is just not written yet.

State as of the first stage: 27 check cases, 37 install cases. Now: 30 check cases, 43 install cases.

## tests/check.sh

| Group | Cases | Left |
|---|---|---|
| pins.json of the wrong shape | `check/pin-error` (a commit that is not a string: a pin error in `omarchyPkgs.error` and the row's build note, no fetch) | omarchyPkgs not an object; `follow` other than master; a bad `ref`. |
| mise answers of odd shapes | none (`check/mise-update` is the plain row) | Each odd answer of `mise ls` and `mise outdated` (not JSON, entries that are not objects, a missing tool) and its `miseError` or row error. |
| the backends mise is told to disable | none | `MISE_DISABLE_BACKENDS` and friends reach mise through the environment. The stubs log argv only, so this needs an env log in the rule stub. |
| notify and showCli from shell.json | `check/notify`, `check/skipped-version`, `check/show-cli-off`, `check/show-cli-on`, `check/show-mise-ignored` (the old name is not read), `check/no-mise-removed` (the old name of `--no-cli` is a usage error) | `notify: false` in shell.json; `--no-cli` against `showCli: true`. |
| feeds whose output is not one version | `check/feed-fail-stale` (a failing feed keeps the last version) | A feed that prints several versions, or junk. |
| recipes in a blob-less clone | `check/vendor-ahead-build-on` (the recipe read with `git ls-tree` / `git show` at the pin, no fetch) | The blob-less specifics: a blob missing from the clone, then fetched on demand. |
| run_killable | none | A bash function, tested directly; the whole-run TERM tests below exercise it. |
| whole runs of omabump-check | `check/repo-update`, `check/lock-held`, `check/usage-error`, `check/bad-paths-json`, `check/user-override`, `check/source-omarchy-dropped` (an entry with the source of 0.1.19 is dropped and named) | TERM/INT/HUP during a hanging mise (exit 143 and the like, `status.json` saying it stopped early); `--wait` while the lock is held; no scratch files left; an unreadable updateBlocked. These need a signal mid-run or a hang, which the runner does not drive yet. |
| status.json's shape | `check/repo-update` (`schemaVersion`, `checking`, `runError`), every check case through its row fields | The switch rows (`switchable`), `updateBlocked` rows, rows kept while a run checks, the day-old scratch sweep. |
| a local refresh (--local) | `check/local-no-status` (81), `check/local-refresh` (0, no network, `checkedAt` kept), `check/local-pacman-busy` (82) | A row installed or removed since the last check, mise rows, a row moving between its package and its self-updating copy, `unread`, exit 80 with the reason, the lock taken by a running check. |
| a check only when one is due (--if-due) | `check/if-due-not-due` (76), `check/if-due-due`, `check/if-due-retry` | A run still marked checking; a clock behind `startedAt`; `--if-due` without `--interval` (usage). |
| an app installed as its self-updating AppImage | none | The AppImage's version read with 7z, rows for the copy and the package, and the AppImage never run. Needs a 7z rule per case and an AppImage fixture. |
| an app installed as its self-updating npm package | none | The copy's `package.json` version, its row and note. |
| the repo route | `check/repo-update`, `check/repo-outage`, `check/release-notes-github` (`repoVersion`) | No `[omarchy]` repo; a pacman.conf pacman-conf cannot read; a database with bad entries; an epoch in the version. |
| Build now | `check/vendor-ahead-build-off`, `check/vendor-ahead-build-on`, `check/pin-error` | Build notes for a recipe that cannot build (no `package.json`, an `upstream.sh`), a clone at another origin, `follow: master`. |
| the notes' parts | `check/vendor-pkg-no-sudo` (`note.missingSudoCurl`, `note.installWith`), `check/vendor-ahead-build-off` (`note.notInRepo`) | The other keys and their args. |
| release notes | `check/release-notes-template`, `check/release-notes-github`, `check/release-notes-changelog` | A template that is not https; a link for a row with no update. |

Also covered with no group of its own: `check/indicator` (the indicator row, `omarchyUpdate`), `check/vendor-pkg` (a vendor-pkg row with Update), `check/mise-update` (a mise row with Update).

## tests/install.sh

| Group | Cases | Left |
|---|---|---|
| an app whose Update apps.json turned off | `install/refuse-update-blocked` | `--prepare`'s `Would refuse:` line. |
| an app installed as its self-updating AppImage | `install/refuse-appimage` (refused, the AppImage never run) | Naming a staged copy that an earlier Update left; the npm copy's refusal; `--prepare` and `--switch` forms. |
| the rule refusals, asked directly | `install/refuse-indicator`, `install/switch-nothing`, `install/build-off`, `install/build-not-allowed`, `install/self-local-checkout`, `install/refuse-unknown-app`, `install/usage-error` | `--switch` on a mise row; `--switch --build`; the `--prepare` form of each. The bash group calls `rule_refusal` directly, which a black box cannot. |
| the vendor route | `install/vendor-installs` (orphan `/usr/bin` link removed after pacman, sudo order), `install/vendor-prepare`, `install/vendor-bad-file-name` (no scratch copy of the feed left), `install/vendor-checksum-mismatch`, `install/vendor-foreign-owner`, `install/bad-paths-json` | n at the prompt on this route (`install/repo-answer-no` covers it on the repo route); a link a package owns, or one to another package's file, stays; a staged copy tampered with after `sudo install`; HUP/TERM at pacman's prompt or while sudo asks (signals mid-run); `sudo install` failing; another pacman installing meanwhile; a non-English `stat`; an unreadable `updateBlocked`. |
| the mise route | `install/mise-installs` | Odd `mise outdated` entries; the environment passed to `mise install` (versions host, disabled tools), which needs an env log; `mise up` after a lockfile kept the old version. |
| functions, sourced | not applicable | Tests of bash functions on their own, with no outside behaviour to compare. |
| the old package's install script on a switch | `install/switch-local-dir-from-dbpath` (read from `local/` in pacman-conf's DBPath) | A `pacmanLocalDir` in paths.json, which wins. |
| Build now, on a local omarchy-pkgs clone | `install/build-installs` (a real git clone at the pin, the sync tool, makepkg, staging, the clone back at the pin), `install/build-prepare`, `install/build-bad-file-name` (a file name Omabump does not stage refused before makepkg builds) | A switch without a declared conflict; the staged copy checked against the build's sha256 (tamper); a build with files not owned by root; the version installed since the panel showed it; `UPSTREAM_GITHUB_TOKEN` kept from the sync tool; pacman.conf unreadable. |
| the repo route | `install/repo-installs`, `install/repo-answer-no`, `install/repo-bad-sha`, `install/repo-bad-signature`, `install/repo-untrusted-key`, `install/repo-bad-file-name`, `install/repo-prepare`, `install/repo-already-installed`, `install/repo-no-repo`, `install/repo-pacman-busy`, `install/pacman-lock-from-dbpath` and `install/pacman-dbpath-not-plain` (the lock file in pacman-conf's DBPath, else the default's), `install/pacman-lock-paths-wins` (paths.json's `pacmanLock` first), `install/repo-staging-open`, `install/repo-staging-owner`, `install/repo-staging-symlink`, `install/repo-staged-left`, `install/staged-left-bad-name-unsafe` (a recorded copy of a name Omabump does not stage, while the staging directory is unsafe: named, no command), `install/repo-hook-fails`, `install/repo-app-locked`, `install/switch` | A text (class 01) signature; an epoch's colon in the URL; `--switch` to an older full version; a conflict that does not cover the version (both stay); a left-over copy kept while pacman is busy, and the record's other lines; nothing newer than the panel showed. |
| Omabump's own update | `install/self-dirty-clone`, `install/self-prepare`, `install/self-local-checkout` | The merge, the validation and the rollback (`self_merge`): they need a real clone of Omabump and a `y` on `/dev/tty`, which a run with no terminal cannot give. The feed behind the panel; the release already installed. |

## Bugs the cases turned up

- `install/vendor-bad-file-name`: a refused vendor file name left the feed's scratch copy, `~/.cache/omabump/.feed.XXXXXX`, behind. Fixed; the case asserts it is gone.
