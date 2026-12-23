# Omabump

Omabump is an Omarchy bar widget that shows which AI desktop apps and coding-agent CLIs on this machine have a newer version, and installs one app's update in a terminal when the user presses its button. These are the words the code, the panel and the docs use for that domain. Each term names the module that owns it (`lib/omabump/` unless a path says otherwise). Decisions that are settled live in [docs/adr/](docs/adr/).

## Apps and rows

**App**:
An entry of the app table: the shipped `apps.json` with the user's `~/.config/omarchy/omabump/apps.json` merged over it by `pkg`. It says how to find the app, where its newest version comes from and which route installs it. Owner: `apps.py` (`App`, `apps_table`).
_Avoid_: entry (fine for the JSON object), package

**Row**:
One app as the last check found it on this machine: an element of status.json's `apps` and one line of the panel. An app that is not installed has no row. Owner: `row.py` (`Row`, `Stored` reads a stored one and is the one list of a row's fields, `derive` makes one from its readings by the rules, `Row.to_json` writes it), `rules.py` (the rules the installer shares), `state.py` stores it.
_Avoid_: item, app (in Python, `App` is the table entry; see ambiguities)

**Row id**:
A row's `pkg`: the package name for a packaged app, `mise:<name>` for a mise entry, `self:omabump` for Omabump's own row. Mute, skip, notifications and `omabump-install <pkg>` all key on it.
_Avoid_: package name (it is not always one)

**Section**:
The group a row is listed in: `desktop`, `cli` or `plugin`, shown as Desktop apps, CLI tools and Plugin. It comes from the route, unless the app names one. Owner: `apps.py` (`SECTIONS`, `Route.section`).

**CLI tool**:
A row in the `cli` section: a coding-agent CLI packaged in Omarchy's repo (repo route with `"section": "cli"`), or a tool the user's mise config asks for (mise route). Show CLI tools hides both kinds.
_Avoid_: mise row, when you mean both kinds

**Omabump's own row**:
The row for Omabump itself (`self:omabump`, source `self`, section `plugin`), listed only while a newer release exists or its check failed. Owner: `route_self.py`, `view.py` (`listed`).
_Avoid_: self row

**Self-updating app**:
An app installed as a copy that replaces itself: the vendor's AppImage (`appImage`) or an npm package that updates in place (`npmPackage`). Its row has no Update, Switch or Build now, and its note says how the app updates (`selfUpdate`). Owner: `installed.py` (reading its version), `row.py` (`derive`).
_Avoid_: self-update (see ambiguities)

**Seed**:
A package kept installed only so Omarchy can set up a self-updating copy from it (`openclaw`). Update is off for it.

## Versions and news

**Installed version**, **installed name**:
What pacman, mise, Omabump's `manifest.json` or the copy's own files report, and the package name it is installed under. `installed` is empty when the version is unknown. Owner: `installed.py`.

**Newest version**:
The newest release known of a row's app (`latest`). On a repo row it is the vendor's while the row is ahead, else the repo's. The row shows it after `→`, except where Update installs an older one: there the view's `offered`, the repo's version, shows instead. `versionFrom` says where it came from (`feed`, `repo`, `mise`). Owner: `row.py` (`derive`), from its readings.
_Avoid_: latest version, target

**Update version**:
The version Update itself will install (`updateVersion`) and where it comes from (`updateFrom`: `repo`, `feed`, `mise`), or empty when Update has nothing to install. On a repo row where the vendor is ahead of Omarchy's repo, `updateVersion` is the repo's full version while `latest` stays the vendor's. Skip, view, notifications and the installer read it instead of re-deriving the condition. Owner: `row.py` (`update_target`, `derive`).

**Feed**:
Where an app's newest release is read: an apt index, a GitHub release, a JSON path, a regex, the AUR RPC, a `latest.yml`, or a local command (user file only). Optional on a repo app; without one the row is never ahead. Owner: `feeds.py` (`feed_version`), `feedpath.py`.
_Avoid_: source (that is the route's name)

**Omarchy's repo**:
The pacman repo `[omarchy]` that `omarchy update` installs from: packages built from omarchy-pkgs and signed with Omarchy's key, listed in an unsigned database. The repo version is its full version (`[epoch:]pkgver-pkgrel`). Owner: `repo.py`.
_Avoid_: omarchy-pkgs (that is where the recipes live), the AUR

**omarchy-pkgs**:
The git repository of Omarchy's build recipes. Update never runs its code; Build now runs it at the pin. Owner: `pkgs.py` (`Clone`).

**Vendor**:
The app's maker. On a repo row the vendor version (`vendorVersion`) is the feed's newest release; on a vendor route row the vendor also ships the package.

**Ahead (of the repo)**:
The vendor has a release newer than the installed version and than the repo's, or the repo is known not to have the package. Never while the repo could not be read (`repoFailed`). It is the second level of news, in the warning colour. Owner: `rules.py` (`vendor_ahead`).
_Avoid_: newer, pending

**Held**:
An ahead repo row whose repo has an older package and whose route works: Update waits for the repo, and the note starts "Not in Omarchy's repo yet" (`held`, `holdClause`).
_Avoid_: waiting, hold (see ambiguities)

**Release-age hold**:
A recipe's `min_release_age`: Build now is not offered for a release until it has been known that long. Owner: `pkgs.py` (`build_hold`).

**Newer**:
What kind of newer version a row has, in its view: `update` (Update installs it), `ahead` (only the vendor has it), `waiting` (no install path here) or empty. Counts, the bar icon and the colour of the version after `→` (the view's `latestTone`) follow it. Owner: `view.py` (`_Row.newer`).

**Stale**, **unchecked**, **unread**:
A row's version is the last known one because this check could not read it; its newest version is not known (a skipped mise check, a self-updating app's pre-release or unknown version); a local refresh wrote it and no check has read it since. None of them may read as current.

## Routes and actions

**Source**:
The `apps.json` field that names an app's route: `repo`, `vendor-pkg`, `indicator`, `mise`, or `self` for Omabump. Code asks the route for its facts, never the source's name. Owner: `apps.py` (`route(source)`).

**Route**:
What a source means: how versions compare, where the newest comes from, what reports the installed version, whether Switch and Build now apply, and the default section. It also answers for its rows: whether Update can install through it on this machine, the Update tip, the card's plain line, why Update refuses, and whether the app restarts after Update. The routes are repo, vendor, indicator, mise and self; a source no route names gets `NO_ROUTE`. Owner: `apps.py` (`ROUTES`, `Route.can_install`), installers in `route_*.py` (`install.INSTALLERS`, by route).
_Avoid_: backend (a mise term), source when you mean the facts

**Update**:
The action on a row (button, `Enter`, `omabump-install <pkg>`): install the newest version through the row's route. It never builds. Owner: `install.py`, `route_repo.py`, `route_vendor.py`, `route_mise.py`, `route_self.py`.
_Avoid_: install, upgrade (see ambiguities for the other meanings)

**Update off**:
The app's `updateBlocked` reason turns Update (and Build now) off for the row; the row still shows versions and notifies (`blocked`).
_Avoid_: blocked, when you mean a recipe blocker

**Build now**:
The action (`b`, `omabump-install --build <pkg>`) that builds Omarchy's recipe for a release the vendor has and the repo does not yet, at the pinned omarchy-pkgs commit, and installs the unsigned result. Off until the `buildAhead` setting is on. Owner: `route_build.py`.
_Avoid_: build ahead (that is only the setting's key)

**Buildable**:
Build now could run for the row: ahead, the app says `"build": true`, Update is not off, the build tools are there, and no recipe blocker or release-age hold is known. It does not depend on `buildAhead`. `buildNoteFrom` says which reason is in the way (`entry`, `off`, `tools`, `recipe`). Owner: `row.py` (`derive`).

**Recipe blocker**:
A reason the recipe cannot follow its vendor: no recipe for the package, or no upstream watch. Owner: `pkgs.py` (`Clone.blocker`).

**Pin**:
The omarchy-pkgs commit in `pins.json` that every recipe read and every Build now starts from. It moves when Build now stops building at it, by a release. Owner: `settings.py` (`load_pins`).
_Avoid_: pinned, when you mean a mise tool (see ambiguities)

**Following master**:
A user's `pins.json` with `"follow": "master"` in place of the pin, at their own risk; the panel says "following master (unpinned)".

**Switch**:
The action (`w`, `omabump-install --switch <pkg>`) that installs the app's canonical package in place of the same app installed under another name (`chatgpt-desktop`, `z-code-bin`), at the same or a newer version. Repo and vendor rows only (`switchRoute`). Owner: `switch.py`.

**Update all**:
The panel's one run for every row Update can install and that is not quiet (`omabump-install --all <pkg>...`): the repo rows and their companions first, in one `pacman -U`, then the other rows one at a time. It never builds, and leaves Omabump's own row alone. One app that fails leaves the others going; no at pacman's prompt, or a stop, ends the run. Owner: `install.py` (`Run.run_all`, `Tally`), `route_repo.py` (`install_batch`).
_Avoid_: batch (that is only its repo part), `omarchy update`

**Rollback**:
The action (`u`, `omabump-install --rollback <pkg>`) that puts back the newest signed version older than the installed one, from pacman's cache or by Omabump's own record of what it installed, with the app's installed companions at that same version, and then skips the version it left. Owner: `rollback.py` (`find_rollback_set`), `route_repo.py` (`install_rollback`).
_Avoid_: downgrade (that is what the staging calls the change to one package), roll back, when you mean what Omabump's own Update does on failure

**Companion**:
A package an app's `companions` in `apps.json` names, split from the same build as the app's own (`opencode-desktop` beside `opencode`): when it is installed, it is updated and rolled back with the app, in the same `pacman -U`. Repo rows only. Owner: `apps.py` (`App.companions`), `route_repo.py`.
_Avoid_: companion for any other package that shares a `pacman -U` (see ambiguities)

**Already installed**:
The outcome of an Update when something else installed the version the panel showed since the last check: it succeeds, says so and refreshes. Owner: `install.py` (`already_installed`), `staging.py` (`guard`), `installed_now.py` (`nothing_newer`).

**Prepare**:
`omabump-install --prepare`: a run that goes as far as it can without installing, and says what a real run would refuse or say.
_Avoid_: dry run (fine in prose)

**Omabump's own Update**:
Update on Omabump's own row: fast-forward the plugin's clone to the release tag, validate, reload, and roll back on failure. Owner: `route_self.py`.
_Avoid_: self-update, plugin update (`omarchy plugin update` is a different command)

## Checking

**Check**:
One run of `omabump-check` that reads every app's installed and newest version and writes status.json: at its start, marked checking, and at its end. Owner: `check.py` (`Checker`).
_Avoid_: refresh (see ambiguities), scan

**Check lock**, **check-run record**:
The lock one run of `omabump-check` holds while it checks (beside the local refresh's, which a check takes while it waits or decides whether one is due), and the record of the last check that took it: when it started, whether it read the CLI tools, and whether it completed. A Refresh (`--follow`) is answered by a check that started after it was asked for; when none has completed, it checks itself under the lock it waited for. A check that stops early takes its record with it. Owner: `check_lock.py` (`CheckLock`).
_Avoid_: lock, on its own (Build now's clone has one too)

**Due**:
A check is due an interval after the last one started (less 30 s), or 5 minutes after a failed one (its retry). `--if-due` runs one only then. Owner: `due.py` (`is_due`, `read_attempt`, `run_recent`).

**Local refresh**:
`omabump-check --local`: reread the installed versions offline between checks and derive each row again from what the last check stored. It fetches nothing and notifies no one. A row it cannot settle offline it marks not checked, and the run exits 80 to ask for a full check. Owner: `local.py` (`refresh`, `refreshed`, `Kept`: the stored readings), `row.py` (`derive`).
_Avoid_: refresh, on its own

**Failure**:
Why a check failed as a whole (`failures`, each with the rows it is about), as opposed to a row's own `error`. It counts unless every row it names is muted or hidden. The checker retries by it and the panel says it, by the same rule. Owner: `state.py` (`failures`, `failure_counts`, `check_failed`), `Model.js` (`failureCounts`).

**Notification**:
A check's announcement of a new version, once per row id and version: `<pkg>` for a row's newer version (on a repo row, one Update installs), `ahead:<pkg>` for a buildable ahead release while `buildAhead` is on. Quiet rows announce nothing. Recorded in `notified.json`. Owner: `notify.py` (`Notifications`), `rules.py` (`announce_action`).

## status.json

**status.json**:
The last check's result in the state directory, and the only interface between the checker and the panel. Only `state.py` reads and writes it. Owner: `state.py` (`Status`, `status_load`).

**Facts**:
Every field of status.json except a row's `view`: what the checker found. The checker, the local refresh and the installer read them.

**View**:
A row's `view`: everything the panel shows of the row (label, section, versions, newer, second line, actions, tips, release notes link, card), made from the facts at every write. The panel reads nothing else of a row. Owner: `view.py` (`row_view`, `VIEW_TYPES`).

**Schema version**:
status.json's top-level `schemaVersion`, 2 since rows carry views. A file of 1 holds the same facts and counts as no check for the panel, `--if-due` and `--local`. Fields are added within a version, never removed or renamed. Owner: `state.py` (`STATUS_SCHEMA`), `Model.js` (`schemaVersion`).

**Note**:
A row's exceptions (`noteParts`, `buildNoteParts`, `omarchyPkgs.noteParts`), made only as parts and written in English beside them (`note`, `buildNote`, `omarchyPkgs.note`), worded from the parts by `en.json`, for terminals, tests and older panels. The panel reads only the parts. Owner: `i18n.py` (`english`), `row.py` (`Row.to_json`).

**Part**:
One clause of a note or a view text as `{key, args}`, a key of `i18n/en.json`, which the panel and notifications word in the user's language. Owner: `i18n.py` (`part`), `Model.js` (`partText`).
_Avoid_: message, string

## The panel's own part

**Mute**:
A setting (`mutedApps`) that takes a row out of every signal (counts, bar icon, failures, notifications) and keeps it listed and its buttons working. Owner: `settings.py` (`load_quiet`), `Model.js` (`isMuted`).
_Avoid_: hide, ignore

**Skip**:
A setting (`skippedVersions`) that silences one version of a row as mute does, until a newer version appears or that version is installed (`skipEnded`, the view's `skipOver`). Owner: `rules.py` (`row_skipped`, `skip_has_ended`), `Model.js` (`isSkipped`).
_Avoid_: ignore version, snooze

**Quiet**:
Muted or skipped. Owner: `rules.py` (`row_quiet`), `Model.js` (`isQuiet`).

**Scheduler**:
When this shell runs a check or a local refresh, and with what command line: one state machine that `Main.qml` hands every event to (the timers, Refresh, the panel opening, status.json read, a run's words and exit) and that answers with the process to start. Owner: `Scheduler.js` (`schedule`).
_Avoid_: timer, when you mean the whole of it

**Show CLI tools**:
The setting (`showCli`) that lists or hides the `cli` section and its failures.

**Card**:
The box beside the panel for the row or button under the cursor: the versions Omabump knows and what each key does. Owner: `view.py` (`card`), `RowCard.qml`, `Model.js` (`card`).
_Avoid_: tooltip (the card replaced it in 0.3.4)

**Release notes**:
The link to the newer version's notes, opened in the browser with `n`. Built only from `apps.json`'s `releaseNotes` or a `github-release` feed's exact tag, never from a feed's document. A link without `{version}` is a changelog page. Owner: `feeds.py` (`release_notes_url`), `view.py` (`notes`).

## Installing safely

**Staging directory**:
`/var/cache/omabump`, root's and writable by root alone, where every package is copied before `pacman -U`. Owner: `staging.py`, `env.py`.

**Run directory**:
`/var/cache/omabump/run.<10 letters or digits>`, made by root for one install run.

**Staged copy**:
The root-owned copy of a verified package in a run directory, checked again before pacman installs it. Owner: `staging.py` (`StagedCopy`, `stage_and_install`); a switch's install scripts are shown from it.

**Recorded copy**:
A staged copy a stopped run left, written to a record in the user's cache, which the next Update of that app removes after checking both directories on disk. Owner: `staging.py` (`staged_left_copies`, `clear_staged_left`).

**Privileged call**:
A command run as root. Each is one function of `privileged.py`, listed with its guard in docs/sudo-surface.md.
_Avoid_: sudo call (makepkg's build is a privileged call too: it runs no sudo itself, but `-s` makes pacman ask sudo for build dependencies)

**Orphan link**:
`/usr/bin/<pkg>` left as a symlink no package owns by a vendor package's install script, removed after a vendor install. Owner: `route_vendor.py`.

## Testing

**Contract case**:
A black-box test in `tests/contract/cases`: a `case.json` with the `world` (stubbed programs' answers, files, settings), the `run` and what to `expect` (exit code, output, status.json, the stubs' call log, files). It names no function of the code it runs.

**paths.json**:
A file in the plugin directory that moves root's paths (the staging directory, pacman's database, `/usr/bin`) for the contract tests. The shipped plugin has none. Owner: `env.py`.

**Shared rules**:
`tests/shared-rules.json`: the cases both the checker and the panel (`Model.js`, `Scheduler.js`) must answer alike, for the rules each still applies (the quiet settings, failures, whether a run is recent).

**Lab**:
The disposable lab VM where `tests/e2e/lab` runs the unmodified plugin against a fake Omarchy repo, feed and omarchy-pkgs, and drives the real panel.

**Live canary**:
A weekly CI workflow that runs Omabump's code against the real mise, every feed and Build now at the pin, and opens the pull request that moves the pin.

## Relationships

- An **App** has one **Source**, which names one **Route**; installed, it has one **Row**.
- A **Row** has **Facts** and one **View**; the checker writes both, the panel reads only the **View** and applies **Mute**, **Skip** and **Show CLI tools** itself.
- A repo **Row** can be **Ahead**, and then **Held** or **Buildable**; Update installs the repo's version, **Build now** the vendor's.
- Every pacman install (**Update** on a repo or vendor row, **Build now**, **Switch**, **Rollback**, the repo part of **Update all**) puts one **Staged copy** of each of its packages in a **Run directory** of its own, installed together through one **Privileged call**. A mise Update and **Omabump's own Update** run no root command.

## Flagged ambiguities

- **"Update"** means five things. The action (`omabump-install <pkg>`, the button) is the glossary's meaning. `updateAvailable` is a fact true for any newer version, ahead included, while the panel's "N updates" counts only rows whose view says `newer: update`. `omarchy update` is Omarchy's system update, which a row reports as "Updates with omarchy update" (`omarchyUpdate`). A self-updating app "updates itself". Omabump's own Update is the self route.
- **"self"** is both Omabump (source `self`, `route_self.py`, `self:omabump`, `tests/contract/self-switch`) and an app that updates itself (`selfUpdating`, `self_update_parts`, `App.self_update`, the `selfUpdate` field). Say "Omabump's own" and "self-updating".
- **"refresh"** is the local refresh (`--local`, offline), but also the panel's Refresh button, `r` and IPC `refresh`, which run a full check (`omabump-check --follow`: one that started after the request, by whichever run took the lock), and the installer's `check_again` after an install, which runs `omabump-check --wait`, a full check too (its `--prepare` line still calls it "the panel's refresh").
- **"hold" / "held" / "waiting"**: `held` is a repo row waiting for Omarchy's repo; a release-age hold is the recipe's `min_release_age`; "Held back by your mise settings" (`note.miseHeld`) is a mise request; the view's `newer: waiting` is a newer version with no install path, not a row waiting for the repo.
- **"blocked" / "blocker"**: `blocked` is Update off (`updateBlocked`); a recipe blocker (`Clone.blocker`, `buildNoteFrom: recipe`) is a recipe that cannot follow its vendor.
- **"pin"**: the omarchy-pkgs commit in `pins.json`, and a mise tool "Pinned to 0.96" by the user's own mise request (`note.misePinned`).
- **"skip"**: Skip a version (`skippedVersions`), and "Update check skipped" (`note.checkSkipped*`), a mise tool on a backend Omabump does not ask about, which leaves the row unchecked.
- **"stale"**: a row whose version is the last known one (`stale`), and a `checking` mark in status.json older than 10 minutes, which the panel stops believing (`Scheduler.js`'s `staleMs`).
- **"switch"**: the Switch action, and `self-switch`, the test of Omabump's own Update from the last bash release.
- **"app"**: in Python, `App` is a table entry; in `Model.js` and the QML, `apps` holds the rows' views; in the UI, "Desktop apps" is a section that excludes CLI tools.
- **"companion"** is a package the app's `companions` declares. The other packages of one `pacman -U` are not: Update all installs several rows' own packages together, and none is another's companion (one that a row of the run also declares is that row's own). In code, `staging.Package.companion` means the declared kind only, and a refusal says "companion" for it alone; what installs together is the plan, a list of `Package`.
- **"vendor"**: the `vendor-pkg` source, which the docs call the vendor route, and on a repo row the vendor's version from the feed. A repo row's "vendor" never installs anything.
- **"note" / "notes"**: `note` is a row's exceptions; the view's `notes` is the release notes link.
- **"installable" / "updatable"**: the fact `installable` means Update can install a newer package now (`Row.installable`); in code, whether the route can install here at all is `Row.route_ok`, and it is not stored. The view code's `updatable` adds `updateAvailable` and not self-updating, and that is what the `update` action follows.
- **Skip's end**: the fact is `skipEnded` (`Row.skip_ended`, the skipped version once `skip_has_ended`), the same thing in the view is `skipOver`.
