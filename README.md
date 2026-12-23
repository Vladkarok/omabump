# Omabump

Updates for your AI apps and coding-agent CLIs: what is newer in Omarchy's repo, at the vendor or in mise, and a button that updates that one app.

![Omabump panel](preview.png)

An Omarchy bar widget. It lists the AI desktop apps and coding-agent CLIs installed on this machine, the installed and the newest version of each, and updates one app in a terminal when you press a button. It never installs anything on its own. The project was previously called Agent Apps.

Omarchy ships these apps as packages of its own pacman repo, [omarchy], built from the recipes in [omacom/omarchy-pkgs](https://github.com/omacom/omarchy-pkgs), and pacman owns their updates. Omabump works with that. For each app it shows the newest version in Omarchy's repo and the newest at the vendor, and **Update** installs the signed package from Omarchy's repo, the one `omarchy update` would install next, without waiting for it. Update never builds anything.

The repo follows a vendor release after a while: usually under an hour, but measured at hours for some apps (Claude Code about 3.5 hours, Codex about 16, Pi about 25, because Omarchy holds that recipe's new releases for 24 hours). In that window the row shows the vendor's version in the warning colour. **Build now** covers it: it builds Omarchy's own recipe for that release on this machine, from a pinned omarchy-pkgs commit. It is off until you turn it on, and the package it produces is not signed by Omarchy. Once the repo publishes a higher version than that build (a later release or pkgrel), Update and `omarchy update` replace it with the repo's signed package.

How it works inside, from the check's schedule to the security model, is in [docs/internals.md](docs/internals.md).

## Prerequisites

- sudo rights: Update runs `pacman -U` and a few file commands as root ([which](#what-update-and-build-now-do-to-your-machine))
- `python` (`python3`) 3.11 or newer and `timeout` (`coreutils`): the check and the installer are Python, and the panel bounds background checks with `timeout`. Without `python3` the check fails with a line in the shell log saying so, and the panel shows the check as failed
- For Update: `sudo`, `curl`, `gpg` (`gnupg`), `bsdtar` (`libarchive`) and `vercmp` (`pacman`)
- For Omabump's own Update: `git` and `ssh-keygen` (`openssh`), which verifies the release's signature
- For Build now, also: `base-devel` (makepkg), `git`, `jq`, `python` 3.11 or newer (what omarchy-pkgs' `bin/sync-upstream` needs), and `gpgconf` (`gnupg`)
- `notify-send` (`libnotify`), optional, for desktop notifications when "Notify on new releases" is on
- `mise`, optional, for the agent CLIs your own mise config still asks for
- `7zip`, optional, to read the version of an app installed as its self-updating AppImage (T3 Code); without it that row shows "version unknown"

When something is missing, the row has no Update button, or no Build now, and says what to install, for example "Missing: makepkg, jq; sudo pacman -S --needed base-devel jq".

## Install

```sh
omarchy plugin add https://github.com/vladkarok/omabump.git --enable
```

`omarchy plugin add` asks for confirmation; from a script pass `--yes`.

The widget lands in the bar's right section. Move it with `omarchy bar move io.github.vladkarok.omabump --section center --index 0` (sections: left, centerBegin, center, centerEnd, tray, right).

## What Update and Build now do to your machine

Nothing changes until you press a button on a row. Update, Build now and Switch each open a floating terminal and run `bin/omabump-install` ([each route in detail](docs/internals.md#update-routes)):

- **Update** (`bin/omabump-install <pkg>`), on a row from Omarchy's repo (the `repo` route): downloads the package Omarchy's repo publishes (and any installed companion split package that moves with it, such as `opencode` and `opencode-desktop`) and checks each one before sudo: its sha256 against the repo's database, its signature with gpg in pacman's keyring (the key must be one pacman trusts fully and has not disabled, which is how Omarchy's own key is there), and its name and version with `pacman -Qp`. It then copies them to a root-owned directory, checks each copy again, and installs them together with `sudo pacman -U`. Nothing is built and no code from omarchy-pkgs runs. It is offered when the repo has a newer package than the one installed.
- **Build now** (`b`, `bin/omabump-install --build <pkg>`), while the vendor has a release the repo does not: runs `bin/sync-upstream` and the recipe's upstream hook from the omarchy-pkgs commit this release pins ([why a pin](docs/internals.md#pinned-snapshots)), prints the recipe diff, builds the package with makepkg and installs it with `sudo pacman -U`. It runs Omarchy's build recipe as you, and the package is not signed by Omarchy. It is off until you turn it on ([Build now](#build-now)).
- **vendor** rows (ZCode): download the vendor's own Arch package over HTTPS, check it against the checksum the vendor publishes, and install it with `sudo pacman -U`.
- **mise** rows: `mise install <tool>@<version>`, with `MISE_MINIMUM_RELEASE_AGE=0` as Omarchy's own agent wrappers run it, so a `minimum_release_age` you set does not hold a release back. No sudo, and your mise config is not touched; when a lockfile keeps the old version, Update then runs `mise up <tool>`, which rewrites the lockfile.
- **Switch** (`w`, on a row installed under another package name, such as Codex as the AUR's `chatgpt-desktop` or ZCode as `z-code-bin`): `bin/omabump-install --switch <pkg>` installs the canonical package in place of the installed one, from Omarchy's repo or the vendor, and pacman asks before it removes the old package ([details](docs/internals.md#switch)). Update does the same when the repo's package is newer.
- **Omabump's own row**: a git fast-forward of the plugin's clone to the release tag, once its signature is verified and you answer y (see [Updating Omabump](#updating-omabump)).
- **indicator** rows, and apps that update themselves, have no Update; the row says how the app updates.

Everything but the install runs as you. sudo runs only in that visible terminal, to install the package you asked for (plus any installed companion split package declared in `apps.json`, such as `opencode` beside `opencode-desktop`), whether you update, build or roll back:

- `sudo install -d` makes `/var/cache/omabump`, root's and 0755, when it is not there. `sudo mkdir` makes the run's own directory in it, and `sudo install` copies each verified package there.
- `sudo pacman -U` installs those copies in one transaction, after pacman asks.
- `sudo rm -f -d` removes the copies and their directory (`sudo -n` when the run is stopped before pacman starts; the next run for that app removes what a run stopped during pacman left).
- After a vendor install, `sudo rm` removes `/usr/bin/<pkg>` when it is a link no package owns to a file of the installed package ([why](docs/internals.md#vendor)). While the vendor build of ZCode is installed, `zcode` is not on PATH, so start it from the app launcher or run `/opt/ZCode/zcode`.
- When the recipe's build dependencies are missing, Build now installs them before makepkg runs, in a step of its own that it prints first: `sudo -k pacman -S --asdeps --needed -- <dependencies>`, from your repos, after pacman asks. makepkg itself runs without `-s` and has no way to sudo.

Once the install is done, or has failed or been declined, Omabump drops the cached sudo credential (`sudo -k`) before anything else runs, so nothing that runs after it can reuse it; that includes one you cached in that terminal before the run. What runs as root is pacman, the package's install script and pacman's hooks. Omabump never changes sudo configuration, and the background check runs as you and executes nothing it downloads. [docs/sudo-surface.md](docs/sudo-surface.md) lists every privileged call with its guard.

Omabump itself writes to `~/.cache/omabump`, `~/.local/state/omarchy/plugins/io.github.vladkarok.omabump`, `/var/cache/omabump` (the staged package, through sudo), the plugin's own clone in `~/.config/omarchy/plugins/io.github.vladkarok.omabump` (its own Update, which refuses while the clone has local changes or untracked files, and rolls a failed update back with `git reset --hard` and `git clean -fd`) and, when you change a setting or roll back, Omarchy's `~/.config/omarchy/shell.json`. Beyond that, pacman installs packages, `mise install` (and `mise outdated`) may write under `~/.local/share/mise`, `mise up` rewrites a lockfile as above, and `bin/sync-upstream`, its hooks and your own `command` feeds can write wherever your user can. What runs at each step, and what each guarantee covers, is in the [security model](docs/internals.md#security-model).

A package built by Build now says `Packager: Unknown Packager` in `pacman -Qi`. pacman replaces it with the repo package once the repo's full version is higher, and `sudo pacman -S <pkg>` puts the repo package back at any time. Switching Omarchy's channel (`omarchy channel set`) runs `pacman -Syyuu --noconfirm`, which also puts the repo's older version back, without asking.

## Using it

The bar icon turns the urgent colour when an app can be updated, and the warning colour when the only news is a release the vendor has and Omarchy's repo does not. Left click opens the panel, middle or right click checks now.

The tooltip and the panel header say one of:

- all current;
- N updates, N ahead of the repo, or both (`2 updates · 1 ahead of the repo`);
- check failed;
- last known: rows that keep an earlier run's version because this run could not get one;
- N newer, no Update here: newer releases on rows without an Update button;
- All checked current, N unchecked: rows whose newest version is not known, such as a CLI tool whose update check was skipped ([How CLI tools are found](docs/internals.md#how-cli-tools-are-found)), a self-updating app's pre-release or unknown version, or a version the local refresh found that no check has read yet.

"(+N muted/skipped)" follows when quiet rows have updates. A failed or skipped check never reads as up to date. A muted row's failed check shows only on the row and in the tooltip ([Mute](#mute)); an unchecked muted row still counts as unchecked. A check that stopped part way, killed or interrupted, says so in every bar, whoever started it.

A check runs once per interval (an hour by default), and a failed one is tried once more about 5 minutes after it started. Between checks the panel rereads the installed versions, offline, so an app updated by `omarchy update` stops offering its Update. [How both are scheduled](docs/internals.md#checks-and-the-local-refresh).

The panel has three sections: Desktop apps, CLI tools and Plugin (Omabump itself, only while it has an update or its check failed, see [Updating Omabump](#updating-omabump)). Apps and packaged CLI tools are found with `pacman -Q` (exact package names), CLI tools of mise with `mise ls`.

A row shows the installed version, or `installed → newest` when there is something newer. A second line appears only for an exception: a pin, a hold and until when, another package name, a failed check, no install route, the reason Build now is not available. On the row under the cursor (the pointer's, or the one picked with the arrow keys) the buttons take the right side, the second line shows the newer version in its colour, and the installed version and the row's exception move to the card.

The card opens beside the panel when you hover a row or move to it with the arrow keys, on the side of the screen with room (below the row when neither side has any). It lists the versions Omabump knows (installed, Omarchy's repo, the vendor's or mise's), the row's note, and what each of its keys does (`Enter` Update, `b` Build now, `w` Switch, `n` release notes, `u` Rollback), or why there is no Update. A button's card says in a line or two what it does. A row with a newer version but no button has no action, and `Enter` does nothing there; its note and card say why, and how the app updates.

A row with a newer version links to that version's release notes when Omabump knows where they are, so you can see what changed before you press Update: `n`, or the 󰧮 button on the row under the cursor (not on a row with two of Update, Build now and Switch, which leave no room), opens them in your browser; the row's card names the key. For a GitHub release feed the link is the release's own page, by its exact tag; other apps have a `releaseNotes` link in `apps.json`, some to a changelog page of every release, which the card calls the changelog. The link is built from `apps.json` and the tag alone, never from what a feed says ([Release notes](docs/internals.md#release-notes)).

### Two levels of news

| What the row shows | Meaning | Colour | Button |
|---|---|---|---|
| `→ <version>` | Omarchy's repo has a newer package than the installed one (or another route has an update) | urgent | Update |
| `→ <version>` | Only the vendor has a newer release; the repo has not caught up | warning | Build now, when the entry allows it and the tools are there |

On a row that has both, Update installs the repo's version and the card also shows the vendor's newer one, in the warning colour. Mute and skip apply to both levels. With the setting "Bar icon only when updates exist" on, the icon also shows while a row is only ahead.

### Build now

Build now is for the window between a vendor release and Omarchy's repo having it. It builds Omarchy's own recipe for the vendor's newest release, here, at the pinned omarchy-pkgs commit. It takes minutes, runs the recipe's code (its `bin/sync-upstream`, upstream hook and PKGBUILD) as you, and the package it makes is not signed by Omarchy, which Update's package is.

It is off by default (setting `buildAhead`). A row where it could run still shows it: the row's version is in the warning colour, and `b` or the Build now button explains it in the row's second line ("Builds it here from Omarchy's recipe: minutes, not signed by Omarchy. Off; b turns it on."); the button's card says it in short, and the row's card says what Build now builds from. The next press turns `buildAhead` on (the button then reads Turn on), and the one after builds. Turn it on from a terminal with `omarchy bar set io.github.vladkarok.omabump buildAhead true --json`.

A row is buildable only when the vendor is ahead of the installed version and of the repo's package, its `apps.json` entry says `"build": true`, Update is not turned off for it, the build tools are installed, and the recipe has no hold or blocker. A release-age hold reads `omarchy-pkgs holds new releases for 24 h, Build now from Nov 28 14:05`. Once the repo has the version, Build now refuses and says to use Update. While Omarchy's repo cannot be read (it is down, or the network is), the row shows the failed check and no Build now, and `--build` refuses: the repo may already have that release, signed. It is offered again once a check reads the repo without it.

Signed sources, such as Claude Code's, are verified with a keyring made for the build alone, holding only the keys the recipe ships at the pinned commit. Your own gpg keyring is not used, there is no keyserver lookup, and `--skippgpcheck` is never passed.

### Update all

`a`, or the Update all button in the panel header, updates every row that has an Update and is not muted or skipped, in one terminal. The packages from Omarchy's repo go first, in one `pacman -U`, then vendor packages, then mise tools. It never runs Build now and never updates Omabump itself.

When one app fails (a download, a checksum, a vendor's feed), the others still update. An app and its companion package, such as OpenCode and its desktop app, stay together: if one cannot be updated, neither is. Answering `n` to pacman, giving no password or pressing Ctrl-C stops the whole run, and so does a failed pacman install, which Omabump cannot tell from an `n`. The run ends with a list of what was updated, what failed and what was not tried, and exits with an error if anything failed.

### Rollback

`u` puts back the newest older version of a pacman package, with its installed companions at that same version. Omabump looks in pacman's own cache and in its own record of the last three versions Update installed for each package. A version in the cache needs no network. One that is only in the record is downloaded again from the server in your `pacman.conf`; if the server no longer has it, Rollback says so and changes nothing (it never silently drops to an older version). Either way the package must carry a signature pacman trusts, and pacman asks before it installs. Packages that came from a vendor or from Build now are not recorded, because no one signs them.

After a rollback Omabump [skips](#skip-a-version) the version you left, so the row stays quiet until a newer one appears. The skip is Omabump's alone: `omarchy update` still installs that version again. To stop that too, add the package to `IgnorePkg` in `/etc/pacman.conf`, and take it out when a fixed version is there.

### Keys

- Arrows, or `j` and `k`: select a row (with CapsLock on, `j` and `k` still move)
- `Enter`: Update; it never builds
- `a`: [Update all](#update-all) (when two or more non-quiet updates are ready)
- `b`: Build now; `w`: switch the package; `u`: [roll back](#rollback) to the previous version
- `m`: mute or unmute the row; `K` (Shift+k): skip or unskip the offered version (the repo's when Update installs it, else the newest)
- `n`: the release notes of its newer version
- `r`: check now; `s`: settings; `Esc`: close

The footer lists `b` only on a row that offers Build now. The panel opens on the first row with something to do. As the rows change (a check, or the refresh on open), the cursor follows the first row with something to do until you move it or act on a row; after that it stays on that app. The selected row always scrolls into view, and a pointer at rest over the rows does not move it.

From a script: `omarchy-shell io.github.vladkarok.omabump status|open|close|toggle|refresh|settings` ([what each answers](docs/internals.md#ipc)).

### Settings

The gear in the panel header (or `s`) opens the settings: check interval (an hour by default, kept between five minutes and a day), show CLI tools, bar icon only when updates exist (it also shows while a check fails, and while a release is ahead of the repo), notify on new releases, and Build now.

![Omabump settings](docs/settings.png)

The scripted equivalent:

```sh
omarchy bar set io.github.vladkarok.omabump <key> <value> --json
```

with the keys `refreshIntervalSec` (seconds), `showCli`, `barIconOnlyWithUpdates`, `notify` and `buildAhead`. Without `--json` the value is stored as a string; `"true"` and `"false"` are read as booleans.

### Notifications

With "Notify on new releases" on, each new version is announced once, in two kinds:

- `<App> <version> available`: an update Update can install now. On a row where the vendor is also ahead, it names the repo's version.
- `<App> <version> released`, low urgency, body "Not in Omarchy's repo yet. Build now is available.": a release only the vendor has. It comes once per vendor version, and only while `buildAhead` is on and Build now could run for the row. With `buildAhead` off, an ahead row never notifies. When the repo later has that version and it is still not installed, the first kind follows.

Muted and skipped rows send neither.

### Mute

Mute (`m`, or the 󰖁 button on the row under the cursor) keeps a row in the list, dimmed with the same glyph after its name, and takes it out of every signal: no badge, no update or ahead count, no urgent or warning icon, no reason to show a hidden bar icon, no notification. Its update stays visible, and its buttons and `Enter` still work.

A muted row's failed check shows only on the row ("Check failed: ...") and in the tooltip and IPC status ("check failed for N muted apps"), not in the header or the bar. An omarchy-pkgs or mise failure that only muted rows share does not fail the check.

Mute again to undo, or Clear in the settings. The list is the widget setting `mutedApps`, an array of row ids (`pkg`), set with `omarchy bar set io.github.vladkarok.omabump mutedApps '["mise:grok-cli"]' --json`. [How mute and skip are applied](docs/internals.md#mute-and-skip-in-detail).

### Skip a version

On a row with something newer, Skip (`K`, Shift+k since `k` moves the cursor, or the 󰒭 button) silences that one version the same way: the row shows `installed → newest skipped`, dimmed, and the buttons still work. When a newer version than the skipped one appears (in Omarchy's repo, while Update installs from there), or that version or a later one is installed, the skip no longer applies, and the row counts and notifies again (once) for a newer release. Skip again to undo. The setting is `skippedVersions`, an object of row id to version: `omarchy bar set io.github.vladkarok.omabump skippedVersions '{"grok-bot": "0.66.0"}' --json`.

Omarchy's settings schema has no array or object type, so `mutedApps` and `skippedVersions` appear only in the panel's own settings (one line, with Clear), not in the bar's widget settings.

### Languages

The panel, the bar tooltip, `status` over IPC and the notifications follow the language picked in Omarchy under Setup > Region > Language, and switch with it without a shell restart. Omabump ships English, Ukrainian and Russian (`i18n/en.json`, `uk.json`, `ru.json`); any other language reads English.

To add a language, copy `i18n/en.json` to `i18n/<code>.json`, with the code Omarchy uses for it (`$OMARCHY_PATH/default/i18n/locales.json` lists them, `pt-BR` for example), and translate the values. Keep the `%1` holes. An entry with `one` and `other` counts something: give it the plural forms your language has (`one`, `few`, `many`, `other` in Ukrainian). Nothing else needs changing. A string a file lacks reads English, so a file of your own can be partial; one sent to this repo needs every key, since `tests/run model` checks each shipped file against English.

What stays English on purpose: everything `bin/omabump-install` and `bin/omabump-check` print in a terminal, like pacman's own output; the English fields of status.json; the errors a check reports (after "Check failed:" on a row, or under the header), which are diagnostics; text from outside (a feed's or curl's error, a vendor's self-update hint, `updateBlocked` in apps.json); the settings labels in `manifest.json`, which Omarchy's bar settings show as written; and product and package names. On Omarchy before 4.5.0, which has no translation support for plugins, the panel is English.

## Supported apps

| App | Package | Route |
|---|---|---|
| <img src="assets/claude.svg" width="16" height="16" alt=""> Claude Desktop | `claude-desktop` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/codex-light.svg"><img src="assets/codex.svg" width="16" height="16" alt=""></picture> Codex (also found as AUR `chatgpt-desktop`) | `openai-codex-desktop` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/t3code-light.svg"><img src="assets/t3code.svg" width="16" height="16" alt=""></picture> T3 Code | `t3code-bin` | repo, Build now, as the `t3code-bin` package; once Omarchy's migration 1792345511 replaces it with T3 Code's self-updating app, the row shows that app's version and no Update (it updates itself) |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/hermes-light.svg"><img src="assets/hermes.svg" width="16" height="16" alt=""></picture> Hermes | `hermes-desktop` | repo |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/grokbot-light.svg"><img src="assets/grokbot.svg" width="16" height="16" alt=""></picture> Grok | `grok-bot` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/lmstudio-light.svg"><img src="assets/lmstudio.svg" width="16" height="16" alt=""></picture> LM Studio | `lmstudio-bin` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/openclaw-light.svg"><img src="assets/openclaw.svg" width="16" height="16" alt=""></picture> OpenClaw | `openclaw` | repo as the `openclaw` package, no Update and no Build now (it is the seed of OpenClaw's own copy); once Omarchy's migration 1792334754 sets that copy up in `~/.openclaw`, the row shows its version and no Update (it updates itself) |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/perplexity-light.svg"><img src="assets/perplexity.svg" width="16" height="16" alt=""></picture> Perplexity | `perplexity` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/antigravity-light.svg"><img src="assets/antigravity.svg" width="16" height="16" alt=""></picture> Antigravity (also found as AUR `antigravity-appimage`) | `antigravity` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/amp-light.svg"><img src="assets/amp.svg" width="16" height="16" alt=""></picture> Amp Desktop | `amp-desktop-bin` | repo, Build now |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/opencode-light.svg"><img src="assets/opencode.svg" width="16" height="16" alt=""></picture> OpenCode Desktop | `opencode-desktop` | repo (updates alongside `opencode` in one transaction) |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/herdr-light.svg"><img src="assets/herdr.svg" width="16" height="16" alt=""></picture> Herdr Desktop | `herdr-app` | repo |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/zcode-light.svg"><img src="assets/zcode.svg" width="16" height="16" alt=""></picture> ZCode (also found as AUR `z-code-bin`) | `zcode` | vendor |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/antigravity-light.svg"><img src="assets/antigravity.svg" width="16" height="16" alt=""></picture> Antigravity IDE | `antigravity-ide` | indicator, version from the AUR; `omarchy update` updates it |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/kimi-light.svg"><img src="assets/kimi.svg" width="16" height="16" alt=""></picture> Kimi | `kimi-bin` | indicator, version from Moonshot's update feed |
| <picture><source media="(prefers-color-scheme: light)" srcset="assets/trae-light.svg"><img src="assets/trae.svg" width="16" height="16" alt=""></picture> Trae | `trae-bin` | indicator, version from the AUR; `omarchy update` updates it |

CLI tools Omarchy installs as packages of its repo (since its migration of 2026-11-23, which moved the coding agents from mise to pacman), listed when the package is installed. Each has Update, from Omarchy's repo (the repo route). All but OpenCode, Cursor CLI, Muse Code, DeepSeek Harness, MiniMax Code and Kilo also have Build now:
<img src="assets/claude.svg" width="14" height="14" alt=""> Claude Code (`claude-code`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/codex-light.svg"><img src="assets/codex.svg" width="14" height="14" alt=""></picture> Codex CLI (`openai-codex`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/grok-light.svg"><img src="assets/grok.svg" width="14" height="14" alt=""></picture> Grok CLI (`grok-cli`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/copilot-light.svg"><img src="assets/copilot.svg" width="14" height="14" alt=""></picture> Copilot CLI (`github-copilot-cli`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/crush-light.svg"><img src="assets/crush.svg" width="14" height="14" alt=""></picture> Crush (`crush-bin`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/opencode-light.svg"><img src="assets/opencode.svg" width="14" height="14" alt=""></picture> OpenCode (`opencode`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/cursor-light.svg"><img src="assets/cursor.svg" width="14" height="14" alt=""></picture> Cursor CLI (`cursor-cli`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/antigravity-light.svg"><img src="assets/antigravity.svg" width="14" height="14" alt=""></picture> Antigravity CLI (`antigravity-cli`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/muse-light.svg"><img src="assets/muse.svg" width="14" height="14" alt=""></picture> Muse Code (`muse-code`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/oh-my-pi-light.svg"><img src="assets/oh-my-pi.svg" width="14" height="14" alt=""></picture> Oh My Pi (`oh-my-pi`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/ori-light.svg"><img src="assets/ori.svg" width="14" height="14" alt=""></picture> Ori (`openrouter-ori`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/kimi-light.svg"><img src="assets/kimi.svg" width="14" height="14" alt=""></picture> Kimi CLI (`kimi-code`),
<img src="assets/qwen.svg" width="14" height="14" alt=""> Qwen Code (`qwen-code`),
<img src="assets/deepseek.svg" width="14" height="14" alt=""> DeepSeek Harness (`deepseek-dsh`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/minimax-light.svg"><img src="assets/minimax.svg" width="14" height="14" alt=""></picture> MiniMax Code (`minimax-code`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/freebuff-light.svg"><img src="assets/freebuff.svg" width="14" height="14" alt=""></picture> Freebuff (`freebuff`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/kilo-light.svg"><img src="assets/kilo.svg" width="14" height="14" alt=""></picture> Kilo (`kilocode-cli`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/devin-light.svg"><img src="assets/devin.svg" width="14" height="14" alt=""></picture> Devin CLI (`devin-cli`),
<picture><source media="(prefers-color-scheme: light)" srcset="assets/amp-light.svg"><img src="assets/amp.svg" width="14" height="14" alt=""></picture> Amp (`amp-cli`), and
<picture><source media="(prefers-color-scheme: light)" srcset="assets/pi-light.svg"><img src="assets/pi.svg" width="14" height="14" alt=""></picture> Pi (`pi-coding-agent`).

mise tools, for an agent your own mise config still asks for, listed when mise has them installed and active ([how they are found](docs/internals.md#how-cli-tools-are-found)):
<img src="assets/claude.svg" width="14" height="14" alt=""> Claude Code,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/codex-light.svg"><img src="assets/codex.svg" width="14" height="14" alt=""></picture> Codex CLI,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/crush-light.svg"><img src="assets/crush.svg" width="14" height="14" alt=""></picture> Crush,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/opencode-light.svg"><img src="assets/opencode.svg" width="14" height="14" alt=""></picture> OpenCode,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/grok-light.svg"><img src="assets/grok.svg" width="14" height="14" alt=""></picture> Grok CLI,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/copilot-light.svg"><img src="assets/copilot.svg" width="14" height="14" alt=""></picture> Copilot CLI,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/cursor-light.svg"><img src="assets/cursor.svg" width="14" height="14" alt=""></picture> Cursor CLI,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/pi-light.svg"><img src="assets/pi.svg" width="14" height="14" alt=""></picture> Pi,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/oh-my-pi-light.svg"><img src="assets/oh-my-pi.svg" width="14" height="14" alt=""></picture> Oh My Pi,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/ori-light.svg"><img src="assets/ori.svg" width="14" height="14" alt=""></picture> Ori,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/antigravity-light.svg"><img src="assets/antigravity.svg" width="14" height="14" alt=""></picture> Antigravity CLI,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/amp-light.svg"><img src="assets/amp.svg" width="14" height="14" alt=""></picture> Amp,
<img src="assets/qwen.svg" width="14" height="14" alt=""> Qwen Code,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/kilo-light.svg"><img src="assets/kilo.svg" width="14" height="14" alt=""></picture> Kilo,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/kiro-light.svg"><img src="assets/kiro.svg" width="14" height="14" alt=""></picture> Kiro CLI,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/devin-light.svg"><img src="assets/devin.svg" width="14" height="14" alt=""></picture> Devin CLI,
<img src="assets/deepseek.svg" width="14" height="14" alt=""> DeepSeek Harness,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/minimax-light.svg"><img src="assets/minimax.svg" width="14" height="14" alt=""></picture> MiniMax Code,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/commandcode-light.svg"><img src="assets/commandcode.svg" width="14" height="14" alt=""></picture> Command Code,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/freebuff-light.svg"><img src="assets/freebuff.svg" width="14" height="14" alt=""></picture> Freebuff,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/muse-light.svg"><img src="assets/muse.svg" width="14" height="14" alt=""></picture> Muse Code,
<picture><source media="(prefers-color-scheme: light)" srcset="assets/kimi-light.svg"><img src="assets/kimi.svg" width="14" height="14" alt=""></picture> Kimi CLI,
<img src="assets/gemini.svg" width="14" height="14" alt=""> Gemini CLI,
<img src="assets/jules.svg" width="14" height="14" alt=""> Jules, and
<picture><source media="(prefers-color-scheme: light)" srcset="assets/herdr-light.svg"><img src="assets/herdr.svg" width="14" height="14" alt=""></picture> herdr.
An agent Omarchy adds later needs an entry: until a release has it, add one to your own `apps.json`.

## Adding an app

`~/.config/omarchy/omabump/apps.json` (or `$XDG_CONFIG_HOME/omarchy/omabump/apps.json`) is merged over the shipped `apps.json` by `pkg`: a new `pkg` adds an app, an existing one overrides the fields it sets, and `"disabled": true` hides one.

```json
[
  { "pkg": "lmstudio-bin", "disabled": true },
  {
    "pkg": "my-app",
    "label": "My App",
    "source": "vendor-pkg",
    "vendorPkg": { "x86_64": "https://example.com/{version}/my-app-{version}-x86_64.pkg.tar.zst" },
    "checksum": { "url": "https://example.com/{version}/SHA256SUMS", "algo": "sha256" },
    "feed": { "type": "github-release", "repo": "owner/my-app" }
  }
]
```

A package of Omarchy's repo takes `"source": "repo"`. Its newest version is then the repo's. A `feed` is optional: with one, the row also knows the vendor's newest release and can show it ahead of the repo; without one, the row is never ahead. `"build": true` lets Build now build the entry's recipe, which needs the recipe to exist in omarchy-pkgs:

```json
{ "pkg": "my-agent-cli", "label": "My Agent", "source": "repo", "section": "cli", "build": true,
  "feed": { "type": "github-release", "repo": "owner/my-agent" } }
```

Every field, and every kind of feed, is in the [apps.json reference](docs/internals.md#appsjson-fields).

## Updating Omabump

`omarchy update` updates Omarchy and your packages, not plugins. So Omabump checks its own GitHub release too, and shows a Plugin section with an Omabump row while a newer release exists or that check failed. Its Update verifies that the release tag is signed by a key your installed copy lists in `keys/release-signers` (this needs `openssh`), prints the release's commits and a diffstat, asks `Update Omabump to <version>? [y/N]`, and on `y` fast-forwards the plugin's clone to the release tag (without overwriting ignored files such as `assets/user/`), validates the plugin and asks the shell to rescan plugins. If the merge or validation fails, the clone goes back to the installed commit and the old version stays; if the post-validation plugin rescan fails, Omabump warns and `omarchy restart shell` loads the new panel code. Mute and skip work on this row too (`self:omabump`). [What it checks first, and the rollback](docs/internals.md#omabump-itself).

`omarchy plugin update io.github.vladkarok.omabump`, run by hand, still follows the repository's HEAD, which can be ahead of the release, and checks no signature. A plugin directory that is a symlink or has no `.git` (a developer checkout) shows "Local checkout, update it with git" and no Update button.

### Upgrading from 0.8.1 or earlier

Releases before 0.8.2 do not verify tag signatures before running the fetched release's launchers. To upgrade an install of 0.8.1 or earlier to a signed release without running any fetched code first, fetch the tag and verify its signature against the pinned release keys before merging (requires `openssh` and `python3`).

Published release signing keys (`keys/release-signers`):

- Primary: `SHA256:BhyAI9ZwQ5XIpABuizTxHYsIoxtsOqw0BOWP2hgl84g` (`omabump-release-primary`)
- Recovery: `SHA256:RifkrqWBFMd63ikOgBAdunZ3zMSBg2+yWuPiAA6TOy4` (`omabump-release-recovery`)

Set `tag` to the signed release you want (for example `v0.8.3`, or `v0.8.2` which is commit `87a9c79fbce04083edce75d5bf561d4d25bccd17`) and run:

```sh
(
  set -euo pipefail
  dir="$HOME/.config/omarchy/plugins/io.github.vladkarok.omabump"
  tag=v0.8.3
  version=${tag#v}

  test -z "$(git -C "$dir" status --porcelain --untracked-files=normal)"

  signers=$(mktemp)
  trap 'rm -f "$signers"' EXIT
  chmod 0600 "$signers"
  cat >"$signers" <<'EOF'
omabump-release namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAEWlL7eqwFYRjNSV88QHzo/VQfw4cv7/4zjBmmddsdP omabump-release-primary
omabump-release namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIIDUdfngVgEvsHCQ7xBslZDwjsCOtu+ASgxfp3qXYCGi omabump-release-recovery
EOF

  GIT_NO_REPLACE_OBJECTS=1 git -C "$dir" fetch --no-tags https://github.com/Vladkarok/omabump "refs/tags/$tag"
  oid=$(GIT_NO_REPLACE_OBJECTS=1 git -C "$dir" rev-parse --verify -q FETCH_HEAD)
  verified=$(
    GIT_NO_REPLACE_OBJECTS=1 git -C "$dir" \
      -c gpg.ssh.program=/usr/bin/ssh-keygen \
      -c "gpg.ssh.allowedSignersFile=$signers" \
      -c gpg.program=/bin/false \
      -c gpg.openpgp.program=/bin/false \
      -c gpg.x509.program=/bin/false \
      -c gpg.minTrustLevel=fully \
      verify-tag --format='%(tag)%09%(type)%09%(object)' "$oid"
  )
  IFS=$'\t' read -r signed_tag obj_type commit <<<"$verified"
  test "$signed_tag" = "$tag"
  test "$obj_type" = commit
  [[ $commit =~ ^[0-9a-f]{40}$ ]]

  GIT_NO_REPLACE_OBJECTS=1 git -C "$dir" cat-file blob "$commit:manifest.json" | python3 -I -c '
import json, sys
doc = json.loads(sys.stdin.read(), parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
assert isinstance(doc, dict) and doc.get("id") == "io.github.vladkarok.omabump" and doc.get("version") == sys.argv[1]
' "$version"

  GIT_NO_REPLACE_OBJECTS=1 git -C "$dir" merge-base --is-ancestor HEAD "$commit"
  test -z "$(git -C "$dir" status --porcelain --untracked-files=normal)"
  git -C "$dir" -c core.hooksPath=/dev/null merge --ff-only --no-squash --no-overwrite-ignore "$commit"
  test "$(git -C "$dir" rev-parse HEAD)" = "$commit"

  omarchy-plugin-validate "$dir"
  omarchy-shell shell rescanPlugins
)
```

Then run `omarchy restart shell` to load the new panel code. No file or launcher from the fetched release executes until `git verify-tag`, the tag name, commit target, and `manifest.json` checks all pass. Every later release can be installed from Omabump's own Update button, which runs the same check automatically.

## Remove

```sh
omarchy plugin remove io.github.vladkarok.omabump
```

That leaves the cache (the omarchy-pkgs clone, downloaded recipe sources, any failed build) and the state directory (the last check, which versions were announced, which versions Rollback can go back to). Remove them with:

```sh
rm -rf ~/.cache/omabump
rm -rf ~/.local/state/omarchy/plugins/io.github.vladkarok.omabump
rm -rf ~/.config/omarchy/omabump   # only if you created overrides (or $XDG_CONFIG_HOME/omarchy/omabump if set to an absolute path)
sudo rm -rf /var/cache/omabump     # the staging directory: empty unless a staged package failed its check or a stopped run left one (in a run.* directory)
```

Packages Omabump installed stay installed; pacman manages them like any other. Build dependencies that Build now installed stay too, marked as dependencies, also after a failed or declined build: `pacman -Qdtq` lists the packages nothing needs, every orphan and not only Omabump's; check the list, then remove the ones you want with `sudo pacman -Rns <package>...`.

## Internals

[docs/internals.md](docs/internals.md) has the rest: how checks and the local refresh are scheduled, exit codes, status.json, how CLI tools are found, each route in detail (Update, Build now, Switch), the pinned omarchy-pkgs snapshot and how it moves when it stops building, the security model, the hosts and GitHub API calls Omabump makes, every apps.json field, and how to run the tests. [GLOSSARY.md](GLOSSARY.md) defines the domain's words, and [docs/adr/](docs/adr/) records the settled design decisions.

## Tested on

Omarchy 4.6.0 with Quickshell 0.3.2 on x86_64, and an end-to-end lab VM that runs the plugin against a fake repo and vendor ([tests/e2e](tests/e2e/README.md)).

## License

MIT, see [LICENSE](LICENSE).

Most marks in `assets/` are copied from Omarchy's first-party Agents plugin or extracted from Omarchy's icon font (`omarchy.ttf`), MIT licensed; `gemini.svg` and `trae*.svg` are from LobeHub `lobe-icons` (MIT), `jules.svg` is from `theSVG` (MIT), and `herdr*.svg` is drawn for this plugin. All brand marks belong to their respective owners.
