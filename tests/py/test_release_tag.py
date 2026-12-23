"""CI's check of a release tag: the script of the release job's "The tag is
signed by a release key" step, read from .github/workflows/ci.yml and run
in a clone of a local repository whose tags are signed with keys made
here."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from omabump import env as envmod
from unit_helpers import ROOT, Scratch, git_env, read, ssh_key, tgit, write

STEP = "      - name: The tag is signed by a release key\n        run: |\n"
SIGNERS = "keys/release-signers"


def script():
    """The step's script, its lines less the YAML's indentation."""
    text = read(os.path.join(ROOT, ".github", "workflows", "ci.yml")).split(STEP)[1]
    return re.match(r"(?:(?: {10}.*)?\n)+", text).group(0).replace("\n" + " " * 10, "\n")[10:]


@unittest.skipIf(any(shutil.which(t) is None for t in ("git", "ssh-keygen", "jq")), "needs git, ssh-keygen and jq")
class ReleaseTag(Scratch):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        keys = tempfile.TemporaryDirectory()
        cls.addClassCleanup(keys.cleanup)
        cls.keys = {k: os.path.join(keys.name, k) for k in ("old", "new")}
        cls.pub = {k: ssh_key(path) for k, path in cls.keys.items()}
        cls.script = script()

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, git_env(self.dir), clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.work = self.path("work")
        tgit("init", "-q", self.work)

    def release(self, version, key="old", pins=("old",), at="HEAD", tag=None, **files):
        """A commit at version whose signers file pins those keys (None: no
        such file), and its tag signed with key."""
        manifest = {"id": envmod.PLUGIN_ID, "version": version}
        signers = None if pins is None else "".join(f'k namespaces="git" {self.pub[k]}\n' for k in pins)
        for path, text in {"manifest.json": manifest, SIGNERS: signers, **files}.items():
            path = os.path.join(self.work, path)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if os.path.lexists(path):
                os.unlink(path)
            if isinstance(text, tuple):
                os.symlink(text[0], path)
            elif text is not None:
                write(path, text)
        tgit("-C", self.work, "add", "-A")
        tgit("-C", self.work, "commit", "-q", "--allow-empty", "-m", version)
        self.tag(tag or f"v{version}", key, at)

    def tag(self, tag, key, at="HEAD"):
        sign = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={self.keys[key]}"] if key else []
        tgit("-C", self.work, *sign, "tag", "-f", "-s" if key else "-a", "-m", tag, tag, at)

    def check(self, tag):
        """The step's exit and output for the tag, as after a checkout that
        left the tag's commit under its name."""
        clone = tempfile.mkdtemp(dir=self.dir)
        tgit("clone", "-q", self.work, clone)
        tgit("-C", clone, "checkout", "-q", "--detach", f"{tag}^{{commit}}")
        tgit("-C", clone, "tag", "-f", tag, "HEAD")
        r = subprocess.run(["bash", "-e", "-c", self.script], cwd=clone, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=60, env=dict(os.environ, GITHUB_REF_NAME=tag, TMPDIR=self.dir))
        return r.returncode, r.stdout

    def passes(self, tag):
        self.assertEqual(self.check(tag), (0, ""))

    def fails(self, tag, why):
        self.assertEqual(self.check(tag), (1, why + "\n"))

    def test_the_first_signed_release_is_checked_against_its_own_signers(self):
        self.release("0.8.1", key=None, pins=None)
        self.release("0.8.2")
        self.passes("v0.8.2")
        self.tag("v0.8.2", "new")
        self.fails("v0.8.2", "v0.8.2 is not signed by a key in v0.8.2's keys/release-signers")
        self.tag("v0.8.2", None)
        self.fails("v0.8.2", "v0.8.2 is not signed by a key in v0.8.2's keys/release-signers")

    def test_no_other_release_is_checked_against_its_own(self):
        self.release("0.8.1", key=None, pins=None)
        self.release("0.8.3")
        self.fails("v0.8.3", "no release before v0.8.3 has keys/release-signers")

    def test_a_later_release_is_checked_against_the_one_before_it(self):
        self.release("0.8.2")
        self.release("0.8.3")
        self.passes("v0.8.3")
        # A new key may not bring itself; signed by the old one it may come.
        self.release("0.8.4", key="new", pins=("old", "new"))
        self.fails("v0.8.4", "v0.8.4 is not signed by a key in v0.8.3's keys/release-signers")
        self.tag("v0.8.4", "old")
        self.passes("v0.8.4")
        # The old key may sign the release that drops it, and none after.
        self.release("0.8.10", pins=("new",))
        self.passes("v0.8.10")
        self.release("0.8.11", pins=("new",))
        self.fails("v0.8.11", "v0.8.11 is not signed by a key in v0.8.10's keys/release-signers")
        # A run again, with later releases there, checks as the first did.
        self.passes("v0.8.10")

    def test_a_rejected_intermediate_tag_cannot_authorize_a_new_key(self):
        # R2-F3: a valid v0.8.2 followed by a rejected v0.8.3 introducing a
        # new key must not advance trust for v0.8.4.
        self.release("0.8.2")
        self.release("0.8.3", key="new", pins=("new",))
        self.fails("v0.8.3", "v0.8.3 is not signed by a key in v0.8.2's keys/release-signers")
        self.release("0.8.4", key="new", pins=("new",))
        self.fails("v0.8.4", "v0.8.4 is not signed by a key in v0.8.2's keys/release-signers")

    def test_an_intermediate_tag_with_a_bad_manifest_cannot_authorize_a_new_key(self):
        # Signed by the trusted old key, introduces new key, but fails its own
        # manifest check: must not advance trust for v0.8.4.
        self.release("0.8.2")
        self.release("0.8.3", key="old", pins=("old", "new"),
                     **{"manifest.json": {"id": "io.github.evil.omabump", "version": "0.8.3"}})
        self.fails("v0.8.3", f"manifest.json is not {envmod.PLUGIN_ID} 0.8.3")
        self.release("0.8.4", key="new", pins=("new",))
        self.fails("v0.8.4", "v0.8.4 is not signed by a key in v0.8.2's keys/release-signers")

    def test_a_release_before_it_whose_signers_file_is_a_link_is_passed_over(self):
        self.release("0.8.2")
        self.release("0.8.3", **{SIGNERS: ("../elsewhere",)})
        self.fails("v0.8.3", "keys/release-signers is not a regular file of 1 byte to 64 KiB")
        self.release("0.8.4", key="new")
        self.fails("v0.8.4", "v0.8.4 is not signed by a key in v0.8.2's keys/release-signers")

    def test_what_the_tag_names(self):
        self.release("0.8.2")
        self.release("0.8.3", at="v0.8.2")
        self.fails("v0.8.3", "v0.8.3 names a tag, not a commit")
        tgit("-C", self.work, "update-ref", "refs/tags/v0.8.3", "refs/tags/v0.8.2")
        self.fails("v0.8.3", "the tag was signed as v0.8.2, not v0.8.3")

    def test_the_manifest(self):
        self.release("0.8.2")
        good = {"id": envmod.PLUGIN_ID, "version": "0.8.3"}
        for name, doc in (("id", dict(good, id="io.github.evil.omabump")), ("version", dict(good, version="0.8.2")),
                          ("number", dict(good, version=0.8)), ("not JSON", "{"),
                          ("two documents", 2 * json.dumps(good)),
                          ("NaN", '{"id":"io.github.vladkarok.omabump","version":"0.8.3","x":NaN}')):
            with self.subTest(name):
                self.release("0.8.3", **{"manifest.json": doc})
                self.fails("v0.8.3", f"manifest.json is not {envmod.PLUGIN_ID} 0.8.3")
        with self.subTest("invalid utf-8"):
            self.release("0.8.3")
            with open(os.path.join(self.work, "manifest.json"), "wb") as f:
                f.write(b'{"id":"io.github.vladkarok.omabump","version":"0.8.3","x":"\xff"}')
            tgit("-C", self.work, "commit", "-q", "-a", "-m", "bad utf-8")
            self.tag("v0.8.3", "old")
            self.fails("v0.8.3", f"manifest.json is not {envmod.PLUGIN_ID} 0.8.3")
        for name, doc in (("link", ("other.json",)), ("over 64 KiB", dict(good, x="x" * 65536)), ("none", None)):
            with self.subTest(name):
                self.release("0.8.3", **{"manifest.json": doc, "other.json": good})
                self.fails("v0.8.3", "manifest.json is not a regular file of 1 byte to 64 KiB")


if __name__ == "__main__":
    unittest.main()
