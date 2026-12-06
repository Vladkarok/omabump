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

The VM is shared with other projects' sessions. `up`, `reset`, `run` and `down` each hold the host's lock `$XDG_RUNTIME_DIR/omarchy-vm.lock` (flock) while they run and wait up to 10 minutes for it (`OMABUMP_LAB_LOCK_WAIT`, seconds); set `OMABUMP_LAB_LOCK_HELD=1` when you already hold it around several commands. Between two commands someone else may have used the guest: `up` and `reset --snapshot` start from a snapshot, `run` and a plain `reset` expect the world `up` left. `down` leaves the guest reverted and off.

`up` reverts the disk to `base-0.3.1`, copies the worktree into the guest's plugin directory, runs `guest/world init` (which needs the real network once, to fetch the pinned omarchy-pkgs files from GitHub), shuts the guest down and saves the disk as `lab-world`. With `lab-world` present, `up` reverts to it instead and only copies the current scripts in; after a change to what `world init` sets up (hosts, CA, keys, the fake omarchy-pkgs), run `up --rebuild` to make the snapshot again. `base-0.3.1` is only ever read. qemu-img runs only while the domain is shut off.

`run` copies the worktree's plugin code and the guest scripts into the guest first, so it tests the worktree as it is. Every scenario starts with `world reset`: grok-cli 1.0.0-1 installed from the lab repo, the repo at 1.0.0-1, the feed at 1.0.0, `buildAhead` off, the pin on `master`, and no status.json, cache or staged copies.

Output is one TAP line per assertion. `.tests/e2e/summary.json` has each scenario's result, duration and the plugin commands it ran with their exit codes. `.tests/e2e/logs/<scenario>/` has each command's full output and the world setup log. An assertion marked `# TODO plugin` records a suspected plugin bug: it is reported, and does not fail the scenario.

## Scenarios

| Scenario | What happens |
|---|---|
| `repo-update` | the repo has 1.1.0-1; the check offers it; Update verifies sha256 and signature and installs it |
| `repo-tampered`, `repo-badsig`, `repo-nosig`, `repo-untrusted-key`, `repo-unknown-key`, `repo-armored-sig` | the repo's package bytes or signature are wrong; Update refuses before sudo, nothing is installed or staged |
| `ahead-build-off` | the feed is ahead of the repo, `buildAhead` off; the row is ahead and held, nothing clones omarchy-pkgs, Build now and Update refuse |
| `build-now` | the same with `buildAhead` on; Build now syncs the recipe, builds, installs 1.2.0-1, restores the clone and leaves no build files |
| `recipe-lags-repo`, `recipe-lags-installed` | the recipe's hook reaches only the repo's version, or only the installed one; Build now refuses |
| `feed-broken` | the feed answers 503, garbage or an odd version: no update is invented, and, with the repo answering, the row has no error (`repo_derive` treats the repo as the answer); a release seen before stays, marked stale; feed and repo both down: the row carries the error |
| `repo-catches-up` | after Build now the repo publishes the same version (nothing offered), then a pkgrel (Update replaces the local build) |
| `repo-outage` | the repo database answers 503 while the repo has the feed's release signed; the row carries the error and is neither ahead nor buildable; Update and Build now refuse, nothing is built or installed |
| `answer-no` | the user answers n at pacman's prompt; the verified download stays for the retry, which uses it |
| `prepare` | `--prepare` on Update and on Build now installs nothing |
| `pin-unreachable` | the pinned commit does not exist on the fake GitHub; the row says why, Build now refuses |
| `outside-update` | something else installs the update; `omabump-check --local` follows, Update says it is already installed |

## Not covered

- The panel, the bar and IPC (`omarchy-shell ... status`): the scenarios drive the bash scripts only.
- Notifications: every check runs with `--no-notify`.
- vendor-pkg, mise and Omabump's own Update routes; Switch (`--switch`); self-updating apps; mute and skip.
- A recipe with signed sources (`validpgpkeys`): grok-cli's has none, so the build keyring is always empty.
- A real password prompt: guest sudo is passwordless, and pacman's prompt is answered from stdin (`yes |`).
- More than one package in the repo database, and other architectures.
- The guest's shell keeps running its own timed checks; the harness's checks use `--wait`, so they never collide, but a timed check may rewrite status.json between two steps of a scenario with the same world.
