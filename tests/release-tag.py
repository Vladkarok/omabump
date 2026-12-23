#!/usr/bin/env -S python3 -I
"""CI's check of a pushed release tag (the release job of
.github/workflows/ci.yml): its signature, name, commit and manifest, as an
installed Omabump checks them.

    python3 -I tests/release-tag.py <tag>

runs in a checkout of the tag with the whole history and every tag, and
exits 1 with the reason when the tag does not pass. The check itself is
the one Update runs, lib/omabump/release_tag.py. What is CI's own is whose
keys count: those of the last release before the tag that passed it too,
found by walking the releases forward from v0.8.2, the first with a
signers file, which is checked against its own. A tag that fails on the
way is passed over, so the keys it brings are never trusted, and so is
one no release is named as. One that could not be checked ends the run."""

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

from omabump import release_tag  # noqa: E402
from omabump.release_tag import CannotCheck, NotVerified, trusted_signers, verify  # noqa: E402
from omabump.text import version_ok  # noqa: E402

FIRST_SIGNED = "v0.8.2"


def git(*args):
    """CI's own plumbing, with the checkout's credentials; what decides
    trust runs through release_tag alone."""
    return subprocess.run(["git", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True,
                          errors="surrogateescape", check=True, timeout=120).stdout.strip()


def release_name(tag):
    """Whether tag is named as a release's."""
    return tag.startswith("v") and version_ok(tag[1:])


def release(repo, tag, signers, scratch):
    """The commit of the release tag, checked against signers."""
    return verify(repo, f"refs/tags/{tag}", tag.removeprefix("v"), signers, scratch)


def signers_before(repo, tag, scratch):
    """The last release before tag that passed, and the signers it pins;
    (None, None) when there is none."""
    last = signers = None
    for t in git("tag", "--list", "v*", "--sort=version:refname").split("\n"):
        if t == tag:
            break
        if not release_name(t) or (last is None and t != FIRST_SIGNED):
            continue
        try:
            by = trusted_signers(repo, git("rev-parse", f"refs/tags/{t}^{{}}")) if last is None else signers
            signers = trusted_signers(repo, release(repo, t, by, scratch))
            last = t
        except CannotCheck:
            # It may be the release that drops a key.
            raise
        except NotVerified as e:
            print(f"passed over {t}: {e}", file=sys.stderr)
    return last, signers


def check(repo, tag, scratch):
    if not release_name(tag):
        raise NotVerified(f"{tag!r} is not a release tag")
    # The tag object itself: checkout may leave only its commit under the
    # tag's name.
    git("fetch", "-q", "--force", "--no-tags", "origin", f"+refs/tags/{tag}:refs/tags/{tag}")
    head = git("rev-parse", "--verify", "HEAD")
    # The next release is checked against these, so they must be readable
    # now, with a key that can sign it, whoever signed this one.
    own = trusted_signers(repo, head)
    last, signers = signers_before(repo, tag, scratch)
    if last is None:
        if tag != FIRST_SIGNED:
            raise NotVerified(f"no release before {tag} has {release_tag.SIGNERS}")
        last, signers = tag, own
    try:
        commit = release(repo, tag, signers, scratch)
    except NotVerified as e:
        raise NotVerified(f"{e} (checked against {last}'s {release_tag.SIGNERS})") from None
    if commit != head:
        raise NotVerified(f"{tag} is not the commit checked out")
    print(f"{tag} is commit {commit}, signed by a key in {last}'s {release_tag.SIGNERS}")


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: release-tag.py <tag>")
    with tempfile.TemporaryDirectory() as scratch:
        try:
            check(os.getcwd(), sys.argv[1], scratch)
        except (NotVerified, subprocess.SubprocessError) as e:
            sys.exit(str(e))


if __name__ == "__main__":
    main()
