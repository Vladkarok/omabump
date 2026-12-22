# End-to-end tests in the lab VM

`tests/e2e/lab` runs the real, unmodified plugin (`bin/omabump-check`, `bin/omabump-install`) inside a disposable lab VM, against a fake world that the harness controls. An update window (a newer repo package, a vendor release ahead of the repo, a broken signature, a feed that is down) happens when a scenario asks for it, not when a vendor releases.

The plugin has no test hooks and the harness adds none. The redirection is done at the system level inside the guest:

| Real host | In the lab |
|---|---|
| `pkgs.omarchy.org` | a pacman repo `[omarchy]` at `edge/x86_64` (the guest's own `pacman.conf` entry), built with `repo-add`, packages signed by a throwaway key that is added to pacman's keyring and lsigned, as Omarchy's key is |
| `x.ai` | grok-cli's vendor feed, `/cli/stable` (the shipped `apps.json` entry, unchanged) |
| `storage.googleapis.com` | the vendor's release artifacts the recipe downloads (a two-line shell script per version) |
| `github.com` | `omacom/omarchy-pkgs.git` over git smart HTTP, and Omabump's own `/releases/latest` |
| `api.github.com` | 404 for everything |

All five names point at 127.0.0.1 in the guest's `/etc/hosts` (systemd-resolved then answers ::1 for them too, so the server listens on both), where `tests/e2e/guest/server.py` (a systemd unit, `omabump-lab.service`) serves them over HTTPS with a certificate from a throwaway CA that the guest trusts (`trust anchor`). The plugin's omarchy-pkgs clone ignores user and system git config, so `url.*.insteadOf` cannot redirect it; the fake GitHub is the only way in.

The fake omarchy-pkgs has two branches. `master` holds the real `bin/sync-upstream` and `helpers/` from the commit in `pins.json`, and the real grok-cli recipe at version 1.0.0 with its upstream regex watch on `https://x.ai/cli/stable`. `lagging` swaps the watch for an `upstream.sh` hook that reaches only the version at `https://x.ai/cli/lagging`. The guest's `~/.config/omarchy/omabump/pins.json` pins one of them. Repo packages are built from the same recipe with makepkg, with the Packager `Omabump Lab Repo`, so `pacman -Qi` tells a repo install from a Build now build.

The guest's `~/.config/omarchy/omabump/apps.json` disables every shipped entry except `grok-cli`. The other rows would read real vendor feeds and look for themselves in the fake repo.

## The code

| File | Runs on | What it does |
|---|---|---|
| `lab` | host | the command; Python, standard library only, with the harness in `harness/` |
| `harness/vm.py` | host | the VM: virsh, the disk's qemu-img snapshots, ssh and rsync into the guest |
| `harness/suite.py`, `harness/scenarios.py` | host | `run`: the assertions, TAP and `summary.json`; the scenarios, in the order they run |
| `harness/desk.py`, `harness/shots.py`, `harness/shell_check.py` | host | the panel on the guest's desktop: `shots` and `shell-check` |
| `weekly` | host | the weekly run and its GitHub issue; Python |
| `test_harness.py` | host | the harness's unit tests, without the VM: every module imports, a command that runs out of time goes with all it started, the shot fixtures build (`python3 -I tests/e2e/test_harness.py`) |
| `guest/world` | guest | bash: the fake world's verbs (`init`, `reset`, `publish`, `feed`, ...) |
| `guest/desk` | guest | bash: the desktop's verbs (`restart`, `open`, `keys`, `point`, `shot`, ...) |
| `guest/server.py` | guest | the fake internet, a systemd unit |

The two guest scripts stay bash: each verb is a short run of the guest's own tools (gpg, makepkg, repo-add, pacman, git, openssl; omarchy-shell, hyprctl, wtype, ydotool, grim), which a shell says most directly. The host side, which holds the logic (the scenarios and their assertions, JSON, the reports, the screenshot comparisons), is Python, and runs the guest scripts over ssh, one verb per call.

## Running

The harness runs on the host and expects `ssh omarchy-vm` (passwordless `sudo -n` in the guest), the libvirt session domain `oskar` and its disk `~/.local/share/omarchy-vm/osk-omarchy.qcow2` with the offline snapshot `base-0.3.1`. `OMABUMP_LAB_HOST`, `OMABUMP_LAB_DOMAIN` and `OMABUMP_LAB_DISK` override these.

```sh
tests/e2e/lab up              # world from base-0.3.1, saved as snapshot lab-world (about 1 min)
tests/e2e/lab run             # every scenario (about 1 min)
tests/e2e/lab run build-now repo-tampered
tests/e2e/lab list
tests/e2e/lab reset           # the world's baseline, undone in place
tests/e2e/lab reset --snapshot  # the same, from the lab-world snapshot
tests/e2e/lab down            # the guest back to base-0.3.1, powered off
```

The VM is shared with other projects' sessions. `up`, `reset`, `run`, `down`, `shots` and `shell-check` each hold the host's lock `$XDG_RUNTIME_DIR/omarchy-vm.lock` (flock) while they run and wait up to 10 minutes for it (`OMABUMP_LAB_LOCK_WAIT`, seconds); set `OMABUMP_LAB_LOCK_HELD=1` when you already hold it around several commands. Between two commands someone else may have used the guest: `up` and `reset --snapshot` start from a snapshot, `run` and a plain `reset` expect the world `up` left. `down` leaves the guest reverted and off.

`up` reverts the disk to `base-0.3.1`, copies the worktree into the guest's plugin directory, runs `guest/world init` (which needs the real network once, to fetch the pinned omarchy-pkgs files from GitHub), shuts the guest down and saves the disk as `lab-world`. With `lab-world` present, `up` reverts to it instead and only copies the current scripts in; after a change to what `world init` sets up (hosts, CA, keys, the fake omarchy-pkgs), run `up --rebuild` to make the snapshot again. `base-0.3.1` is only ever read. qemu-img runs only while the domain is shut off.

`run` copies the worktree's plugin code and the guest scripts into the guest first, so it tests the worktree as it is. Every scenario starts with `world reset`: grok-cli 1.0.0-1 installed from the lab repo, the repo at 1.0.0-1, the feed at 1.0.0, `buildAhead` off, the pin on `master`, and no status.json, cache, staged copies or `/var/cache/omabump`.

Output is one TAP line per assertion. `.tests/e2e/summary.json` has each scenario's result, duration and the plugin commands it ran with their exit codes. `.tests/e2e/logs/<scenario>/` has each command's full output and the world setup log. An assertion marked `# TODO plugin` records a suspected plugin bug: it is reported, and does not fail the scenario.

## Scenarios

| Scenario | What happens |
|---|---|
| `repo-update` | the repo has 1.1.0-1; the check offers it; Update verifies sha256 and signature and installs it |
| `repo-tampered`, `repo-badsig`, `repo-nosig`, `repo-untrusted-key`, `repo-unknown-key`, `repo-armored-sig` | the repo's package bytes or signature are wrong; Update refuses before sudo, nothing is installed or staged |
| `ahead-build-off` | the feed is ahead of the repo, `buildAhead` off; the row is ahead and held, nothing clones omarchy-pkgs, Build now and Update refuse |
| `build-now` | the same with `buildAhead` on; Build now syncs the recipe, builds, installs 1.2.0-1, restores the clone and leaves no build files |
| `recipe-lags-repo`, `recipe-lags-installed` | the recipe's hook reaches only the repo's version, or only the installed one; Build now refuses |
| `feed-broken` | the feed answers 503, garbage or an odd version: no update is invented, and, with the repo answering, the row has no error (`row.derive` treats the repo as the answer); a release seen before stays, marked stale; feed and repo both down: the row carries the error |
| `repo-catches-up` | after Build now the repo publishes the same version (nothing offered), then a pkgrel (Update replaces the local build) |
| `repo-outage` | the repo database answers 503 while the repo has the feed's release signed; the row carries the error and is neither ahead nor buildable; Update and Build now refuse, nothing is built or installed |
| `answer-no` | the user answers n at pacman's prompt; the verified download stays for the retry, which uses it |
| `prepare` | `--prepare` on Update and on Build now installs nothing |
| `pin-unreachable` | the pinned commit does not exist on the fake GitHub; the row says why, Build now refuses |
| `outside-update` | something else installs the update; `omabump-check --local` follows, Update says it is already installed |
| `staging-unsafe` | `/var/cache/omabump` is world-writable; Update refuses before it stages anything, and installs once the directory is gone (it makes it again, root's, with a run directory of its own that it removes) |

## The panel: shots and shell-check

Two more commands drive the panel itself on the guest's real shell. They need no fake world: they start from `base-0.3.1`, copy the worktree's plugin into the guest, replace the guest copy's `bin/omabump-check` with a no-op (otherwise the panel's own refresh rewrites status.json), restart the shell, and write a crafted status.json. `tests/e2e/guest/desk` does the guest's side: the session's environment taken from the running shell, `omarchy restart shell` and the wait for the panel's IPC, the widget's settings in `shell.json`, Omarchy's language file, keys with `wtype`, the pointer with Hyprland's `hl.dsp.cursor.move` plus a small `ydotool` nudge (a warp alone sends the panel no hover; `desk prepare` installs ydotool and starts `ydotoold`), and `grim`. Both hold the VM lock like the other commands and end with the guest reverted to `base-0.3.1` and off, also when they fail.

```sh
tests/e2e/lab shots                       # every state, English (about 4 min)
tests/e2e/lab shots --lang uk             # the same in Ukrainian (or ru)
tests/e2e/lab shots repo-update self      # some states only
tests/e2e/lab shell-check                 # the panel on the snapshot's Omarchy (about 2 min)
tests/e2e/lab shell-check --update        # first bring the guest to current Omarchy
```

### shots

`tests/e2e/shots/base.json` is a status.json (schemaVersion 2) modeled on a real one: sixteen rows, all current, their facts only. The harness writes each fixture through the checker's own `state.Status.to_json` (`harness/desk.py`'s `fixture`), which adds what the panel reads, each row's view and the check's failures, so a fixture shows what a check would write; `tests/e2e/test_harness.py` checks that every fixture builds, with a view on every row. Each entry of `tests/e2e/shots/scenarios.json` patches one row (`target`, `patch`), may set widget settings (`buildAhead`, `mutedApps`, `skippedVersions`, over the defaults) and moves that row to the top of the list, so it sits at a known place. Omabump's own row always comes last, so its scenario keeps three rows only (`only`) and gives the row's and the button's position itself (`row`, `button`).

| Shot scenario | The target row |
|---|---|
| `repo-update` | Claude Desktop, a newer signed package in Omarchy's repo: Update |
| `release-notes` | the same, with the pointer on the row's release notes button |
| `ahead-build-off`, `ahead-build-on` | Codex, the vendor ahead of the repo, with the Build now setting off and on |
| `row-error` | LM Studio, whose feed and repo could not be fetched |
| `self-updating` | T3 Code, which updates itself: a note, no Update |
| `current` | Grok, nothing to do |
| `muted`, `skipped` | Claude Desktop with an update, muted, or at the skipped version |
| `self` | Omabump's own row with a newer release |

For each state the panel is opened over IPC (`omarchy-shell io.github.vladkarok.omabump open`) and grabbed four times: as it opens, with the keyboard cursor on the target row (Down, then Up or Down until the end of the list), with the pointer on the row, and with the pointer on the row's main button. For `row-error`, `current` and `self-updating`, which have no main button, the last shot points at the same spot. `release-notes` gives its own `button`, the release notes button left of Skip. Where a row has a main button, its last shot must show that button's card, not the row's: otherwise the point missed the button (a new icon beside it moves it), and `shots` fails, naming those scenarios, after writing every shot. The screenshots are cropped to the panel and the card area left of it (736x652, framed like the repo's `preview.png`) and written to `.tests/e2e/shots/<lang>/<scenario>-<n>-<step>.png`, with the whole screens in `full/` and a contact sheet of all of them in `sheet.png`.

Every run also makes `preview.png` in the same directory: the shipped list in its order, Codex ahead of the repo with Build now on, and the pointer on Codex's row between the name and the button, so its card shows beside the panel and the pointer covers no text. An English run copies it to `.tests/e2e/shots/preview.png`, ready to replace the repo's.

`--lang` writes the code to the guest's `~/.config/omarchy/language`, the file Omarchy's language setting writes and both the shell (`Commons.I18n`) and the checker (`lib/omabump/i18n.py`) read, before the shell restarts.

### shell-check

`shell-check` loads the `repo-update` state and checks that the panel still works on the guest's shell. It prints TAP and writes `.tests/e2e/shell-check.json` with each check's result and the Omarchy, quickshell, Hyprland and kernel versions, with a failed update marked apart from the panel's checks (`updateFailed`); the screenshots of each step are in `.tests/e2e/shell-check/`. It exits non-zero when any check fails.

1. `omarchy update -y` succeeded (only with `--update`).
2. `omarchy-shell io.github.vladkarok.omabump status` answers.
3. The panel opens: its region of the screen changes after `open`.
4. Hovering the updatable row shows its card: the region left of the panel changes.
5. Hovering the Update button shows its own card: that region differs both from no card and from the row's card.
6. Down moves the keyboard selection: the panel changes.
7. The shell's journal since the restart has no warning or error that names the plugin, except Quickshell's harmless "Module path ... is outside of the config folder".

With `--update`, the guest first runs `omarchy update -y`, Omarchy's own update: `-y` skips its confirmation and sets `OMARCHY_UPDATE_UNATTENDED`, so a reboot it wants is only reported, and the guest's sudo is passwordless, so nothing waits on a prompt. It runs with stdin from `/dev/null` and a one-hour timeout, and its output goes to `.tests/e2e/shell-check/update.log`. The guest then reboots onto the updated kernel, Hyprland and shell before the checks. The update is thrown away with the rest when the guest reverts: the next run updates again from `base-0.3.1`.

### Weekly

`tests/e2e/weekly` runs `lab shell-check --update` and then `lab shots --lang en`. While checks of the panel fail, it keeps one issue open in Vladkarok/omabump titled "Lab: the panel fails on current Omarchy"; while the guest's own `omarchy update` fails, another, "Lab: omarchy update fails on the lab's guest", which says whether the panel's checks passed all the same. Each has the TAP output, the versions before and after the update, and where the screenshots are on the lab's host (they are not uploaded). A run in which it passes closes each, but a panel that passes on a guest that did not update leaves the panel's issue open, as it did not run on current Omarchy. When the lab does not get as far as the checks (the VM is busy, it does not boot), or `gh` cannot list or change the issues, the run exits 2 and leaves the issues alone. Each run's TAP, logs and issue text are kept in `.tests/e2e/weekly/`.

`tests/e2e/weekly --dry-run` (or `OMABUMP_WEEKLY_DRY_RUN=1`) does everything but change the issue: it prints the `gh` command it would run and the issue's body. `OMABUMP_WEEKLY_REPO` points it at another repository, and `OMABUMP_WEEKLY_LAB` at a stand-in for `lab` (one that writes a `shell-check.json`), to try the issue handling without the VM.

`tests/e2e/systemd/` has a user service and timer for it: Sunday at 03:30 (within half an hour), `Persistent=true` so a week missed while the machine was off runs at the next boot, at `Nice=15` and idle I/O priority. The service assumes the checkout at `~/Projects/omabump`; edit `ExecStart` and `WorkingDirectory` if yours is elsewhere. It runs whatever branch that checkout has. To install:

```sh
mkdir -p ~/.config/systemd/user
cp tests/e2e/systemd/omabump-lab-weekly.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now omabump-lab-weekly.timer
systemctl --user list-timers omabump-lab-weekly.timer   # the next run
systemctl --user start omabump-lab-weekly.service       # one run now
journalctl --user -u omabump-lab-weekly.service         # its output
```

The service needs what the lab needs without a terminal: `ssh omarchy-vm` with a key that does not wait for a passphrase (`BatchMode=yes` fails rather than asks), and `gh` logged in for the issue. A user timer fires only while your user manager runs: without `loginctl enable-linger` a Sunday night spent logged out is caught up at the next login instead (`Persistent=true`). To remove it: `systemctl --user disable --now omabump-lab-weekly.timer` and delete the two files.

## Not covered

- The bar, notifications from the panel, and the panel's buttons doing their work: shots and shell-check only look at the panel; the scenarios drive the checker and the installer.
- Notifications: every check runs with `--no-notify`.
- vendor-pkg, mise and Omabump's own Update routes; Switch (`--switch`); self-updating apps; mute and skip (shots shows how the panel draws them, nothing runs them).
- A recipe with signed sources (`validpgpkeys`): grok-cli's has none, so the build keyring is always empty.
- A real password prompt: guest sudo is passwordless, and pacman's prompt is answered from stdin (`yes |`).
- More than one package in the repo database, and other architectures.
- The guest's shell keeps running its own timed checks; the harness's checks use `--wait`, so they never collide, but a timed check may rewrite status.json between two steps of a scenario with the same world.
