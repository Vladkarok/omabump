# Omabump internals

How Omabump works inside: when it checks, what it reads, and what Update and Build now run. Installing and using it is in the [README](../README.md).

The words this page uses for the domain are defined in [GLOSSARY.md](../GLOSSARY.md), and the settled design decisions, with the reasons for them, are in [adr/](adr/).

## Contents

- [Checks and the local refresh](#checks-and-the-local-refresh)
  - [Python](#python)
  - [When a check runs](#when-a-check-runs)
  - [A check you ask for](#a-check-you-ask-for)
  - [The local refresh](#the-local-refresh)
  - [What a check writes and fetches](#what-a-check-writes-and-fetches)
  - [IPC](#ipc)
- [Exit codes](#exit-codes)
- [status.json](#statusjson)
  - [The panel's own part](#the-panels-own-part)
- [Release notes](#release-notes)
- [Mute and skip in detail](#mute-and-skip-in-detail)
- [Notifications](#notifications)
- [Languages](#languages)
- [How CLI tools are found](#how-cli-tools-are-found)
- [Update routes](#update-routes)
  - [Route facts](#route-facts)
  - [repo](#repo)
  - [Build now](#build-now)
    - [PGP keyring](#pgp-keyring)
  - [vendor](#vendor)
  - [mise](#mise)
  - [Already installed](#already-installed)
  - [Omabump itself](#omabump-itself)
  - [Self-updating apps](#self-updating-apps)
  - [indicator](#indicator)
  - [Switch](#switch)
  - [Trying a route with --prepare](#trying-a-route-with---prepare)
- [Pinned snapshots](#pinned-snapshots)
- [Security model](#security-model)
  - [Marketplace baseline](#marketplace-baseline)
  - [External services contacted](#external-services-contacted)
  - [GitHub API calls](#github-api-calls)
- [apps.json fields](#appsjson-fields)
- [Development and tests](#development-and-tests)
  - [Live canary](#live-canary)
- [Differences from the bash era](#differences-from-the-bash-era)

## Checks and the local refresh

### Python

The checker and the installer run in Python: `lib/omabump/`, standard library only, under `python3 -I`. `bin/omabump-check`, which the panel, the installer's refresh and a terminal all run, and `bin/omabump-install`, which the panel's Update and Build now run in a terminal, are launchers. Each needs `python3` 3.11 or newer on `PATH`: without it, or with an older one, it says so in one line on stderr and exits, the checker with 69 (sysexits' `EX_UNAVAILABLE`, which the panel shows as a failed check, with the line in the shell log) and the installer with 1. Otherwise it replaces itself with Python (`exec`), so the shell's deadline and a Ctrl-C reach the run itself.

Up to 0.4.0 both were bash scripts (`bin/omabump-common` held what they shared), and 0.4.0 shipped the Python checker with the bash one as its fallback. [Differences from the bash era](#differences-from-the-bash-era) lists what changed on the way.

The Python checker parses the JSON and the repo database and compares versions in process, where bash ran `jq`, `vercmp`, `sed`, `awk` and the rest for every step. On the host, a full check took 3.3 to 3.7 s in Python (0.4.0) and 7.1 to 8.3 s in bash, and started 43 processes instead of 1405; a local refresh (`--local`) takes 0.1 s instead of 1.4 s. Since the feeds are read side by side, a check takes about 0.7 s (see [What a check writes and fetches](#what-a-check-writes-and-fetches)). pacman's version comparison runs in process too (`lib/omabump/vercmp.py`, held to the real `vercmp` by its unit tests).

### When a check runs

Each bar asks `bin/omabump-check --if-due` once a minute, and when the panel opens, whether a check is due. The checker decides under its lock, counting from the last check's start in status.json, which all bars share, or from its own last attempt when that run wrote nothing (it counts as failed, and its retry as the retry). A check is due an interval after the last one started, less 30 seconds of slack, so the bars on several monitors agree on one check.

A check that failed (the summary says "Check failed": offline after a resume, a feed that timed out, a run that stopped early) is tried once more about 5 minutes after it started, instead of a whole interval later. If that one fails too, the next check comes the usual interval after it, so an outage, or a GitHub rate limit that lasts the hour, is not asked again every few minutes. A muted row's failure earns no retry. A check killed outright leaves status.json marked as checking; the panel shows it as checking for up to 10 minutes, but the next bar to ask finds the lock free, so it knows the run is dead and retries it on the same 5-minute schedule.

### A check you ask for

A check you ask for with a click or `r` while one runs is not lost: a check that starts after your request answers it (yours, or another bar's, the timer's or a terminal's that ran after the one you waited for). Several bars that ask at once get one check between them when it completes. The bar runs it as `bin/omabump-check --follow` (see [Exit codes](#exit-codes)). IPC `refresh` does the same unless it is throttled (see [IPC](#ipc)). A second Refresh while the bar still waits is answered with the first; when another check answers the first, the bar asks once more, since that check may have started before the second. If the running check holds its lock for over 11 minutes, yours is not run, and the panel says "Check not run: another check held the lock for over 11 min" until a later check completes. The timer's own check skips while any check runs. Turning Show CLI tools on or off also checks again, after any check in progress.

### The local refresh

Between checks, apps also change outside Omabump: Omarchy updates a mise CLI when it launches, and `omarchy update` runs `mise up` and pacman. So the panel rereads the installed versions, offline, when it opens (or runs the full check instead, when one is due) and, while the bar counts an update or a release ahead of the repo, every 5 minutes: with no update shown there is nothing a refresh could take back, and nothing runs between checks. That local refresh reads `pacman -Q`, `mise ls` (offline), Omabump's own `manifest.json` and a self-updating app's AppImage version, as the check reads them; it keeps everything else the last check found, except each row's `icon` and `iconLight`, which it takes from `apps.json` again, and never notifies.

Each row is derived again by the check's own `row.derive`, from the installed version and the stored readings (`local.Kept`) in place of the fetched ones (`check.Fresh`): a repo row from the stored `repoVersion`, `repoFailed` and `vendorVersion`, so an install of the repo's package, or of one Build now made, clears the row without a check. Update's and Build now's own reasons (Update off, missing tools) are read again; the recipe's reason (`buildNoteFrom` `recipe`) is kept as the check left it. A version it cannot judge on its own (past the newest known one, a mise tool at another version, an app new since the check or moved between package and AppImage) shows "Not checked yet" and starts one full check. Another package name, or a mise tool that reached the newest known version, shows as read and starts one too. It never moves "checked N min ago" or puts off the next check.

### What a check writes and fetches

A check writes status.json twice: at its start, with every row of the last check flagged `checking` (the panel shows each as being checked), and at its end. A run that stops early (an error, or TERM, INT or HUP) writes it once more on its way out: the rows it read, the rest as the last check left them, none flagged, and `runError` saying it stopped. Every write makes every row's view again, and every bar's panel rereads the file, so each panel reloads twice a check. Up to 0.6.0 the check wrote the file after every row as well: 18 writes and 18 reloads per bar for 16 rows.

The feeds are read side by side. Before any row is derived, the check starts one curl for the first download each installed app's feed makes (`feeds.feed_request`) and, when a repo row is installed, one for Omarchy's repo database once `pacman-conf` has named its server. It reads them all under one selector (`procs.start` and `procs.collect`, each curl with the limits `procs.run` gives it, at most 16 at once), and the rows take those answers as they come to them (`Net.fetch`). The requests are the ones the rows would make one after another, and only those: a feed's fallback to GitHub's API, a command feed, mise, pacman and bsdtar still run in their row's turn, one at a time.

Measured on the host with 16 rows, 20 runs each, the two alternating, with the state and cache in a scratch directory: 0.6.0 took 2.6 to 4.3 s (median 3.1 s), about 2.1 s of it in curl, one request after another. With the feeds side by side a check took 0.6 to 1.5 s (median 0.7 s) in 18 of the 20 runs; the other two took 2.5 and 4.8 s, when one download (Cursor's feed, the repo database) was that slow on its own. Both started 32 processes and made the same 17 requests.

### IPC

`omarchy-shell io.github.vladkarok.omabump status|open|close|toggle|refresh|settings`. `status` counts what the bar counts, including unchecked rows, and the rows ahead of the repo (`2 updates, 1 ahead of the repo`), and adds "(+N muted/skipped)" when quiet rows have updates, with "check failed for N muted apps" inside it when muted rows failed. `refresh` answers `throttled` and starts nothing while this bar's own Refresh check runs or within a minute after its last check ended (a run that left because another check held the lock, or never ran, does not count); during another bar's or a terminal's check it waits for that one and then checks. `open`, `close`, `toggle` and `settings` go through the shell's own panel handling, as `omarchy-shell shell toggle io.github.vladkarok.omabump` does, so the panel opens on the focused monitor (or the open one closes), whichever monitor's bar received the call.

## Exit codes

Run by hand, `bin/omabump-check` exits 0 when it ran a check, 75 when it did not because another check holds the lock (one line on stderr; `--wait` runs one after it instead, and exits 75 if that wait passes 11 minutes), and anything else when the check failed (status.json's `runError` says how). `--if-due --interval SEC` runs a check only when one is due, SEC after the last one started, or the retry of one that failed (saying `due` on stdout first), and otherwise exits 76 having written nothing. `--follow` is the panel's Refresh: it needs a check that started after it was asked for. It waits up to 11 minutes for a check that holds the lock, without a word. Once it holds the lock, it reads `check-run` in the state directory, where every check records when it started (the boot's id and its clock since boot, which no change of the wall clock moves), whether it read the CLI tools, and then that it completed: when a check that started after the request, with the CLI tools if yours would read them, has completed, that one answers it, and it exits 77 having run nothing. Otherwise it says `started` on stdout and runs the check under the panel's deadline (10 minutes, then KILL 10 seconds later), which counts from there, so the wait never eats into it; it hands that check the lock it holds, so no other run takes it in between. Every bar that waited with it, however late it wakes, then finds that check completed and exits 77: one check answers them all. A check that exits before it completes (an error, or TERM, INT or HUP) removes `check-run`, so it answers no one (one killed outright, by KILL, cannot): each run that waited behind it runs a check of its own, in turn. If the lock stays held past the 11 minutes, it exits 77 when the check `check-run` names answers it, running or completed (one that then fails says so in status.json), and 75 otherwise. `-h` is `--help`. `--help` prints the usage and what each mode does. A check that finds a local refresh, or an `--if-due` run still deciding, holding the lock waits for it (at most 130 seconds) and then runs. `bin/omabump-check --local` is the local refresh: it exits 0 when done, 80 when a change needs a full check, 81 without a finished check's status.json to start from, 82 while pacman is mid-transaction (it writes nothing then), and 75 when a check or another local refresh holds the lock. What `bin/omabump-install --prepare` exits with is under [Trying a route with --prepare](#trying-a-route-with---prepare).

## status.json

The last check's result is `~/.local/state/omarchy/plugins/io.github.vladkarok.omabump/status.json`, with a top-level `schemaVersion` (2). Only `lib/omabump/state.py` writes it (`Status.to_json`, for a check and for a local refresh) and only it reads it for the checker and the installer (`status_load`): a file whose `schemaVersion` is neither 2 nor 1, or whose rows are not each an object with a `pkg`, counts as no check at all. Fields are added within a schema version, never removed or renamed.

The file has two halves. The **facts** (the top-level fields and each row's fields but `view`) are what the checker found: the checker, the local refresh and the installer read them. The **views** (each row's `view`) are what the panel shows of a row, made from the facts at every write (`lib/omabump/view.py`): the panel reads them and nothing else of a row, so every decision about a row (its section, its buttons, its second line, its card) is made once, in Python. The top-level `failures` (`state.failures`) are facts too, gathered for the panel: why the check failed as a whole, with the rows each is about. Whether one counts depends on the mutes and Show CLI tools, so both sides apply that rule: the checker to retry a failed check (`state.failure_counts`, `check_failed`), the panel to say it (`Model.failureCounts`), on the shared cases in `tests/shared-rules.json`. No presentation change in `view.py` can change when the checker retries. What the panel keeps for itself is what changes between checks: mute, skip, Show CLI tools and Build now's setting (see [The panel's own part](#the-panels-own-part)).

Who reads what:

| Reader | Reads |
|---|---|
| the checker, `--if-due` | `startedAt` (else `checkedAt`), `retry`, and whether the check failed: `failures`, the rows' `error` and `section`, `checking` (`state.check_failed`) |
| a check | the last check's rows, for what it carries over (a stale row's versions, `vendorVersion` when the feed fails, the skip it judged) and `omarchyPkgs.commit` |
| the local refresh | every fact, which it updates from the installed versions alone and writes back with fresh views |
| the installer | the row of the app it updates: `latest`, `installed`, `versionFrom`, `updateAvailable`, `vendorVersion` (`InstalledNow.panel`) |
| the panel (`Model.parseStatus`) | `schemaVersion`, `checkedAt`, `startedAt`, `checking`, `inventoryAt`, `runError`, `failures`, `omarchyPkgs.following` and `omarchyPkgs.noteParts`, and each row's `pkg` and `view` |

**A file of schema 1** (0.5.1 and before, no views) holds the same facts, and is no check of this release: a check starts from its facts as from any last check's (a feed that fails keeps the last known version, a pacman transaction keeps the rows as they were) and the installer reads its row, but the checker's `--if-due` finds a check due at once, whatever the last attempt says (an older checker still running when this release came in may write one after the panel's first check left on the lock; the poll's next `--if-due` run writes it anew), `--local` exits 81, and the panel, which reads such a file as none, starts a check at once (`Scheduler.js`'s `checkOutdated`), which writes the file anew (`state.status_load`'s `current`). A panel of 0.5.1, still loaded after an update of Omabump until the shell restarts, reads a file of schema 2 as before: it never looked at `schemaVersion`, and every fact it read is still there.

Top level:

| Field | Meaning |
|---|---|
| `checkedAt`, `startedAt` | when the last check ended, and when the last (or running) one started |
| `checking` | true while a check runs; a killed run leaves it, and `startedAt` tells the panel the run is stale |
| `inventoryAt` | when the installed versions were last read: a full check's start, or a local refresh |
| `runError`, `retry`, `miseError` | why the check failed as a whole; whether it was the retry of a failed one (`--if-due` chose it, or `--retry` said so); why mise's inventory could not be read |
| `omarchyPkgs` | `{commit, following, error, note, noteParts}`: the omarchy-pkgs pin. `error` counts as a failed check only while a listed, unmuted row is `ahead`; `noteParts` is `note` as parts (see [Languages](#languages)) |
| `failures` | why the check failed as a whole, first first, each `{text, rows, cli}`: `runError`; `omarchyPkgs.error`, about the rows that are `ahead` (written only when there is one); `miseError`, about the mise rows that are no self-updating copy, `cli` true. One counts unless it names rows and every one of them is muted or not shown, and a `cli` one only while Show CLI tools is on: the panel says the first that counts, and the checker retries a check by the same rule |
| `apps` | the rows, in the panel's order |

A row:

| Field | Meaning |
|---|---|
| `pkg`, `label`, `source`, `section`, `switchRoute` | the entry; `section` is `desktop`, `cli` or `plugin`, and `switchRoute` whether the route installs a package by `pkg` (repo and vendor rows). Both come from the route, unless `apps.json` names the section |
| `installedName`, `installed` | what is installed, and under which name; `installed` is empty when the version is unknown |
| `latest`, `versionFrom` | the newest version the row shows and where it came from (`feed`, `repo`, `mise`) |
| `repoVersion` | the full version (`[epoch:]pkgver-pkgrel`) Omarchy's repo has of a repo row's package, empty when unknown (no repo, no such package, a database that could not be read) |
| `repoFailed` | `repoVersion` is empty because Omarchy's repo database could not be read (fetched or parsed), not because the repo lacks the package: the row is then never `ahead`, and the local refresh keeps it so. False on other rows, and missing in a file from an older checker (read as false) |
| `vendorVersion` | the feed's newest version on a repo row, empty without a feed; kept from the last check when the feed fails |
| `updateAvailable` | the installed version is behind the repo's, or the row is `ahead`, or (with `repoFailed`) the vendor's version is newer than the installed one; that row also has the repo's error in `error` |
| `installable` | Update can run now: the repo's package is newer than the installed one and the route works. A current repo row has `installable: false` |
| `ahead` | the vendor's version is newer than the installed one and than the repo's upstream version, or the repo is known to have no package: it was read without one, or this machine has no `[omarchy]` repo with an https Server. Never while `repoFailed`: the repo may have that release signed |
| `buildable` | Build now could run: `ahead`, the entry has `"build": true`, Update is not off, the app is not a self-updating copy, no recipe blocker or hold is known, and the build tools are there. It does not depend on `buildAhead`; with that off no recipe is read |
| `buildNote`, `buildNoteFrom` | why not, while ahead and not buildable, and which reason that is: `entry`, `off`, `tools` or `recipe` |
| `held`, `holdClause` | a repo row waiting for Omarchy's repo (`Not in Omarchy's repo yet`) while the repo has an older package; the clause leads `note`, and the local refresh takes exactly it off once the version is installed |
| `note`, `error` | the row's exceptions (not "installed under another name": that is in `installedName`, `switchable` and `updateAvailable`) and its failure, in English |
| `noteParts`, `buildNoteParts` | `note` and `buildNote` as parts, which the panel words in the user's language (see [Languages](#languages)); `null` for a note the local refresh carried over from an older checker's row |
| `switchable` | installed under another name, at a version not newer than the repo's full version (repo rows) or the vendor's (vendor rows) |
| `stale`, `unchecked`, `unread` | the version is the last known one; the newest version is not known; a local refresh wrote the row and no check has read it since |
| `checking` | while a check runs, every row: the last check's, carried over as it was, since a check writes the rows it read only when it ends; the end's write, and a stopped run's, have none |
| `skipped`, `skipEnded` | the settings' skip applies to the row; whether a check found it over |
| `blocked` | Update is off by `updateBlocked` |
| `omarchyUpdate` | an indicator row that `omarchy update` updates |
| `selfUpdating` | the app updates itself (see [Self-updating apps](#self-updating-apps)); its `installedName` is the AppImage's or npm package's path as `apps.json` writes it |
| `icon`, `iconLight` | the marks, from `apps.json` |
| `releaseNotes`, `releaseNotesVersion`, `releaseNotesChangelog` | the link to the release notes of the version `releaseNotesVersion`, and whether it is a changelog page of every release rather than that version's notes; without one the first two are empty and `releaseNotesChangelog` is false (see [Release notes](#release-notes)) |
| `rollbackVersion` | newest signed cached package version strictly older than `installed` in pacman's `CacheDir` (with matching cached versions for any installed companions), empty when none exists |
| `view` | what the panel shows of the row, below |

A row's `view`. A text is a string, or a part `{key, args}` the panel words in the user's language; a list of parts reads as its clauses joined by `; ` (see [Languages](#languages)). Which fields may hold a part is `view.VIEW_TYPES` (`tests/py/test_view.py` checks every view it makes against it). The panel reads a field missing, or of another kind than its default, as that default (`Model.emptyView`), takes a part only in a text field (`Model.textFields`, which it words with `partText`), and `tests/qml.sh` holds both to `VIEW_TYPES`.

| Field | Meaning |
|---|---|
| `label`, `icon`, `iconLight` | the row's name (its `pkg` without a label) and marks |
| `section`, `listed` | `desktop`, `cli` or `plugin`; whether the row shows: Omabump's own row only while a newer release exists or its check failed |
| `installed`, `latest` | the versions the row shows: the installed one without its pkgrel unless that is the only difference (a mise tool's and a self-updating copy's as they are, or the part `row.versionUnknown`), and the newest |
| `newer` | what the newer version is: `update` (Update installs it), `ahead` (only the vendor has it: Build now's), `waiting` (no install path here), or empty with none. The counts and the bar icon's level follow it |
| `latestTone` | the colour of the row's newest version, by `newer`: `urgent` for an update, `warning` for a release only the vendor has, else `plain`; the panel dims it on a quiet row |
| `checking`, `stale`, `unchecked`, `error` | the row's own facts, as the counts read them |
| `skipped`, `skipOver` | the checker found the settings' skip applies; the skip a check could judge and found over, which the panel's next settings write drops (empty while the row failed, is stale, being checked, unchecked or has no newest version) |
| `skippable` | the newest version is one a skip may hold (`skip_version_ok`, by which `load_quiet` reads the skips): K stores it, else says it cannot |
| `line` | the row's second line, its exception, as parts: the check's failure, why Build now cannot run (a release-age hold by its end alone), the name it is installed as, the note's first clause, no install route, or the last known version; empty for none |
| `actions` | the buttons, in order: `update`, `build`, `switch` |
| `tips` | the cards of the Update, Switch, Rollback and release notes buttons, each a part, for the buttons the row has |
| `notes` | the link to the newer version's release notes, one `notes_url_ok` takes, or empty |
| `rollback` | the cached previous signed version Rollback can install (`rollbackVersion`), or empty |
| `card` | the card beside the panel: `versions`, each `{label, value, tone, newest}` (label a catalog key, tone `dim`, `plain`, `urgent`, `warning`, or `latest` for the row's own colour of its newest version, `latestTone`, `newest` on the line of the newest version), and `lines`, each `{key, text}` (the key it names, `Enter`, `b`, `w`, `n`, `u` or none, and its text as parts) |

0.2.0 added `vendorVersion`, `ahead`, `buildable`, `buildNote` and `buildNoteFrom`, and no longer writes `muted`, `request` and `recipe`, which nothing read. The release after it added `noteParts`, `buildNoteParts` and `omarchyPkgs.noteParts`, the release after 0.3.1 `repoFailed`, and the release after 0.3.8 `releaseNotes`, `releaseNotesVersion` and `releaseNotesChangelog`, each within schema 1. Schema 2 (0.6.0) added `failures` and each row's `view`, and the release after it the view's `latestTone` and `skippable`, which a panel of 0.6.0 does not read (it words the card's `latest` tone itself). A row the local refresh carries over from an older file lacks the new facts until a check reads it, and a view an older checker wrote lacks the new fields until the next write (Omabump's own Update writes it at once): the panel reads them as `plain` and true, so K stores the newest version and the checker judges it.

Meanings that changed in 0.2.0: `latest` is the vendor's version while the row is ahead, else the repo's (by its upstream version when that equals the vendor's), and the repo's alone without a feed. Every packaged app's `source` is `repo` now, and `switchRoute` is true on those rows. `omarchyPkgs.error` fails the check only while an unmuted row is ahead; it used to fail it unless every omarchy row was muted.

### The panel's own part

`Model.js` keeps what a check cannot know because the user changes it between checks, each from the settings as they are now, and nothing else of a row:

- **Mute** takes a row out of every count, the bar icon and the failures (`failures` that name only muted rows, a muted row's `error`), and dims its update on the card.
- **Skip** applies while the row's `skipped` says so, or, before a check has read a new skip, while the skipped version is the row's newest and one a skip may hold (`skippable`: K stores exactly that): a skip shows, and an unskip ends, at once. Which versions a skip may hold is the checker's alone (`skip_version_ok`): the panel keeps every skip of the first 200, as `load_quiet` reads them, and K refuses to store a version that is not `skippable`, so a skip the checker ignores quiets nothing; one set by hand is listed in the settings until Clear. A settings write drops a skip once a check found it over (`skipOver`).
- **Show CLI tools** off hides the `cli` section and the `cli` failures until the next check, which writes neither.
- **Build now's setting** decides what `b` does on a row that offers `build` (build, or explain and then turn the setting on).

The rest of `Model.js` is presentation: the words in the user's language, how long ago a check ran, the layout, the keys and the cursor. When this shell runs a check or a local refresh, and with what command line, is `Scheduler.js`'s: one state machine, `schedule(state, event)`, that `Main.qml` hands every event to (the settings, `status.json` read, the poll and local timers, Refresh, IPC `refresh`, the panel opening, a run's words on stdout and its exit) and that answers with its new state and the process to start, if any. `Main.qml` only forwards the events and starts that process; `tests/scheduler.test.mjs` plays scripts of events through it.

## Release notes

A row with an update whose newest version is the feed's (`versionFrom` `feed`) gets a link to that version's release notes, so you can read what changed before Update. The check builds it only from what Omabump holds, never from a feed's document (`release_notes_url` in `lib/omabump/feeds.py`):

- the entry's `releaseNotes` in `apps.json`, with `{version}` replaced by the version, percent-encoded (`1.2+3` becomes `1.2%2B3`); without `{version}` it is a changelog page of every release (`releaseNotesChangelog`);
- else, while `releaseNotes` is unset or `null`, for a `github-release` feed, `https://github.com/<repo>/releases/tag/<tag>`: the repo `apps.json` names and the exact tag github.com named as the latest release (`v1.2` or `1.2`, as the project tags it), percent-encoded, and only when that tag is the version less at most one `v`;
- else none.

The link must be https, of at most 512 characters, with a host name (no IP address, no user part) and only a URL's plain characters after it: no blank, control character, quote, backslash, `<` or `>`, and no `%` but an escape of two hex digits that is not a control character, `%` or `\`. `apps_table` drops an entry whose `releaseNotes` breaks that rule, the check writes no link that breaks it (`notes_url_ok`), and the panel hands `Qt.openUrlExternally` nothing but an https link, whatever the file says (`Model.notesUrl`). Omabump never fetches the page; your browser does.

When a `github-release` feed fails, it names no tag: the row keeps the last check's link only while its newest version stays the one the link is for and the link is exactly that version's release page (a `releaseNotes` link since removed goes with it). A `releaseNotes` link needs no feed answer. A row the check found current has no link, so one that gains an update by the local refresh alone (a downgrade) gets it at the next check. The panel shows the link only while the row has a newer version and `releaseNotesVersion` is that version: on the row's card (`n Release notes for <version>, in the browser`, or `n Changelog, in the browser` for a changelog page), which follows the keyboard cursor too, as a button on the row under the cursor (but not on a row with two of Update, Build now and Switch, whose buttons leave the name no room), and with `n`. The footer does not list `n`: it is full on a row with an update. The panel closes once the browser has the link; when no handler takes it, the row's second line says the browser could not be opened.

## Mute and skip in detail

Mute, skip, Notify, Show CLI tools and Build now apply to every check, whoever starts it: the shell's timer, `bin/omabump-check` in a terminal, or the refresh after an Update. The checker reads them itself from the widget's entry in `~/.config/omarchy/shell.json` (in `bar.layout` or the top-level `plugins` list), up to 1 MiB of file and 200 entries each; an id or version it does not accept is ignored with a line in the shell log. `--no-notify` and `--no-cli` still win, and the settings are read once the check holds its lock. Show CLI tools is the key `showCli`. Build now's `buildAhead` is read the same way, by the checker and by the installer.

A muted row's failed check shows only on the row itself ("Check failed: ...") and in the tooltip and IPC status ("check failed for N muted apps"), not in the header or the bar; an omarchy-pkgs or mise failure that only muted rows share, or an omarchy-pkgs failure with no unmuted row ahead, does not fail the check. The settings list the muted rows the last check showed; a mute for a row hidden by Show CLI tools is kept, not listed.

Once a skip no longer applies, the settings stop listing it once a check has seen that, and it is dropped the next time the panel writes a setting. A skip on a row the last check could not judge (failed, stale, still checking, unchecked or not listed) is kept. pacman and feed versions are compared with `vercmp`, so a feed that rolls back below the skipped version stays skipped; mise and Omabump's own versions must match exactly, so `1.0.0` after a skipped `1.0.0-beta.1` is new. Those comparisons are the checker's, which writes its answer into status.json; the panel shows a skip of the row's newest version, and an undone skip, at once, and any other change to the setting from the next check.

## Notifications

A check announces what notified.json (in the state directory) has not recorded for a key, once, and records it as soon as it is sent. Nothing notifies with `--no-notify` or with Notify off, and a muted or skipped row announces nothing.

| Key | Sent when | Text |
|---|---|---|
| `<pkg>` | the row has an update Update installs (a repo row: the repo's package is newer, installed under any name), or another route's update | `<App> <version> available`, body `Installed: <v>. Open the Omabump panel to update.` |
| `ahead:<pkg>` | the row is ahead and buildable, `buildAhead` is on, once per vendor version | `<App> <version> released`, low urgency (`-u low`), body `Not in Omarchy's repo yet. Build now is available.` |

A repo row's `<pkg>` entry holds the repo's full version, and its text names the repo's version when the row is also ahead. The `ahead:<pkg>` entry holds the vendor's version. When the repo later has that version and it is still not installed, the `<pkg>` notification follows. With `buildAhead` off an ahead row never notifies.

A row without Update says why instead of "Open the Omabump panel to update" (its note: `Installed: <v>. Update off: <reason>.`), and a self-updating app says how it updates itself. The texts above are English; a notification is in the language Omarchy is set to ([Languages](#languages)).

## Languages

Every word the panel shows (rows, header, footer, tooltips, the settings view, the bar tooltip and the IPC `status` answer) and the notifications come from the catalogs in `i18n/`: flat JSON, one file per Omarchy language code (`en.json`, `uk.json`, `ru.json`), keyed `<area>.<name>` (`hint.update`, `note.updateOff`). `i18n/en.json` is English's one home. A value is a string with `%1`..`%n` holes, or, for a string that counts something, a plural entry: an object of CLDR categories (`one` and `other` in English; `one`, `few`, `many` and `other` in Ukrainian and Russian). `format.dateTime` is a Qt date format, how the language writes a moment in a note (the end of a recipe's release-age hold).

**The panel.** `Translator.qml` builds the translator `tr` that every function of `Model.js` that returns text takes first: `t(key)`, `tn(key, count)`, `num(n)` and `date(epochSeconds)`. It goes through Omarchy's `Commons.Translations` over `i18n/` (language, then its base language, then English, then the key), numbers through `Commons.I18n.formatNumber`, dates through `Qt.locale(Commons.I18n.formatLocale)`. Model.js picks the key and its arguments and fills the holes itself (`Model.fill`, one pass, so an argument that holds `%1` stays as it is); QML passes `tr` and binds. A language switch gives a new `tr`, and every binding that passed it words its text again, without a restart. Text that is kept between events (why the last Skip did nothing, what Build now does while it is off, why this shell's check failed) is kept as a key and arguments, or as an outcome, and worded where it shows. Keys are written out whole, never put together from pieces; `tests/model.test.mjs` finds them in `Model.js`, the QML and the scripts, and checks that each is in `en.json`, that `en.json` has no key nothing uses, that every catalog has exactly English's keys, the same holes, and the plural categories its language needs, and that no string of `en.json` is spelled out in `Model.js` or the QML.

**A shell without `Commons.Translations`.** Omarchy added `Commons/Translations.qml`, `I18n.qml` and `Plural.js` in one change (omacom/omarchy#15326, 2026-10-14), first released in 4.5.0-rc1 (2026-10-20) and 4.5.0 (2026-11-05). `Translations.qml` is used only by `Strings.qml`, which `Translator.qml` loads with a `Loader`: on an older shell only that file fails to load, the panel words its text with `Model.catalogTranslator` over `en.json` (which `Panel.qml` reads with a `FileView`), English plural rules, numbers and dates as Qt writes them, and the rest of the panel works as before. `Commons.I18n` is read inside a `try`, so a shell without it changes nothing but the format of dates. `tests/tst_strings_new.qml` and `tests/tst_strings_old.qml` run `Translator.qml` offscreen against a stand-in `qs.Commons` of each kind (`tests/qs-new`, `tests/qs-old`).

**Notes the checker writes.** A row's `note` and `buildNote`, and `omarchyPkgs.note`, stay English for an older panel, terminals and the tests. Beside each the checker writes its parts (`noteParts`, `buildNoteParts`, `omarchyPkgs.noteParts`): a list of clauses, each `{key, args}`, the key one of `en.json`'s and its string the clause in English, an argument a string, `{date: <epoch seconds>}` or, in a view, `{parts: [...]}` (a whole note inside a clause). The English field is the clauses joined with `; `. For example a vendor row with Update off and a tool missing:

```json
{"note": "Update off: broken in 2.1, see #12; Missing: sudo or curl; sudo pacman -S --needed base-devel curl",
 "noteParts": [{"key": "note.updateOff", "args": ["broken in 2.1, see #12"]},
               {"key": "note.missingSudoCurl", "args": []},
               {"key": "note.installWith", "args": ["base-devel curl"]}]}
```

The checker makes a note only as parts (`part` in `lib/omabump/i18n.py`, called by the rules, the routes and the local refresh), and words each English field from them where status.json is written (`Row.to_json`, `OmarchyPkgs.to_json`), by `en.json` (`i18n.english`), which is also how a terminal message quotes a note; free text from outside (a feed's or curl's error, `updateBlocked`, a vendor's `selfUpdate`) is an argument, through `clean_text`. `holdClause` is the clause `note.notInRepo` in English while the row is held. The panel words only parts: the views hold the notes as parts, and the English fields are for terminals, the tests and a panel of 0.5.1. A key the panel's catalogs lack reads as the key itself. The view shortens a release-age hold (`build.hold`) on the row's second line by that key (`build.holdShort`), never by its words. The check cases pin each note with its parts and their arguments ([COVERAGE.md](../tests/contract/COVERAGE.md) names them), and `tests/py/test_rows.py` holds every English note they pin to its parts worded by `en.json`.

**Notifications.** They are sent by `bin/omabump-check`, outside the shell, so `say` in `lib/omabump/i18n.py` words them: it reads the language code from `~/.config/omarchy/language` (`$OMARCHY_LANGUAGE_FILE` overrides where, as for the shell) as `Commons.I18n` reads it (trimmed, `^[a-z]{2,3}(-[A-Za-z]{2})?$`, anything else and no file are `en`), takes each key from `i18n/<code>.json`, then the base language's (`pt-BR` to `pt`), then `en.json`, then the key itself, and fills the holes as `Model.fill` does. A catalog is data: parsed as JSON, never run, at most 256 KiB, and one that is not a JSON object, or a value that is not a non-empty string, reads as missing. `say_parts` words a note's parts the same way for a notification's body. No notification counts anything, so the checker has no plural rules.

Everything the scripts print to a terminal or stderr stays English, as pacman's own output does, and so do the errors a check reports (a row's `error`, `runError`, `miseError`, `omarchyPkgs.error`), which the panel shows after "Check failed:" as diagnostics. The settings in `manifest.json` are Omarchy's bar settings, which take their labels as written. Right-to-left languages: the panel is a `KeyboardPanel`, which Omarchy mirrors; the header tooltips, placed by `x`, follow `LayoutMirroring.enabled`; a row's card (beside the panel, `Model.cardPlace`) goes to the side of the screen with more room in either direction, and reads mirrored as the panel does; and the `→` before a newer version turns to `←` with `Commons.I18n.rightToLeft`.

**Adding a language** is one file, `i18n/<code>.json`, with every key of `en.json`; the tests read every catalog there, by Omarchy's plural rules (`tests/plural.js`, a copy of `Commons/Plural.js` they check against the installed one). **Adding a string** is its key in `en.json` and in every translation, and the one place that uses it.

## How CLI tools are found

A CLI row is one of two kinds of `apps.json` entry.

Since Omarchy's migration 1795441383 (2026-11-23) the coding agents are packages of the [omarchy] repo, not mise tools, and `omarchy update` is what updates them: the packaged `claude` runs with its own updater turned off, `codex` with its update check off. Each of the twenty has an entry on the [repo](#repo) route with `"section": "cli"`, found with `pacman -Q` like a desktop app, and listed in the CLI section. Its newest version in the vendor's feed shows when the vendor is ahead, and its Update installs the signed package from Omarchy's repo. For `cursor-cli`, `muse-code` and `deepseek-dsh`, whose package version is put together from two parts of the vendor's answer, which no feed type does, the entry has no feed: the repo's version is the only newest one and the row is never ahead.

The other kind is a `mise` entry, for an agent your own mise config still asks for (Omarchy's migration leaves those alone), and for tools Omarchy never packaged. Each `mise` entry of `apps.json` that names the keys mise may have the tool under (`"tool": ["claude", "npm:@anthropic-ai/claude-code"]`). The first of them `mise ls` reports as installed and active is the row's tool; a tool mise does not have shows no row. The shipped entries cover the agents Omarchy's menu offers and a few more.

Until 0.1.13 Omabump found the agents itself, in Omarchy's menu and the wrappers Omarchy wrote to `~/.local/bin`. Omarchy 4 renamed the menu's entries and no longer writes those wrappers, so the list is now the only source.

Every mise call Omabump makes, in the check and in Update, runs with `MISE_DISABLE_BACKENDS` set to `asdf`, `vfox` and the name of every plugin in mise's plugins directory (a vfox backend plugin is disabled by its own name), plus the backends you disabled yourself (your `MISE_DISABLE_BACKENDS` and mise's `disable_backends` setting, read once per run with `mise settings get`), so a tool named with an `asdf:`, `vfox:` or plugin backend runs no plugin script while mise resolves your config; `mise ls` still lists such a tool. A bare name that mise resolves to an installed asdf plugin is not covered: when its configured version is not installed, mise may run that plugin's version-listing script (once per mise cache period). `mise outdated` is asked only about the key each row resolved to, and only when one `mise ls --backend` call puts it on a backend agent CLIs ship on: aqua, github, gitlab, forgejo, npm, http, ubi, pipx, cargo. A tool on any other backend (asdf, vfox, another plugin, or mise's core, go and gem) shows its installed version and "Update check skipped", has no Update button and counts as unchecked in the summary. When `mise ls` fails (a broken mise config), or `mise outdated` cannot fetch a tool's versions (offline, rate limited; mise still exits 0 then, and for a pinned or ranged request names only the backend's tool, `openai/codex` for `codex`), the rows keep the last known version and the check reads as failed.

## Update routes

A button on a row runs `bin/omabump-install` in a floating terminal, and the row's route decides what happens. Update is `omabump-install <pkg>`, Build now is `omabump-install --build <pkg>`, Switch is `omabump-install --switch <pkg>`.

### Route facts

One table in `lib/omabump/apps.py` (`ROUTES`, a `Route` for each source) holds what differs between routes. The check, the local refresh and the installer ask it with `route(source)`, never by the source's name; a source the table does not name gets `NO_ROUTE`, which has none of the facts.

| Route | versions | newest | installed | switch | section | build |
|---|---|---|---|---|---|---|
| `repo` | vercmp | repo | pacman | yes | desktop | yes |
| `vendor-pkg` | vercmp | feed | pacman | yes | desktop | no |
| `indicator` | vercmp | feed | pacman | no | desktop | no |
| `mise` | exact | mise | mise | no | cli | no |
| `self` (Omabump's own row) | exact | feed | manifest | no | plugin | no |

- `versions`: `vercmp`, or `exact` (a string that differs, since mise decides what is newer and vercmp would call `1.0.0` and `1.0.0-beta.1` equal).
- `newest repo`: the repo's version is the row's newest, with the entry's feed, when it has one, giving the vendor's release for the window where the vendor is ahead.
- `build yes`: Build now may build the entry's recipe, when the entry says `"build": true` (`build_allowed`).
- An app installed as a self-updating copy keeps its source's section and switch but takes no route.

### repo

Omarchy builds its packages, the coding agents among them, in its own pacman repo [omarchy] and signs each with its key. A repo row's Update installs the package from there, the one `omarchy update` would install next:

1. It finds the repo's server with `pacman-conf --repo omarchy Server` (the first https one) and reads the database, `omarchy.db`, again, never from status.json. The database is not signed (`SigLevel = Required DatabaseOptional`), so it only names the file: the entry whose `%NAME%` is exactly the row's package (`crush-bin-debug` is not `crush-bin`), its `%VERSION%`, its `%FILENAME%` (one path component, `<name>-<version>-<arch>.pkg.tar.<ext>` for this machine's architecture or `any`) and its `%SHA256SUM%`.
2. When that version is not newer than the installed one, it ends as under [Already installed](#already-installed). A success when the installed version has reached the row's newest; otherwise `Omarchy's repo has 0.103.0-1, not the 0.104.0 the vendor's feed shows; Update cannot install it yet. It usually follows within the hour.`, and for an entry with `"build": true` the sentence `Build now (b in the panel) builds it from Omarchy's recipe meanwhile.`
3. It downloads the package and its `.sig` over HTTPS into `~/.cache/omabump/packages` (an epoch's `:` in the file name is sent as `%3A`). The file's sha256 must be the database's.
4. gpg, run in pacman's keyring (`pacman-conf GPGDir`, held to the rule a `paths.json` path is, or refused; `/etc/pacman.d/gnupg` when it names none) in batch mode, must find a good signature over the package's bytes (signature class 00) by a key that keyring trusts fully or ultimately, which is how Omarchy's own key is there, all in the status lines of one signature. A signature that does not verify, a good one by a key the keyring holds but does not trust, one of another class (a text or standalone signature, which does not cover the file), an armored one, or any bad, expired or revoked signature beside a good one deletes both files and Update refuses.
5. The file goes through the install every pacman route shares ([From the verified file to installed](#from-the-verified-file-to-installed)): `pacman -Qp` must name exactly that package at that full version, newer than what is installed now, the package's files must all be root's, and the copy staged under `/var/cache/omabump` is checked again, its signature included, and installed with `sudo pacman -U`, which asks first. When pacman refuses (a dependency the rest of the system does not have yet), Update says to run `omarchy update`.

Omabump reads gpg's status lines itself rather than run `pacman-key --verify`, which in pacman 7.1.0 tests the trust in a `PIPESTATUS` an earlier test has already reset and so passes an untrusted key's good signature. The sha256 comes from the unsigned database, so the signature is what ties the root-owned copy to Omarchy's key. `pacman -U` on a local file would not check it (`LocalFileSigLevel = Optional`), which is why Omabump does, before sudo (a bad file never asks for a password) and on the staged copy.

No code from omarchy-pkgs runs and its clone is not touched. What is trusted is the keys in pacman's keyring: a package Omarchy's key, or another key pacman trusts, signed is installed, whatever the database says. Update never builds.

What the check records for such a row:

- It reads the database once (at most 8 MB), on the first repo row, and records the repo's full version in each row (`repoVersion`). A machine without the [omarchy] repo, or a repo without the package, has rows with no Update that say why.
- With a feed, it records the vendor's newest release (`vendorVersion`). `row.derive` then decides, as the one home of this rule, the fields below.
- A database that cannot be fetched or read fails a row only when the row shows an update it cannot say Update will install, or when its feed failed too. Such a row records `repoFailed`: an unknown repo is not a repo without the package, so the row is not ahead and Build now is not offered for it (the repo may have that release signed). A machine without the [omarchy] repo (or without an https Server for it) is the other case: nothing failed, there is no repo that could have the release, and Build now is offered for the vendor's newer release.

| Fact | Rule |
|---|---|
| `updateAvailable` | the repo's package is newer than the installed one (`repo_new`, so a pkgrel counts), or the row is ahead, or the database could not be read and the vendor's release is newer than the installed one (shown with the repo's error) |
| `installable` (Update) | `repo_new` and the route works (Update not off, its tools there) |
| `ahead` | `vendor_ahead`: the vendor's release is newer than the installed upstream version and than the repo's upstream version, or the repo is known to have no package; never while the database could not be read |
| `latest` | the vendor's version while ahead; else the repo's, by its upstream version when that equals the vendor's; the repo's alone without a feed |
| `held` | ahead, the repo has an older package and the route works: the note starts `Not in Omarchy's repo yet` |

An app installed under another package name (`chatgpt-desktop`) is replaced by Update when the repo's package is newer, and by Switch at the same version, as on the vendor route. The notification of a repo row is recorded by the repo's full version, whatever the row's newest shows: `latest` is the feed's upstream version at one check and the repo's full version at another, and an epoch-less `1.2` ranks below `1:1.1-1`.

`row.derive` (`lib/omabump/row.py`) gathers a row's readings (installed, newest, repo) and applies every rule that makes a row, top to bottom, the check's and the local refresh's alike: Update off, the newest version and Update above, the hold, Build now, Switch, mute and skip. Build now's note (`buildNoteFrom`) names the first reason in its way, in this order: the entry does not let it build (`entry`), Update is off (`off`), a build tool is missing (`tools`), the recipe cannot build the release (`recipe`). Only a row ahead with none of the first three asks for the recipe (`Readings.recipe`), which the check reads only while `buildAhead` is on. The rules the installer and the notifications apply too are in `lib/omabump/rules.py`: `vendor_ahead`, which `route_build` asks again before it builds, `update_blocked`, `switch_target_ok`, the version comparisons and the skips.

### Build now

Build now is the other path of a repo row, for a vendor release the repo does not have yet. `omabump-install --build <pkg>` builds Omarchy's recipe at the pinned omarchy-pkgs commit (see [Pinned snapshots](#pinned-snapshots)) in `~/.cache/omabump/omarchy-pkgs`, with the code Update never runs. It dispatches apart from Update: `install_main` calls `install_build` and `build_recipe` for `--build`, `install_repo` otherwise.

`rule_refusal` refuses before anything is written or fetched:

| Case | Refusal |
|---|---|
| `--switch --build` | `--switch and --build do not go together: Build now replaces a package installed under another name itself, as Update does` |
| entry without `"build": true` | `Build now is not available for <App>: Omabump does not build its recipe ...` |
| `buildAhead` off | `Build now is off. It builds <App> on this machine from Omarchy's own recipe ...`, with the `omarchy bar set` command that turns it on |
| Update off, a self-updating app, an indicator row | as for Update |

Then `install_build` reads the vendor's newest release again (the feed, else `vendorVersion` of the panel's row) and reads the repo:

- The repo has a newer package and the vendor is not ahead of it: Build now refuses and says to use Update, which installs the signed package. When the vendor's version is unknown too, it says that as well.
- The vendor is known and not ahead of what is installed: it ends as under [Already installed](#already-installed).
- The repo's database could not be read: Build now refuses, `<curl's or the parser's reason>, so Omabump cannot tell whether Omarchy's repo already has <App> <version>, signed; try Build now again once the repo answers`, as the check counts no such row `ahead` (`vendor_ahead`): the repo may have that release signed. A machine with no `[omarchy]` repo with an https Server has no repo to wait for, and builds.
- The vendor is unknown and the repo has nothing newer: it goes on, and the recipe's sync decides.

When the check reads a recipe: only for a row that is ahead, whose entry has `"build": true`, with Update not off, the build tools present and `buildAhead` on. It then fetches the pinned clone (as before) and reads the recipe's blocker and `min_release_age` as text, holding the clone's lock for the fetch and for each recipe it reads, so a Build now waits for the read to end. With `buildAhead` off it never clones or fetches omarchy-pkgs; the installer fetches it only for a Build now. While an install holds the clone, the check reads no recipe, then or for the rest of the run, and the row's note says `The omarchy-pkgs clone is busy with an update; Build now reads its recipe when asked`.

The recipe's other reasons show as the row's `buildNote`: `No <pkg> recipe in omarchy-pkgs`, `Repo recipe has no upstream watch yet` (also `... (sync: false)`), `Could not fetch omarchy-pkgs: <git's last line>` and `Could not read Omarchy's <pkg> recipe: <reason>`. Without `"build": true` the note is `Not in Omarchy's repo yet`; with Update off, `Update off: <reason>`; with tools missing, `Missing: <tools>; sudo pacman -S --needed <packages>`.

`build_recipe` then runs:

1. Takes the clone's lock, reads `buildAhead` again (the wait can be long; turned off meanwhile, the run refuses), fetches the pinned commit and checks it out detached.
2. Reads the recipe's blocker and `PKGBUILD` as text and makes the build's keyring ([PGP keyring](#pgp-keyring)) before any recipe code runs.
3. Runs `bin/sync-upstream <pkg>` and the recipe's hook, as you, with an HTTPS-only `.curlrc`, a scratch `TMPDIR`, the build's keyring as `GNUPGHOME` and without `BYPASS_MIN_RELEASE_AGE` or `UPSTREAM_GITHUB_TOKEN`.
4. Prints `Build now: building <App> on this machine from Omarchy's recipe. The package is not signed by Omarchy.` and the recipe diff, checks the recipe builds the expected package at a version newer than the installed one and newer than the repo's (a recipe that reaches only what the repo has is refused: `use Update instead`), installs the build dependencies missing from the system in a step of its own (below), builds it with `makepkg -fC` (every makepkg call of the run has the build's keyring as `GNUPGHOME`), and stages and installs it with `sudo pacman -U`.
5. Puts the clone back as the pin has it.

A recipe may hold new releases for a while (`min_release_age`), and `bin/sync-upstream` does not move it to a younger release. Such a row says `omarchy-pkgs holds new releases for <N> h, Build now from <Mon D HH:MM>` and is not buildable until then. A feed gives no release date, so the wait counts from the first check that saw the version.

Update is off for `openclaw` (`updateBlocked`): since [omarchy-pkgs#797](https://github.com/omacom/omarchy-pkgs/pull/797) the package is the seed of a copy in `~/.openclaw` that updates itself, and a build would take OpenClaw out of `/usr` on a machine that still runs it from there. Build now is off for it too. Its copy's row is under [Self-updating apps](#self-updating-apps).

#### PGP keyring

A recipe that checks a vendor's signature on its sources (Claude Code's) lists the keys in `validpgpkeys`, and omarchy-pkgs ships each as `keys/pgp/<FPR>.asc`. The functions are in `lib/omabump/signature.py`, which knows nothing about rows:

| Function | Does |
|---|---|
| `recipe_fingerprints` | reads `validpgpkeys` from the pinned commit's PKGBUILD text, parsed and never sourced, as bash leaves the array: `=` starts it again, `+=` adds; an entry that is not a 40-hex fingerprint, code after the closing parenthesis, an array never closed, or a form it does not read, refuses |
| `srcinfo_fingerprints` | reads `validpgpkeys` from `makepkg --printsrcinfo` of the synced recipe, bash's own reading of it; Build now refuses a sync that took out a key the pinned commit lists |
| `recipe_keyring` | makes a new directory (mode 700, `no-auto-key-retrieve`) and imports each `keys/pgp/<FPR>.asc`, read with git at the pinned commit, whose one primary key must be exactly that fingerprint; then checks the keyring holds exactly the listed keys. A name already taken is not this run's: it refuses and removes nothing (`KeyringNotMade`) |
| `keyring_drop` | stops the keyring's gpg-agent and removes it |

Every build gets such a keyring, an empty one when nothing is listed, in `~/.cache/omabump/gnupg.XXXXXX`, and makepkg runs with `GNUPGHOME` set to it. Your own keyring is never used, there is no keyserver and no `--skippgpcheck`. It is removed after the build or on any exit. The refusal texts name the recipe, the fingerprint and the commit. This is covered by unit tests of the keyring; a full makepkg of a signed recipe is not part of the test suite.

### vendor

The vendor publishes a ready Arch package (ZCode does). `apps.json` gives its URL and a feed for the newest version. When the feed's version is not newer than the installed one, Update ends as under [Already installed](#already-installed), before it reads the package URL or checksum; otherwise it downloads the file over HTTPS (an earlier run's download of it is used only when its digest is the vendor's; any other is removed and downloaded anew, as on the repo route), and verifies it against the sha512 the vendor lists for that exact file in its update manifest. It refuses if the manifest has no checksum for the file, and deletes a file that does not match. Then it goes through the install every pacman route shares ([From the verified file to installed](#from-the-verified-file-to-installed)): `pacman -Qp` checks the package name and its upstream version (the feed knows no epoch or pkgrel; the file gives them), the installed version is read again, and only then is the file staged and installed with `sudo pacman -U`, after pacman asks. pacman does not fetch the URL itself because it would check a remote file against `SigLevel = Required`, and the vendor does not sign the package. On a fresh install ZCode's install script links `/usr/bin/zcode` to `/opt/ZCode/zcode`, and no package owns that link, so pacman refuses the AUR's `zcode` (which ships that path) and `omarchy update` fails. After a vendor install Omabump therefore removes `/usr/bin/<pkg>` with `sudo rm` when it is a link no package owns, pointing at a file of the package just installed. While the vendor build is installed, `zcode` is not on PATH: start ZCode from the app launcher or run `/opt/ZCode/zcode`. If Omabump falls behind or is uninstalled, a normal update replaces the vendor build with the AUR's `zcode`, which brings `/usr/bin/zcode` back.

### From the verified file to installed

The repo, vendor and Build now routes differ only in how they get the package file: the repo route downloads it and checks its sha256 and signature, the vendor route downloads it and checks the vendor's digest, Build now builds it with makepkg and takes its sha256 at once. Each hands the file, with what it must be (name and version, the digest it was verified by, on the repo route its signature), to `staging.stage_and_install`, which does the rest the same way for all three:

1. Before sudo, on each file in your cache (the primary package, plus any installed companion split package on the repo route): `pacman -Qp` must name the package at that full version (on the vendor route, at that upstream version); no pacman may run (its lock file); what is installed is read again (the guard, below); every file of each package must be root's; on a switch, one package must declare a conflict with the other. `--prepare` stops after these, saying what the rest would run.
2. Root makes the run's own directory under `/var/cache/omabump` and copies each file into it from the descriptor the run opened as you.
3. Each copy is checked again: its digest, its signature on the repo route, `pacman -Qp`, its owners; a switch's install scripts are shown from the primary copy. Then the guards once more: sudo may have waited for a password meanwhile.
4. `sudo pacman -U` on the staged copies in one transaction, which asks first, then `pacman -Q` must name each package at that version. The copies and their directory go; on the vendor route the orphan link (above); then `sudo -k`, and the package files in your cache.

The guard is one rule. When pacman has what the install would leave already (the package at that full version, or at a newer one installed since the run started, and on a replacement the old name gone), something else installed it meanwhile: the run ends as under [Already installed](#already-installed), the package file goes, and nothing is staged when it is seen before sudo (a copy staged already is removed). When the package the run started with has changed meanwhile to another, older version, the run refuses, naming both: `ct-build 1.0.0-1 changed to ct-build 1.5.0-1 while this run worked; not installing`. Otherwise the version must still be newer than the installed one (with `--switch`, at least as new), or the run refuses, naming both.

### mise

The check asks `mise outdated` for the version each tool's configured request reaches, and Update installs exactly that version with `mise install <tool>@<version>` in `$HOME`, with asdf and vfox disabled; your config is not touched, and its request makes the new version the active one (a `latest` request uses the newest version installed, which is also what Omarchy's wrappers then run). Both run with `MISE_MINIMUM_RELEASE_AGE=0`, as Omarchy's own agent wrappers and `omarchy update` do, so an agent CLI's new release shows and installs at once. Finding it skips mise's versions host (`mise-versions.jdx.dev`), which can list a release hours after its tag (Codex 0.164.0: more than nine hours): mise asks each installed tool's own source instead, one light request per tool (GitHub's `/releases/latest` for aqua and github tools), cached for an hour, and never resolves the tools your config names but you have not installed (they are passed to mise as `MISE_DISABLE_TOOLS`, with the ones you disabled yourself; not to Update's install, which rewrites every tool's shims, and an unused tool's shim is how Omarchy installs it on first use). That is one request per installed tool an hour for a `latest` request; a pinned or ranged one makes mise list the tool's releases, for aqua and github tools GitHub's whole paged list. Installing goes through the host: there mise maps the version to its release from the host's cache, where GitHub's own list of a tool's releases can be tens of MB (45 MB for Codex) and often times out. So while the host answers, Update needs no GitHub API request; if it fails, mise falls back to GitHub's list. If you turned the host off yourself (`use_versions_host = false`), Update keeps it off. When a lockfile keeps the request on the old version, so that the new one is installed but not active, Update then runs `mise up <tool>`, which rewrites the lockfile. Without a token those count against GitHub's 60 requests an hour per address; if a check goes past it, those rows show the check as failed until the limit resets. A token raises the limit. The panel's check starts from the session, not from your shell, so either let mise ask gh for it (`mise settings set github.credential_command 'gh auth token'`) or put `GITHUB_TOKEN` in the session's environment (a file in `~/.config/uwsm/env.d/`, then log in again). mise's install counter (`use_versions_host_track`) is off for every call Omabump makes. A tool pinned below the newest release shows "Pinned to 0.96, 0.97.1 exists" (the newest release itself, not mise's rewritten request) and no Update button. Omabump passes `mise outdated` only the key each row resolved to, on the allowed backends, never every tool in your mise config, and Update asks only about its own tool (see [How CLI tools are found](#how-cli-tools-are-found)).

### Already installed

The panel may offer a version that was installed some other way since the last check. When the route has nothing newer than what is installed, it compares the installed version with the row's newest known one: if it has reached it, Update says `<app> <version> is already installed; nothing to do.`, refreshes the panel and ends as a success. Otherwise it fails and names both versions, for example `omarchy-pkgs' recipe reaches 0.75.2-1, not the 0.76.0 the vendor's feed shows; Build now cannot install it yet.` `--switch` still installs at the same version, and an older version is never installed. A version installed some other way while Update downloaded or built ends the same way, by the guard of [From the verified file to installed](#from-the-verified-file-to-installed), when it is the version being installed or a newer one.

### Omabump itself

Update installs the release the row names, in a terminal: in the plugin's own clone it checks that `origin` is `https://github.com/vladkarok/omabump` and that there are no local changes, fetches the tag `v<version>` and nothing else, and requires the tagged commit to be a fast-forward of the installed one. It prints that commit, the commits since the installed one and a diffstat, then asks `Update Omabump to <version>? [y/N]`. On `y` it fast-forwards to the tagged commit, validates the plugin with `omarchy-plugin-validate` and reloads the shell's plugins. If the fast-forward or the validation fails, or the run is stopped before the validation passes, it resets the clone to the installed commit with `git reset --hard` and `git clean -fd` (your ignored files stay) and says the old version is still installed; if the rollback fails, it prints the `git reset --hard` to run. `omabump-install --prepare self:omabump` stops before the question. When the release the row offered is installed already (by `omarchy plugin update` or a git pull), Update says so and refreshes the panel, as for any app ([Already installed](#already-installed)); the local refresh reads Omabump's version from `manifest.json`, so the row usually clears by itself.

### Self-updating apps

An app installed as a copy that replaces itself when it updates has no Update or Switch, and `bin/omabump-install` refuses it; the row's note says how the app updates. The copy is the vendor's own AppImage (T3 Code, since Omarchy's migration 1792345511: open the app to update it), whose version is read with 7z from its desktop entry without running it, or an npm package that updates itself in place (OpenClaw, since Omarchy's migration 1792334754 set it up in `~/.openclaw`: run `openclaw update`), whose version is its `package.json`'s, read in process (`lib/omabump/installed.py`). The row compares it with the newest release and notifies once per new version. A stable version is compared with vercmp; a pre-release (`0.1.1-nightly.20261019.1`) or an unknown version is not compared and counts as unchecked, with the reason in its note. The local refresh follows the app's own updates. When the package is installed too, it wins over an AppImage, which Omarchy installs in the package's place, and loses to an npm package's copy: Omarchy sets that copy up from the package and keeps the package installed as its seed.

### indicator

No Update button. These rows show the installed and newest version. Update them the way you installed them. `omarchy update` runs pacman, then `yay -Sua`: a row whose package one of pacman's repos has says "Updates with omarchy update", an AUR row installed from the AUR says "Updates with omarchy update (AUR)".

### Switch

Codex may be installed as the AUR's `chatgpt-desktop` and ZCode as `z-code-bin`. When the canonical package has the same or a newer version, the row offers Switch (`w`), which runs `omabump-install --switch <pkg>`. It works on repo rows and vendor rows; `--switch` on another row is refused (`--switch works for rows from Omarchy's repo and vendor rows only`), and so is `--switch --build`.

- It checks that one package declares a conflict with the other, prints both packages' install scripts and the app's config directory, and lets pacman ask before removing the old package.
- On repo and vendor rows the conflict is read from the downloaded, verified package before sudo, and read again, with the install scripts shown, from the root-owned staged copy pacman installs (below), once its checks have passed. On a Build now run the installer never switches, but replaces a package installed under another name the way Update does, and reads the conflict from the recipe (`makepkg --printsrcinfo`, this machine's architecture included) before makepkg builds, so a refusal costs no build; it is checked again on the built package.
- On a repo row, Switch refuses a package older than the installed one: `<repo version> is older than the installed <name> <installed>; nothing to do`.
- Both names are read again before sudo and once more with the copy staged and checked, right before `sudo pacman -U` (the guard of [From the verified file to installed](#from-the-verified-file-to-installed)). If the target is installed under the row's own name already, at a version it is not newer than, while the old package is still there, the run ends with `<pkg> is installed now, at <v>, which <target> is not newer than; not installing`. A refusal after staging removes the staged copy.
- If pacman installed the package but the old one is still there (its conflict does not cover that version), the run says so and prints the `sudo pacman -R <old>` to run.

### Trying a route with --prepare

`bin/omabump-install --prepare <pkg>` goes as far as it can without installing: with `--build` it syncs the recipe and stops before makepkg builds; on vendor rows it downloads and verifies the package and stops before `pacman -U`; on repo rows it reads the repo's database, says each step a run would take, and stops before it downloads the package. Where a real run would refuse by Omabump's rules (Update off, Build now off or not allowed for the entry, a self-updating app, a hold, a mise request or backend, an indicator row, no [omarchy] repo or no such package in it, no https package or published checksum, a vendor package with files another account would own, a switch with nothing to switch or no declared conflict, nothing newer, a local checkout of Omabump), it prints `Would refuse: ...` or `Would say: ... already installed ...` and stops there, with exit 0. A failure on the way (a download, a build, git) still exits 1.

## Pinned snapshots

`pins.json` holds the omarchy-pkgs commit every check that reads a recipe and every Build now starts from:

```json
{ "omarchyPkgs": { "commit": "cc0fd12b5248adb797b090d2b111c4d46d124c75", "date": "2026-12-03T21:44:46Z", "ref": "refs/heads/master" } }
```

Build now executes code from that repository (`bin/sync-upstream` and each recipe's upstream hook), so it runs only code from a commit reviewed for the release, never a moving branch. Update runs none of it. The marketplace baseline checks for exactly this. Moving the pin is a plugin release: usually by merging the pull request the pin repair opens (below), else by hand, with the commit and date `.github/scripts/pin-watch` suggests after reading its diff; then release.

The pin moves when it stops building, not because omarchy-pkgs changed. An old pin keeps working for a long time: `bin/sync-upstream` rewrites pkgver and checksums at build time, while omarchy-pkgs' tooling changes within days, so a diff on its own is noise. The live canary ([Live canary](#live-canary)) builds crush-bin at the pin every week. When that `build` check fails in two scheduled runs in a row at the same pin (the canary's own rule and state, which also records the pin a failing build built), the same workflow repairs the pin:

1. The `candidate` job picks the newest master commit at least 3 days old (`.github/scripts/pin-watch --candidate`; a bad commit usually gets reverted within that time) and writes the diff report between the pin and it (`pin-watch --to <commit>`).
2. The `candidate-build` job runs the same build check at that commit (`live-canary build <commit>`), through the user-level `pins.json` the plugin merges over its own, and checks that the omarchy-pkgs clone ended at that commit.
3. Only when the candidate builds does the `pin` job open one pull request (branch `bot/omarchy-pkgs-pin`) that changes `commit` and `date` in `pins.json`. Its body has the build's output at the old pin, its output at the candidate, and the diff report, cut to fit GitHub's 65536 characters. While that pull request is open, the next broken run updates it (rebuilding that one branch on the base and force-pushing it) instead of opening another, unless a person has pushed commits to the branch: then the bot leaves it alone and says so in the run's summary. A scheduled run whose build check passes closes it again.
4. When the candidate fails too, or no commit past the pin is 3 days old yet, there is no pull request: the canary's issue, which already says the build is broken, gets one line saying so.

Nothing merges on its own, and the pull request leaves `CHANGELOG.md` alone: the release commit writes that line. It targets the branch named by `PIN_BASE` at the top of `.github/workflows/live-canary.yml` (`main`). The canary builds the pin of the branch the run is on, the default branch for scheduled runs; when `PIN_BASE` pins another commit, there is no pull request, and the run's summary says to move the pin by hand. A manual run of the workflow with `pin_candidate` on goes through the same steps whatever the build check says, for a pin move before a release. Its pull request is left open when the pin builds, it adds no line to the canary's issue, and it leaves alone a pull request opened for a broken pin.

The jobs that run omarchy-pkgs code get no token at all and fetch the plugin as a tarball. Only the `pin` job can write (`contents`, `pull-requests`, `issues`); it runs this repository's scripts and git, and takes the logs and the report as data, from the environment and files, into fenced blocks. Two settings matter for it:

- Settings, Actions, General, "Allow GitHub Actions to create and approve pull requests" must be on, or `gh pr create` fails.
- A pull request opened with the workflow's `GITHUB_TOKEN` starts no workflow, so CI (`.github/workflows/ci.yml`) does not run on it by itself. The ways to run it: close and reopen the pull request by hand (a person's reopen starts CI); push a commit to the branch yourself (the bot then stops updating it); or give the `pin` job a GitHub App token or a fine-grained personal access token as a secret, whose pull requests do start workflows (not set up here). Adding `workflow_dispatch` to `ci.yml` and dispatching it on the branch would also work, its checks showing on the pull request's commit.

`.github/workflows/pin-watch.yml` no longer runs on a schedule and keeps no issue. Run it by hand (Actions, "omarchy-pkgs pin", Run workflow) to see the diff between the pin and master and the commit to bump to, in the run's summary; `.github/scripts/pin-watch` prints the same from a terminal. The report covers the code Build now runs and the recipes of the shipped apps. A shipped app is an entry with `"build": true`. The code Build now runs is `bin/sync-upstream` and the files in `bin/` and `helpers/` that it or a shipped app's hook names in code (not in comments), followed through the files they name, at the pin and on master; the rest of `helpers/` is omarchy-pkgs' own build and publish tooling, whose changes the report lists without counting them. Where that code computes a helper's name instead, every file in `helpers/` counts again, and the report says which file does it. A file the clone cannot fetch fails the run rather than reading as unchanged.

A routine sync is what a build rewrites itself: a recipe's pkgver, pkgrel and checksums (`bin/sync-upstream`), what a recipe's own hook writes, listed in the script's `hook_writes` (grok-bot's `_commit`, which its hook points at Cursor's newest build), and the variables under `.upstream.watch.variables` of the recipe's `.omarchy/package.json` at the pin (`_build` and `_hash` of openrouter-ori and amp-cli, `_npmver` of deepseek-dsh), which `bin/sync-upstream` fills from the vendor's answer as it fills pkgver.

The weekly issue the pin watch used to keep ("omarchy-pkgs: changes since the pin worth a look") is closed by the canary's report job, with a comment pointing here; that step finds nothing once it is closed and can then go.

omarchy-pkgs merges most of these recipes' bot pull requests on its own, so a recipe can change on master without a person reading it. Merging the pin's pull request is where that reading happens: the whole diff of the code Build now runs, hooks, install scripts and `package()` included, not only the version lines.

To track master instead, at your own risk, create `~/.config/omarchy/omabump/pins.json`:

```json
{ "omarchyPkgs": { "follow": "master" } }
```

The bar tooltip and the panel footer then say "omarchy-pkgs: following master (unpinned)". The same file can also set `"commit"` to another 40-hex commit. A file whose values have the wrong type is a pin error on the rows that read a recipe, never a stopped check.

## Security model

Which uses of sudo there are, and where Omabump writes, is in the README's [What Update and Build now do to your machine](../README.md#what-update-and-build-now-do-to-your-machine). Every privileged call, all of them in `lib/omabump/privileged.py`, with the check that guards it, is listed in [sudo-surface.md](sudo-surface.md); `tests/run sudo-surface` fails when the code and that list differ.

| Step | What runs | As whom |
|---|---|---|
| Background check (timer, Refresh) | curl of the feeds below and of Omarchy's repo database, read with bsdtar as text; with Build now on, for a row the vendor is ahead on, the pinned omarchy-pkgs commit, fetched with git, and its recipes read as text with `git show`; your `shell.json` read for the widget's settings; a self-updating app's AppImage read with 7z, never run; `mise ls` and `mise outdated` for the listed tools on the allowed backends, asdf and vfox disabled; your own `command` feeds | you |
| Local refresh (panel open; every 5 minutes while the bar counts an update) | `pacman -Q`; `mise ls` and `mise settings get` with `MISE_OFFLINE=1`, asdf and vfox disabled; your `shell.json` and Omabump's `manifest.json` read as text; a self-updating app's AppImage read with 7z as in the background check; no network, no notification | you |
| Build now (`--build`) | the pinned omarchy-pkgs commit checked out, a keyring made from the recipe's own key files, `bin/sync-upstream` and the recipe's upstream hook, then makepkg and the PKGBUILD | you; sudo for the missing build dependencies, a step of its own before makepkg |
| Update, vendor row | download, digest check against the vendor's published list, `pacman -Qp` | you |
| Update, repo row | `pacman-conf`, Omarchy's repo database read with bsdtar as text, download of the package and its signature, sha256 check against the database, `gpg --verify` in pacman's keyring with a trusted key required, `pacman -Qp`; the signature again on the staged copy | you |
| Install of any built, repo or vendor package | `sudo install -d` of `/var/cache/omabump` when it is not there, `sudo mkdir` of the run's own directory in it, `sudo install` of the copy into that, `pacman -U` on that copy, `sudo rm -f -d` of the copy and its directory, the package's install script, pacman hooks | root |
| Update, mise row | `mise install <tool>@<version>` and the tool's backend, asdf and vfox disabled | you |
| Update, Omabump row | git fetch of the release tag into the plugin's clone, after you answer y a fast-forward to it, `omarchy-plugin-validate`, then the shell loads the new plugin code | you |

What each guarantee covers, exactly:

- **No fetched code in the background check.** Feeds and recipes are parsed as text; nothing Omabump downloads is executed. A self-updating app's AppImage is only read: 7z extracts its one top-level desktop entry to standard output (at most 64 KiB, within 20 seconds); it is never run or mounted. mise runs with asdf, vfox and every installed plugin disabled as backends, so a tool named with one of them runs no plugin script (another plugin backend mise may add later is not covered by that setting; `mise outdated` is still asked only about tools on the allowed backends). A plugin you installed yourself can still run its version-listing script for a bare tool name whose configured version is missing (see [How CLI tools are found](#how-cli-tools-are-found)); that is your plugin's code, not something Omabump downloads. A `command` feed in your own `apps.json` is your code, and it runs. The shipped table has no command feeds. The whole check runs under `timeout -k 10 600`.
- **HTTPS only.** Omabump's own downloads allow only HTTPS, redirects included, with connect, total-time and size limits (8 MB for a feed, 4 GB for a package). Code from omarchy-pkgs that Build now runs is held to the same rule from outside: `bin/sync-upstream` and its hooks run with `CURL_HOME` pointing at a generated `.curlrc` (`proto = "=https"`, `proto-redir = "=https"`, time and size limits), and makepkg runs with a generated `--config` that sources your makepkg configuration and replaces `DLAGENTS` with an HTTPS-only curl (`http`, `ftp`, `scp` and `rsync` sources fail). Not covered: a hook that bypasses curl, git calls inside `bin/sync-upstream` (git does not read `.curlrc`), a PKGBUILD that sets its own `DLAGENTS`, and VCS sources (`git+https://...`), which makepkg fetches with git. None of the shipped apps' recipes does any of these at the pinned commit. `bin/sync-upstream` gets `TMPDIR` under `~/.cache/omabump/scratch` and runs without the maintainer-only `BYPASS_MIN_RELEASE_AGE`.
- **Checksums are integrity, not authenticity.** The vendor package's digest comes from the vendor's own unsigned manifest or list over HTTPS. It catches a corrupted or swapped download on the way (transport, CDN), not a compromised vendor. Build now likewise takes its hashes from the vendor's unsigned index through `bin/sync-upstream`, except for a source the recipe signs: that one is checked against the recipe's own keys (see [PGP keyring](#pgp-keyring)). Update's sha256 comes from Omarchy's unsigned database; what authenticates its package is the signature, by a key pacman's keyring trusts, which gpg checks before sudo and again on the root-owned staged copy pacman installs.
- **Every file a package installs is root's.** pacman installs each file with the numeric owner its package records. A vendor archive unpacked in `package()` without `--no-same-owner` keeps the IDs of the machine that packed it, as does a vendor package built that way: omarchy-pkgs found 222 files of bitwarden's aarch64 build owned by 1001:1001, a GitHub runner's IDs. On your machine uid 1001 is the second account, which could then replace them. So Update refuses a package, built or downloaded, with an entry not owned by root or in a group other than root, tty (5), ftp (11) or games (50), the fixed IDs Arch's own packages use. omarchy-pkgs' builds follow the same rule since 98353c6b; Build now builds newer releases than theirs, here, so it checks for itself: a download (the repo's or the vendor's) before sudo (`--prepare` too), the package Build now built before sudo stages it, and every staged copy again. A listing that cannot be read refuses as well. The message names the first entries and their owners, the staged copy (when it got that far) goes, and the package stays in `~/.cache/omabump/packages`.
- **Build now is not signed by Omarchy.** It runs Omarchy's recipe code, `bin/sync-upstream`, the recipe's upstream hook and the PKGBUILD, as you, from a commit reviewed for the release, and installs what makepkg built. The package carries no Omarchy signature. It is off until `buildAhead` is on, and it never runs from a check or in the background. Signed sources are verified in a keyring made for the build alone, from the key files the recipe ships at the pinned commit; your own keyring and keyservers are not consulted, and `--skippgpcheck` is never passed.
- **pacman asks before it installs.** Every install runs plain `sudo pacman -U`, so pacman shows the package and asks "Proceed with installation?". sudo may not ask for a password at all (a credential you cached in that terminal before the run), so the pacman prompt is the point where you can still stop. Once the install and its cleanup are done, Omabump drops the credential its own sudo calls cached (`sudo -k`), before anything else runs. Answering n prints "pacman did not install <pkg> <version> (you answered no, or it failed above)", and the verified package stays in `~/.cache/omabump/packages` for a retry. When pacman exits with an error after installing (a failed hook or install script), the install counts as done, with a warning to read pacman's output. However the run ends once staging has begun (pacman refused or failed, a check, a stop), the `sudo -k` comes before anything else runs: before the recipe's keyring goes and the omarchy-pkgs clone is checked out again.
- **Build dependencies are a step of their own.** Build now reads the build's dependencies from `makepkg --printsrcinfo` of the synced recipe (the pkgbase's `depends`, `makedepends` and, when makepkg will run the recipe's `check()` (there is one, and `BUILDENV` in your makepkg configuration does not end on `!check`), `checkdepends`, this architecture's too), asks `pacman -T` as you which are missing, and installs those with `sudo -k pacman -S --asdeps --needed -- <deps>`, printed before it runs; pacman asks. A dependency that is not a package name (upper case allowed, as in sonames like `libX11.so`; never a leading `-`) with an optional version constraint is refused. makepkg then builds without `-s`, under a configuration that pins `PACMAN=/usr/bin/pacman` and sets `PACMAN_AUTH` to `/usr/bin/false`, with `PACMAN`, `PACMAN_AUTH`, `PACMAN_OPTS`, `MAKEPKG_CONF`, `BUILDFILE` and `BUILDSCRIPT` taken out of its environment: no process that runs the recipe's code calls sudo. `-k`: that sudo caches no credential, though one you cached in the terminal before the run stays.
- **What is printed before pacman is inert.** Install scripts and the recipe diff go through a filter that shows ESC as `^[` and drops other control characters, so they cannot drive the terminal.
- **git and limits.** git, for the omarchy-pkgs clone and Omabump's own update alike, runs with hooks, fsmonitor, automatic gc and maintenance off and only the `https` protocol allowed. For the omarchy-pkgs clone, Omabump's own, your and the system's git config do not apply, so a `url.*.insteadOf` rule cannot point it elsewhere; only their `http.*` settings (proxy, CA bundle) are passed on, and proxy environment variables apply too. git fetches, `bin/sync-upstream` and mise calls run under `timeout -k`. Names from `apps.json` and `pins.json` (packages, mise tools, git refs) are checked before any of them reaches pacman, git, mise or a file name.
- **Temporary files.** Omabump's own locks and temporary files live under `~/.cache/omabump` and `~/.local/state`, never in the system temp directory; `bin/sync-upstream` gets a `TMPDIR` there too. Each check removes what a killed check left at once, and, once they are a day old, the scratch files a killed Update or an older release left (half downloads in `~/.cache/omabump/packages`, sync-upstream's temporary directories).

Before `pacman -U`, the verified package (the repo's or the vendor's download, or the makepkg output) is copied into a directory of the run's own and checked again there (its digest: the vendor's published one on the vendor route, the repo database's on the repo route, the sha256 of the file makepkg built, taken right after the build, for Build now; the signature on the repo route; the name and full version; and who owns its files), and pacman installs that copy. In order, as root:

1. `sudo install -d -o root -g root -m 0755 -- /var/cache/omabump`, only when it is not there. First each directory above it (`/var/cache`, `/var`, `/`) must be a directory, not a link, owned by root and not writable by group or others (a sticky one, as `/tmp`, may be), or the run refuses. When it is there, Omabump reads it with `stat` (not following a link) first: it must be a directory, owned by root, and not writable by group or others. Anything else is refused before anything is staged, with the fix: `sudo rm -rf -- /var/cache/omabump`, which the next run makes again (a directory `stat` cannot read is named, without the fix). In a directory only root can write, nobody else can make, replace or remove an entry, so what `stat` saw holds for the rest of the run.
2. `sudo mkdir -m 0755 -- /var/cache/omabump/run.XXXXXXXXXX`, the run's own directory, its 10 letters and digits picked at random in the installer (`secrets`) before the call, so that a run stopped while sudo asks for the password can record the name. mkdir fails on a name that is there already. It is 0755 because the checks run as you and read the copy.
3. `sudo install -o root -g root -m 0644 -- /dev/stdin /var/cache/omabump/run.XXXXXXXXXX/<package file>` for each verified file (the primary package and any installed companion split package), fed from a descriptor that Omabump opened as you without following a link (`O_NOFOLLOW`) and checked with `fstat` to be a regular file, so a symlink in its place cannot make root copy a file you cannot read.
4. `sudo pacman -U -- /var/cache/omabump/run.XXXXXXXXXX/<package file>...`.
5. `sudo rm -f -d -- /var/cache/omabump/run.XXXXXXXXXX/<package file>... /var/cache/omabump/run.XXXXXXXXXX`: the copies, then the directory, which `rm -d` removes only when it is empty. Nothing outside the run's directory is removed.

The copy in the user-writable cache can no longer be swapped between verification and install, and an update of the same package from another account stages in a directory of its own: neither run touches the other's.

The staged copies and their directory are removed once pacman finishes, whether or not it installed, and when any copy fails its signature or root-owner check; only when a copy fails its digest or version check are the run directory's staged copies kept, and the message names them. A run stopped while its copy is checked removes it and its directory with `sudo -n rm -f -d`. A run stopped while pacman runs (killed, or the terminal closed at pacman's prompt) leaves the copy to pacman, which may still be reading it, and one stopped while sudo makes the directory or writes the copy (or still asks for the password) leaves what may appear after it, with no `sudo -n rm` beside that sudo; the run never signals sudo itself, so one still asking for the password is left in your terminal (it may already be starting its command; see [the sudo surface](sudo-surface.md)): the copy's path is recorded and printed with the `sudo rm -f -d --` to run once pacman or sudo has ended, and the next Update of that app removes recorded copies and their directories first, before it reads a feed or downloads anything (not while pacman's lock file exists: `db.lck` in the DBPath `pacman-conf` names, a plain absolute path, else in `/var/lib/pacman`). The record is a file of yours, so only a line of the form `/var/cache/omabump/run.<10 letters or digits>/<file name not starting with a dot>` counts; anything else in it is dropped. A recorded copy in such a run directory whose file name holds other characters than a staged package's (letters, digits and `@._+:~-`) is never removed: it is named, quoted for the terminal, and dropped, with the `sudo rm -f -d --` that removes it when both directories pass the check below, else with why root removes nothing there. Before root removes a recorded copy, Omabump reads `/var/cache/omabump` and the copy's run directory with `stat` as in step 1: when either is a link, not root's, or writable by others, no sudo runs on it, and the message names the path and why, with no command to run. Such a record is dropped when its run directory is the problem, and kept while `/var/cache/omabump` is, since no Update stages until that is fixed. A copy 0.3.6 or older left directly in `/var/cache/omabump` is not named any more; the `sudo rm -rf /var/cache/omabump` of [Remove](../README.md#remove) removes it. Nothing is staged while that lock file exists; Update says a pacman is running, or that the lock file is stale.

### Marketplace baseline

The marketplace's static security baseline will report these capabilities, all expected:

- `privilege`: `sudo pacman -U` in `lib/omabump/privileged.py`, which `bin/omabump-install` runs
- `package-manager`: pacman (and gpg in pacman's keyring, and in a scratch keyring for a build), makepkg and mise
- `installer`: `bin/omabump-install` (scanned by its name)
- `remote-build`: Build now, once turned on, builds the omarchy-pkgs recipe at the pinned commit with makepkg

The two baseline findings that apply to this kind of plugin are addressed: omarchy-pkgs code runs only from a pinned 40-hex commit checked out detached (the clone fetches that commit by its SHA; only when a server refuses that does it fetch the pin's ref, and the commit must then be in it), and the vendor package is verified against the vendor's published digest before pacman sees it. Following master instead is an explicit opt-in ([Pinned snapshots](#pinned-snapshots)), and pinning the recipe code does not authenticate the vendor payload it downloads; see the checksum note above.

### External services contacted

The local refresh contacts no host: it fetches nothing, and runs mise with `MISE_OFFLINE=1`. The background check (every hour by default) fetches version feeds:

- `downloads.claude.ai` (Claude Desktop apt index)
- `persistent.oaistatic.com` (Codex apt index)
- `packages.perplexity.ai` (Perplexity apt index)
- `api2.cursor.sh` (Grok's update feed)
- `github.com` (`/releases/latest` redirects for T3 Code, Hermes, Crush, Antigravity CLI, Oh My Pi, Pi and Omabump itself; the omarchy-pkgs clone, fetched only while Build now is on and a row is ahead), and `api.github.com` for such a release when github.com's page fails
- `registry.npmjs.org` (OpenClaw, OpenCode Desktop; and the CLI tools Codex CLI, OpenCode, Copilot CLI, Kimi CLI, Qwen Code, MiniMax Code, Freebuff and Kilo, only while installed and CLI tools are shown)
- `downloads.claude.ai/claude-code-releases` (Claude Code, the same condition)
- `lmstudio.ai` (LM Studio download page)
- `antigravity.google` (Antigravity download page)
- `static.ampcode.com` (Amp Desktop apt index; and Amp CLI, only while installed and CLI tools are shown)
- `releases.herdr.dev` (Herdr Desktop update manifest)
- `zcode.z.ai` (ZCode update manifest)
- `kimi-img.moonshot.cn` (Kimi update feed)
- `x.ai` (Grok CLI), `openrouter.ai` (Ori) and `static.devin.ai` (Devin CLI): their version feeds, only while that CLI tool is installed and CLI tools are shown
- `aur.archlinux.org` RPC (Antigravity IDE, Trae)
- the [omarchy] repo's server pacman.conf names (`pkgs.omarchy.org`), for its database, `omarchy.db`, once a check, when a repo row is installed
- the source mise uses for each installed tool (`mise outdated`: npm, GitHub's API, PyPI or the vendor's URL, and mise's own registry, depending on the tool's backend; not mise's versions host). `mise ls` runs offline.

Update and Build now additionally contact:

- Update on repo rows: the [omarchy] repo's server (the database, the package and its signature)
- Build now: Omarchy's repo server too (its database, to see whether the repo has the release), then every host the recipe's sources and its upstream hook name: the vendor hosts above, `downloads.cursor.com` (Grok's packages), `storage.googleapis.com` (Antigravity's packages), and GitHub release assets (T3 Code)
- vendor rows: `cdn-zcode.z.ai` (the ZCode package)
- mise rows: mise's versions host `mise-versions.jdx.dev` (the release's metadata, from its cache) and the tool's download host
- Omabump's own row: `github.com` (the release tag)

A row's release notes link (`n`) is opened by your browser, not by Omabump: the hosts in `apps.json`'s `releaseNotes` and `github.com`.

No other host, no telemetry.

### GitHub API calls

Without a token GitHub's REST API allows 60 calls an hour per IP address, shared by everything on the machine (and behind the same NAT) that calls it without one, mise in your terminal included; calls with a token count against your account's own 5,000 an hour instead. Omabump sends no token of its own: mise sends the one you gave it. `bin/sync-upstream` runs without `UPSTREAM_GITHUB_TOKEN`, even when your environment has it: with a token it replaces the `.curlrc` that holds its downloads to HTTPS and to their limits, and writes the token to a file under the cache. What it calls:

- mise rows: the check's `mise outdated` asks the API for the newest release of each installed tool whose versions come from GitHub (aqua and github backends, such as Claude Code, Codex, Crush and herdr), and mise caches each answer for an hour: about one call per such tool an hour, however often the panel checks. Tools from npm (OpenCode) or a vendor's site ask those instead. The check asks mise about a tool on GitHub only while at least 20 of the hour's calls are left, counting the ones it is about to spend on the tools before it: the rest keep the versions the last check found and say why, and so do all of them when GitHub does not say how many are left. If you gave mise a token (`MISE_GITHUB_TOKEN`, `GITHUB_TOKEN`, `github.credential_command`, git's credentials, or gh's when gh keeps it in its `hosts.yml` rather than the keyring), its calls count against your account, and the check asks as usual. Update installs through mise's versions host, which needs no call while it answers; it calls the API when that host fails, when you turned the host off (`use_versions_host = false`), and when a lockfile keeps the old version and Update runs `mise up`.
- GitHub release feeds (T3 Code, Hermes, Crush, Antigravity CLI, Oh My Pi, Pi, Omabump itself): none, since the `/releases/latest` page is not the API. Only when github.com does not answer that page, or answers it with a 5xx, 403 or 429, does a feed ask the API: one call, and only while at least 20 of the hour's calls are left, counting the ones the check's mise rows may spend. A check reads that count once, from `/rate_limit`, which GitHub does not count against the limit. With fewer left, or no answer about them, the row says so and the check tries again later.

When the limit runs out, GitHub answers 403 or 429 until the hour is over. Omabump then shows the check as failed and tries once more five minutes later, not again until the next check.

## apps.json fields

How your own `~/.config/omarchy/omabump/apps.json` is merged over the shipped one, with an example, is in the README's [Adding an app](../README.md#adding-an-app). An entry larger than 64 KiB, after the merge, is dropped with a line on stderr. The fields:

- `pkg`: the package name in Omarchy's repo (also the omarchy-pkgs recipe's name), or the package name the vendor's package installs as. Any unique id for mise entries (`mise:<name>`).
- `source`: `repo`, `vendor-pkg`, `mise` or `indicator`; an entry with any other source (`self` is Omabump's own row) is dropped. That includes `omarchy`, the source of 0.1.19 and before: such an entry is dropped with a line on stderr like any other, a shipped app your entry overrides with it included; give it `"source": "repo"` and `"build": true`.
- `build` (optional, `repo` entries): `true` lets Build now build the entry's recipe in omarchy-pkgs. It must be a boolean: any other value drops the entry with a line on stderr. Without it the row is never buildable, and its note says `Not in Omarchy's repo yet`.
- `installed` (optional): package names to look for with `pacman -Q`, default `[pkg]`.
- `section` (optional, not for mise): `"cli"` lists a pacman package among the CLI tools, which Show CLI tools hides with the mise rows; `"desktop"` is the default. An entry with any other value is dropped.
- `tool` (mise only): the mise tool name, or a list of names; the first one mise has active is used. Setting it in your file replaces the list.
- `vendorPkg` (vendor-pkg): HTTPS package URL per architecture (`uname -m`), with `{version}` replaced by the feed's version.
- `checksum` (vendor-pkg, required for Update): `"feed"` reads the base64 `sha512` listed next to the file's `url` in the feed document (electron-updater's `latest.yml` format, as ZCode's manifest uses), or `{"url": ..., "algo": "sha256"|"sha512"}` reads a `sha256sum`-style list.
- `configDir` (optional): where the app keeps its settings, printed before a switch.
- `companions` (optional, `repo` route only): list of sibling package names from `[omarchy]` that must move in the same `pacman -U` transaction when installed (such as split packages with exact version pins: `opencode` and `opencode-desktop`). Each installed companion whose `[omarchy]` version is newer is downloaded, verified by sha256, signature and root owners, staged into the same run directory and installed alongside the primary package.
- `appImage` (optional, not for mise): the app's self-updating AppImage, a path under your home written `~/...` (letters, digits and `._+-`, no `.` or `..` component, at most 200 characters), used only when none of the `installed` packages is there. It must be a regular file you own, not a symlink, at most 2 GiB. `"appImage": ""` in your own file turns a shipped one off.
- `npmPackage` (optional, not for mise): the directory of the app's self-updating npm package, a path written as for `appImage`. Its `package.json`, a regular file you own, not a symlink, at most 1 MiB, gives the version, and while it is there the row is that copy's, whatever packages are installed. `"npmPackage": ""` in your own file turns a shipped one off.
- `selfUpdate` (optional): how the app updates itself, at most 100 characters, for a self-updating row's note (`Updates itself: <selfUpdate>`), its notification and the installer's refusal. The default is `open <label> to update`.
- `releaseNotes` (optional; a mise row has no link): an https link to the app's release notes, with `{version}` standing for the feed's version, or a changelog page without it. It is the row's [release notes](#release-notes) link, and wins over a `github-release` feed's own. An entry whose link breaks the rule there is dropped with a line on stderr; `"releaseNotes": ""` in your own file turns the link off, a `github-release` feed's too.
- `updateBlocked` (optional): a short reason, at most 200 characters, that turns Omabump's Update off for the row: the row still shows its versions and notifies, and says "Update off: <reason>", and `bin/omabump-install` refuses it. The shipped table uses it for a known problem in what Update would install. `"updateBlocked": ""` in your own file turns a shipped block off.
- `feed`: where the newest version comes from. Optional on a `repo` entry: without one the repo's version is the only newest one and the row is never ahead. `url` may be a string or an object keyed by `uname -m`, and must be HTTPS.
  - `apt-index` with `url` and `package`: a Debian `Packages` file.
  - `zcode-manifest` or `latest-yml` with `url`: YAML with `version:`.
  - `github-release` with `repo` (`owner/name`; anything else is the row's error, and nothing is fetched): the tag behind `/releases/latest`. When github.com does not answer that page or answers it with a 5xx, 403 or 429, the REST API's latest release names it instead, one unauthenticated call. A 404 or a redirect to the releases page means no release.
  - `json` with `url` and `path`: a jq path into a JSON document. The body must be exactly one JSON document and the path must give one value. The Python checker reads the path itself and knows only this much of jq's syntax: `.name`, `."name"`, `.["name"]`, `.[N]`, `.[]`, `?` and `|`, as in `.versions[0].name` or `.[] | .tag?`. A path with anything else (a function such as `select` or `map`, `..`, a slice) fails as "the feed path fails on this feed"; the bash checker, which ran the path through `jq`, accepted more.
  - `regex` with `url` and `pattern`: a Python regex with one capture group.
  - `aur-rpc` with `name`: the AUR's version, pkgrel stripped.
  - `command` with `command`: a local shell command that prints the version. It runs during the background check, so it is accepted only when your own `~/.config/omarchy/omabump/apps.json` sets the entry's `feed`; a command feed from the shipped `apps.json` is refused.
- `icon` and `iconLight` (optional): SVG marks for dark and light themes, as paths relative to the plugin directory. Absolute paths, URLs and `..` are ignored. Put your own marks in `assets/user/`, which git ignores, so they never count as local changes that would stop Omabump's own Update. A mark under a new path, or a removed one, shows at the next [local refresh](#the-local-refresh), the next time the panel opens. An SVG edited in place can keep its old picture until the shell restarts (`omarchy restart shell`), because the shell caches a picture by its path; give the file a new name to see it at once.

pacman versions are compared with `vercmp`; mise versions are left to mise; a self-updating AppImage's stable version is compared with `vercmp` as it is, and a pre-release not at all.

## Development and tests

`tests/run` runs every suite, in parts that `tests/run --list` names: `contract` (whole runs of `bin/omabump-check` and `bin/omabump-install` against fake `pacman`, `pacman-conf`, `gpg`, `sudo`, `curl`, `git` and `mise`: no network, no root; Omarchy's repo database is a zstd tar the tests build with bsdtar), `py` (the unit tests of `lib/omabump`, `tests/py/run`), `self-switch` (Omabump's own Update from the last bash release to this tree), `model` (the panel's own part of `Model.js` through node, `tests/model.test.mjs`, and when it runs a check, `Scheduler.js`, by scripts of events, `tests/scheduler.test.mjs`, on views as the checker writes them, in English, Ukrainian and Russian, the catalogs in `i18n/`, and the rules it applies as well as the checker on the cases in `tests/shared-rules.json`, which `tests/py/test_shared_rules.py` holds the checker to), `qml` (the panel's cursor under the pointer and its translator on shells with and without `Commons.Translations`, `tests/tst_pointer.qml` and `tests/tst_strings_*.qml`, offscreen through qmltestrunner, every QML file through qmllint, resolved against Omarchy's `qs.Commons` and `qs.Ui` where the shell is installed, the checker run by the command lines `Scheduler.js` builds, and that the panel reads of a row only what its view holds), `panel` (`Main.qml` itself in a headless quickshell, against a stub `bin/omabump-check` that notes each run: the runs it starts at start, when the panel opens, on Refresh and IPC refresh, on Show CLI tools and on a file of an older schema; skipped without quickshell, as on CI, where `qml` still checks the wiring by reading `Main.qml`), `sudo-surface` (every privileged call is `lib/omabump/privileged.py`'s, see [sudo-surface.md](sudo-surface.md)), `pin-watch`, `apps-watch` and `live-canary` (the workflows' scripts, tested in `tests/workflows/`: the pin report and its candidate, the agent list, the live canary's report and the pin repair's decisions, pull request body and `pins.json` edit, each stopped by TERM half way, and the canary's three checks, `live_canary_probe.py`, run against this tree's `lib/omabump` in a contract world, stubs for mise, curl, git, makepkg and pacman), `runner` (`tests/run` and `tests/contract/run` themselves: a part's plan, its scratch, and TERM half way, which must stop all a part or case started and remove its scratch), and `lint` (`bash -n` and shellcheck on every tracked bash script, the list `tests/run --bash-files` prints and CI's lint job checks too). It needs `jq`, `python` 3.11 or newer and `git`; without `node` the `Model.js` tests, without `qt6-declarative` the pointer test and qmllint, and without shellcheck the shellcheck half of `lint` are reported as skipped, except on CI, where the first two fail. Run it in the foreground: the Ctrl-C tests need a shell that can trap INT. `tests/run contract py` runs only those two, each from a clean scratch directory, and every part prints its time as it ends. After a change, run the part that tests it (`py` and `contract` for `lib/omabump/`, a row's view included, `model` and `qml` for `Model.js` and `Scheduler.js`, `qml` for the QML, `sudo-surface` for a privileged call), then the whole suite before a commit. CI also checks that `manifest.json`, `apps.json`, `pins.json` and the catalogs in `i18n/` parse.

Each part is a program of its own that prints TAP, and `tests/run` (Python) numbers their tests, gives each part a fresh scratch directory under `.tests/` with every XDG directory in it, and counts a part that died, timed out or reported fewer tests than it planned as a failure. The Python parts are unittest files run through `tests/tap.py`, whose `Checks` names each check as a subtest, so a scenario runs to its end with every check a line of its own, and `tests/py/run` writes its TAP with the same file. A part with nothing to run (`model` without node) says so with the plan `1..0 # SKIP`; any other part that runs no test fails. TERM or HUP to `tests/run`, `tests/contract/run` or a script they test is an exception (`tests/signals.py`, a copy in each script that runs alone), so what it started is stopped and its scratch removed, as a bash EXIT trap did. `model`, `qml` and `panel` are still bash, sourced by `tests/part.sh` with its helpers (`pass`, `fail`, `check`, `refuse`, `same`). Bash is left where it is the language of the job: the launchers in `bin/` (they must run before Python is known to be there), the contract stubs (they stand in for command-line tools: `makepkg` sources the case's PKGBUILD, the others start in about 7 ms against 12 to 18 ms for Python, at some 3400 calls a run), the live canary's container entry (`.github/scripts/live-canary` runs in a bare `archlinux:latest`, installs Python and changes to its user before anything else can run), the three bash parts and a user's own `command` feed ([ADR 0008](adr/0008-python-standard-library-only.md) has the list).

There is no Makefile. Nothing here is built, so make would only forward to `tests/run`, a second front door to keep in step with the first, and make is in neither Arch's `base` nor CI's container. `tests/run --help` and `--list` say what there is; the lab has its own entry, `tests/e2e/lab`.

The widget's QML sits beside `Model.js`, which holds the panel's own part (see [The panel's own part](#the-panels-own-part)); what each row shows is the checker's, in its view. `Panel.qml`, the manifest's entry point, is the bar icon, the IPC target and the panel's state: the cursor, the settings view, the notes the last keys left, and what each key and button does. It draws the panel with parts that take what they show as properties and answer by signals, never by reaching back into `Panel.qml`: `PanelHeader.qml` (the hero, Refresh and settings, why a check failed), `AppList.qml` (the sections and their rows), `AppRow.qml` (one row and its buttons), `RowVersions.qml` (a row's versions), `RowCard.qml` (the card beside the panel for a row or its button), `SettingsView.qml` and `PanelFooter.qml` (the key hints). `PanelLook.qml` holds what they all draw and word with: the theme's colours and font as the bar has them, the marks and the translator. `Main.qml` runs the checker when `Scheduler.js` says to and reads `status.json`, `Translator.qml` and `Strings.qml` word the text, and `PointerGate.qml` tells a hover from a pointer that moved. Each names the others through `import "." as Omabump` (`Omabump.AppRow`), since an explicit import such as `qs.Ui` outranks a file's own directory and a type of the same name added there later would take their place. The `qml` part checks that no file but `Panel.qml` names one of its ids.

`tests/run contract` runs the black-box contract suite: each case in `tests/contract/cases` runs `bin/omabump-check` or `bin/omabump-install` as a command, in a scratch home with stub programs on `PATH`. The case states the world as data and checks the exit code, the output, `status.json`, the stubs' call log and the files left behind. `tests/contract/self-switch` builds the same world with the plugin clone at v0.4.0, the last release whose installer is bash, and this tree committed after it as a release, and runs that release's own Update of Omabump: it must complete, roll back when the validation fails or the run is stopped, and leave an installer that runs (CI fetches the tag; a shallow clone without it skips the part). [tests/contract/README.md](../tests/contract/README.md) says how to write a case, and [COVERAGE.md](../tests/contract/COVERAGE.md) maps each group of the bash era's tests to the cases and unit tests that took it over.

`tests/e2e/lab` (a Python harness on the host, `tests/e2e/harness/`, driving two bash scripts in the guest) runs the unmodified scripts end to end in a disposable lab VM, against a fake Omarchy repo, vendor feed and omarchy-pkgs that it controls; the VM runs are not part of `tests/run` or CI, only the harness's own unit tests are (`tests/e2e/test_harness.py`, the `lab-harness` part). [tests/e2e/README.md](../tests/e2e/README.md) says how to run it and what it covers.

Before you file a marketplace [Verify], follow [Before filing a Verify](sudo-surface.md#before-filing-a-verify): the `sudo-surface` part, then `tests/verify-review`, which has Codex review the files that run something as root, read-only and whole, at the commit you will file.

### Live canary

The tests stub every outside tool, so they cannot see one change: on 2026-12-04 mise 2026.12.2 dropped its `ubi` backend, `mise ls --backend ... ubi` failed, and every mise row read "Update check skipped" until someone noticed. A weekly workflow (`.github/workflows/live-canary.yml`) runs Omabump's own code against the real thing, each check in a fresh `archlinux:latest` container, as a user of its own (`.github/scripts/live-canary`):

- `mise`: mise from Arch's repos, `crush` installed at 0.50.0 under a `latest` request, as Omarchy's config asks for its agents. The checker's mise code (`lib/omabump/mise.py`, through `.github/scripts/live_canary_probe.py`) must read it with no error, on an allowed backend, with a newer version to update to. Against the checker from before the ubi fix it fails with `backend_error`.
- `feeds`: `feed_version` for every entry of `apps.json` with a feed, and Omabump's own. A feed that fails is asked again once, 30 seconds later.
- `build`: `bin/omabump-install --build crush-bin`, the real run, with `buildAhead` on: the pinned omarchy-pkgs commit, `bin/sync-upstream`, the recipe's hook when it has one, makepkg. `sudo` is a stub that refuses every call but the `mkdir` of the run's own staging directory (which it only pretends to make), so the run ends at the next one, which must be the copy of the package it built into that directory; the package's files must then all be root's (`foreign_owners`). Not covered: the staged copy's checks, `pacman -U`, the package's install script, and the comparison with Omarchy's repo (the container has no [omarchy] repo, so the run never refuses for "use Update instead"). The job runs omarchy-pkgs' code with no token at all.

Each check runs the same by hand, from the plugin's directory: `docker run --rm -v "$PWD":/src:ro archlinux:latest /src/.github/scripts/live-canary mise` (or `feeds`, `build`). `build <40-hex commit>` builds at that omarchy-pkgs commit instead of the pin.

A check's failure, or its step's time limit, does not fail the run, so a network error mails nobody; only a runner or container that never starts does. The report job saves the ids that failed (`mise`, `build`, or `feed:<pkg>` for one feed; a check that stopped half way counts under its own name too), with `pin:<commit>` beside a failing `build`, as the run's `live-canary-state` artifact, reads the one the scheduled run before it left, and opens or updates one issue ("Live canary: a real-world check is failing") only when an id failed in both. Any run that finds every check passing closes it. The issue names the failing checks with their logs, under 65536 characters. A `build` failure in two scheduled runs in a row also starts the pin repair ([Pinned snapshots](#pinned-snapshots)). mise gets the run's read-only token for its GitHub calls, as it would a user's; `feed_version` sends none, as in a check. GitHub pauses scheduled workflows after 60 days without activity in the repository; Actions then offers to enable it again.

## Differences from the bash era

0.4.0 is the last release whose checker and installer hold bash code. Its checker had a Python port beside it, held to the bash one by a tool that ran both on every case and diffed what they left; the installer's port was held the same way before it replaced the bash one. What the ports did on purpose differently, and the bash bugs fixed on the way:

- **Fewer processes.** `jq`, `vercmp`, `mktemp`, `stat`, `sed`, `awk`, `sha256sum` and the rest run in process. pacman's installed packages are read with one `pacman -Q`; the machine's architecture is the kernel's (`os.uname`, no `uname -m`); `pacman-conf DBPath` and git's `http.*` settings are asked once, when first needed; Build now's `--prepare` of a switch runs `makepkg --printsrcinfo` once.
- **The staging directory's checks** use `lstat` and give `stat`'s own words in any locale; the run directory's random name is picked in process (`secrets`), the same form as before. The package file root reads is checked on the descriptor (`fstat` after an `O_NONBLOCK` open), not through `/proc/self/fd`.
- **A `json` feed's path** is read by a small reader of jq's path syntax (see [apps.json fields](#appsjson-fields)): a path with a jq function fails where the bash checker, which ran `jq`, accepted it.
- **Stopping a run.** TERM to the checker's pid alone (`kill <pid>`) ended it only once the command it waited for ended, up to 120 s for mise; it now stops that command and ends at once, exit 143. The panel signals the whole group through `timeout`, which both always handled. A Ctrl-C during Omabump's own fast-forward was sometimes lost in bash, which then kept the release; Python rolls back every time.
- **A status.json of the wrong shape.** One whose `omarchyPkgs` was not an object stopped every check with a jq error and exit 5, so the rows never refreshed until the file was removed; a check now starts from no pin commit. One holding several JSON documents was accepted; it now counts as no check.
- **An apps.json feed that is not an object** printed jq's errors as the row's error and on the indicator's stderr; the row now says the feed is not an object.
- **JSON files read as plain JSON.** The checker no longer imitates jq on its own files: a `shell.json` that holds several JSON documents is ignored as not JSON (jq read each, and the settings joined their answers line by line); a user `pins.json` whose `omarchyPkgs` is `null` or `false` leaves the shipped pin in place, as for every other field where `null` means not set (jq's merge took it as no pin at all); a pin's `commit`, `ref` or `follow` keeps a trailing newline, which then fails its check, where a shell's `$(...)` dropped it. A row's `error` counts toward a failed check when it is set to anything but `null`, `false`, `0`, `""` or an empty list, as the widget reads it; a `runError` or `miseError` that is no string counts as none.
- **Build now's keyring.** The keyring's name was chosen before the directory was made, so a run whose name was taken removed another run's keyring on its way out; a name taken now refuses and removes nothing.
- **Shell errors.** No terminal for the `[y/N]` of Omabump's own Update printed bash's own error with a line number; it now says `omabump: no terminal to ask on (/dev/tty: ...)`, and reads it as no as before. `omabump-install` with options and no package exited 1 with bash's `${1:?}` error; it now prints the usage line and exits 2, as for an unknown option.
- **Paths printed for you to paste** are quoted in the form of bash's `printf %q`, but a path with any character that does not show as itself (a no-break space, a zero-width or format character, a private-use one) is written whole as `$'...'`, where `printf %q` left those as they were.
- **Old status.json rows.** A row without `switchRoute` (written by 0.1.17 or earlier) offers no Switch until the next check rewrites the file, where the panel used to guess it from the row's source. A row's `unread` is its field alone, no longer guessed from its note.
