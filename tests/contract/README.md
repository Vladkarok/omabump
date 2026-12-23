# Contract tests

Black-box cases for `bin/omabump-check` and `bin/omabump-install`, the checker and the installer (both in Python, `lib/omabump`). Each case runs one of them as a command, in a scratch home, with stubs on `PATH` for every outside program. It then checks only what can be seen from outside: the exit code, stdout and stderr, `status.json`, the stubs' call log, and the files left behind. Nothing in a case names a function or variable of the code it runs:

    python3 -I tests/contract/run                      # every case, against this checkout
    python3 -I tests/contract/run install/repo-        # the cases whose id contains it (or matches it as a glob)
    python3 -I tests/contract/run -v --keep check/notify
    python3 -I tests/contract/self-switch [-v] [--keep]   # Omabump's own Update from the last bash release to this tree

The output is TAP, and the exit status is 1 when any case fails. `-v` prints the output and the call log of each case that fails. `--keep` keeps each case's scratch directory (`.tests/contract.*` in the checkout), with the run's `out`, `err` and `rc` in it. `--list` lists the cases. `tests/run contract` runs the suite as one part of the test run, one test per case.

The runner needs Python 3 (standard library only), `jq` and `bsdtar` on the host, `git` for a case with `realGit`, and `ssh-keygen` for one whose `gitRepos` has `$PLUGIN`. It never needs root, sudo or the network. It never touches `/var`, `/usr` or your home: root's paths come from a `paths.json` it writes into its copy of the plugin (see [docs/sudo-surface.md](../../docs/sudo-surface.md)).

## What a run sees

The runner copies the plugin tree (without `.git`, `tests` and `docs`) to `<scratch>/home/.config/omarchy/plugins/io.github.vladkarok.omabump`. It writes a `paths.json` there that points every root path into `<scratch>/sys`, and its `toolDir` at `<scratch>/tools`: the installer runs pacman, pacman-conf, gpg and bsdtar by their path there, with `PATH=/usr/bin` (`tools` holds the same pacman, pacman-conf and gpg stubs, and a link to the host's bsdtar). A case that writes its own `pathsJson` names `"toolDir": "$TOOLS"`, or the run reaches the host's `/usr/bin`. It then runs `bin/<command>` with:

- `HOME=<scratch>/home`, the XDG directories under it, `TMPDIR` in the scratch directory, `LANG=C.UTF-8` and `TZ=UTC`;
- `PATH=<scratch>/stubs:<scratch>/hostbin`. `stubs` holds the stubs. `hostbin` holds links to the plain tools listed in `HOST_TOOLS` in `run` (bash, coreutils, grep, sed, awk, jq, bsdtar, flock, timeout, python3 and a few more). No other program of the host can be found, so a run cannot reach the real pacman, sudo, git or mise. `vercmp` is the host's when it has one, else a port of alpm's (`stubs/vercmp.py`);
- stdin from `run.stdin`, or `/dev/null`;
- a session of its own (no controlling terminal) and a time limit (`run.timeout`, 120 s by default). The process group is killed when the limit is reached.

The stubs read their answers from `<scratch>/world`, which the runner builds from the case. Each call appends one line to `world/calls.log`: the program's name and its arguments, joined by spaces.

| Stub | Answers from |
|---|---|
| `pacman` | `-Q`, `-Qi`, `-Qqn`, `-Qqm` and `-Qqo` from `installed`, `native`, `foreign`, `qi` and `owners`; a bare `-Q` lists every installed package. `-Qp` and `-Qip` read the package's `.PKGINFO`. `-T` prints each dependency no installed package's name satisfies and exits 127 when there is one. `-S --asdeps --needed` installs from `sync`, asking as `-U` does (`pacmanS` answers instead). `-U` prints pacman's prompt and reads one line of stdin (`y`, `yes` or an empty line installs; anything else, or EOF, answers no). `pacmanU` overrides the answer. Installing updates the installed packages and drops the ones the package conflicts with. |
| `pacman-conf` | `DBPath` (`dbPath`), `CacheDir` (`cacheDirs`) and `GPGDir` in the scratch `sys`, and `--repo omarchy Server` from `repo.server`. |
| `sudo` | Logs, then runs only the installer's own commands, on paths in the scratch directory: `install -d`, `mkdir` of a run directory, `install … -- /dev/stdin`, `pacman -U` and `-k pacman -S --asdeps --needed` (through the pacman stub), `rm -f [-d]`, and `-k`, `-n`. Anything else exits 97. `install -o root` does not chown; the copy is yours. |
| `curl` | `http`, by exact URL: body, status, redirect or exit code. `-f` turns a status of 400 or more into exit 22. An unknown URL gets exit 7 (no network). |
| `gpg` | `--verify`: the signature file's text decides (see `signature` below). |
| `makepkg` | Reads `./PKGBUILD`. `--packagelist` and `--printsrcinfo` answer from it (`depends`, `makedepends` and `checkdepends` among them), and `-fC` packs a package of its `.PKGINFO` (owned by root, or by `makepkgOwner`), after failing as makepkg does (exit 8) when `pacman -T` finds a `depends` or `makedepends` missing. |
| `uname` | `-m` prints `arch` (x86_64), for the `makepkg` stub's file names. The checker and the installer read the machine's own architecture from the kernel (`os.uname`), which no stub answers: the cases expect an x86_64 machine, as Omarchy is. |
| `git`, `mise`, `gpgconf`, `7z`, `notify-send`, `omarchy`, `omarchy-shell`, `omarchy-plugin-validate` | `commands` rules, then defaults (git: `config` fails; mise: no tools, empty settings; the rest succeed silently). With no matching rule a stub exits 99 and says so. With `realGit`, `git` is the host's git behind a logging stub. |

## A case

A case is a directory under `cases/check` or `cases/install` that holds `case.json`. Its id is its path under `cases`, e.g. `install/repo-installs`.

```json
{
  "about": "one line: what the case shows",
  "run": {"cmd": "install", "args": ["ct-repo"], "stdin": "y\n"},
  "world": { ... },
  "expect": { ... }
}
```

`run.cmd` is `check` or `install`. `args`, `stdin`, `env` and `timeout` are optional. `run.signal`, `{"name": "TERM", "group": true}`, sends that signal once a rule's `hang` is reached: to the command alone, or with `group` to its whole process group, as the shell's `timeout` or a terminal's Ctrl-C does. Answer pacman's prompt through `stdin`. The self route's `[y/N]` reads `/dev/tty`: a case without `run.tty` has no terminal, so that question reads as no. With `run.tty` (`"y\n"`), the run gets a terminal of its own (a pty, as its controlling terminal, echo off) with that text typed at it; `expect.tty` checks what the run wrote to it. A run killed by a signal has the exit code a shell gives it, 128 plus the signal's number.

`self-switch` builds a case's world itself: the plugin clone at the last release whose installer is bash (`LAST_BASH`), and this checkout's tree committed after it as v99.0.0. It runs that release's own `bin/omabump-install self:omabump` and checks that the switch to the Python tree completes, rolls back when the validation fails or the run is stopped, and leaves an installer that runs. Its docstring says why the old bash survives being replaced as it runs. It needs the tag in the checkout: without it the scenarios are skipped, and fail under CI.

### Placeholders

Strings in `world` and `run`, and paths in `expect.files`, may use these placeholders. Output, the call log and values read from `status.json` have the real paths turned back into them, longest first, before they are compared.

| Placeholder | Is |
|---|---|
| `$ROOT` | the case's scratch directory |
| `$HOME`, `$CONFIG` | `$ROOT/home`, `$HOME/.config` |
| `$PLUGIN` | the plugin copy |
| `$STATE` | the plugin's state directory, where `status.json` is |
| `$CACHE` | `$HOME/.cache/omabump` |
| `$SYS` | `$ROOT/sys`, the scratch root file system |
| `$STAGING`, `$PKGDB`, `$BIN` | `stagingDir`, pacman's DBPath (`pacmanLock` is `$PKGDB/db.lck`), `binDir` |
| `$TOOLS` | `toolDir`, where the installer finds pacman, pacman-conf, gpg and bsdtar |
| `$UID` | the uid the runner runs as, also `stagingOwner` |
| `$NOW`, `$NOW-<secs>` | a timestamp, now or that many seconds ago, as `date -Iseconds` writes it in UTC |
| `$SELFVER` | the version in the tested plugin's `manifest.json` |
| `$SHA256(<id>)` | the sha256 of that package fixture |
| `$BOOTID` | this boot's id (`/proc/sys/kernel/random/boot_id`), as the checker's `check-run` record names it |

In output and the call log, a staging run directory's random name reads `run.<RUN>`. The literal `run.XXXXXXXXXX` of a `--prepare` line stays as it is. In expected values (`status`, a file's `json`), only `$NOW`, `$SELFVER`, `$UID` and `$SHA256(<id>)` are filled in, because the values read back already have their paths turned into placeholders.

### world

Every key is optional.

| Key | Meaning |
|---|---|
| `settings` | the plugin's entry in `shell.json` (`showCli`, `buildAhead`, `notify`, `mutedApps`, `skippedVersions`, ...) |
| `apps` | your `apps.json`, merged over the shipped one by `pkg` |
| `pins` | your `pins.json` |
| `language` | the Omarchy language file's text |
| `status`, `notified` | a `status.json` and `notified.json` from an earlier run |
| `installed` | `{"name": "version"}`: what pacman has installed |
| `sync`, `pacmanS` | `{"name": "version"}`: what your repos have for `pacman -S`; its answer (`yes`, `no`) in place of stdin |
| `native`, `foreign` | the names `pacman -Qqn` and `-Qqm` list |
| `qi` | `{"name": "text"}`: what `pacman -Qi` prints (it is made up from `installed` when not given) |
| `owners` | `{"path": "package"}` for `pacman -Qqo`, any other path is owned by no package |
| `packages` | package fixtures by id: `{"pkginfo": {"pkgname", "pkgver", "conflict": [], "provides": [], "depend": []}, "install": ".INSTALL text", "files": {}, "owner": "uid:gid"}` |
| `repo` | Omarchy's repo: `server` (or `"broken"`: pacman-conf cannot read pacman.conf; leave it out for no repo), `db: false` (the database is not served), and `packages`: `{"name", "version", "package": fixture id, "sha256", "file", "sig": "signed"/"untrusted"/"text"/"bad"/null, "serve": false}`. The database, each package and its `.sig` are served by curl. |
| `http` | `{"url": spec}`. A spec is one of `body`, `bodyJson`, `bodyFile` (in the case directory), `package` (a fixture id), `signature: {"of": fixture id, "trust": ...}`, or `latestYml: {"package", "version", "url"}` (a `latest.yml` with that package's sha512). It may also carry `status`, `redirect` and `exit`. |
| `commands` | rules for the rule-driven stubs: `{"git": [rule, ...]}`. A rule matches the arguments joined by spaces, exactly (`args`) or as a bash glob (`glob`); for git, `-c x=y` pairs are left out before matching. It answers with `stdout`, `stdoutJson`, `stdoutFrom` (a file), `stderr` and `exit`, after copying files with `writes` / `appends` (`{"dest": text or JSON}`). With `hang: true` it then sleeps until something stops it, its pid in `world/hang.pid`. The first rule that matches wins. |
| `logEnv` | `{"mise": ["MISE_OFFLINE", ...]}`: each call of that rule-driven stub also goes to `world/env.log`, with `NAME=value` for each of those variables that is set |
| `files` | `{"path": spec}`: a string, `{"text", "mode"}`, `{"dir": true, "mode"}`, `{"symlink": target}`, `{"package": id}`, `{"signature": {"of": id, "trust": ...}}` (as in `http`), `{"json": value}`. Any of these can add `mtimeDaysAgo`. Paths must be in `$ROOT`. Files are made in order, so list a parent directory before what goes in it. |
| `gitRepos` | `{"path": {"origin", "files", "pin": true, "tag", "commits", "head"}}`: a real git repository with one commit (on a fixed date, so its id repeats), tagged `tag`; `pin` makes it your `pins.json`'s omarchy-pkgs commit, and gives it an origin of its own, a bare repository in the scratch directory whose `master` is that commit (`"onOrigin": false`: a commit of its own, as for a commit only a fork has); the run's fetch of `+refs/heads/master:refs/remotes/origin/master` fetches from it (a rule after the case's own). `refs/remotes/origin/master` starts at the pin when it is on origin, as a fetch leaves it, or as `"trackedLocally"` says (a ref code running as you could have moved). `gitConfig` adds its text to the repository's own `.git/config`. `commits` adds commits after it, each `{"files": {path: text or spec, or null to remove}, "force": [paths added despite .gitignore], "tag", "message"}`; `head` (a revision) is then checked out with `git reset --hard`. The plugin copy itself (`$PLUGIN`) can be one: its `keys/release-signers` then names a key made for the case, each tag is signed with it (`"unsigned": true` beside the `tag`: annotated, not signed), and a tagged commit in `commits` gets the tag's version in `manifest.json` unless it writes that file itself. Needs `realGit` to be read by the run. |
| `realGit` | the host's git instead of the rule-driven stub. The case's own `git` rules still come first (no default rule applies); a rule with `"real": true` hands the call to the host's git, and `"realArgs": [...]` runs the host's git with those arguments instead, without hardening (no `-c` pairs, no `GIT_ALLOW_PROTOCOL`), e.g. to fetch a tag from the repository itself (`fetch . -- refs/tags/v1`) |
| `stop` | `[{"at", "when", "signal", "group", "wait", "then"}]`: a stop point, each fired once. When a stub's call, as logged, matches the glob `at` (`"sudo install -o root *"`, `"pacman -U *"`, `"git * merge *"`, `"omarchy-plugin-validate *"`), `before` (default) or `after` the stub acts (`after` for sudo's `mkdir`, `install` and `rm`; pacman's `-U` fires once its prompt is printed, and `-Qp` only on a staged copy), the stub sends `signal` (TERM by default) to the command, or with `group` to its whole process group as a terminal does (the stub ignores it itself). It then waits until the command has ended (`wait`: `"end"`, the default, at most 10 s) or for `wait` seconds, and then goes on (`then`: `run`, the default), fails (`fail`: exit 1, what it did so far stays done) or dies of the signal itself (`die`). Stops work in the sudo, pacman, rule-driven and realGit stubs. |
| `locks` | files the runner holds an flock on while the command runs (another check, another Update): a path, or `{"path", "releaseAfter": seconds}` for a lock let go while the command runs |
| `pacmanBusy` | pacman's lock file (`$PKGDB/db.lck`) is there |
| `dbPath` | what `pacman-conf DBPath` prints (`$PKGDB/` by default) |
| `cacheDirs` | the lines `pacman-conf CacheDir` prints (`["$SYS/var/cache/pacman/pkg/"]` by default) |
| `paths` | keys that override the runner's `paths.json`; `pathsJson`: the file's raw text, or `null` for none |
| `absent` | stubs or host tools left out of `PATH` (`["sudo"]`) |
| `arch`, `pacmanU`, `makepkgOwner`, `sudo: {"n": "fail", "k": "fail", "install": "fail"}` | the architecture `makepkg` builds for; pacman's answer (`yes`, `no`, `hookfail`); the owner makepkg packs with; sudo `-n`, a bare `-k` or `install` failing |
| `sudo: {"tamper": true, "meanwhile": ["name version"]}` | sudo's `install` adds a byte to the staged copy once written; puts those lines in what pacman has installed, in place of the same names', as another pacman would while sudo asked |
| `pacmanKeep` | pacman `-U` leaves installed the packages the new one conflicts with |
| `qpStaged` | what `pacman -Qp` prints for a staged copy (a path under `$STAGING`), or `"fail"` |
| `gpgKeyDisabled` | the signer's key is listed disabled (`D`), as pacman-key leaves a key it revokes; its signatures still verify good |
| `gpgGoodOutsideStaging` | every file outside `$STAGING` verifies as signed, as a file swapped for the signed one while it was checked would; the staged copy is still checked against its signature |
| `queryFail` | packages `pacman -Q -- <name>` fails on with a database error, not "was not found" |
| `ownersFail` | paths `pacman -Qqo` fails on with an error, not "No package owns" |
| `makepkgInstalls` | `{"name": "version"}`: what pacman has installed once makepkg's build is done, as when omarchy update installs it meanwhile |

### expect

Every key is optional. Each one adds checks; the case fails, with each reason, when any of them fails.

| Key | Checks |
|---|---|
| `exit` | the exit code, or one of a list |
| `stdout`, `stderr`, `output` (both), `tty` (what the run wrote to its terminal) | a list of `{"contains"}`, `{"notContains"}`, `{"regex"}` / `{"notRegex"}` (Python, multiline), `{"equals"}` or `{"lastLine"}`; a plain string is `contains` |
| `status` | `null`: no `status.json`. Otherwise a list of `{"q": jq filter, "equals" / "all" / "contains"}` (`all` is the list of every value the filter gives), or `{"row": pkg, "fields": {...}}` / `{"row": pkg, "absent": true}` |
| `calls` | a list of checks on the call log, each on the lines matching `filter` (a regex) when given: `equals` (the whole list), `inOrder` (patterns that appear in this order), `has`, `hasNot`, `count`. A pattern is exact but for `*`, which stands for any text, or `{"re": regex}` |
| `hangStopped` | whether the command a rule hung in has stopped a second after the run (the runner kills it either way) |
| `maxSecondsAfterSignal` | the run ended within that many seconds of `run.signal` |
| `files` | a list of `{"path"}` with `exists`, `entries` (the directory's names), `glob` and `count`, `contains`, `equals`, `lines`, `json` (checks as in `status`) and `mode` (`"0755"`). `$ROOT/world/installed` is pacman's installed list after the run. |

## Writing one

1. Copy the case closest to what you want, and change `about` first: it says what the case shows, in one line.
2. Run it with `-v --keep`, and read what the command printed and called (`out`, `err`, `world/calls.log`, `home/.local/state/.../status.json` in the kept directory).
3. Assert what the contract is, not what happens to be printed: the user-facing lines that matter, the sudo calls in their order, the rows' fields the panel reads, and what is left on disk. Leave out what a rewrite could change without anyone noticing (incidental `pacman -Q` reads, curl's exact options).
4. Base expectations on the behaviour the existing tests and docs describe. A case that pins down a bug is a bug report, not a contract: report it instead.
