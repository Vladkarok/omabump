# Sudo surface

Every place `bin/` runs something as root, and what makes each one safe. The marketplace review of 0.3.6 and of 0.3.7 each found a path from something you can write to `sudo`: a package staged by its file name in the shared `/var/cache/omabump`, which another account could replace between its checks and pacman (fixed in 0.3.7), and `sudo rm` of a path read from the record file in your cache before the directories on disk were checked (fixed in 0.3.8). This list exists so that every new or changed privileged call gets the same review before it lands.

## Inventory

`bash tests/run.sh sudo-surface` reads the scripts in `bin/` with `tests/sudo-surface.py` and compares their privileged calls with the table below. A call is its file, its enclosing function and its command as written (from the privileged word to the end of its simple command, redirections included, words joined by single spaces); line numbers play no part. The test fails, naming the call, when the code makes a call the table does not list, when a row names a call the code no longer makes, or when a row's guard is empty. Change a call and its row in the same commit, and have the guard reviewed.

What counts as a privileged call: a word naming `sudo`, `doas`, `pkexec`, `run0` or `su` as code anywhere (also as `/usr/bin/sudo`, `sudo$x` or `${SUDO:-sudo}`; after `run_unlocked`, `env` or `timeout`, in an array, after `xargs`, inside `$(...)`, in an unquoted heredoc), except a lookup such as `command -v sudo`; an assignment of one to a variable (`priv=sudo`); a string that `eval` or `bash -c` runs and that names one of them; makepkg with `-s`, `-i` or `-r`, which run `sudo pacman` themselves, or with an expansion that could hold one; and a call of a function that passes `"$@"` or `"$*"` to sudo, to makepkg (`mkpkg`) or to another such function. Text that only prints a command (messages, `Would run:` lines, comments, quoted heredocs) does not count. The test cannot follow a command word that is only an expansion (`"$cmd" args`, `eval "$cmd"`); `bin/` uses those only in `run_unlocked` and `run_killable`, whose callers spell the command out, and review has to catch a new one.

`$staging_dir` is `/var/cache/omabump`, `$bin_dir` is `/usr/bin` and `$staging_owner` is 0. `bin/omabump-install` sets them after it sources `bin/omabump-common`, whatever the environment says.

| File | Function | Command | Guard |
|---|---|---|---|
| `bin/omabump-install` | `staging_parent` | `sudo install -d -o root -g root -m 0755 -- "$staging_dir"` | Runs only when nothing, not even a dangling link, is at the fixed `/var/cache/omabump`, in `/var/cache`, which only root can write. Then `root_dir_why_not` reads it with `stat` (no link followed) and the run refuses unless it is a directory owned by root and not writable by group or others. |
| `bin/omabump-install` | `stage_and_install` | `sudo mkdir -m 0755 -- "$run"` | `$run` is `$staging_dir/run.` plus 10 random letters or digits from `mktemp -u`, checked to have exactly that form (and the package file name to hold only letters, digits and `@._+:~-`) whatever `mktemp` printed, made only after `staging_parent` has seen `$staging_dir` root's and writable by root alone. mkdir fails on a name that exists, so root never takes over a directory it did not just make. |
| `bin/omabump-install` | `stage_and_install` | `sudo install -o root -g root -m 0644 /dev/stdin "$staged" <&"$src"` | Root copies from a file descriptor you opened, checked through `/proc/self/fd` to be a regular file, so a link or FIFO swapped in for the package cannot make root read something else. The target is the basename of that file inside the run directory root has just made. The copy is root's and checked again (digest, signature on the repo route, `pacman -Qp` name and version, root owners) before pacman. |
| `bin/omabump-install` | `stage_and_install` | `sudo pacman -U -- "$staged"` | `$staged` is this run's root-owned copy in a directory only root can change, after its checks above and `guard_again` pass; nothing you can write lies on the path. No `--noconfirm`: pacman asks before it installs. |
| `bin/omabump-install` | `unstage` | `sudo rm -f -d -- "$1" "${1%/*}"` | Its callers (`stage_and_install`, `guard_again`, `require_root_owners`) pass only this run's `$staged`, held in memory, never read from a file. `-d` removes the run directory only when it is empty, and nothing outside it. |
| `bin/omabump-install` | `on_exit` | `sudo -n rm -f -d -- "$staged_copy" "${staged_copy%/*}" 2>/dev/null </dev/null` | `$staged_copy` is set only in `stage_and_install`, to this run's copy, and cleared when mkdir fails, so a directory the run did not make is never removed. Skipped while pacman may be reading the copy (`pacman_running`). `-n` and `</dev/null`: it never asks for a password. `-d` as in `unstage`. |
| `bin/omabump-install` | `clear_staged_left` | `sudo -k rm -f -d -- "$p" "${p%/*}"` | `$p` comes from your record file, so `staged_left_copies` keeps only lines of the form `/var/cache/omabump/run.<10 letters or digits>/<package file name>`, the name of letters, digits and `@._+:~-`, not starting with a dot (`staging_name_re`). The commands printed for you to paste quote the path. `staged_copy_unsafe` then reads `$staging_dir` and the run directory with `stat` and needs both root's, not links, and not writable by others, so the path cannot leave root's directories. Nothing runs while pacman's lock file exists. `-k`: the cleanup neither uses nor caches a sudo credential, so the recipe code and downloads that follow it in the run cannot reuse one. `-d` as in `unstage`. |
| `bin/omabump-install` | `drop_orphan_link` | `sudo rm -f -- "$link"` | `$link` is `/usr/bin/$pkg`, with `$pkg` the app table's name after `app_id_ok`. It runs only on a symlink pacman says no package owns ("No package owns"; any other failure of `pacman -Qqo` leaves it) and whose target the package just installed owns. `/usr/bin` is root's, so nobody else can swap the link between the check and rm, and rm removes the link, not its target. |
| `bin/omabump-install` | `build_and_install` | `mkpkg -sfC` | Indirect: makepkg `-s` runs `sudo pacman -S --asdeps` for build dependencies missing from the system, named by the PKGBUILD at the pinned omarchy-pkgs commit (reviewed with each release), from your configured repositories under pacman's own signature checks. No `--noconfirm`: pacman asks first. Runs only for Build now, with `buildAhead` on, in a terminal. The makepkg configuration Omabump writes (`write_download_policy`) sets `PACMAN_AUTH` to `sudo -k` when yours is empty and adds `-k` to a `sudo` of yours, so this sudo neither uses nor caches a credential that the recipe's code, which runs next, could reuse; `doas`, `run0` and other values stay as you set them. |
| `bin/omabump-install` | `sudo_forget` | `sudo -k </dev/null >/dev/null 2>&1` | No command and no input: sudo only drops the credential cached for this terminal, and never asks for a password. Runs only when this run has called sudo with a credential it may have cached (`sudo_used`, set by `staging_parent`, `stage_and_install` and `drop_orphan_link`), once those steps are done: after the install and the orphan link, before makepkg reads the recipe again or the panel's refresh runs its feeds (`already_installed`, `refresh_panel`), and in `on_exit` after its cleanup. |

## Threat model

In scope, as the marketplace reviewer reads it:

- another local account: it cannot become root or write your files, but can write wherever others may, make links there, and race a run;
- the network and remote content (feeds, checksums, packages) until a check binds them;
- what Omabump itself keeps in files you can write (records, caches): each value that reaches a privileged call is checked against what is on disk, not trusted for its spelling.

Out of scope: code already running as you. It does not need Omabump: it can put a `sudo` of its own first on your `PATH`, or alias it in your shell's startup file, and catch your password the next time you type it. So a fake `mktemp`, `gpg` or `pacman` on `PATH`, `LD_PRELOAD`, a hostile `makepkg.conf` (makepkg sources it as bash) or a rewritten feed file in your cache are not attacks on Omabump's sudo. Where blocking one costs one line, Omabump does it anyway (the staging name's form, the orphan link's owner check); it does not build a root helper for them. What you choose to install is yours to choose: an `apps.json` of yours that names a package and its checksum, or Build now with your build settings, installs what you configured, as `sudo pacman -U` on a file of yours would.

## Decisions on the review of 0.3.8 (2026-12-08)

`tests/verify-review` on 2e23e5e gave 11 findings. Fixed: the staging name `mktemp` printed now must have the run directory's form; a `pacman -Qqo` failure other than "No package owns" leaves the orphan link; record file names are limited to package file characters and the printed commands are quoted. Kept, with the reason:

- `gpg`, `pacman-conf`, `timeout`, `readlink` and `pacman` found on `PATH`, any fully trusted key in pacman's keyring accepted: code on your `PATH` is out of scope (above). The keys are the ones pacman itself trusts.
- The vendor route installs what your `apps.json` names, with the checksum it names, and the feed copy in your cache is read again before install: your configuration, and your files (out of scope).
- Build now runs makepkg as you, with your makepkg config, and `-s` asks pacman (through makepkg's `PACMAN_AUTH`) for build dependencies: that is how makepkg works for any AUR helper; makepkg refuses to run as root.
- A record naming another account's run directory: removing it takes that account's own `sudo rm`, which it can run directly.
- `/var/cache`, `/usr/bin` and their parents writable by others: the system is compromised already; Omabump checks the directories it makes.
- A sudo still asking for a password after an interrupted run, a pacman that outlives the installer: the copy is recorded, and cleanup waits while pacman's lock file exists.
- pacman's prompt reads the terminal's stdin, which is yours.

## Decisions on the review of 56c71df (2026-12-08)

Gemini 4 Neon's review gave 3 findings. Fixed: makepkg `-s` asks sudo with `-k`, so its build dependencies leave no cached credential for the recipe's code; the credential that staging and `pacman -U` cached is dropped with `sudo -k` as soon as they and the orphan link are done; `package_signature_ok` accepts a signature only when one signature's own status lines show a good binary signature (class `00`) by a fully or ultimately trusted key, and refuses on any bad, expired, revoked or unverifiable one. Kept, with the reason:

- A credential cached before Omabump's run, by a `sudo` you ran in that terminal shortly before, is not dropped when the run starts: it is yours until sudo's own timeout, or until Omabump's own sudo calls are done (`sudo_forget` then drops it with the rest). Anything running as you in that terminal could use it without Omabump.
- Code running as you that waits for your next `sudo`, Omabump's or any other: it is code already running as you (out of scope, above).

## Decisions on the review of f14e004 (2026-12-08)

Gemini 4 Neon's review gave 1 finding, fixed: `package_signature_ok` passed when awk returned no verdict, since only named bad verdicts refused. gpg's status lines went to awk as a here-string, which past 64 KiB needs a scratch file in `/tmp` that another account can fill. They now go through a pipe, and anything but a good verdict refuses.

## Decisions on the review of eefe7e9 (2026-12-08)

Gemini 4 Neon's review of the fix above found no way left for `package_signature_ok` to pass without a good, class `00`, trusted signature. Fixed: a `PACMAN_AUTH` whose sudo takes `-k` further along (`sudo -p "enter -k" %c`) now gets `-k` right after sudo too, since only the word after sudo counts; a `mktemp` failure in the signature check says so instead of blaming gpg; the tests now fail on the old code (awk that fails after a good verdict, status lines that reach awk other than through a pipe, `set -u` in your makepkg.conf, a `source` that fails). Not a bug, handled anyway: a plain-string `PACMAN_AUTH=sudo` was said to become `(sudo -k udo)`; bash 5.3 makes it an array before the assignment expands, so it gave `sudo -k`. It is made an array of one first all the same.

## Before filing a Verify

1. Run `bash tests/run.sh sudo-surface`. A failure names the call; fix the code or the row.
2. Run `tests/verify-review` on the commit you will file (HEAD by default). It has Codex review, read-only, the whole files that make privileged calls, with this inventory, against the marketplace reviewer's threat model (`tests/verify-review.prompt`). When OpenAI's filter refuses (it has, for this prompt), Gemini 4 Neon reviews instead through `agy`; `VERIFY_REVIEWER=neon` or `both` asks for it directly. It takes several minutes.
3. Fix every finding on a sudo path, or add it to the decisions above with why it stays.
4. Rerun `tests/verify-review` on the fix commits before you push them: a fix on a sudo path is new privileged code.
