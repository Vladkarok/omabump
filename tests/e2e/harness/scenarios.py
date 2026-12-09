"""The scenarios of `lab run`, in the order it runs them.

Every scenario starts from `world reset`: grok-cli 1.0.0-1 installed from
the lab repo, the repo at 1.0.0-1, the feed at 1.0.0, buildAhead off, the
pin at the fake omarchy-pkgs master, no status.json and no cache.
"""

import functools

from . import vm
from .suite import PKG
from .vm import LAB

SCENARIOS = {}  # name -> (about, steps)


def scenario(name, about):
    def add(steps):
        SCENARIOS[name] = (about, steps)
        return steps
    return add


@scenario("repo-update", "the repo has a newer signed package; Update installs it")
def repo_update(s):
    s.setup("publish", "1.1.0-1")
    s.setup("feed", "1.1.0")
    s.check()
    s.expect_rc(0)
    s.expect_row(installed="1.0.0-1", repoVersion="1.1.0-1", vendorVersion="1.1.0", latest="1.1.0",
                 updateAvailable=True, installable=True, ahead=False, error="")
    s.log_mark()
    s.update()
    s.expect_rc(0)
    s.expect_out("sha256 matches.")
    s.expect_out("Signature: good, by Omabump Lab trusted <trusted@lab.invalid>")
    s.expect_out("Installed grok-cli 1.1.0-1.")
    s.expect_installed("1.1.0-1")
    s.expect_packager("repo")
    s.expect_log("upgraded grok-cli (1.0.0-1 -> 1.1.0-1)")
    s.expect_eq(vm.read("grok"), "grok (omabump lab) 1.1.0", "grok runs the new version")
    s.row_read()
    s.expect_row(installed="1.1.0-1", updateAvailable=False, installable=False, error="")
    s.expect_none(".cache/omabump/packages", "-name 'grok-cli*'")
    s.expect_staging_empty()


def repo_refusal(s, how, refusal):
    """The repo's package signed or broken as `world publish` does it for how;
    Update refuses with refusal."""
    s.setup("publish", "1.1.0-1", how)
    s.setup("feed", "1.1.0")
    s.check()
    s.expect_rc(0)
    s.expect_row(repoVersion="1.1.0-1", installable=True)
    s.log_mark()
    s.update()
    s.expect_rc(1)
    s.expect_out(refusal)
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_staging_empty()
    s.expect_none(".cache/omabump/packages", "-name '*.part'")
    if how != "nosig":
        s.expect_none(".cache/omabump/packages", "-name 'grok-cli*'")


for _name, _how, _what, _refusal in (
    ("repo-tampered", "tamper", "bytes other than the database's sha256", "sha256 of the download is"),
    ("repo-badsig", "badsig", "a trusted key's signature of another file", "did not verify (gpg exited"),
    ("repo-nosig", "nosig", "no .sig on the server",
     "could not download https://pkgs.omarchy.org/edge/x86_64/grok-cli-1.1.0-1-x86_64.pkg.tar.zst.sig"),
    ("repo-untrusted-key", "untrusted", "a good signature by a key in pacman's keyring that it does not trust",
     "the signature is good, but its key is not one pacman's keyring trusts"),
    ("repo-unknown-key", "stranger", "a good signature by a key pacman's keyring lacks", "did not verify (gpg exited"),
    ("repo-armored-sig", "armored", "an armored signature by the trusted key", "the signature is armored"),
):
    scenario(_name, f"the repo's package has {_what}; Update refuses and installs nothing")(
        functools.partial(repo_refusal, how=_how, refusal=_refusal))


@scenario("ahead-build-off", "the vendor is ahead of the repo, buildAhead off; Build now refuses")
def ahead_build_off(s):
    s.setup("feed", "1.2.0")
    s.check()
    s.expect_rc(0)
    s.expect_row(ahead=True, updateAvailable=True, installable=False, held=True, latest="1.2.0",
                 versionFrom="feed", repoVersion="1.0.0-1", error="")
    s.expect_row_has("note", "Not in Omarchy's repo yet")
    s.expect_none(".cache/omabump/omarchy-pkgs")
    s.expect_eq(vm.read(f"grep -c omarchy-pkgs.git {LAB}/access.log"), "0", "no omarchy-pkgs fetch with buildAhead off")
    s.log_mark()
    s.build()
    s.expect_rc(1)
    s.expect_out("Build now is off.")
    s.update()
    s.expect_rc(1)
    s.expect_out("Omarchy's repo has 1.0.0-1, not the 1.2.0 the vendor's feed shows; Update cannot install it yet.")
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_none(".cache/omabump/omarchy-pkgs")


@scenario("build-now", "the vendor is ahead, buildAhead on; Build now builds and installs it")
def build_now(s):
    s.setup("feed", "1.2.0")
    s.setup("build-ahead", "true")
    s.check()
    s.expect_rc(0)
    s.expect_row(ahead=True, buildable=True, buildNote="", latest="1.2.0", installable=False, error="")
    main_sha = vm.read(f"cat {LAB}/state/main.sha")
    s.expect_eq(s.status_at("omarchyPkgs", "commit"), main_sha, "status.json names the user-pinned commit")
    s.log_mark()
    s.build()
    s.expect_rc(0)
    s.expect_out(f"omarchy-pkgs pinned at {main_sha}, checked out detached")
    s.expect_out("Recipe builds grok-cli 1.2.0-1")
    s.expect_out("The package is not signed by Omarchy.")
    s.expect_installed("1.2.0-1")
    s.expect_packager("local")
    s.expect_log("upgraded grok-cli (1.0.0-1 -> 1.2.0-1)")
    s.expect_eq(vm.read("grok"), "grok (omabump lab) 1.2.0", "grok runs the built version")
    s.row_read()
    s.expect_row(installed="1.2.0-1", updateAvailable=False, ahead=False, buildable=False, error="")
    s.expect_clone_clean("main")
    s.expect_build_leftovers_none()
    s.expect_none(".cache/omabump/packages", "-name 'grok-cli*'")
    s.check()
    s.expect_rc(0)
    s.expect_row(installed="1.2.0-1", updateAvailable=False, installable=False, ahead=False, latest="1.2.0")


def lagging(s, repo, reach, refusal):
    """The pin on the lagging recipe, whose hook reaches only reach, with the
    repo at repo; Build now refuses with refusal."""
    s.setup("pin", "lagging")
    s.setup("lagging", reach)
    if repo != "1.0.0-1":
        s.setup("publish", repo)
    s.setup("feed", "1.2.0")
    s.setup("build-ahead", "true")
    s.check()
    s.expect_rc(0)
    s.expect_row(ahead=True, buildable=True, repoVersion=repo)
    s.log_mark()
    s.build()
    s.expect_rc(1)
    s.expect_out(f"Recipe builds grok-cli {reach}-1")
    s.expect_out(refusal)
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_clone_clean("lagging")
    s.expect_build_leftovers_none()


for _name, _repo, _reach, _refusal in (
    ("recipe-lags-repo", "1.1.0-1", "1.1.0",
     "omarchy-pkgs' recipe reaches 1.1.0-1, and Omarchy's repo has 1.1.0-1 already; use Update instead"),
    ("recipe-lags-installed", "1.0.0-1", "1.0.0",
     "omarchy-pkgs' recipe reaches 1.0.0-1, not the 1.2.0 the vendor's feed shows; Build now cannot install it yet."),
):
    scenario(_name, f"the vendor is at 1.2.0, the recipe's hook reaches only {_reach}; Build now refuses")(
        functools.partial(lagging, repo=_repo, reach=_reach, refusal=_refusal))


@scenario("feed-broken", "the vendor feed is unreachable or garbage")
def feed_broken(s):
    # With the repo answering, a failed feed is no failure (repo_derive): the
    # row reads from the repo and must not invent an update. So error= is
    # asserted: that design, not "the row carries an error".
    s.setup("feed-status", "503")
    s.check()
    s.expect_rc(0)
    s.expect_row(updateAvailable=False, ahead=False, latest="1.0.0-1", versionFrom="repo", vendorVersion="", error="")
    for garbage in ("<html>moved</html>", "1.2.0 rm -rf"):
        s.setup("feed-raw", garbage)
        s.check()
        s.expect_rc(0)
        s.expect_row(updateAvailable=False, ahead=False, vendorVersion="", error="")
    # A release seen before stays, marked stale, when the feed then breaks.
    s.setup("feed", "1.2.0")
    s.check()
    s.expect_row(ahead=True, vendorVersion="1.2.0", stale=False)
    s.setup("feed-status", "503")
    s.check()
    s.expect_rc(0)
    s.expect_row(ahead=True, vendorVersion="1.2.0", latest="1.2.0", stale=True)
    # Feed and repo both down: the row carries the error, claims nothing.
    s.setup("reset")
    s.setup("feed-status", "503")
    s.setup("repo-status", "503")
    s.check()
    s.expect_rc(0)
    s.expect_row_has("error", "could not fetch Omarchy's repo database")
    s.expect_row_has("error", "could not fetch https://x.ai/cli/stable")
    s.expect_row(updateAvailable=False, installable=False, ahead=False, latest="")


@scenario("repo-catches-up", "after Build now, the repo publishes the same version, then a pkgrel")
def repo_catches_up(s):
    s.setup("feed", "1.2.0")
    s.setup("build-ahead", "true")
    s.check()
    s.build()
    s.expect_rc(0)
    s.expect_installed("1.2.0-1")
    s.setup("publish", "1.2.0-1")
    s.check()
    s.expect_rc(0)
    s.expect_row(installed="1.2.0-1", repoVersion="1.2.0-1", vendorVersion="1.2.0", updateAvailable=False,
                 installable=False, ahead=False, held=False, error="")
    s.log_mark()
    s.update()
    s.expect_rc(0)
    s.expect_out("Grok CLI 1.2.0-1 is already installed; nothing to do.")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_packager("local")
    s.build()
    s.expect_rc(0)
    s.expect_out("Grok CLI 1.2.0-1 is already installed; nothing to do.")
    s.expect_installed("1.2.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    # A rebuild in the repo (pkgrel 2) is an update: the signed build replaces
    # the local one.
    s.setup("publish", "1.2.0-2")
    s.check()
    s.expect_rc(0)
    s.expect_row(repoVersion="1.2.0-2", updateAvailable=True, installable=True, ahead=False)
    s.update()
    s.expect_rc(0)
    s.expect_installed("1.2.0-2")
    s.expect_packager("repo")
    s.expect_log("upgraded grok-cli (1.2.0-1 -> 1.2.0-2)")
    s.check()
    s.expect_row(installed="1.2.0-2", updateAvailable=False, installable=False)


@scenario("repo-outage", "the repo database is unreachable")
def repo_outage(s):
    s.setup("publish", "1.1.0-1")
    s.setup("feed", "1.1.0")
    s.check()
    s.expect_row(repoVersion="1.1.0-1", installable=True, ahead=False)
    s.setup("repo-status", "503")
    s.check()
    s.expect_rc(0)
    s.expect_row_has("error", "could not fetch Omarchy's repo database")
    s.expect_row(installable=False)
    # The repo had 1.1.0-1 signed; not being able to read it is not "the repo
    # has no package": the row is not ahead, and shows the release with the
    # repo's error.
    s.ok(s.field("ahead") == "false", "an unreadable repo does not make the row ahead "
         f"(got ahead={s.field('ahead')}, buildable={s.field('buildable')})")
    s.expect_row(buildable=False, updateAvailable=True, repoFailed=True, latest="1.1.0")
    s.log_mark()
    s.update()
    s.expect_rc(1)
    s.expect_out("could not fetch Omarchy's repo database from https://pkgs.omarchy.org/edge/x86_64")
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    # With buildAhead on, Build now during the outage: the repo may have the
    # release signed (it had 1.1.0-1 at the last check that could read it),
    # so the row is not buildable and Build now refuses, building nothing.
    s.setup("build-ahead", "true")
    s.check()
    s.expect_row(ahead=False, buildable=False)
    s.build()
    s.ok(s.rc != 0, f"Build now does not build a release the repo had signed at the last good check (exit {s.rc})")
    s.expect_out("so Omabump cannot tell whether Omarchy's repo already has Grok CLI 1.1.0, signed")
    installed = s.installed()
    s.ok(installed == "1.0.0-1", f"no unsigned local build replaces the repo's signed release (installed: {installed})")
    s.expect_no_transaction()
    s.expect_pacman_not_run()


@scenario("answer-no", "the user answers no at pacman's prompt, then retries")
def answer_no(s):
    s.setup("publish", "1.1.0-1")
    s.setup("feed", "1.1.0")
    s.check()
    s.log_mark()
    s.plug(f"yes n | bin/omabump-install {PKG}")
    s.expect_rc(1)
    s.expect_out("pacman did not install grok-cli 1.1.0-1 (you answered no, or it failed above)")
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_staging_empty()
    s.expect_eq(vm.read("ls ~/.cache/omabump/packages | grep -c '^grok-cli-1.1.0-1'"), "2",
                "the verified package and its signature stay for a retry")
    s.update()
    s.expect_rc(0)
    s.expect_out("Using the download from an earlier run")
    s.expect_installed("1.1.0-1")
    s.expect_none(".cache/omabump/packages", "-name 'grok-cli*'")


@scenario("prepare", "--prepare stops before installing, on Update and on Build now")
def prepare(s):
    s.setup("publish", "1.1.0-1")
    s.setup("feed", "1.1.0")
    s.check()
    s.log_mark()
    s.plug(f"bin/omabump-install --prepare {PKG}")
    s.expect_rc(0)
    s.expect_out("Prepared: stopping before the download.")
    s.expect_none(".cache/omabump/packages", "-name 'grok-cli*'")
    s.setup("reset")
    s.setup("feed", "1.2.0")
    s.setup("build-ahead", "true")
    s.check()
    s.plug(f"bin/omabump-install --prepare --build {PKG}")
    s.expect_rc(0)
    s.expect_out("Recipe builds grok-cli 1.2.0-1")
    s.expect_out("Prepared: stopping before makepkg builds.")
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_clone_clean("main")
    s.expect_build_leftovers_none()


@scenario("pin-unreachable", "the pinned omarchy-pkgs commit does not exist upstream")
def pin_unreachable(s):
    s.setup("pin", "bogus")
    s.setup("feed", "1.2.0")
    s.setup("build-ahead", "true")
    s.check()
    s.expect_rc(0)
    s.expect_row(ahead=True, buildable=False, buildNoteFrom="recipe")
    s.expect_row_has("buildNote", "Could not fetch omarchy-pkgs: pinned omarchy-pkgs commit 0123456789ab is unreachable")
    s.log_mark()
    s.build()
    s.expect_rc(1)
    s.expect_out("could not fetch omarchy-pkgs")
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_build_leftovers_none()


@scenario("outside-update",
          "something else installs the repo's update (omarchy update); the panel follows without a check")
def outside_update(s):
    s.setup("publish", "1.1.0-1")
    s.setup("feed", "1.1.0")
    s.check()
    s.expect_row(updateAvailable=True, installable=True)
    s.setup("install", "1.1.0-1")
    s.plug("bin/omabump-check --local")
    s.expect_rc(0)
    s.row_read()
    s.expect_row(installed="1.1.0-1", updateAvailable=False, installable=False)
    s.log_mark()
    s.update()
    s.expect_rc(0)
    s.expect_out("Grok CLI 1.1.0-1 is already installed; nothing to do.")
    s.expect_no_transaction()
    s.expect_pacman_not_run()


@scenario("staging-unsafe", "/var/cache/omabump can be written by every account; Update refuses before it "
          "stages, and installs once it is gone")
def staging_unsafe(s):
    s.setup("publish", "1.1.0-1")
    s.setup("feed", "1.1.0")
    s.setup("staging", "0777")
    s.check()
    s.log_mark()
    s.update()
    s.expect_rc(1)
    s.expect_out("/var/cache/omabump, where packages are staged for pacman, can be written by accounts other than "
                 "root (mode 777); nothing was staged. Remove it with: sudo rm -rf -- /var/cache/omabump")
    s.expect_installed("1.0.0-1")
    s.expect_no_transaction()
    s.expect_pacman_not_run()
    s.expect_none("/var/cache/omabump")
    s.setup("staging", "absent")
    s.update()
    s.expect_rc(0)
    s.expect_out("Staged copy checked: /var/cache/omabump/run.")
    s.expect_installed("1.1.0-1")
    s.expect_packager("repo")
    s.expect_staging_empty()
