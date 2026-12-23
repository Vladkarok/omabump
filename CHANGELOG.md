# Changelog

## 0.8.3 (2026-12-23)

Changed

- Documented a manual verified first-upgrade procedure in `README.md` (referenced from ADR 0002) for installs of 0.8.1 or earlier, verifying the signed release tag, commit and `manifest.json` against the pinned release keys before merging or running any fetched launcher.
- Recorded the version Update installs (`updateVersion` and `updateFrom`) once in `row.derive`, so skip rules, view fields, notifications and `InstalledNow.panel_newest` read one fact instead of separate conditions, while keeping backward compatibility with older schema-2 `status.json` files.
- Unified every staged install (Update, Switch, Build now, Update all and Rollback) behind one flat `staging.Package` plan (`UPGRADE`, `SWITCH`, `DOWNGRADE`, `KEEP`) and one `staging.guard`, and unified repo package fetching, verification and `--prepare` narration in `lib/omabump/repo_fetch.py`.
- Shared one release-tag verifier (`lib/omabump/release_tag.py`) between Omabump's own Update and CI (`tests/release-tag.py`), removing the duplicate bash verification script from `.github/workflows/ci.yml`.

Fixed

- `pacman -Q` failures that do not report a missing package (such as an unreadable database) now raise `QueryError` instead of being treated as confirmed package absence. The staging guard removes staged copies and refuses, single runs exit with an error, `Update all` fails only the affected app (including unreadable companions) and continues across independent apps, and a post-install `QueryError` after a non-zero `pacman -U` stops `Update all` as declined.
- The staging guard now reads `pacman -Q` once per package name for both identity and version checks, only treats a multi-package plan as already installed once every package in the plan has reached its target (so a concurrent primary update no longer skips a pending companion), and disowns a failed staging run directory before leaving the sudo scope.
- Pressing Ctrl-C during a foreground download or staging step (including when the child survives SIGINT and exits 0) now stops before the next download, copy or `pacman -U`. `curl` downloads stop on signals (including signals delivered while restoring the signal mask) and always remove leftover `.part` files.
- Release-tag verification now separates unreadable git objects, missing enumerated tags and verifier failures (`CannotCheck`) from rejected signatures (`NotVerified`), skips non-release tag names during CI's intermediate key walk, validates that `keys/release-signers` contains at least one usable `namespaces="git"` Ed25519 key (rejecting empty or NUL-containing security-key application fields), and removes the doubled error prefix on git timeouts.

## 0.8.2 (2026-12-23)

Changed

- Omabump's own Update now requires an SSH-signed annotated release tag verified against the public keys pinned in the installed release's `keys/release-signers` (read directly from the installed commit's git object, never from the fetched release or a modified working tree). OpenPGP and X.509 backends are explicitly disabled during verification, the signed tag must name the requested version and point directly to a commit, and that commit's `manifest.json` must match Omabump's plugin ID and version. Verification runs before showing commits, prompting, merging, validating or running any fetched launcher, including under `--prepare`.
- Failures during Omabump's own Update (including an unexpected `origin` or `url.*.insteadOf` rewrite) no longer suggest falling back to `omarchy plugin update`, which installs unverified repository HEAD.
- GitHub Actions' `release` job now verifies every `v*` tag against the trusted release signers chain from the previous verified release (bootstrapping from `v0.8.2`) and validates `manifest.json` with strict UTF-8 and JSON parsing.

Fixed

- Omabump's own Update now passes `--no-squash` to `git merge --ff-only`, checks that `HEAD` landed cleanly on the verified commit before running `omarchy-plugin-validate` and each launcher, and stops without resetting or cleaning the clone if a concurrent checkout, orphan branch or local edit appears while updating.

## 0.8.1 (2026-12-23)

Changed

- Rollback now installs through the same root-owned staging flow as Update, and records the last three versions Update installed per package in Omabump's state directory. When pacman's cache no longer holds the previous archive, Rollback downloads it from the mirror in your `pacman.conf`, checks its sha256 and GPG signature against pacman's keyring, and refuses if the server returns 404. After a rollback succeeds, Omabump automatically skips the version you left so the row stays quiet until a newer release arrives.
- Update all now continues across independent routes after ordinary per-app failures (downloads, checksums, repo or vendor feed errors) and prints a per-app summary of what updated, stayed current, failed, was skipped, or was not tried. Declining at pacman's prompt, a signal, Ctrl-C, or a failed `sudo -k` still stops the run before any next route.
- When a row offers both Update and Build now, the row now shows the repo version that Update installs in the urgent colour and puts the ahead vendor version on the second line. Pressing `K` skips the repo version Update installs rather than the ahead vendor version, matching the checker and post-rollback auto-skip.
- The panel now separates "Not checked yet" and "Could not check what is installed" from "No agent desktop apps or CLIs installed", wraps long localized status headers instead of clipping them, shows `a` and `u` in the footer hints when those actions apply, and allows a third footer line on narrow screens so hints never truncate.
- Build now passes `--nosign` to `makepkg` and removes leftover `.part` downloads and stale cached source files before building.
- Omabump's own Update now verifies that the new release starts (`omabump-install --help`) before accepting the merge, rolling back if a broken Python import would leave the installer unusable.
- Removed the broken Hermes upstream feed from `apps.json` (Hermes stays on the signed `[omarchy]` repo route) and added renamed npm package names for Pi, OpenCode and Amp.

Fixed

- `mise outdated` now counts failed version lookups as errors instead of reporting tools as current, including scoped npm names like `npm:@google/gemini-cli@0.20.0`, overrides `MISE_QUIET` so warnings remain visible, and resets per-tool state between sequential `Update all` runs so one failure does not poison later tools.
- Pressing Ctrl-C during `Update all` (including when `pacman` catches SIGINT and exits 130 after hooks, or during recorded staged-copy cleanup) now stops before any later route or post-install callback runs, forgets the cached sudo credential, and still prints the per-app summary.
- Rollback now snapshots every declared split-package companion (including ones already at the target version and ones not currently installed) and refuses before `pacman -U` if any companion changes while `sudo` waits for a password.
- If `sudo -k` fails after a `Build now` install, Omabump retries it and skips `gpgconf` and `git` cleanup rather than running external commands while a cached credential may remain active, naming the leftover keyring and clone paths.
- Pressing `K` on a repo update with an epoch or pkgrel now stores the full repo version the checker compares against instead of losing the skip on the next check. Pressing Update on a dual-action row after another updater already installed the repo version now exits cleanly as already installed instead of blaming the ahead vendor feed.
- A failed repo fetch no longer hides a known vendor update, and a failed vendor feed now appears in the row's note instead of vanishing silently.
- Pre-staging archive checks (`file_digest`, `pacman -Qp`, and `bsdtar` install-script inspection on `--switch`) now reject non-regular files and symlinks without blocking and enforce 60-second timeouts, failing closed on timeouts or read errors. Download rename failures now fail only that package instead of aborting unrelated routes in `Update all`.
- If removing a staged copy fails after `pacman` finishes, Omabump now retries unattended, records leftovers once without misleading or duplicate warnings, and skips post-install privileged callbacks if the run was interrupted.

## 0.8.0 (2026-12-15)

Added

- **Update all (`a` / `omabump-install --all`)**: when two or more non-quiet updates are ready (excluding `Build now` and Omabump's own row), the panel header shows an `Update all (N)` button. All eligible `[omarchy]` repo packages and their split-package companions install in a single verified, staged `pacman -U` transaction with one password prompt, followed by any `vendor-pkg` or `mise` updates and one post-update refresh.
- **Rollback (`u` / `omabump-install --rollback`)**: for installed pacman packages (except `updateBlocked` and self-updating copies), Omabump scans pacman's `CacheDir` offline for the newest signed previous archive strictly older than the installed version (keeping split-package companions aligned). Rows with a cached rollback show a rollback icon with a tooltip when no text action button occupies the row, plus the `u` shortcut and row-card entry on any eligible row. Cached archives are verified (root-owned directory chain and files, GPG signature against pacman's keyring, `pacman -Qp`, root-owned payload) and left in pacman's cache after rollback.
- **Cursor (`cursor-bin`)**: added to the shipped desktop apps catalog on the signed `[omarchy]` repo route.
- Added English, Russian and Ukrainian catalog strings (including plural forms for `Update all`), Russian/Ukrainian keyboard shortcuts for `a` (`ф`) and `u` (`г`), and documented `pacmanCacheDir` and `staging.install_rollback` in `docs/sudo-surface.md` and `docs/internals.md`.

## 0.7.1 (2026-12-11)

Changed

- Contrast inside the panel and row cards now meets WCAG AA (4.5:1) for urgent, warning and secondary text on light and dark themes alike, including under the cursor highlight; the bar icon keeps the theme's raw urgent and warning colours so it matches other bar widgets.
- Single-letter shortcuts (`j`, `k`, `r`, `s`, `m`, `b`, `w`, `n` and `Shift+K`) now work on Russian and Ukrainian JCUKEN keyboard layouts without switching back to Latin, and ignore `Alt`/`Meta` chords.
- Tapping a row without pointer motion now selects it on touchscreens. Only `Enter` triggers `Update` in the app list (a stray `Space` no longer starts an update).
- When `Show CLI tools` is off and only CLI tools are installed, the panel shows a dedicated message pointing to Settings instead of "No agent desktop apps or CLIs installed", and the bar tooltip and IPC `status` no longer report "none installed".

Fixed

- A failed `pacman -Q` while pacman is not busy no longer wipes the panel to "All current": stale rows are kept with their error, and stale rows no longer keep `Build now` or `Switch` actions. A mid-transaction pacman race during `--local` no longer publishes removed rows.
- Omabump's own Update now strips `GIT_DIR`/`GIT_WORK_TREE` and passes `--no-overwrite-ignore` to `git merge --ff-only` (and prints it in `--prepare`), and warns when `omarchy-shell shell rescanPlugins` or the post-update check fails.
- Split-package repo updates now retry pending companion packages when the primary package is already current, take the "already installed" path if another pacman finished the sole pending companion meanwhile, and print the primary package's version in the restart notice.
- `Build now` now refuses to upgrade an explicitly installed package (or one providing a virtual/soname alias) via `pacman -S --asdeps`, failing safe if `pacman -Qei` cannot be read.
- Repo database loading now tries every HTTPS `Server` mirror in `pacman-conf` order and falls back when a mirror returns HTTP 200 with a corrupt archive.
- `mise` updates no longer run `mise up` when `mise ls` fails after `mise install`. Vendor feeds with quoted `sha512` values now parse cleanly.
- If `sudo -k` fails after an install, Omabump warns and skips the post-install check instead of running it with a cached credential.
- Relative `XDG_STATE_HOME` / `XDG_CONFIG_HOME` values are ignored per the XDG Base Directory Specification in both Python and QML, and an unset `HOME` falls back to `passwd` instead of `/.local/state`.
- A missing `notify-send` warns once on stderr instead of failing silently; a check process that cannot start (`exit -1`) shows a plain message in the panel; a malformed `build.hold` entry in `status.json` no longer crashes view rendering.
- Fixed panel layout issues: wrapped the `Build now` off-note across the row width and guarded against double-clicks and held-key auto-repeat (`b`), kept the muted glyph outside elided names, prevented short app names from eliding prematurely, wrapped long localized footer hints to two lines, added a hover tooltip for truncated header errors, preserved the target version first on narrow rows, and fixed RTL version arrows and section header alignment.

## 0.7.0 (2026-12-10)

Changed

- A check is faster and the panel reloads less. The checker reads the version feeds side by side instead of one after another, and writes `status.json` at a check's start and end instead of after every row as well. On a machine with 16 apps a check took about 0.7 s instead of 3.1 s (median of 20 runs), and each bar's panel rereads the file twice a check instead of 18 times. While a check runs, every row says it is being checked until the check ends. The check makes the same requests as before.
- A skip set by hand in `shell.json` to a version Omabump does not store (`1..2`) is now listed in the settings until you clear it, instead of being dropped by the panel's next settings write. It still silences nothing: the checker ignores it, and so does the panel.
- Build now installs the recipe's missing build dependencies in a step of its own before makepkg runs, printing `sudo -k pacman -S --asdeps --needed -- <dependencies>` first; pacman asks as before. makepkg runs without `-s`, with `PACMAN` pinned to `/usr/bin/pacman` and no way to sudo, and `PACMAN`, `PACMAN_AUTH`, `PACMAN_OPTS`, `MAKEPKG_CONF`, `BUILDFILE` and `BUILDSCRIPT` from your environment no longer reach it. Upper-case soname dependencies (`libX11.so`, `libFLAC.so=12-64`) are taken, and the recipe's `checkdepends` are installed only when makepkg will run its `check()`, as `makepkg -s` decides (not with `!check` in your `BUILDENV`).
- The makepkg configuration Build now uses is written afresh right before each makepkg call. A recipe whose `bin/sync-upstream` takes a key out of its `validpgpkeys`, as `makepkg --printsrcinfo` reads them, is no longer built, nor one whose changes git cannot show after the sync.
- The installer runs pacman, pacman-conf, gpg and bsdtar from `/usr/bin` with a minimal environment, not from your `PATH`.
- A switch's install scripts are shown from the root-owned staged copy pacman installs, once its checks pass, instead of from the file in your cache.
- When something else installs the version an Update is installing while it downloads, builds or stages it, the vendor route now says it is already installed and succeeds, as the repo route and Build now do, instead of refusing. Every route now does so whatever version the panel showed, and also when a newer version was installed meanwhile; it refuses, naming both versions, when the installed package changed meanwhile to another, older one.
- Antigravity (`antigravity`, and switching from AUR `antigravity-appimage`) now uses the repo route with Build now, reading Google's download page instead of the AUR, and links to its changelog; Omarchy now ships `antigravity` in `[omarchy]`.
- Added the desktop apps Omarchy now packages in `[omarchy]` to `apps.json`: Amp Desktop (`amp-desktop-bin`, repo with Build now), OpenCode Desktop (`opencode-desktop`, repo) and Herdr Desktop (`herdr-app`, repo), with their brand icons.
- Split packages with exact version pins (`opencode` and `opencode-desktop`, declared via `companions` in `apps.json`) now update together in one `pacman -U` transaction when both are installed: both packages are downloaded, verified by sha256, GPG signature and root owners, and staged into the same run directory before install.

Fixed

- When pacman was refused or failed, or a check after staging failed, the cached sudo credential stayed until the run ended, so the recipe's keyring cleanup and the omarchy-pkgs clone's checkout ran with it. It is now dropped right after the last privileged step on every way out.
- A user `apps.json` can no longer turn a shipped repo app, whose package Omarchy signs, into an unsigned vendor-pkg one, by changing its source or by naming its package in an entry of its own: that entry is ignored, and the row's error says why.
- A commit your `pins.json` names must now be on an omarchy-pkgs branch or tag, fetched from origin each time, before Build now builds it; GitHub serves a fork's commit by its id, and a fork's pull request, from the parent repository.
- Git no longer runs in an omarchy-pkgs clone whose `.git/config` holds anything Omabump does not set there (a filter or diff driver, a pager, an ssh command, an include, ...), whose `.git` is a link or has a `commondir`, or that has `info/attributes`, `info/grafts` or replace refs; the next fetch makes the clone again.
- The directories above the staging directory must now be root's and not writable by others (sticky ones such as `/tmp` aside), as the staging directory must, and root makes a missing one only where no other account can write.
- A symbolic link at the package's path is refused instead of followed when the installer opens the file root copies.
- A TERM or HUP while sudo copies the package no longer runs `sudo -n rm` beside it: the copy is recorded for the next Update. A TERM or HUP never signals sudo itself: one still asking for the password is left in your terminal, since sudo may already be starting pacman. A `sudo -k` cut short is run again as the run ends.
- A switch to a vendor package whose file name has no `.pkg.tar` printed the package's raw bytes as its install script; it now shows the package's `.INSTALL`.
- `paths.json` is opened once, without following a link or blocking, and read only up to its size limit. A GPGDir from pacman-conf that is not a plain absolute path now refuses the package, as one that was not absolute did, and `pacmanGpgDir` in `paths.json` wins over pacman-conf, as `pacmanLock` does.
- The omarchy-pkgs clone takes only your `http.*` git settings, read as NUL-separated records: a setting whose value held a newline could pass git another key (an `insteadOf` among them), and an `http.sslVerify` written with no value, which means true, reached the clone's git as false.
- A `pacman-conf` that fails while the repo route looks up pacman's keyring now refuses the package instead of checking it against `/etc/pacman.d/gnupg`.
- The installer finds an app by its `tool` name only for a mise entry: an `apps.json` entry of your own under another source could reach a shipped repo package by naming it as its `tool`.
- A HUP that cut short the `sudo -k` after a successful install left the credential cached while Build now cleaned up; that `sudo -k` now runs again at once.
- The repo route refuses a package signed by a key pacman's keyring has disabled (as `pacman-key --revoke` leaves it), as pacman does, even when the key is still trusted fully.
- Build now removes the omarchy-pkgs clone's index before each checkout, so a file marked `skip-worktree` there can no longer keep its changes into the build.
- Omabump's cache directory is now made 0700 before each Update and Build now, so no other account can reach the packages built and downloaded there. A cache another account could replace (`XDG_CACHE_HOME` in a directory it can write) is refused: that account could have swapped the built package before its digest.

## 0.6.0 (2026-12-09)

Changed

- The checker decides what the panel shows of each row and writes it into `status.json` as the row's `view`, with the check's `failures`: the panel no longer works it out again from the row's facts. The panel looks and behaves the same. `status.json` is now `schemaVersion` 2. A file from 0.5.1 or before counts as no check: the first panel to read it after the update starts one, which starts from that file's facts and writes it anew. A panel of 0.5.1 still loaded until the shell restarts reads the new file as before.
- When the panel runs a check or a local refresh is decided in one place, `Scheduler.js`, a state machine that the panel hands its events to, tested by scripts of events instead of by reading `Main.qml`. The panel checks when it did before.
- Refresh waits for a check that is already running through `bin/omabump-check --follow` instead of a bash `flock` command the panel built: the checker waits for the lock, says so, and puts the check under the panel's deadline only once the wait is over. `bin/omabump-check --help` prints what each mode does.
- Refreshes waiting for the same check, from several bars or pressed in a row, now get one check between them when it completes. Before, a bar that woke late could run a second check after the first one, or give up while a newer check ran. A Refresh is answered by any check that started after it was pressed and read the CLI tools if it would (exit 77, recorded in `check-run` in the state directory), and runs one only when there is none. A check that exits part way (an error, or TERM, INT or HUP) answers none of them (each then runs its own, in turn), but one still running when a Refresh gives up its 11 min wait answers it, and may yet fail.
- The checker reads the machine's architecture from the kernel instead of running `uname -m`, and the times in `status.json` in process instead of with `date -d`. A time without its UTC offset, which no checker writes, now reads as no time.

Fixed

- When the panel opened while the timer's check was deciding whether one was due, and that check then failed, or left the run to another bar's check that had started before the panel opened, the panel did not reread the installed versions until the next check. It now does, once no check is running, as it already did when none was due.
- A widget in the bar's centerBegin, centerEnd or tray section had its mute, skip, Notify, Show CLI tools and Build now settings ignored by the check and by Update: only left, center and right were read. Every section is now.
- A row whose newer version differs only by its pkgrel showed the installed version without it (`1.0.0 → 1.0.0-2`). It now shows both whole (`1.0.0-1 → 1.0.0-2`).
- A check read the recipes Build now would build after it had let go of the omarchy-pkgs clone, so a Build now started meanwhile could change the clone under the read. The check now holds the clone's lock while it reads each recipe.
- Update on a vendor row stopped with a checksum error when an earlier run's download of the same file no longer matched the vendor's checksum (the vendor had published the file again), until you removed it by hand. It now removes that file and downloads it again, as the repo route does.
- Omabump's own Update took a `git status` that failed after you answered its question for a clean clone, and went on to merge. It now stops there with nothing changed.
- An `aur-rpc` feed whose package name holds a `+` (`libsigc++`) asked the AUR for another name; the name is now encoded. A `github-release` feed's `repo` that is not `owner/name` is now the row's error, and nothing is fetched for it.
- Build now refused a package with files not owned by root only after sudo had staged it. It now refuses before sudo, as Update does on the other routes.

## 0.5.1 (2026-12-09)

Changed

- The Python code no longer imitates jq: `status.json`, `apps.json`, `pins.json` and the widget's settings are read into typed models, and jq's path syntax is kept only for a `json` feed's `path`. A `status.json` error field that is `0` or `[]` no longer counts as a failed check, as the panel already read it, and a mise version written as a JSON number reads as written (`2.5`, not `2.50`). A `status.json` with NUL bytes in it is now unreadable, as it is for the panel, instead of read with the NULs dropped.
- Update and Build now clean up through `with` blocks: the staged copy, the cached sudo credential, the PGP keyring, the recipe checkout and the clone lock each go when their block ends, by an error or by Ctrl-C, TERM or a closed terminal. Messages, exit codes and the order of the sudo calls are the same.
- The panel's QML is split from one `Panel.qml` into components (`PanelHeader`, `AppList`, `AppRow`, `RowCard`, `RowVersions`, `SettingsView`, `PanelFooter`, `PanelLook`), with no visible change.

Fixed

- A vendor download that failed its checksum was removed, but the run still said its download files stay.

## 0.5.0 (2026-12-08)

Changed

- Update and Build now run in Python too (`lib/omabump/`), as the check does since 0.4.0, with the same terminal prompts, sudo calls in the same order, messages and exit codes. Omabump now needs `python3` 3.11 or newer: without it, `bin/omabump-check` says so in one line on stderr, which the shell logs, and exits 69, and the panel shows the check as failed; `bin/omabump-install` says so and exits 1. Updating Omabump itself from 0.4.0 works as before: 0.4.0's installer fast-forwards to this release, validates it and rolls back on a failure or a Ctrl-C.
- Update no longer needs `jq`.
- A path printed for you to paste (the command that removes a staged copy left behind, for example) is quoted whole as `$'...'` when it holds a character that does not show as itself, such as a no-break space or a zero-width character, which bash's `printf %q` left as they were.
- `.github/scripts/live-canary` runs its mise, feed and package-owner checks through `lib/omabump`.

Fixed

- A `status.json` whose `omarchyPkgs` was not an object stopped every check with a jq error (exit 5), so the rows never refreshed until the file was removed. The check now starts from no pin commit.
- A `status.json` holding more than one JSON document counted as a check; it now counts as none.
- An `apps.json` entry whose `feed` is not an object showed jq's errors as its row's error, and an indicator entry printed one on stderr. The row now says the feed is not an object.
- `kill <pid>` of a running check (TERM to its pid alone) ended it only once the command it waited for ended, up to 120 seconds for mise. It now ends at once, exit 143.
- A Ctrl-C during Omabump's own fast-forward was sometimes lost, and the update kept the release. It now rolls back every time.
- Build now could remove another run's PGP keyring when the two drew the same name. A name taken now refuses the run and removes nothing.
- With no terminal for the `[y/N]` of Omabump's own Update, the run printed bash's own error with a line number; it now says `omabump: no terminal to ask on (...)`. `omabump-install` with options and no package now prints the usage line and exits 2, as for an unknown option, instead of bash's error and exit 1.

Removed

- The bash checker (`bin/omabump-check-bash`), the fallback of 0.4.0, and the bash installer with `bin/omabump-common` and `bin/omabump-prompt`. A panel of 0.1.13 or earlier still loaded runs `bin/omabump-prompt` for Ask agent and Copy prompt: restart the shell after the update, as it says.
- The panel's reading of `status.json` rows a checker of 0.1.17 or earlier wrote, without `switchRoute`: until the next check rewrites the file, such a row offers no Switch.

## 0.4.0 (2026-12-08)

Changed

- The checker runs in Python (`lib/omabump/`, Python 3.11 or newer) instead of bash, with the same flags, files, output and exit codes. On the host a full check takes 3.3 to 3.7 s instead of 7.1 to 8.3 s, and starts 43 processes instead of 1405; the local refresh (`--local`) takes 0.1 s instead of 1.4 s.
- `bin/omabump-check` now picks the checker. When `python3` is missing or older than 3.11, it says so in one line on stderr and runs the bash checker, now `bin/omabump-check-bash`, with the same arguments. The bash checker stays for this release as that fallback, and goes in the next.
- A `json` feed's `path` in your own `apps.json` may use only jq's path syntax: `.name`, `."name"`, `.["name"]`, `.[N]`, `.[]`, `?` and `|`. A path with anything else, which the bash checker handed to `jq`, now fails the feed ("the feed path fails on this feed").

## 0.3.10 (2026-12-08)

Fixed

- Build now refused a package file name Omabump does not stage only after the whole build; it now refuses it once makepkg names the file, before it builds.
- While `/var/cache/omabump` was not root's alone, a recorded staged copy whose file name Omabump does not stage was dropped from the record without a word. It is now named, quoted, with why no command is offered. One already gone whose run directory is left is named too, with the command that removes the directory.
- Update read pacman's lock file and the old package's install script at fixed paths under `/var/lib/pacman`, while the check asked `pacman-conf DBPath`. Both now take `db.lck` and `local/` in the DBPath pacman-conf names, when it is a plain absolute path, else `/var/lib/pacman/`.
- 0.3.9 said that `sudo -k` with a command (the cleanup of a stopped run's copy, and makepkg's `-s` for build dependencies) leaves no cached credential for the code that runs next. It caches none of its own, but it does not remove one you cached in that terminal before the run; the comments and docs now say so.
- `tests/verify-review`: Neon standing in for a refused Codex overwrote Codex's log, and `VERIFY_REVIEWER=both` ran only Neon when the filter refused Codex. Each reviewer now has its own findings and log file, and `both` runs both and fails when either did not review.
- A vendor package refused for its file name (a URL with `%2B` in it) left the feed's scratch copy, `~/.cache/omabump/.feed.XXXXXX`, behind.

Removed

- `omabump-check --no-mise`, the name of `--no-cli` until 0.1.19. It is now a usage error (exit 2); use `--no-cli`.
- The `showMise` setting, the name of `showCli` until 0.1.19. A `showMise` in `shell.json` no longer counts for Show CLI tools, and the panel no longer moves it to `showCli` on its next settings write; set `showCli` instead.
- `"source": "omarchy"` in your `apps.json`, the route of 0.1.19 and before, which was read as `repo` with `"build": true`. Such an entry is now dropped with a line on stderr, as any unknown source is; give it `"source": "repo"` and `"build": true`. This holds for an entry of yours that overrides a shipped app too: with `"source": "omarchy"` in it, that app's row goes from the panel until you change or remove the source.
- The handling of staged copies 0.3.6 and older recorded directly in `/var/cache/omabump`: Update no longer names such a copy with a command to remove it, and drops the line from the record like any other line that is not a run directory's copy. `sudo rm -rf /var/cache/omabump` (README, Remove) removes one that is left.

## 0.3.9 (2026-12-08)

Fixed

- Update now checks that the staging name `mktemp` gave has the run directory's form before root makes it, and limits recorded staged copies to package file names. The `sudo rm` commands it prints for you to paste are quoted.
- A package file name with characters Omabump does not stage (a vendor URL with `%2B` in it) is refused before the download, and in `--prepare`, rather than after it.
- Removing a stopped run's leftover copy ran `sudo` in a way that cached your credential for the recipe code and downloads that follow in the same run; it now runs `sudo -k`, which neither uses nor caches one. A copy 0.3.6 left is named with a command only while `/var/cache/omabump` is root's alone.
- An orphan link in `/usr/bin` was removed when `pacman -Qqo` failed for any reason; now only when pacman says no package owns it.
- The sudo credential that staging and `pacman -U` cached stayed live for the rest of the run: Build now's `makepkg --printsrcinfo` on the recipe and the panel's refresh with its feeds could use it. Update now drops it with `sudo -k` as soon as the install and the orphan link are done, and when a run stops after staging. Build now's `makepkg -s` asks sudo for build dependencies with `-k` too (Omabump's makepkg configuration adds it to a `sudo` in `PACMAN_AUTH`, or sets `sudo -k` when you set none), so the recipe's code that runs next finds no cached credential.
- The repo route's signature check read gpg's status lines as a whole: a good signature, a valid one and a trusted key counted even when they came from different signatures, and a signature of any class was accepted. It now needs one signature that is good, over the package's own bytes (class 00, not a text or standalone signature) and by a fully or ultimately trusted key, refuses on any bad, expired, revoked or unverifiable signature beside it and when gpg's status cannot be read, and runs gpg in batch mode with `--` before the files.

Added

- A row with a newer version links to that version's release notes: `n`, or a button on the row under the cursor, opens them in the browser, and the row's card names the key. For a `github-release` feed the link is the release's page by the exact tag github.com named (`v1.2` or `1.2`); other apps take an optional `releaseNotes` link in `apps.json`, with `{version}` for the version; a link without it is a changelog page, and the card calls it the changelog. The shipped table has one for Claude Desktop, Codex, LM Studio, OpenClaw, Claude Code, Codex CLI, OpenCode, Copilot CLI, Kimi Code, Qwen Code and Kilo. The link comes only from `apps.json` and the tag, never from a feed's document: https only, a host name, plain URL characters, the version percent-encoded, and the panel checks it again before it opens it. status.json rows carry it as `releaseNotes`, `releaseNotesVersion` and `releaseNotesChangelog`.
- `docs/sudo-surface.md` lists every privileged call with its guard, and the threat model. `bash tests/run.sh sudo-surface` fails on a call the list does not have, and `tests/verify-review` runs a Codex review of those paths before a Verify (Gemini Neon when OpenAI refuses the review).

## 0.3.8 (2026-12-07)

Fixed

- The next Update removed a copy that a stopped run had recorded, using `sudo rm` on the recorded path, before it checked that path on disk. The record is a file you can write (found in the marketplace review of 0.3.7). Now `/var/cache/omabump` and the copy's run directory must both be root-owned directories, not links, that no other account can write to; otherwise the path is named with no command to run, and root removes nothing there. A `/var/cache/omabump` that `stat` cannot read stops the run with the error instead of an offer to `rm -rf` it.

## 0.3.7 (2026-12-07)

Fixed

- Update staged the verified package by its file name in the shared `/var/cache/omabump`, under a lock in your own cache only, so an update of the same package from another account could replace or remove the copy between its checks and pacman (found in the marketplace review of 0.3.6). Each run now stages in a root-owned directory of its own, `/var/cache/omabump/run.XXXXXXXXXX`, made by root in a `/var/cache/omabump` that must be root's and writable by root alone (otherwise the run refuses and stages nothing). Cleanup removes only that run's copy and then its empty directory.

## 0.3.6 (2026-12-07)

Fixed

- A pacman.conf that pacman-conf could not read (an Include only root can read, a timeout) was taken for "no Omarchy repo", and Build now went on without asking the repo whether it already had that release signed. It now counts as a failed repo: no Build now, and the refusal says to fix pacman.conf.
- An `insecure` in `~/.curlrc` turned off TLS verification for Omabump's downloads; they now pass `--no-insecure` (the file's proxy and CA settings still apply).
- The omarchy-pkgs clone's http settings from your git config (a proxy URL with a password, an extra header) were passed on git's command line, which every user can read; they now go through git's environment. Replace refs in the clone, or in Omabump's own clone, can no longer swap the tree a pinned commit names, and a caller's `git -c` no longer reaches the clone.
- A feed version Omabump refused was printed with its control bytes.

Changed

- The list of hosts a check contacts names the CLI tools' feeds too, and Remove says that Build now's build dependencies stay installed.

## 0.3.5 (2026-12-07)

Fixed

- A row with both Update and Build now pushed its mute button past the row's right edge. The newer version under the buttons now gives way with an ellipsis; the row's card has it whole.

Added

- `tests/e2e/lab shots` drives the panel in the lab VM through ten row states (open, keyboard, hovered row, hovered button) and writes a contact sheet and the preview image.
- `tests/e2e/lab shell-check [--update]` brings the lab VM to current Omarchy and checks that the panel loads without QML warnings, opens, moves its selection and shows its cards. `tests/e2e/weekly` runs it from a user timer (`tests/e2e/systemd/`) and keeps one GitHub issue open while it fails.

## 0.3.4 (2026-12-07)

Changed

- A row's details and a button's hint open as a card beside the panel, on the side with room (below the row when neither side has any), instead of a tooltip over the rows. The row's card lists the installed, repo and vendor versions in the row's colours, one note, and the action with its key. Nothing opens until the pointer or the keyboard picks a row.
- Under a selected row's buttons the second line shows only the newer version, so Update and Build now no longer cover it; the installed version is in the card.
- With Build now turned off, its hint says so plainly: "Build now is off: it builds here, without Omarchy's signature. Press for details".
- A new preview image.

## 0.3.3 (2026-12-06)

Changed

- The omarchy-pkgs pin moves from `a4a3f95` (2026-11-27) to `cc0fd12` (2026-12-03), the first move by the live canary's pull request, here asked for by hand: Build now built `crush-bin` at both commits. In the code Build now runs, `bin/sync-upstream` now lets a recipe's hook name a `pkgrel` for a rebuild of the same version, and a release download is retried when GitHub's signed link has expired.
- `tests/e2e/lab` holds the lab VM's lock while it runs, and `down` leaves the guest off.

## 0.3.2 (2026-12-06)

Fixed

- While Omarchy's repo database could not be read, a row turned "ahead of the repo" and Build now could install an unsigned local build of a release the repo already had signed. An unreadable repo is no longer read as "the repo has no such package": the row is not ahead, shows the repo's error, and `bin/omabump-install --build` refuses until the repo answers. A machine with no `[omarchy]` repo at all can still use Build now.

Added

- Status rows gain `repoFailed`: true when `repoVersion` is empty because the repo could not be read. `schemaVersion` stays 1.

Changed

- The omarchy-pkgs pin moves only when it stops building. A weekly live canary runs Omabump's own code against the real mise, every feed in `apps.json` and Build now at the pin; when the build fails at the same pin twice in a row and a newer commit builds, a pull request moves `pins.json`. The weekly "changes since the pin" issue is gone; `pin-watch` runs by hand.
- `tests/e2e/lab` runs the unmodified plugin end to end in a lab VM against a fake Omarchy repo, vendor feed and omarchy-pkgs.

## 0.3.1 (2026-12-04)

Fixed

- mise 2026.12.2 has no `ubi` backend and refuses any call that names it, so every mise row read "Update check skipped: mise ls --backend failed". A backend mise refuses by name is now left out and the others are asked again; any other failure still skips the check and says so. A mise that has `ubi` is asked as before.

## 0.3.0 (2026-11-28)

Added

- Omabump follows the language picked in Omarchy under Setup > Region > Language, and switches with it without a shell restart: the panel, the bar tooltip, `status` over IPC and the notifications. It ships English, Ukrainian and Russian in `i18n/`; another language reads English, and adding one is one file, `i18n/<code>.json`.
- Status rows gain `noteParts` and `buildNoteParts`, and `omarchyPkgs` gains `noteParts`: the English `note`, `buildNote` and `omarchyPkgs.note` as a list of `{key, args}`, which the panel words in the user's language. The English fields stay as they were, and `schemaVersion` stays 1.

Changed

- The panel no longer reads a note by its English words: a recipe's release-age hold is shortened to "Build now from <date>" by its key, and its end is written in the language's own way. A status.json from an older checker shows its English notes as they are, unshortened, until the next check.
- `bin/omabump-install` and `bin/omabump-check` print English to a terminal as before; only notifications are translated. On Omarchy before 4.5.0, which has no translation support for plugins, the panel stays English and works as before.
- In a right-to-left language the header's tooltips open towards the card, and the arrow before a newer version points the other way.

Fixed

- A notification whose title starts with a dash (an app label, a translation) is no longer read by `notify-send` as an option.
- An `apps.json` `selfUpdate` text of `-n` or `-e` is shown instead of being swallowed.

## 0.2.0 (2026-11-28)

Added

- Build now, for the window when the vendor has released an app and Omarchy's repo has not caught up. It builds Omarchy's own recipe on this machine from the pinned omarchy-pkgs commit and installs the result with `sudo pacman -U`. Omarchy's repo usually follows within the hour, but measured delays are hours for some apps (Claude Code about 3.5 h, Codex about 16 h, Pi about 25 h). The package is not signed by Omarchy, the recipe's code runs as you, and the build takes minutes.
- Build now is off by default. The setting is `buildAhead` ("Build now" in the panel's settings); `omarchy bar set io.github.vladkarok.omabump buildAhead true --json` turns it on. `b` on a row, or its Build now button, first says what it does and that it is off, then turns it on, then builds. The footer lists `b` only on a row that offers it.
- `bin/omabump-install --build <pkg>` is Build now. `--switch` now also works on rows from Omarchy's repo, and `--switch --build` is refused.
- Two levels of news. A release only the vendor has shows its `→ <version>` in the theme's warning colour and counts apart in the header (`2 updates · 1 ahead of the repo`), the tooltip and the IPC status. The bar icon turns the warning colour when only such rows exist, and "Bar icon only when updates exist" shows it for them too. Mute and skip apply to both levels.
- A second notification, low urgency and once per vendor version: `<App> <version> released`, "Not in Omarchy's repo yet. Build now is available." It is sent only while `buildAhead` is on and Build now could run for the row.
- Status rows gain `vendorVersion`, `ahead`, `buildable`, `buildNote` and `buildNoteFrom`.
- An `apps.json` entry on the `repo` route can say `"build": true` to let Build now build its recipe, and its `feed` is optional: without one the repo's version is the only newest one and the row is never ahead.
- Build now verifies a recipe's signed sources (Claude Code's) in a keyring made for the build, holding only the keys the recipe ships at the pinned commit. Your own keyring is not used, there is no keyserver lookup, and `--skippgpcheck` is never passed.

Changed

- Omabump no longer builds on Update. Update installs the signed package from Omarchy's repo for every app Omarchy packages (the `repo` route), with the checks of 0.1.19: sha256 against the repo's database, signature by a key pacman's keyring trusts, `pacman -Qp`, root-owned files, the signature again on the staged copy. The desktop apps that had the `omarchy` route take it too.
- A repo row's `installable` means Update can run now: the repo's package is newer than the installed one. A current repo row has `installable: false` (0.1.19 wrote true). `updateAvailable` is also true while the row is ahead, and `latest` is the vendor's version while ahead.
- A repo row installed under another package name now notifies, since Update replaces it, and offers Switch.
- `omarchyPkgs.error` fails the check only while an unmuted row is ahead; it used to fail it unless every omarchy row was muted. With `buildAhead` off the check never clones or fetches omarchy-pkgs.
- The release-age hold of a recipe now reads `omarchy-pkgs holds new releases for <N> h, Build now from <date>`.
- The local refresh also runs while only ahead rows exist, and re-derives a repo row from the stored `repoVersion` and `vendorVersion`, so installing the repo's package or a built one clears the row.
- `Show CLI tools` is the setting `showCli`, and the checker's flag is `--no-cli`. The pin-watch report treats the variables of a recipe's upstream watch (`_build`, `_hash`, `_npmver`) as routine syncs, and reads "shipped app" as an entry with `"build": true`.
- The description in `manifest.json` says what the plugin does now: what is newer in Omarchy's repo, at the vendor or in mise, and updating that one app.
- `cursor-cli`, `muse-code` and `deepseek-dsh` have no feed any more; they read omarchy-pkgs' master PKGBUILD for one, which showed what the repo was about to ship. Their rows are never ahead.

Fixed

- Switch on a repo row refuses a package older than the installed one, and both package names are read again right before staging.
- When a switch leaves the old package installed beside the new one, the run says so and prints the `sudo pacman -R` to run.
- The installer says "run Update again" or "run Build now again" when pacman's lock stops staging.
- Both package names are read once more with the copy staged and checked, right before pacman, so a package another pacman installed while sudo waited for the password is not taken back down.
- Build now refuses when Omarchy's recipe reaches only a release Omarchy's repo already has (the vendor's newest is still held): that one is Update's, signed.
- A skipped version with an epoch (`1:2.0-2`) no longer hides a later release the vendor names without one (`3.0`).
- A package file an earlier run kept for a retry (you answered no to pacman, or it failed) is removed from `~/.cache/omabump/packages` after a week, at the next successful install; it stayed for good.
- A local refresh that finds a row behind the vendor's release again asks for a full check, which reads the recipe.

Removed

- The `omarchy` route. `"source": "omarchy"` in your own `apps.json` is still read, as `repo` with `"build": true` unless the entry sets `build`.
- Compatibility: a `showMise` in `shell.json` counts while `showCli` is absent, and the panel's next settings write stores `showCli` and drops it. `--no-mise` stays as an alias of `--no-cli`.
- Status rows no longer carry `muted`, `request` and `recipe`, which no panel read. `schemaVersion` stays 1, and a panel still loaded from 0.1.19 reads the new file.
- The note `Installed as <name>; Update from Omarchy's repo replaces only <pkg> itself`.

## 0.1.19 (2026-11-27)

- The coding agents Omarchy now installs as packages are back in the CLI section. Omarchy's migration of 2026-11-23 moved them from mise to its pacman repo, and Omabump listed only mise tools there, so the rows went. Twenty packages have a row, each with Update. The mise rows stay for a tool your own mise config asks for.
- A new route, `repo`, which those twenty rows take: Update installs the package from Omarchy's own repo [omarchy], which follows the vendors within the hour, instead of building a recipe. The repo's database is unsigned, so it only names the file; Update checks the download's sha256 against it, its signature with gpg in pacman's keyring, which must be by a key that keyring trusts (`pacman-key --verify` lets a good signature by an untrusted key through), and its name and version with `pacman -Qp`, before the usual staging and `sudo pacman -U`; the staged copy's signature is checked again before pacman opens it. No code from omarchy-pkgs runs. When the vendor is ahead of the repo, the row shows the update without an Update button or a notification, and says "Not in Omarchy's repo yet", until the repo has it. A repo row notifies only for an update its Update can install: not when this machine has no [omarchy] repo, the repo has no such package, or the app is installed under another package name, which the route does not replace (that row has no Update either).
- An omarchy row's Update installs the repo's package the same way when the repo already has the vendor's newest release, and builds the recipe only when it does not. Such a row is then neither held by the recipe's release-age window nor without Update for a missing build tool, in the panel or in Update.
- A row of status.json gains `repoVersion`, the version Omarchy's repo has of a repo or omarchy row's package. The check reads the repo's database once, from the first https Server `pacman-conf` gives the [omarchy] repo; without that repo nothing fails, and repo rows say they have no Update.
- "Show mise tools" is now "Show CLI tools" and hides the whole CLI section, packages included. The setting's key is still `showMise`, and the checker's flag still `--no-mise`.
- An `apps.json` entry can say `"section": "cli"` to list a pacman package among the CLI tools.
- The pinned omarchy-pkgs commit moves to `a4a3f954` (2026-11-27).
- Update no longer passes `UPSTREAM_GITHUB_TOKEN` to omarchy-pkgs' sync tool. At the new commit the tool, given a token, swaps in a curl configuration of its own, which would take Omabump's HTTPS-only rule and download limits off the run.
- An `apps.json` entry larger than 64 KiB is dropped with a line on stderr. One over 128 KiB used to end every check with "Argument list too long".

## 0.1.18 (2026-11-27)

- The panel, the checks and Update work as in 0.1.17. This release moves code: the rules that make a row, the reading and writing of status.json and what each Update route can do each have one place in `bin/omabump-common`, which the check, the local refresh and the installer all use, and the panel's layout and the command lines it starts are in `Model.js`.
- A row in status.json gains `holdClause`, `unread`, `section` and `switchRoute`. No field went or changed its name, and `schemaVersion` stays 1, so a panel still loaded from 0.1.17 reads the new file, and this panel reads a 0.1.17 one.
- The checker and the installer read status.json only when it has `schemaVersion` 1 and an object for every row; a file edited by hand into another shape counts as no check. Before, only the local refresh was that strict.
- `bin/omabump-install` refuses an indicator row, and Omabump run from a local checkout, before it creates its build directories instead of after. `--prepare` and a real run take those refusals from the same code.
- When a check that is dying cannot write status.json, the last one stays. Before, an empty file could take its place.
- More of the tests run the real thing: the checker's exit codes, its `due` and `started` words and its lock waits are checked by running `bin/omabump-check`, and the rules the checker and the panel both hold (when a check counts as failed, the 30 seconds of slack, the order of the rows) are run on both sides and compared.

## 0.1.17 (2026-11-21)

- The Grok desktop app shows Grok Bot's own round mark, so it no longer looks the same as Grok CLI.
- The T3 Code mark is vertically centred and drawn a little larger, in line with the other rows.
- The fallback marks (the terminal glyph for a CLI without a logo, the window glyph for an app without one) are centred in the icon column instead of sitting off to one side.
- A local refresh no longer fails with a very large user `apps.json`: the table no longer goes to jq as a single command-line argument.
- `docs/internals.md` now says a local refresh takes `icon` and `iconLight` from `apps.json`, so a changed or removed mark shows the next time the panel opens.

## 0.1.16 (2026-11-20)

- Every shipped desktop app and mise CLI now has its own SVG mark in `assets/`, with dark and light variants where needed, instead of falling back to the generic box or terminal glyph. T3 Code and ZCode also get cleaner marks.
- A row without a custom logo falls back to a filled window glyph (`󰣆`) instead of the outlined one (`󰘔`); icons dim on muted rows and use mipmap smoothing.
- Local refreshes (`--local`, run when the panel opens) now copy updated `icon` and `iconLight` paths from `apps.json` onto existing rows, so new or overridden icons show up right away without waiting for the next hourly check.
- Updated `preview.png` and the README's supported apps list with the new icons.

## 0.1.15 (2026-11-12)

- A row held by omarchy-pkgs' release-age hold says "Held until" and the date, instead of a note cut off before it. The tooltip still has the whole note.
- The list shows its scroll bar whenever it is longer than the panel, so it says it scrolls before you scroll it.
- A desktop app without a logo shows a window mark instead of the terminal one the CLI tools have, and Omabump's own row shows Omabump's mark.
- A check is cheaper: it starts about 330 processes where it started 820, and a local refresh about 170 where it started 550. What it writes to status.json is the same.
- `bin/omabump-prompt` stays as the stub 0.1.14 left, for a 0.1.13 panel still loaded when you update; CI now runs shellcheck on it too.

## 0.1.14 (2026-11-12)

- When a check runs is decided by the checker, under its lock, instead of by each bar's panel: every minute, and when the panel opens, each bar asks `bin/omabump-check --if-due`, which runs a check only when one is due by the times in status.json and otherwise exits 76 having written nothing. The bars on several monitors now agree on when a check is due. A check killed outright is retried about five minutes after it started, by the next bar to find its lock free, instead of after ten minutes of waiting for its "checking" mark to go stale. A check that died before it wrote anything counts as failed by its attempt (`check-attempt` in the state directory), so it is retried once, not every minute. The panel shows no "Checking…" for a question that finds no check due.
- Ask agent is gone, with Copy prompt (`c`) and `bin/omabump-prompt`. It started your default coding agent on a row Omabump cannot update, and `omarchy-agent` starts most agents without their own approval prompts, so the agent could run commands on the system without asking, for a case where the row's note already says how the app updates. Such a row now has no action: `Enter` does nothing on it and the cursor's first-action logic skips it; its note and tooltip stay. Until you restart the shell after this Update, the 0.1.13 panel it loaded keeps its Ask agent; for this release `bin/omabump-prompt` stays as a stub that starts nothing and makes that row's note say to restart the shell.
- Mute and skip take the checker's word: the panel reads whether a skip applies from status.json instead of working it out with its own copy of vercmp. A skip or unskip with `K` still shows at once; a skip set by hand in shell.json, of any version but the row's newest, shows after the next check. A skip leaves the settings only once a check found it over (status.json's new `skipEnded`): before, pressing `m` or `K` on any row could delete a skip no check had read yet, such as `0.66.0` against a newest of `0.66`. The panel reads the settings with the checker's limits too (the first 200 entries, only skip versions it accepts), so it no longer shows a row as quiet that the checker notifies about.
- Omabump's own Update rolls back plainly: when the fast-forward or the validation fails, or the run is stopped before the validation passed, it resets the clone with `git reset --hard` and `git clean -fd` and says the old version is still installed. What still holds: the clone ends at the installed commit or at a released, validated one; Ctrl-C, a closing terminal or a `kill` of the installer during the merge or the validation waits for that step to end and then rolls back, so a rollback never races a merge still running; neither cuts the rollback short, so it finishes and says how it went; `git clean` never takes `-x`, so your ignored files stay; and the clean-tree checks see untracked files even under `status.showUntrackedFiles=no`, which hid files the rollback then deleted. What no longer does: a rollback after a merge that git itself failed part way no longer removes the files that release added that git ignores.
- The tests run in parts: `tests/run.sh --list` names them (unit, model, qml, check, install, pin-watch), `tests/run.sh check install` runs only those, each from a clean scratch directory, and each part prints its time as it ends. No argument runs them all, as CI does.
- The README is the short one now: what Update does to your machine, using it, the supported apps, adding an app. How it works inside, from the check's schedule and exit codes to the security model and the full apps.json reference, moved to [docs/internals.md](docs/internals.md). The development notes no longer say CI runs `py_compile`, which it does not, and say which tools a missing test skips for.
- Less code behind the panel: the JavaScript port of vercmp and its 310-row parity table, the panel's own check schedule, and some of the tests that only read source text are gone.

## 0.1.13 (2026-11-12)

- The CLI rows come from the list in apps.json alone: Omabump no longer reads Omarchy's menu and the `~/.local/bin` wrappers to find agents. Omarchy 4 renamed the menu's entries and stopped writing those wrappers, so the search found nothing there and the panel said "Agent discovery: … lists no entries". The list gains the agents it lacked: Kilo, Kiro CLI, Devin CLI, DeepSeek Harness, MiniMax Code, Command Code, Freebuff, Muse Code, and Omarchy's Kimi package under Kimi CLI. An agent Omarchy adds later shows once apps.json, or your own, names it. An entry's `command` field went with the search, and so did hiding a row by Omarchy's command name: `{"pkg": "mise:grok", "disabled": true}` no longer hides Grok CLI, its own `mise:grok-cli` does.
- voxtype-bin is no longer in the list; `omarchy update` updates it as before. Its recipe is the heaviest of these apps' and changed often enough that keeping Update working took a plugin release each time (0.1.5, 0.1.8, 0.1.11, 0.1.12), for a lead of hours: the recipe holds a new release for 24 h, then the [omarchy] repo follows. A row without Update would show GitHub's newer version for that day with nothing to do about it, and dictation is now a choice of three in Omarchy. The build keyring 0.1.12 added for its signed downloads goes with it. To keep a row, add `{"pkg": "voxtype-bin", "label": "Dictation (voxtype)", "source": "indicator", "feed": {"type": "github-release", "repo": "peteonrails/voxtype"}}` to your own apps.json.
- An indicator row whose package one of pacman's repos has says "Updates with omarchy update", as an AUR one installed from the AUR already did.
- An Update of a mise tool that did not make the new version the active one now fails. It said so and then ended as a success.
- A check no longer spends GitHub's last 20 unauthenticated API calls on a batch of mise tools: with 20 left and 17 tools on GitHub it asked about all 17. Each tool now counts, and those past the reserve keep the last check's versions and say why.
- A check that runs while pacman is replacing a package keeps that package's row, marked failed and read again by the retry five minutes later, instead of dropping it.
- The panel's header says "N updates" for the rows with an Update button only, as the bar icon counts them. Newer releases Omabump does not install read "N newer, no Update here". The list follows: a new version is red only on a row with an Update, and plain where it is held, updated elsewhere or has no install path.
- Less work in the background: the offline refresh of the installed versions, every 5 minutes on each bar, now runs only while the bar counts an update, and when the panel opens, as before.
- The check interval is at least 5 minutes. It was one, and set that low by hand it meant a full check every minute. The shell's settings page words the toggles as the panel does.
- The weekly pin-watch issue keeps a recipe's diff inside its code block when the recipe has a line of three backticks of its own; such a line closed the block, and the rest of the diff then read as the issue's Markdown, mentions included.
- Removed: the `recipeCommit`, `recipeFetch` and `recipeNote` options of apps.json, which no shipped row has used since 0.1.4, and the handling of a status.json written by 0.1.1 or older.

## 0.1.12 (2026-11-12)

- Update works for voxtype-bin again. The omarchy-pkgs pin moves from c1f46a3 (2026-11-01) to a988526 (2026-11-12), the merge of [omarchy-pkgs#2518](https://github.com/omacom/omarchy-pkgs/pull/2518). The recipe now downloads a GGUF worker for every voxtype binary, checks its signature like the binary's, and installs it beside the binary; requires `vulkan-icd-loader` on x86_64, which the workers of the Vulkan and ONNX binaries link; and ships voxtype's Settings panel for Omarchy in `/usr/share/voxtype/omarchy-plugin`. To lay the panel out, `package()` runs `scripts/stage-omarchy-plugin.sh` from voxtype's source archive, whose signature the recipe checks too; in 1.2.1 that script only copies files into the package. Nothing else Update runs differs between the two pins: `bin/sync-upstream` and the helpers it names are the same files, and the other shipped apps' recipes changed only in the lines a sync rewrites. The pin is hours old, not the three days the weekly pin report waits for, because that one recipe is all that changed and it was read in full. The `updateBlocked` entry from 0.1.11 is gone.
- Update of voxtype-bin no longer needs voxtype's signing key in your keyring. The recipe checks a PGP signature on every file it downloads, and makepkg looked for the key in your own keyring: without it there, the build stopped at "unknown public key", after the downloads (so the Update 0.1.11 turned off could install a 1.2.1 without workers only where the key was). Since omarchy-pkgs c05469c8 a recipe ships the keys it trusts as `keys/pgp/<FINGERPRINT>.asc`, and omarchy-pkgs' own builds import exactly those. Update now does the same: the build gets a keyring of its own in `~/.cache/omabump/gnupg`, made from the files `validpgpkeys` names at the pinned commit, each of which must hold that one key and nothing else, and removed after the build. Your keyring is neither read nor changed, no keyserver is asked, and with that keyring makepkg signs nothing (`--nosign`). The run names the keys the build trusts, under `--prepare` too. A recipe that lacks the file of any key it trusts builds with your keyring, as before.

## 0.1.11 (2026-11-12)

- Update is off for voxtype-bin until [omarchy-pkgs#2518](https://github.com/omacom/omarchy-pkgs/pull/2518) is merged and pinned. Since voxtype 1.2.0 every voxtype binary runs GGUF models, its new default Parakeet model among them, through a worker binary shipped beside it (`*.gguf-worker`), and the recipe at the pinned omarchy-pkgs commit lists only the files 1.1 had. Every file that recipe names still exists in the 1.2.1 release, so the build does not fail: once the recipe's 24-hour hold on 1.2.1 is over (2026-11-11 21:23 UTC at the earliest), Update in 0.1.10 and older builds and installs it without its workers. If you ran that Update, `sudo pacman -S voxtype-bin` puts the repo's package back. The row still shows its versions and notifies; Update and Ask agent are gone, and the row says why. `omarchy update` installs 1.2 as soon as the [omarchy] repo has it.

## 0.1.10 (2026-11-08)

- Update refuses a package whose files pacman would install with an owner other than root. pacman installs each file with the numeric owner its package records, and a vendor archive unpacked without `--no-same-owner` keeps the IDs of the machine that packed it: omarchy-pkgs found 222 files of bitwarden's aarch64 build owned by 1001:1001, which on your machine is the second account, able to replace them. Every file must be root's, in group root, tty, ftp or games, the rule omarchy-pkgs' own builds follow since 98353c6b. Update builds newer releases than theirs, here, so it checks for itself: a vendor download before sudo (and under `--prepare`), and every staged copy, built or downloaded, again. The message names the first entries and their owners, and the package stays in `~/.cache/omabump/packages`. omarchy-pkgs' builds of all its other packages pass.
- The weekly omarchy-pkgs pin report ([#2](https://github.com/Vladkarok/omabump/issues/2)) no longer flags what an Update would not do differently after a bump. It follows the files `bin/sync-upstream` and the shipped apps' hooks name in code, through what those name, at the pin and on master, instead of all of `helpers/`; the rest, such as `artifact-helpers.sh` and `package-owners.sh`, is omarchy-pkgs' build and publish tooling, listed but not counted. Should that code start computing a helper's name, every helper counts again. A file the blob-less clone fails to fetch now fails the run; before, a recipe could read as unchanged and the issue close. grok-bot's `_commit`, which its hook points at Cursor's newest build on every Update, counts as routine, as pkgver does. The pin stays at c1f46a3: nothing Update runs has changed since.

## 0.1.9 (2026-11-08)

- A GitHub release feed (T3 Code, Hermes, voxtype, Omabump itself) no longer fails the check when github.com's release pages fail. On 2026-11-08 they answered 504 for minutes, cached at GitHub's edge, while the REST API answered: a feed now asks the API's latest release when the `/releases/latest` page gives no answer, a 5xx, a 403 or a 429, one unauthenticated call. Those 60 calls an hour per address are shared with everything else here that calls the API without a token, mise in your terminal included, so the fallback first reads `/rate_limit` (not counted) and leaves the last 20 alone.
- The check leaves those last 20 calls alone for mise too. While fewer are left, or GitHub does not say, it does not ask mise about the tools whose versions come from GitHub (aqua, github and ubi backends), and their rows keep the last versions found and say why. Unless mise sends a token of yours: then its calls count against your account's 5,000 an hour. A check reads `/rate_limit` once and counts what its mise rows and fallbacks may spend. The error no longer reads "has no latest release (504)" for a page that failed: it names what github.com and the API answered.
- The README's new "GitHub API calls" section lists every call Omabump makes to GitHub's API and when.

## 0.1.8 (2026-11-02)

- Update works for voxtype-bin again. The omarchy-pkgs pin moves from eba2a95 (2026-10-13) to c1f46a3 (2026-11-01), which has omarchy-pkgs#937: the recipe's install script hands the active backend from `pre_upgrade` to `post_upgrade` through `/run/voxtype-backend-upgrade`, which only root can write, and installs only a binary from `/usr/lib/voxtype`. The `updateBlocked` entry from 0.1.5 is gone.
- OpenClaw's row has no Update. omarchy-pkgs made the `openclaw` package the seed of a copy in `~/.openclaw` that updates itself (omarchy-pkgs#797), which Omarchy's migration 1792334754 sets up. Update built the package from the pinned recipe: at the old pin it put OpenClaw back in `/usr`, ahead of that copy on PATH, and at the new one it would take OpenClaw out of `/usr` on a machine that still runs it from there. Once the copy is there, the row shows its version, read from its `package.json` without running it, against npm's newest, says "Updates itself: run openclaw update", and notifies once per release, as T3 Code's AppImage row does. While only the package is there, the row says Update is off and why. New `apps.json` fields `npmPackage` and `selfUpdate`. A self-updating row's notification now ends as its note does ("Updates itself: open T3 Code to update.").
- Grok's newest version comes from Cursor's update feed, as its recipe's watch now does; Cursor's apt index, which the row read before, can lag it. On an Update the recipe's hook downloads both architectures' packages to hash them, about 210 MB more.
- What else the bump brings: routine version bumps, Hermes on aarch64 (still no upstream watch, so still no Update), and in `bin/sync-upstream`'s helpers GitHub requests over HTTP/1.1 with retries and at most 30 s per attempt; the rest of what changed in `bin/` and `helpers/` is the [omarchy] repo's own build and publish tooling, which Update does not run. Every recipe's version bump now merges once CI passes.

## 0.1.7 (2026-10-23)

- A new agent CLI release shows and installs as soon as its source has it. Finding it no longer goes through mise's versions host, which listed Codex 0.164.0 more than nine hours after its release while T3 Code already offered it: mise asks each installed tool's own source, one light request per tool (GitHub's `/releases/latest`), cached for an hour. Update now installs exactly the version the check found (`mise install <tool>@<version>` instead of `mise up`, which still runs when a lockfile keeps the old version active), through the host unless you turned it off, so it no longer pulls GitHub's 45 MB list of Codex releases, which timed out with 504s, and needs no GitHub API request while the host answers. The check leaves alone the tools Omarchy's config names but you have not installed (`MISE_DISABLE_TOOLS`) and runs `mise ls` offline, which cut its GitHub requests from about 14 an hour to one per installed tool. mise's install counter is off. Without a GitHub token the requests count against GitHub's 60 an hour per address; the README says how to give mise one.
- A pinned or ranged mise tool whose version list could not be fetched (a rate limit, a 504) reads as a failed check, not as current.
- A check that failed (offline after a resume, a feed that timed out) is tried once more 5 minutes after it started instead of an hour later. Only once: a retry that fails waits the usual interval. status.json gains `retry`; `bin/omabump-check` gains `--retry`.
- The panel's cursor follows the pointer onto a row again when one fast move lands there, which 0.1.6 missed. A pointer at rest still moves nothing, now also when the card moves under it (a bar at the bottom or a side, as the content grows) or when it rests on a section header while the list scrolls. The rule is in `PointerGate.qml`, and `tests/tst_pointer.qml` runs it under qmltestrunner.

## 0.1.6 (2026-10-23)

- The panel rereads installed versions between checks, offline (mise with `MISE_OFFLINE=1`): when it opens (or it runs the full check, when one is due) and every 5 minutes (`bin/omabump-check --local`). An app updated outside Omabump, by `omarchy update` or an Omarchy wrapper updating a mise CLI on launch, no longer keeps offering an Update that is already installed; nor does Omabump's own row after `omarchy plugin update`. A version the refresh cannot judge alone (past the newest known one, a mise tool at another version, a new app) shows "Not checked yet" and starts one full check. status.json gains `inventoryAt`; a check that meets a local refresh waits for it.
- Update no longer ends in a red "Failed" when the version the panel offered is already installed: it says so, refreshes the panel and succeeds. When the route cannot reach the version the panel showed, it fails naming both versions. Omabump's own Update ends the same way. On vendor rows, a missing checksum no longer fails an Update with nothing to download. `--prepare` prints the decision and stops where a real run would: a refusal by Omabump's rules prints `Would refuse: ...` and exits 0, while a failure (a download, a build, git) still exits 1.
- T3 Code shows again after Omarchy's migration 1792345511 replaced its package with T3 Code's self-updating AppImage: the row reads the AppImage's version with 7z (optional dependency `7zip`), without running it, and offers no Update, Switch or Ask agent, since the app updates itself; the installer refuses it. A nightly or unreadable version is shown but not compared, and counts as unchecked. The local refresh follows the app's own updates. New `apps.json` field `appImage`; status.json rows gain `selfUpdating`.
- The panel's cursor stays on its app when the rows change under it (a check, or the refresh on open), or, until you move it or act on a row, goes to the first row with something to do, and scrolls into view: Enter no longer does nothing, or acts on another app, right after the panel opens. A pointer at rest over the rows no longer pulls the cursor to its row when they are rewritten.

## 0.1.5 (2026-10-20)

- Update is off for voxtype-bin until omarchy-pkgs#937 is merged and pinned. Its recipe's root install script hands the active backend from `pre_upgrade` to `post_upgrade` through `/tmp/.voxtype-backend-upgrade`, and another local user can plant that file to have their own executable installed as `/usr/bin/voxtype` (reported in the marketplace review, omacom/omarchy-plugin-marketplace#10910). The row still shows its versions and notifies; Update and Ask agent are gone, and the row says why.
- A new `apps.json` field, `updateBlocked`, turns Update off for a row with a reason; the checker marks such rows `blocked` in status.json and `bin/omabump-install` refuses them.

## 0.1.4 (2026-10-16)

- The omarchy-pkgs pin moves from 2c1d7c0 (2026-10-01) to eba2a95 (2026-10-13). T3 Code 0.1.0 renamed the compatibility libraries inside its AppImage, and the old recipe's check stopped the build ("Unexpected files in the AppImage's usr/ tree"); the new recipe accepts the new names, which are still left out of the package.
- Grok's recipe is omarchy-pkgs' own now (PR #725 was merged), with its own watch on Cursor's apt index; the `recipeCommit` entry in apps.json is gone.
- What else the bump brings: routine version bumps, LM Studio's recipe adds aarch64 (on x86_64 its sync also downloads the arm64 AppImage to hash it, about 1.3 GB), and `auto_merge` in omarchy-pkgs for most of these recipes, so the [omarchy] repo follows their vendors within hours. The code Update runs (`bin/sync-upstream`, `helpers/`) changed only where no shipped app reaches it. Hermes still has no upstream watch, so it still has no Update.

## 0.1.3 (2026-10-10)

- The panel reads the shell palette as `Commons.Color`. qt6-declarative 6.12 ships a QtQuick `Color` type that shadows the Omarchy shell's palette singleton, so the panel background and the accent resolved to undefined and the shell log said "Unable to assign [undefined] to QColor". Same fix as Omarchy's own plugins (basecamp/omarchy#14553).

## 0.1.2 (2026-10-08)

Worth knowing before you update:

- The default check interval is one hour (was 15 minutes). A setting you chose stays.
- Agent CLIs: mise runs with `MISE_MINIMUM_RELEASE_AGE=0` in the check and in Update, as Omarchy's own wrappers and `omarchy update` do, so a new release shows and installs at once instead of after mise's cooldown.
- Skip is Shift+K only; with CapsLock on, `j` and `k` move the cursor.
- `bin/omabump-check` exits 75 when it ran no check: without `--wait` when another check holds the lock (it used to exit 0), with `--wait` when its wait passes 11 minutes. One line on stderr says so.
- status.json has `"schemaVersion": 1`, and a row's `note` no longer carries "Installed as X, switch to Y": that comes from `installedName`, `switchable`, `updateAvailable` and `installable`. An older file is read as before until the next check rewrites it.

A failed check never reads as current:

- A `mise outdated` that failed without an error message (killed by its timeout) aborted the whole check, and an Update of a mise row stopped without a word. It is now a failed check for the mise rows only.
- A failing `mise ls` (a broken mise config) emptied the CLI section and the summary said "All current". The last known CLI rows stay, marked as failed, and the panel says why.
- Offline or rate limited, `mise outdated` exits 0 and leaves the tool out, so the row read as current. mise's warning now makes it a failed check that keeps the last known version, and a pending CLI update keeps counting.
- A check that stops part way (killed, Ctrl-C, closed terminal) writes `runError` into status.json, and every bar reads it as failed, not only the one that started it. A TERM to the check's process group, as the shell's `timeout` sends it, stops a running git, mise or feed command at once, and rows are never left "checking".
- "Hide icon until an update" no longer hides a failed check. A muted row's failed check stays on its row and in the tooltip, and no longer makes the header or bar read as failed.
- A malformed `pins.json` is a pin error on the omarchy rows instead of stopping every check and install. A recipe file the blob-less clone cannot download is a check error, not "no recipe". An odd entry in mise's answer is a row error, not a crash.

Versions:

- apt indexes: a version with a Debian revision or epoch (`2.0-1`, `1:2.0`) was skipped, so an older one could read as newest, and only the first (oldest) 500 matching stanzas counted; now revisions and epochs compare and the last 500 count. A hyphenated pre-release (`2.0.0-beta1`) is still not taken for the release.
- openclaw and voxtype hold new releases for 24 h in omarchy-pkgs (`min_release_age`), and Update failed with "nothing to do" until then. Such a row says from when Update works, and notifies then.
- A pinned mise row shows the real newest release, not mise's rewritten request.
- Feeds: a regex that matched nothing, a JSON path with several values, an empty body or several JSON documents are plain errors, not the version "None", two versions run together or a bash arithmetic error. CRLF update manifests work.

Refresh and the panel:

- A check you ask for while one runs is no longer dropped: a check that starts after your request answers it. A Refresh that waited over 11 minutes behind another check says "Check not run". The widget waits for a running check only before its 10-minute deadline, and a run that merely found the lock taken no longer clears an error.
- A shell reload or a second monitor no longer starts a check when one ran within the interval, and on two monitors a Show mise tools change or a Refresh during a check runs one check after it, not one per bar.
- Turning Show mise tools on or off while another check runs gets a check after it. Notify and Show mise tools apply to checks started from a terminal or by the installer too.
- Settings stored as strings (`omarchy bar set ... notify false` without `--json`) read as booleans everywhere; the toggles and the checker used to disagree. The interval picker keeps following the setting.
- A skip ends once that version or a later one is installed, and the settings list only skips that still apply. The panel applies mutes and skips by the checker's rules. Clear removes only what it lists. The header shows "(+N muted/skipped)" like the tooltip.
- A row with no Update says so, and why, in its tooltip. The selected row scrolls into view. IPC open, toggle and settings open the panel on the focused monitor. Ask agent starts the agent through `omarchy-agent-prompt`. Dimmed text is dimmer than normal text on light themes too.
- Rows are built only while the panel shows, and a status write that changes no row rebuilds nothing.

Agent discovery:

- Wrappers are read line by line, not as one byte-exact template, and an `@version` (also one holding a colon) is dropped from the key.
- The "wrapper not recognised" warning appears only for a file that runs mise but cannot be read. Discovery reads such a file as shell: another installer's launcher, your own script, `mise` in an `echo` string, a comment or a here-document's body, and a disabled row stay silent, while mise after `&&`, `env`, `sudo -E`, `nice`, `timeout` or a runner given by path counts.
- A deeply nested menu, or a menu with no agent entries (Omarchy renamed its ids), is reported instead of crashing or silently listing none. A long line of flags no longer stalls discovery.
- Omabump's disabled mise backends include yours (`MISE_DISABLE_BACKENDS`, `disable_backends`). Update asks mise only about its own tool.
- AUR rows installed from the AUR say "Updates with omarchy update (AUR)" and offer no Ask agent: `omarchy update` runs `yay -Sua`.

Update:

- The staged copy in `/var/cache/omabump` is read by you and written by root from a file checked to be regular, so a swapped-in symlink or device cannot make root copy a file you cannot read or an endless stream. On the omarchy route it is checked against the sha256 of the package makepkg built.
- makepkg no longer installs missing build dependencies with `--noconfirm`: pacman asks for those too.
- Answering n at pacman's prompt says so, removes the staged copy and keeps the verified package for a retry. A hook failing after the install is reported as done with a warning.
- A run stopped before pacman starts removes its staged copy. A run stopped while pacman runs leaves the copy to pacman, records it and prints the `sudo rm` to run; the next Update of that app removes recorded copies first, and nothing is staged while pacman's lock file exists.
- The refresh after an Update waits for a running check instead of being skipped, so the panel no longer offers the update just installed.
- Switch, and Update replacing a package installed under another name, read the declared conflict from the recipe before building. `pacman -Qi` runs with `COLUMNS` unset, so a wrapped Provides or Conflicts line no longer hides a name.
- A self update that fails or is stopped part way rolls back fully, waits for git first, cannot be cut short by a second Ctrl-C or a closed terminal, and says whether the rollback worked. Afterwards it asks you to restart the shell, since a plugin reload can keep the old panel code.
- A `url.*.insteadOf` rule for github.com in your git config made every check re-create the omarchy-pkgs clone, and the omarchy route never worked. The clone ignores your and the system's git config, except `http.*` (proxy, CA bundle).
- After a successful omarchy install, the sources that recipe downloaded are removed; the old name-prefix guess could remove another recipe's files. Checks remove day-old scratch files a killed Update or an older release left.
- Names in `apps.json` ending in a newline are dropped (jq's `$` matched before it).

Development:

- The widget's logic moved into `Model.js`, tested with node; `vercmp` is checked against a table taken from `/usr/bin/vercmp`. tests/run.sh runs every suite (723 tests, whole checks and installs against fake tools) and reports every failure. CI installs node, pins shellcheck, has job timeouts, and a release tag must match `manifest.json` and have a CHANGELOG entry.
- README: install and usage come first, the security model states exactly what each guarantee covers, own icons go in `assets/user/` (ignored by git, so they do not block self-update), and an Omarchy channel switch is noted to put repo versions back.

## 0.1.1 (2026-10-02)

- Agent CLIs are discovered instead of listed by hand. Omarchy's migration 1790863209 moved Grok CLI from `npm:@xai-official/grok` to mise's first-party `grok`, and the row disappeared because its key was not in `apps.json`; Copilot CLI, Cursor CLI, Pi, Oh My Pi and Ori were never there. `bin/omabump-discover` now reads Omarchy's agent menu (stock and your extension) and each agent's `omarchy-mise-install` wrapper, as text, and takes the mise key from the wrapper. Known agents keep their shipped name and icon (new `command` field), new ones get a row with the menu's label, disabled rows stay hidden.
- `mise outdated` is asked only about the key each row resolved to, and only on mise's own backends (`mise ls --backend`); a tool on asdf, vfox or another plugin backend shows "Update check skipped" and has no Update.
- A failed `mise outdated --bump` call is a check failure; it used to be ignored, and the row could read as current.
- The app table is built once per run, so the check, the mise queries and the installer see the same rows.
- The panel footer and the bar tooltip say when agent discovery failed, when the discovered agents could not be merged, and when a wrapper script exists but no longer matches Omarchy's template. A missing wrapper, a symlink or a binary in its place stays silent.
- Disabling `mise:<command>` or the shipped row with that `command` hides the agent everywhere: `mise:grok` and `mise:grok-cli` both hide Grok CLI.
- A failed merge of the discovered agents keeps the shipped and user rows. Discovered agents and the mise inventory reach jq as files, so a large one no longer empties the table or the mise selection, and a failed selection is a check failure.
- Table entries need one of the sources `omarchy`, `vendor-pkg`, `mise` or `indicator`.
- Discovery hardening: menus open without blocking and must be regular files owned by you or root, menu ids match whole, labels lose control and format characters and stop at 64 characters, at most 64 agents. Python helpers run with `-I`. The installer prints labels through the terminal filter.
- Every mise call runs with `MISE_DISABLE_BACKENDS` set to asdf, vfox and every installed plugin by name (a vfox backend plugin is disabled by its own name), so no plugin script runs during a check or an update. The checked backends are aqua, github, gitlab, forgejo, npm, http, ubi, pipx and cargo, listed in one `mise ls` call.
- CLI tools whose update check was skipped count as unchecked: the summary says "All checked current, N unchecked" instead of "All current", muted or not.
- Mute a row (`m`): it stays in the list, dimmed, with no badge, count or notification until unmuted; Update still works. Stored in the widget setting `mutedApps`.
- Skip a version (`K`): that version stops counting and notifying; a newer one lights the row up again and is announced once. Stored in `skippedVersions`. pacman and feed versions compare with `vercmp`, mise and Omabump's own versions as exact strings, for skips and for notifications alike.
- The checker reads `mutedApps` and `skippedVersions` from `shell.json` itself, so a check from a terminal or after an Update honours them too.
- Omabump checks its own GitHub release, since `omarchy update` does not update plugins. A newer one, or a failed check, shows in a PLUGIN section. Update fetches the release tag into the plugin's clone, prints its log and diffstat, asks, then checks the clone did not change while it waited, fast-forwards to the tagged commit and validates it, rolling back to the previous commit on failure. A symlinked or non-git checkout says "Local checkout, update it with git".

## 0.1.0 (2026-10-01)

First release, formerly Agent Apps.

- Bar widget and panel for installed agent desktop apps and the agent CLIs mise manages: installed and newest version, update count, notifications once per new version, settings and keyboard control inside the panel.
- Background check (`bin/omabump-check`) that reads each app's newest version from the vendor's own feed (apt index, GitHub release redirect, JSON, update manifest, AUR RPC) and never executes fetched code.
- Three Update routes, run in a visible terminal by `bin/omabump-install`:
  - omarchy: Omarchy's own recipe from omarchy-pkgs, synced to the vendor's
    release with omarchy-pkgs' `bin/sync-upstream`, built with makepkg and
    installed with `sudo pacman -U`. The recipe comes from a pinned 40-hex
    omarchy-pkgs commit (`pins.json`) checked out detached; following master
    is an explicit user opt-in.
  - vendor: the vendor's Arch package, verified against the sha512 in the
    vendor's update manifest before `pacman -U`.
  - mise: `mise up <tool>`, under the same request and cooldown the check
    used.
- Switch from an AUR package name (`chatgpt-desktop`, `z-code-bin`) to the canonical package, with both install scripts printed first.
- Ask agent for rows without an install route: a plan-first prompt for the default agent, or copied to the clipboard.
- User overrides in `~/.config/omarchy/omabump/apps.json` and `pins.json`.
- `--prepare` dry run, uncompressed local builds, and cache cleanup after a successful install.

Hardening before release:

- `command` feeds run only from the user's `~/.config/omarchy/omabump/apps.json`; one in the shipped `apps.json` is refused, and the tests assert the shipped file has none.
- Text written to `status.json` and notifications has control characters removed and `<`/`>` replaced. The scripts run under `LC_ALL=C.UTF-8` (`C` without it).
- The check holds the omarchy-pkgs clone lock only while it fetches; an install in progress no longer blocks it, and the check still reports the clone as busy when an install holds the lock at fetch time.
- A feed listing the vendor package both by name and by exact url no longer yields two digests and a failed checksum.
- `tests/run.sh` (plain bash, no network) and a CI workflow running `bash -n`, `jq`, shellcheck and the tests.
- pacman always asks before it installs: neither `pacman -U` passes `--noconfirm`. The verified package is copied into the root-owned `/var/cache/omabump`, checked again there and installed from that copy, so it cannot be swapped between verification and install. `--prepare` prints these steps and calls no sudo.
- `bin/sync-upstream` and its hooks run with an HTTPS-only `.curlrc` (`CURL_HOME`), `TMPDIR` under the cache and without the release-age bypass variables; makepkg runs with a generated config whose `DLAGENTS` allow only HTTPS, with time and size limits.
- `mise outdated` is asked about the listed, installed tools only; `MISE_HIDE_UPDATE_WARNING=1` for every mise call.
- Limits: feeds are capped at 8 MB and the vendor package at 4 GB, apt indexes count at most 500 matching stanzas and validate each version before `vercmp`, versions must start with a letter or digit, hold no `..` and stay within 64 characters (`full_version_ok` for pacman versions), and the shell runs the check under `timeout -k 10 600`.
- Package, installed, mise tool and git ref names from `apps.json` and `pins.json` are validated; bad entries are dropped with a message, and refs reach `git fetch` after `--`.
- git runs without hooks, fsmonitor, automatic gc or maintenance and with the `https` protocol only. The omarchy-pkgs clone fetches the pinned commit by SHA into an empty repo and is made again when its origin differs. Children (git, mise, sync-upstream, makepkg, sudo, command feeds) do not inherit the lock fds.
- Install scripts and the recipe diff shown before pacman have terminal escapes neutralised; the diff is printed without colour.
- The panel clamps the interval to 60 s to 1 day, throttles IPC `refresh` to once a minute, and loads icons only from the plugin directory.
- `&` in status text is replaced for notify-send markup, and large JSON reaches jq through `--slurpfile` instead of the command line.
- The README states each guarantee exactly: what the background check runs (mise backends, your own command feeds), where HTTPS-only applies, that a checksum proves integrity and not vendor authenticity, and where Omabump and the tools it runs write.
