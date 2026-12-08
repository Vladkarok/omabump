# Sudo surface

Every place Omabump runs something as root, and what makes each one safe. The marketplace review of 0.3.6 and of 0.3.7 each found a path from something you can write to `sudo`: a package staged by its file name in the shared `/var/cache/omabump`, which another account could replace between its checks and pacman (fixed in 0.3.7), and `sudo rm` of a path read from the record file in your cache before the directories on disk were checked (fixed in 0.3.8). This list exists so that every new or changed privileged call gets the same review before it lands.

## Inventory

Omabump runs a command as root only through `lib/omabump/privileged.py`, which has one function per command. Each function runs its command in the terminal's foreground (`procs.fg`) with an argv list, never a shell, and checks nothing itself. Its callers keep the guards, and each caller is listed below with what it passes. `bin/` holds only the two launchers, which exec `python3` and name no way to root.

`bash tests/run.sh sudo-surface` reads every module of `lib/omabump` with `tests/sudo-surface.py pycalls`, through Python's own parser (`ast`), and compares what it finds with the tables below. A call is its file, its enclosing function and its command as written; line numbers play no part. The test fails, naming the call, when the code makes a call the tables do not list, when a row names a call the code no longer makes, or when a row's guard is empty. Change a call and its row in the same commit, and have the guard reviewed.

**What is checked**
- Every command a function of `privileged.py` runs as root has a row in the first table. The command is shown as its argv's words, with an expression written as `{expr}`.
- Every call into `privileged` from another module has a row in the second table, with the call as written.
- No script in `bin/` names `sudo`, `doas`, `pkexec`, `run0`, `su` or `makepkg`.

**What fails whatever the tables say**
- A command run anywhere else, through `procs`, `subprocess`, `os.system`, `os.exec*`, `os.spawn*` or `pty.spawn`, whose first word is, or may be, `sudo`, `doas`, `pkexec`, `run0` or `su`. This counts the word as a constant, as a path, through `shutil.which`, or through a variable or a parameter followed to what is assigned or passed to it in that file.
- A `bash -c` or `sh -c` string that names one of them.
- makepkg with `-s`, `-i` or `-r`, including through a wrapper's `*args` whose callers pass one, or pass something other than a constant.
- A command whose first word the reader cannot follow to a constant.
- `privileged` imported by name or under another name, or used other than by calling one of its functions.

`lib/omabump/procs.py` runs every command for the others, so its own `subprocess.Popen(argv)` is not read: the argv is its caller's.

The staging directory is `/var/cache/omabump`, the bin directory `/usr/bin` and the staging owner 0, constants in `lib/omabump/env.py` that no environment variable can change. pacman's lock file and local database are the exception: they come from the `pacman-conf` found on `PATH` (below), as pacman's own do, held to the same rule as a path in `paths.json`; a `pacman-conf` of yours on `PATH` is code running as you (see the threat model). A `paths.json` in the plugin directory can replace them; the shipped plugin has none. The black-box contract tests (`tests/contract`) write one in their copy of the plugin, so a run as a command stages in a scratch directory. `Env.paths_load` reads it before a run does anything: the installer before it locks, the checker before it makes its state directory. It takes only these keys: `stagingDir`, `stagingOwner`, `pacmanLock`, `binDir`, `pacmanLocalDir`, `pacmanDbPath` and `pacmanGpgDir`. Each path must be a plain absolute path, with no `.` or `..` component, no `//` and no control character, and at most 4096 characters; `pacmanLock`, a file, takes no trailing slash. Both commands find pacman's lock file and its local database as pacman does, as `db.lck` and `local/` in the DBPath `pacman-conf` names (`Env.pacman_paths`), unless the file names `pacmanLock` or `pacmanLocalDir`, which win. The lock file decides whether a pacman is running: while it is there nothing is staged and no recorded copy is removed. So the DBPath answer is held to the rule above (a plain absolute path, no control character); an answer that breaks it, or none, is `pacmanDbPath`, `/var/lib/pacman/` unless the file names another. `stagingOwner` must be a uid from 0 to 4294967294. A file that is not a regular file, is over 64 KiB, is not one JSON object, or has one bad or unknown key stops the run (exit 1, one line on stderr) before it locks, calls or writes anything, with none of its values applied. Paths that stay fixed: `/etc/makepkg.conf` and `/usr/bin/curl` in the makepkg configuration Build now writes, and `/dev/stdin` in the staging copy.

The installer opens the package as you and checks the open file with `fstat` to be a regular file, without following a link (and without blocking on a FIFO), before root reads it from that descriptor.

| File | Function | Command | Guard |
|---|---|---|---|
| `lib/omabump/privileged.py` | `make_staging_dir` | `sudo install -d -o root -g root -m 0755 -- {staging_dir}` | Its one caller, `staging.staging_parent`, runs it only when nothing, not even a dangling link, is at the staging directory (`lstat`). It then reads the directory without following a link (`root_dir_why_not`), and the run refuses unless it is a directory owned by root and not writable by group or others. |
| `lib/omabump/privileged.py` | `make_run_dir` | `sudo mkdir -m 0755 -- {run_dir}` | `run_dir` is the staging directory plus `/run.` and 10 random letters or digits from `secrets`, made in this process; no outside `mktemp` names it. It is made only after `staging_parent` has seen the staging directory root's and writable by root alone. The package file name must match `NAME_RE` first. mkdir fails on a name that exists, so root never takes over a directory it did not just make. |
| `lib/omabump/privileged.py` | `copy_to_stage` | `sudo install -o root -g root -m 0644 /dev/stdin {staged}` | stdin is a file descriptor this run opened as you. `_open_regular` opens it with `O_NONBLOCK`, `O_NOCTTY` and `O_CLOEXEC` and checks it with `fstat` to be a regular file, so a link or FIFO swapped in for the package cannot make root read something else or hang. The target is that file's base name inside the run directory root has just made. The copy is root's and is checked again before pacman: digest, signature on the repo route, `pacman -Qp` name and version, and root owners. |
| `lib/omabump/privileged.py` | `pacman_install` | `sudo pacman -U -- {staged}` | `staged` is this run's root-owned copy in a directory only root can change, after the checks above and `guard_again` pass. Nothing you can write lies on the path. There is no `--noconfirm`: pacman asks before it installs, on the terminal the run inherits. |
| `lib/omabump/privileged.py` | `unstage` | `sudo rm -f -d -- {staged} {_parent(staged)}` | It is called only from `staging.unstage`, whose callers (`stage_and_install`, `Run.guard_again`, `require_root_owners`) pass this run's `staged`, held in memory and never read from a file. `-d` removes the run directory only when it is empty, and nothing outside it. |
| `lib/omabump/privileged.py` | `unstage_unattended` | `sudo -n rm -f -d -- {staged} {_parent(staged)}` | `Run.staged_copy` is set only in `stage_and_install`, to this run's copy, and cleared when `make_run_dir` fails, so a directory the run did not make is never removed. It is skipped while pacman may be reading the copy (`pacman_running`). `-n`, with stdin and stderr on `/dev/null`: it never asks for a password. `-d` works as in `unstage`. |
| `lib/omabump/privileged.py` | `unstage_recorded` | `sudo -k rm -f -d -- {staged} {_parent(staged)}` | `staged` comes from your record file, so `staged_left_copies` keeps only lines of the form `<staging dir>/run.<10 letters or digits>/<package file name>`. The name must match `NAME_RE` and must not start with a dot. The commands printed for you to paste are quoted for a shell, and anything that does not show as itself is escaped (`shell_quote`). `staged_copy_unsafe` then reads the staging directory and the run directory with `lstat` and needs both root's, not links, and not writable by others. Nothing runs while pacman's lock file exists. `-k`: this sudo neither uses a cached credential nor caches one, so the cleanup adds nothing the recipe code and downloads that follow it in the run could reuse. It does not remove a credential you cached in that terminal before the run (`sudo -k` with a command leaves it; see the decisions on the review of 56c71df below). |
| `lib/omabump/privileged.py` | `remove_orphan_link` | `sudo rm -f -- {link}` | `link` is `<bin dir>/<pkg>`, with `pkg` the app table's name after `app_id_ok`. It runs only on a symlink pacman says no package owns ("No package owns"; any other failure of `pacman -Qqo` leaves it), and only when the package just installed owns its target. The bin directory is root's, and rm removes the link, not its target. |
| `lib/omabump/privileged.py` | `forget` | `sudo -k` | It takes no command, and stdin, stdout and stderr are all on `/dev/null`: sudo only drops the credential cached for this terminal, and never asks. It runs only when this run may have cached one (`Run.sudo_used`), once the privileged steps are done, and in `on_exit` after its cleanup. |
| `lib/omabump/privileged.py` | `makepkg_build` | `makepkg --config {config} -sfC` | This one is indirect: `-s` runs `PACMAN_AUTH pacman -S --asdeps` for build dependencies missing from the system, named by the PKGBUILD at the pinned omarchy-pkgs commit. The `config` it is passed is the makepkg.conf `route_build.write_download_policy` writes (0600, in your cache). Its text is `route_build.MAKEPKG_CONF`: `PACMAN_AUTH` is `sudo -k` when yours is empty, and `-k` is added to a `sudo` of yours (also when your `sudo` takes `-k` further along); `doas`, `run0` and other values stay as you set them. This sudo ignores a cached credential and caches none of its own for the recipe's code, which runs next. It runs only for Build now, with `buildAhead` on, in a terminal, in the recipe's directory, with the recipe's own keyring as `GNUPGHOME`. |

| File | Function | Command | Guard |
|---|---|---|---|
| `lib/omabump/staging.py` | `staging_parent` | `privileged.make_staging_dir(d)` | `d` is `env.staging_dir`, the fixed path or `paths.json`'s, and it is passed only when `lstat` finds nothing there. It is skipped under `--prepare`. |
| `lib/omabump/staging.py` | `stage_and_install` | `privileged.make_run_dir(rdir)` | `rdir` is `run_dir_name(env.staging_dir)`, made here. It is called after `pkg_file_ok`, the pacman lock check, `guard_again` and `staging_parent`, and never under `--prepare`. |
| `lib/omabump/staging.py` | `stage_and_install` | `privileged.copy_to_stage(src, staged)` | `src` is the descriptor `_open_regular` returned for the verified file; `staged` is `rdir` plus that file's checked name. It is called only after `make_run_dir` succeeded. |
| `lib/omabump/staging.py` | `stage_and_install` | `privileged.pacman_install(staged)` | It is called after the staged copy's digest, its signature (repo route), `pacman -Qp` and root owners have passed, and a second `guard_again`, with `pacman_running` set so that a stop leaves the copy to pacman. |
| `lib/omabump/staging.py` | `unstage` | `privileged.unstage(staged)` | Its callers pass this run's `staged` alone. |
| `lib/omabump/staging.py` | `clear_staged_left` | `privileged.unstage_recorded(p)` | `p` is from `staged_left_copies` and has passed `staged_copy_unsafe`. It runs with no pacman lock file and not under `--prepare`. |
| `lib/omabump/install.py` | `Run.on_exit` | `privileged.unstage_unattended(copy)` | `copy` is `self.staged_copy`, this run's own. It runs only when the copy or its directory is there, and not while `pacman_running`. |
| `lib/omabump/install.py` | `Run.drop_orphan_link` | `privileged.remove_orphan_link(link)` | `link` is `<bin dir>/<pkg>`, a symlink no package owns whose target the installed package owns (checked just before). It is skipped under `--prepare`. |
| `lib/omabump/install.py` | `Run.sudo_forget` | `privileged.forget()` | It runs only when `sudo_used` is set, and clears it. |
| `lib/omabump/route_build.py` | `build_and_install` | `privileged.makepkg_build(f'{run.env.cache_dir}/makepkg.conf', recipe_dir, _makepkg_env(run))` | `recipe_dir` is the recipe in the omarchy-pkgs clone, checked out detached at the pinned commit and diffed for you first. The makepkg.conf has just been written by `write_download_policy`. `_makepkg_env` exports `PKGDEST`, `SRCDEST` and `BUILDDIR` in your cache, `PKGEXT=.pkg.tar` and the recipe keyring as `GNUPGHOME`. |

## Threat model

In scope, as the marketplace reviewer reads it:

- another local account: it cannot become root or write your files, but can write wherever others may, make links there, and race a run;
- the network and remote content (feeds, checksums, packages) until a check binds them;
- what Omabump itself keeps in files you can write (records, caches): each value that reaches a privileged call is checked against what is on disk, not trusted for its spelling.

Out of scope: code already running as you. It does not need Omabump: it can put a `sudo` of its own first on your `PATH`, or alias it in your shell's startup file, and catch your password the next time you type it. So a fake `mktemp`, `gpg` or `pacman` on `PATH`, `LD_PRELOAD`, a hostile `makepkg.conf` (makepkg sources it as bash) or a rewritten feed file in your cache are not attacks on Omabump's sudo. Where blocking one costs one line, Omabump does it anyway (the staging name's form, the orphan link's owner check); it does not build a root helper for them. What you choose to install is yours to choose: an `apps.json` of yours that names a package and its checksum, or Build now with your build settings, installs what you configured, as `sudo pacman -U` on a file of yours would.

The `paths.json` seam opens no new path to root. It sits in the plugin directory, next to `bin/` and `lib/omabump`. Whoever can write it can already rewrite that code, which chooses what reaches sudo. An environment variable would be different: any process that starts the installer could set it and move root's writes, so the paths take none. The checks on the directories still run on the paths the file names: the staging directory must be a real directory owned by `stagingOwner` and not writable by others, and the record's run directories must sit inside it.

## Decisions on earlier reviews

These were taken on the bash installer of 0.3.8 to 0.4.0. Each function they name has its Python counterpart: `package_signature_ok` is `signature.package_signature` (its verdict `signature.status_verdict`), `sudo_forget` is `Run.sudo_forget`, `staged_left_copies` and `staged_copy_unsafe` are `staging`'s, `write_download_policy` is `route_build`'s, and the `mktemp` that named the run directory is `staging.run_dir_name`, which picks the name in process.

### The review of 0.3.8 (2026-12-08)

`tests/verify-review` on 2e23e5e gave 11 findings. Fixed: the staging name `mktemp` printed now must have the run directory's form; a `pacman -Qqo` failure other than "No package owns" leaves the orphan link; record file names are limited to package file characters and the printed commands are quoted. Kept, with the reason:

- `gpg`, `pacman-conf`, `timeout`, `readlink` and `pacman` found on `PATH`, any fully trusted key in pacman's keyring accepted: code on your `PATH` is out of scope (above). The keys are the ones pacman itself trusts.
- The vendor route installs what your `apps.json` names, with the checksum it names, and the feed copy in your cache is read again before install: your configuration, and your files (out of scope).
- Build now runs makepkg as you, with your makepkg config, and `-s` asks pacman (through makepkg's `PACMAN_AUTH`) for build dependencies: that is how makepkg works for any AUR helper; makepkg refuses to run as root.
- A record naming another account's run directory: removing it takes that account's own `sudo rm`, which it can run directly.
- `/var/cache`, `/usr/bin` and their parents writable by others: the system is compromised already; Omabump checks the directories it makes.
- A sudo still asking for a password after an interrupted run, a pacman that outlives the installer: the copy is recorded, and cleanup waits while pacman's lock file exists.
- pacman's prompt reads the terminal's stdin, which is yours.

### The review of 56c71df (2026-12-08)

Gemini 4 Neon's review gave 3 findings. Fixed: makepkg `-s` asks sudo with `-k`, so its build dependencies cache no credential of their own for the recipe's code; the credential that staging and `pacman -U` cached is dropped with `sudo -k` as soon as they and the orphan link are done; `package_signature_ok` accepts a signature only when one signature's own status lines show a good binary signature (class `00`) by a fully or ultimately trusted key, and refuses on any bad, expired, revoked or unverifiable one. Kept, with the reason:

- A credential cached before Omabump's run, by a `sudo` you ran in that terminal shortly before, is not dropped when the run starts: it is yours until sudo's own timeout, or until Omabump's own sudo calls are done (`sudo_forget` then drops it with the rest). Anything running as you in that terminal could use it without Omabump.
- Code running as you that waits for your next `sudo`, Omabump's or any other: it is code already running as you (out of scope, above).

### The review of f14e004 (2026-12-08)

Gemini 4 Neon's review gave 1 finding, fixed: `package_signature_ok` passed when awk returned no verdict, since only named bad verdicts refused. gpg's status lines went to awk as a here-string, which past 64 KiB needs a scratch file in `/tmp` that another account can fill. They now go through a pipe, and anything but a good verdict refuses.

### The review of eefe7e9 (2026-12-08)

Gemini 4 Neon's review of the fix above found no way left for `package_signature_ok` to pass without a good, class `00`, trusted signature. Fixed: a `PACMAN_AUTH` whose sudo takes `-k` further along (`sudo -p "enter -k" %c`) now gets `-k` right after sudo too, since only the word after sudo counts; a `mktemp` failure in the signature check says so instead of blaming gpg; the tests now fail on the old code (awk that fails after a good verdict, status lines that reach awk other than through a pipe, `set -u` in your makepkg.conf, a `source` that fails). Not a bug, handled anyway: a plain-string `PACMAN_AUTH=sudo` was said to become `(sudo -k udo)`; bash 5.3 makes it an array before the assignment expands, so it gave `sudo -k`. It is made an array of one first all the same.

### The rewrite in Python (2026-12-08)

The installer was written again in Python, `lib/omabump`, which then replaced the bash one. Every privileged command, with its arguments, its order and its guard, stayed as the bash installer had it: until the switch, the contract cases held the two to the same sudo calls, in the same order, on every install case. What changed, with the reason:

- **One module runs every root command.** That module is `lib/omabump/privileged.py`, with one function per command and no checks of its own, so each guard is read in its caller, next to what it guards. `tests/sudo-surface.py pycalls` reads the code with Python's parser instead of a shell lexer. It fails on any other way to root, whatever the inventory says; there is no "not followed" class of command words left to review by hand.
- **The run directory's random name is picked in the installer** (`secrets`), not by a `mktemp` found on `PATH`. The fake-`mktemp` case of the review of 0.3.8 is gone. The name still has to have the run directory's form.
- **The package file is checked by the open descriptor.** The installer opens it with `O_NONBLOCK` and checks it with `fstat` before root reads it from that descriptor, instead of reading `/proc/self/fd` with `readlink`. The property is the same: root reads only the regular file this run opened, and a FIFO cannot hang it.
- **gpg's status lines are parsed in the installer.** They come from gpg's pipe and are parsed by `signature.status_verdict`, under the same rule as before: one signature with a good binary signature (class `00`) by a fully or ultimately trusted key, and any bad, expired, revoked or unverifiable one refuses. With no awk and no here-string, no scratch file is needed for the status lines, however long they are.
- **The commands printed for you to paste are quoted in `printf %q`'s form** (`staging.shell_quote`): the whole path as one `$'...'` with escapes when any character does not show as itself, so no control or invisible character reaches the terminal.
- **Signals.** TERM and HUP end the run at once, and `on_exit` still runs its cleanup (`sudo -n rm`, or the record) before the process dies of the signal, as the bash `EXIT` trap did. INT waits for the command in the foreground, as bash does.

## Before filing a Verify

1. Run `bash tests/run.sh sudo-surface`. A failure names the call; fix the code or the row.
2. Run `tests/verify-review` on the commit you will file (HEAD by default). It has Codex review, read-only, the whole modules that make privileged calls (`privileged.py` and its callers), with this inventory, against the marketplace reviewer's threat model (`tests/verify-review.prompt`). When OpenAI's filter refuses (it has, for this prompt), Gemini 4 Neon reviews instead through `agy`. `VERIFY_REVIEWER=neon` asks for Neon alone, and `both` has each review (the run fails, after Neon's findings, when the filter refuses Codex). Each reviewer writes its findings and its log to files of its own, `.tests/verify-review/<commit>.codex.md` and `.codex.log`, `.neon.md` and `.neon.log`. A module that reaches root outside `privileged.py` (which `tests/sudo-surface.sh` fails on) is reviewed too, and named on its own in the output and the prompt. A commit from 0.4.0 or before, whose root commands are bash in `bin/`, gets the review of that time: d57ca0d's script, prompt and bash reader, the findings in the same place. It takes several minutes.
3. Fix every finding on a sudo path, or add it to the decisions above with why it stays.
4. Rerun `tests/verify-review` on the fix commits before you push them: a fix on a sudo path is new privileged code.
