"""The pin-watch part of tests/run: .github/scripts/pin-watch against a small
omarchy-pkgs of its own, built here, so nothing reaches the network."""

import datetime
import json
import os
import re
import shutil
import subprocess
import tempfile

from tap import ROOT, Checks, run, scratch, stop_midway

SCRIPT = os.path.join(ROOT, ".github", "scripts", "pin-watch")


def section(text, start, end=None):
    """The lines of text from the one matching start, as sed -n
    '/start/,/end/p' prints them: through the next one matching end, or to
    the end."""
    out, on = [], False
    for line in text.split("\n"):
        if not on and re.search(start, line):
            on = True
            out.append(line)
        elif on:
            out.append(line)
            if end and re.search(end, line):
                on = False
    return "\n".join(out)


def has_line(text, pattern):
    return any(re.search(pattern, line) for line in text.split("\n"))


class PinWatch(Checks):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pin-watch.", dir=scratch())
        self.up = os.path.join(self.dir, "up")
        self.plugin = os.path.join(self.dir, "plugin")
        os.makedirs(self.plugin)
        # A copy of the script, its HOOK_WRITES its own.
        self.script = os.path.join(self.dir, "pin-watch")
        shutil.copy(SCRIPT, self.script)

    # --- the fixture's omarchy-pkgs ----------------------------------------------

    def git(self, *args):
        return subprocess.run(["git", "-C", self.up, "-c", "user.name=t", "-c", "user.email=t@t",
                               "-c", "commit.gpgsign=false", *args], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=True).stdout.strip()

    def write(self, path, text, mode="w"):
        path = os.path.join(self.up, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode) as f:
            f.write(text)

    def sed(self, path, *pairs):
        """Each (pattern, replacement) on each line of the file, the first
        match a line has, as sed's s/// does."""
        path = os.path.join(self.up, path)
        with open(path) as f:
            lines = f.read().split("\n")
        for pattern, repl in pairs:
            lines = [re.sub(pattern, repl, line, count=1) for line in lines]
        with open(path, "w") as f:
            f.write("\n".join(lines))

    def commit(self, days, msg):
        """A commit dated days ago, with the files written before it."""
        when = (datetime.datetime.now().astimezone() - datetime.timedelta(days=days)).isoformat(timespec="seconds")
        self.git("add", "-A")
        subprocess.run(["git", "-C", self.up, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                        "commit", "-q", "-m", msg], env=dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, check=True)

    def head(self):
        return self.git("rev-parse", "HEAD")

    def pins(self, commit, ref="refs/heads/master"):
        entry = {"commit": commit, "ref": ref} if ref else {"commit": commit}
        with open(os.path.join(self.plugin, "pins.json"), "w") as f:
            f.write(json.dumps({"omarchyPkgs": entry}) + "\n")

    def bump(self):
        self.pins(self.head())

    def hook_writes(self, writes):
        with open(self.script) as f:
            text = f.read()
        text = re.sub(r"(?m)^HOOK_WRITES = .*$", lambda _: f"HOOK_WRITES = {writes!r}", text)
        with open(self.script, "w") as f:
            f.write(text)

    def watch(self, *args, env=None):
        return run([self.script, "--repo", f"file://{self.up}", "--plugin-dir", self.plugin, *args], env=env,
                   cwd=self.dir)

    def build(self):
        subprocess.run(["git", "init", "-q", "-b", "master", self.up], check=True, stdout=subprocess.DEVNULL)
        # As GitHub does: a blob-less clone, and a fetch of a commit by its id.
        self.git("config", "uploadpack.allowFilter", "true")
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        # sync-upstream sources a.sh, which runs watch.py, which imports
        # util.py; a comment names ci.sh, which only omarchy-pkgs' own tooling
        # runs, as does bin/auto-release. The hooked app's hook writes its
        # _commit and runs hook.sh.
        self.write("bin/sync-upstream", '#!/bin/bash\nBUILD_ROOT=$(realpath "${BASH_SOURCE[0]%/*}/..")\n'
                   'source "$BUILD_ROOT/helpers/a.sh"\n# helpers/ci.sh publishes what bin/auto-release tags.\necho sync\n')
        self.write("bin/auto-release", "echo release\n")
        self.write("helpers/a.sh", 'helper() { python3 "${BASH_SOURCE[0]%/*}/watch.py"; }\n')
        self.write("helpers/watch.py", "import util\n")
        self.write("helpers/util.py", "X = 1\n")
        self.write("helpers/ci.sh", "publish() { :; }\n")
        self.write("helpers/hook.sh", "hookhelp() { :; }\n")
        self.write("pkgbuilds/hooked/.omarchy/upstream.sh",
                   'source "$BUILD_ROOT/helpers/hook.sh"\nsed -i "s/^_commit=.*/_commit=$c/" PKGBUILD\n')
        self.write("pkgbuilds/hooked/PKGBUILD",
                   'pkgname=hooked\npkgver=1\n_commit=aaaa\nsource=("https://example.invalid/$_commit/x.deb")\n')
        self.write("pkgbuilds/app/PKGBUILD", "pkgname=app\npkgver=1.0\npkgrel=1\ndepends=('glibc')\n"
                   "sha256sums=('aaaa'\n            'bbbb')\nsha256sums_x86_64=('cccc')\n")
        self.write("pkgbuilds/app/.omarchy/package.json", '{"upstream": {"github": "o/app"}}\n')
        self.write("pkgbuilds/pinned/PKGBUILD", "pkgname=pinned\npkgver=1\n")
        self.write("pkgbuilds/pinned/.omarchy/package.json", '{"sync": false}\n')
        self.write("pkgbuilds/other/PKGBUILD", "pkgname=other\n")
        # watched (build true) has an upstream watch that rewrites _build and
        # _hash on every sync, as openrouter-ori's and amp-cli's do; nobuild
        # is a repo entry Build now may not build, whose recipe is none of the
        # report's.
        self.write("pkgbuilds/watched/PKGBUILD", "pkgname=watched\npkgver=1\n_build=b1\n_hash=h1\ndepends=(a)\n")
        self.write("pkgbuilds/watched/.omarchy/package.json", '{"upstream": {"watch": {"regex": "https://example.invalid", '
                   '"variables": {"_build": "{build}", "_hash": "{hash}"}}}}\n')
        self.write("pkgbuilds/nobuild/PKGBUILD", "pkgname=nobuild\ndepends=(a)\n")
        self.commit(10, "base")
        self.bump()
        with open(os.path.join(self.plugin, "apps.json"), "w") as f:
            json.dump([{"pkg": "app", "source": "repo", "build": True},
                       {"pkg": "pinned", "source": "repo", "build": True},
                       {"pkg": "hooked", "source": "repo", "build": True},
                       {"pkg": "watched", "source": "repo", "build": True},
                       {"pkg": "nobuild", "source": "repo"},
                       {"pkg": "mise:x", "source": "mise", "tool": "x"}], f)

    # --- the report --------------------------------------------------------------

    def test_stopped(self):
        """TERM while omarchy-pkgs is cloned: its work directory goes, as
        bash's EXIT trap took it, and the clone with it."""
        self.build()
        self.bump()
        stub, tmp, mark = (os.path.join(self.dir, n) for n in ("bin", "tmp", "cloning"))
        os.makedirs(stub)
        os.makedirs(tmp)
        with open(os.path.join(stub, "git"), "w") as f:
            f.write(f'#!/bin/bash\nif [[ $1 == clone ]]; then echo $$ >"{mark}"; exec sleep 60; fi\n'
                    f'exec {shutil.which("git")} "$@"\n')
        os.chmod(os.path.join(stub, "git"), 0o755)
        rc, left = stop_midway([self.script, "--repo", f"file://{self.up}", "--plugin-dir", self.plugin],
                               lambda: os.path.exists(mark), cwd=self.dir,
                               env={"PATH": f"{stub}:{os.environ['PATH']}", "TMPDIR": tmp})
        self.same("pin-watch: TERM ends it as a shell has it", 143, rc)
        self.same("pin-watch: TERM leaves no work directory", [], os.listdir(tmp))
        self.same("pin-watch: and no clone running", [], left)

    def test_pin_watch(self):
        self.build()
        self.hook_writes({"hooked": ("_commit",)})
        with open(self.script) as f:
            self.check("pin-watch: the test's copy has its own hook_writes",
                       "HOOK_WRITES = {'hooked': ('_commit',)}" in f.read().split("\n"))
        r = self.watch()
        self.same("pin-watch: master at the pin is no news", (0, ""), (r.rc, r.out))
        self.routine_sync()
        self.hooks_and_watches()
        self.code_build_now_runs()
        self.fences_and_failures()
        self.candidate_and_to()

    def routine_sync(self):
        # A routine sync, as omarchy-pkgs' bot makes it (the hooked recipe's
        # _commit too), plus changes to code and a recipe Update never runs.
        self.sed("pkgbuilds/app/PKGBUILD", (r"^pkgver=1.0", "pkgver=1.1"), ("aaaa", "dddd"), ("bbbb", "eeee"),
                 ("cccc", "ffff"))
        self.sed("pkgbuilds/hooked/PKGBUILD", (r"^pkgver=1$", "pkgver=2"), (r"^_commit=aaaa", "_commit=bbbb"))
        self.write("bin/auto-release", "echo release v2\n")
        self.write("helpers/ci.sh", "publish() { echo v2; }\n")
        self.write("pkgbuilds/other/PKGBUILD", "pkgname=other\ndepends=(x)\n")
        self.sed("pkgbuilds/watched/PKGBUILD", (r"^pkgver=1$", "pkgver=2"), (r"^_build=b1", "_build=b2"),
                 (r"^_hash=h1", "_hash=h2"))
        self.write("pkgbuilds/nobuild/PKGBUILD", "pkgname=nobuild\ndepends=(b)\n")
        self.commit(8, "chore: sync upstream releases")
        r = self.watch()
        self.same("pin-watch: a routine sync, a hook's or a watch's own rewrite, a recipe Build now may not build and "
                  "code nothing Build now runs names are no news", (0, ""), (r.rc, r.out))

        self.sed("pkgbuilds/app/PKGBUILD", (r"^depends=\('glibc'\)", "depends=('glibc' 'gtk3')"))
        self.commit(6, "app: needs gtk3")
        r = self.watch()
        self.same("pin-watch: a recipe change beyond the sync is news", 3, r.rc)
        self.check("pin-watch: the report names the recipe and shows the change",
                   has_line(r.out, r"^\+depends=\('glibc' 'gtk3'\)"), r.out)
        self.refuse("pin-watch: the report leaves out the routine lines", has_line(r.out, r"^\+pkgver=1.1"), r.out)
        self.refuse("pin-watch: and the code Update never runs", "auto-release" in r.out, r.out)
        self.check("pin-watch: and names what a hook or a watch rewrites",
                   "what the recipe's own hook or upstream watch rewrites (`_commit` of hooked, `_build` `_hash` of "
                   "watched)" in r.out, r.out)
        self.refuse("pin-watch: the recipe of an entry Build now may not build is left out", "nobuild" in r.out, r.out)
        self.check("pin-watch: and the helpers left out", "that nothing Build now runs names, omarchy-pkgs' own build "
                   "and publish tooling: `helpers/ci.sh`." in r.out, r.out)
        self.refuse("pin-watch: without their diff", has_line(r.out, r"^\+publish"), r.out)
        self.check("pin-watch: the report suggests a commit at least 3 days old",
                   f'"commit": "{self.head()}"' in r.out, r.out)

    def hooks_and_watches(self):
        # The hooked recipe beyond its hook's rewrite: news, shown without the
        # line the hook writes. A HOOK_WRITES entry the pinned hook does not
        # write (it names no "_build=") changes nothing.
        self.sed("pkgbuilds/hooked/PKGBUILD", (r"^_commit=bbbb", "_commit=cccc"), ("/x.deb", "/y.deb"))
        self.commit(5, "hooked: another file")
        self.hook_writes({"hooked": ("_commit", "_build")})
        r = self.watch()
        self.same("pin-watch: a hooked recipe changed beyond its hook's rewrite is news", 3, r.rc)
        self.check("pin-watch: the change is shown",
                   '+source=("https://example.invalid/$_commit/y.deb")' in r.out.split("\n"), r.out)
        self.refuse("pin-watch: the line the hook writes is not", has_line(r.out, r"^[-+]_commit="), r.out)
        # Without the entry the hook's rewrite is news, line and all.
        self.hook_writes({})
        r = self.watch()
        self.check("pin-watch: without a hook_writes entry the line shows", has_line(r.out, r"^\+_commit=cccc"), r.out)
        self.refuse("pin-watch: and no hook is named as rewriting it", "own hook rewrites" in r.out, r.out)
        self.hook_writes({"hooked": ("_commit",)})

        # The watched recipe beyond its watch's rewrite: news, shown without
        # the lines the watch writes. A variable master's watch names but the
        # pin's does not is news, line and all.
        self.sed("pkgbuilds/watched/PKGBUILD", (r"^_build=b2", "_build=b3"), (r"^depends=\(a\)", "depends=(a c)"))
        self.commit(5, "watched: needs c")
        r = self.watch()
        self.same("pin-watch: a watched recipe changed beyond its watch's rewrite is news", 3, r.rc)
        self.check("pin-watch: the change is shown", has_line(r.out, r"^\+depends=\(a c\)"), r.out)
        self.refuse("pin-watch: the variable the watch writes is not", has_line(r.out, r"^[-+]_build="), r.out)
        self.write("pkgbuilds/watched/PKGBUILD", "_extra=e1\n", mode="a")
        self.write("pkgbuilds/watched/.omarchy/package.json", '{"upstream": {"watch": {"regex": "https://example.invalid", '
                   '"variables": {"_build": "{build}", "_hash": "{hash}", "_extra": "{x}"}}}}\n')
        self.commit(5, "watched: a new variable")
        r = self.watch()
        self.check("pin-watch: a variable only master's watch names shows", has_line(r.out, r"^\+_extra=e1"), r.out)
        self.git("reset", "-q", "--hard", "HEAD~2")
        self.sed("pkgbuilds/watched/PKGBUILD", (r"^_build=b2", "_build=b3"))
        self.commit(5, "chore: sync upstream releases")
        r = self.watch()
        self.refuse("pin-watch: a watch's rewrite alone is no news of its recipe",
                    "watched" in section(r.out, r"### Recipes of the shipped apps"), r.out)

    def news_of(self, path, text):
        """A change of path to text: news, and the file's diff in the report."""
        self.write(path, text + "\n")
        self.commit(4, f"change {path}")
        r = self.watch()
        self.same(f"pin-watch: a change to {path} is news", 3, r.rc)
        self.check(f"pin-watch: a change to {path} is shown under Code Build now runs",
                   f"diff --git a/{path} b/{path}" in section(r.out, r"^### Code Build now runs", r"^### "), r.out)
        self.refuse(f"pin-watch: {path} is not among the helpers left out",
                    "that nothing Build now runs names" in r.out, r.out)

    def code_build_now_runs(self):
        # Code Build now runs: what sync-upstream names, through the files
        # named (a.sh, then watch.py, then the util.py it imports), and what
        # a hook names.
        self.bump()
        self.news_of("helpers/util.py", "X = 2")
        self.bump()
        self.news_of("helpers/hook.sh", "hookhelp() { echo 2; }")
        self.bump()
        # A helper master's sync-upstream starts to source is news, though
        # the pinned one names nothing of it.
        self.write("helpers/new.sh", "newhelp() { :; }\n")
        self.write("bin/sync-upstream", 'source "$BUILD_ROOT/helpers/new.sh"\n', mode="a")
        self.commit(4, "sync-upstream: new helper")
        r = self.watch()
        self.check("pin-watch: a helper master's sync-upstream starts to source is shown",
                   "diff --git a/helpers/new.sh b/helpers/new.sh" in r.out, r.out)
        self.same("pin-watch: a helper master's sync-upstream starts to source is news", 3, r.rc)
        self.bump()

        # A bin/ file sync-upstream runs is Update code; one only a comment
        # names, however it names it, is not.
        self.write("bin/sync-lib", "echo lib\n")
        self.write("bin/notes", "echo notes\n")
        self.write("bin/sync-upstream", '"$BUILD_ROOT/bin/sync-lib"\n# "$BUILD_ROOT/bin/notes" writes the notes\n',
                   mode="a")
        self.commit(4, "sync-upstream runs bin/sync-lib")
        self.bump()
        self.news_of("bin/sync-lib", "echo lib v2")
        self.bump()
        self.write("bin/notes", "echo notes v2\n")
        self.commit(4, "notes v2")
        r = self.watch()
        self.same("pin-watch: a bin/ file only a comment names is no news", (0, ""), (r.rc, r.out))
        self.bump()

        # A Python package helpers/ holds, imported by a helper Build now
        # runs: all of its files count.
        self.write("helpers/providers/__init__.py", "")
        self.write("helpers/providers/github.py", "URL = 1\n")
        self.write("helpers/watch.py", "import util\nfrom providers import github\n")
        self.commit(4, "watch.py: providers package")
        self.bump()
        self.news_of("helpers/providers/github.py", "URL = 2")
        self.bump()

        # A helper name computed in code makes every file in helpers/ count,
        # and the report says which file computes one.
        self.write("helpers/a.sh", 'helper() { python3 "${BASH_SOURCE[0]%/*}/watch.py"; '
                   'for p in x; do source "${BASH_SOURCE[0]%/*}/prov-$p.sh"; done; }\n')
        self.commit(4, "a.sh: providers by name")
        self.bump()
        self.write("helpers/ci.sh", "publish() { echo v3; }\n")
        self.commit(4, "ci.sh v3")
        r = self.watch()
        self.same("pin-watch: with a computed helper name, a change to any helper is news", 3, r.rc)
        self.check("pin-watch: the report names the file that computes one", "Every file in `helpers/` counts, as "
                   "`helpers/a.sh` finds files by a name computed in code." in r.out, r.out)
        self.write("helpers/a.sh", 'helper() { python3 "${BASH_SOURCE[0]%/*}/watch.py"; }\n')
        self.commit(4, "a.sh: back to named helpers")
        self.bump()

        # hook_names counts a name only while the pinned hook assigns it in
        # code: a hook that reads _commit (current_commit=, a comment) no
        # longer writes it, so its changes are news again; master's hook
        # writing it does not count.
        self.write("pkgbuilds/hooked/.omarchy/upstream.sh", 'source "$BUILD_ROOT/helpers/hook.sh"\n'
                   "current_commit=$(grep _commit PKGBUILD)\n# sed rewrote _commit= here\n")
        self.commit(4, "hooked: the hook only reads _commit")
        self.bump()
        self.write("pkgbuilds/hooked/.omarchy/upstream.sh",
                   'source "$BUILD_ROOT/helpers/hook.sh"\nsed -i "s/^_commit=.*/_commit=$c/" PKGBUILD\n')
        self.sed("pkgbuilds/hooked/PKGBUILD", (r"^_commit=cccc", "_commit=dddd"))
        self.commit(4, "hooked: _commit by hand, and a hook that writes it again")
        r = self.watch()
        self.same("pin-watch: a _commit change the pinned hook does not write is news", 3, r.rc)
        self.check("pin-watch: and is shown", has_line(r.out, r"^\+_commit=dddd"), r.out)
        self.refuse("pin-watch: and no hook is named as rewriting it", "own hook rewrites" in r.out, r.out)
        self.bump()
        self.sed("pkgbuilds/hooked/PKGBUILD", (r"^_commit=dddd", "_commit=eeee"))
        self.commit(4, "hooked: a routine _commit")
        r = self.watch()
        self.same("pin-watch: once the pinned hook writes _commit again, its change is no news", (0, ""), (r.rc, r.out))
        self.bump()

    def fences_and_failures(self):
        # A recipe file with a Markdown code block of its own. As a context
        # line of the diff (" ```"), three backticks would close a
        # three-backtick block, and what follows would be the issue's own
        # Markdown, an @mention among it. So the block's fence is one backtick
        # longer than the longest run in the diff.
        self.write("pkgbuilds/app/app.install", "post_install() {\n  cat <<EOM\n```\nrun it\n```\nEOM\n}\n")
        self.commit(4, "app: an install note")
        self.bump()
        self.sed("pkgbuilds/app/app.install", (r"^run it$", "@someone run it"))
        self.commit(4, "app: the note names someone")
        r = self.watch()
        block, on = [], False
        for line in r.out.split("\n"):
            if line == "````diff":
                on = True
            elif line == "````":
                on = False
            elif on:
                block.append(line)
        self.same("pin-watch: a diff with a line of three backticks is news as any other", 3, r.rc)
        self.check("pin-watch: its block has a four-backtick fence, and that line stays inside it", " ```" in block, r.out)
        self.check("pin-watch: and so does the line after it", "+@someone run it" in block, r.out)
        self.refuse("pin-watch: no three-backtick fence opens a block of that report", "```diff" in r.out.split("\n"),
                    r.out)
        self.bump()

        # A blob the blob-less clone cannot fetch is an error, never a file
        # that is not there (a change that would then go unseen).
        self.write("helpers/a.sh", 'helper() { python3 "${BASH_SOURCE[0]%/*}/watch.py"; echo unreadable; }\n')
        self.commit(4, "a.sh: unreadable")
        r = self.watch(env={"GIT_NO_LAZY_FETCH": "1"})
        self.same("pin-watch: a blob it cannot fetch is an error", 1, r.rc)
        self.check("pin-watch: and says which", has_line(r.out, r"^pin-watch: cannot read "), r.out)
        self.bump()

        self.write("helpers/a.sh", 'helper() { python3 "${BASH_SOURCE[0]%/*}/watch.py"; echo changed; }\n')
        self.write("pkgbuilds/pinned/.omarchy/package.json", '{"upstream": {"github": "o/pinned"}}\n')
        self.commit(1, "helpers and a watch for pinned")
        r = self.watch()
        self.check("pin-watch: a change to a helper sync-upstream sources is news",
                   has_line(r.out, r"^### Code Build now runs"), r.out)
        self.check("pin-watch: the report lists what Build now runs", "name there or on master: `bin/sync-lib`, "
                   "`helpers/a.sh`, `helpers/hook.sh`, `helpers/new.sh`, `helpers/providers/__init__.py`, "
                   "`helpers/providers/github.py`, `helpers/util.py`, `helpers/watch.py`." in r.out, r.out)
        self.refuse("pin-watch: the suggestion skips a commit younger than 3 days",
                    f'"commit": "{self.head()}"' in r.out, r.out)

        self.bump()
        r = self.watch()
        self.same("pin-watch: after a bump to master, no news", (0, ""), (r.rc, r.out))
        self.pins("1" * 40, ref=None)
        self.same("pin-watch: a pin that is not on master is an error", 1, self.watch().rc)

    # --- --candidate and --to: the pin repair's halves ----------------------------

    def candidate_and_to(self):
        first = self.git("rev-list", "--max-parents=0", "HEAD")
        old = self.git("log", "-1", "--format=%H", "--grep=^a.sh: unreadable$")
        old_ct = int(self.git("show", "-s", "--format=%ct", old))
        self.pins(first)
        r = self.watch("--candidate")
        self.same("pin-watch --candidate: the newest commit at least 3 days old, past the pin", (0, old),
                  (r.rc, r.out.split(" ")[0]))
        self.same("pin-watch --candidate: with its committer date in UTC, as pins.json holds it",
                  datetime.datetime.fromtimestamp(old_ct, datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  r.out.split(" ", 1)[-1])
        r = self.watch("--candidate", "--age", "0")
        self.same("pin-watch --candidate --age 0: the tip", self.head(), r.out.split(" ")[0])
        self.bump()
        r = self.watch("--candidate")
        self.same("pin-watch --candidate: none when nothing past the pin is old enough", (0, ""), (r.rc, r.out))

        self.pins(first)
        r = self.watch("--to", old)
        self.same("pin-watch --to: the changes up to that commit are news", 3, r.rc)
        ahead = self.git("rev-list", "--count", f"{first}..{old}")
        self.check("pin-watch --to: the report compares the pin with it",
                   f"`{old[:7]}` ({self.git('show', '-s', '--format=%cs', old)}), on master, is {ahead} commits ahead"
                   in r.out, r.out)
        self.check("pin-watch --to: names the commit the code list was read at",
                   f"hooks name there or at `{old[:7]}`:" in r.out, r.out)
        self.refuse("pin-watch --to: what changed after it is not there", "echo changed" in r.out, r.out)
        self.refuse("pin-watch --to: nor the advice on bumping", "### Bumping the pin" in r.out, r.out)
        r = self.watch()
        self.refuse("pin-watch: the report no longer speaks of an issue", "issue" in r.out.lower(), r.out)
        self.check("pin-watch: the suggested date is UTC, as pins.json holds it",
                   re.search(r'`"date": "[0-9-]{10}T[0-9:]{8}Z"`', r.out), r.out)
        r = self.watch("--to", first)
        self.same("pin-watch --to the pin itself: no news", (0, ""), (r.rc, r.out))
        self.bump()
        r = self.watch("--to", old)
        self.same("pin-watch --to a commit before the pin is an error", 1, r.rc)
        self.check("pin-watch --to: and says so", "is not past the pin" in r.out, r.out)
        self.same("pin-watch --to a commit it cannot fetch is an error", 1, self.watch("--to", "2" * 40).rc)
        self.same("pin-watch --to takes only a 40-hex commit", 2, self.watch("--to", "HEAD").rc)
        self.same("pin-watch: --to and --candidate together are a usage error", 2,
                  self.watch("--to", old, "--candidate").rc)
