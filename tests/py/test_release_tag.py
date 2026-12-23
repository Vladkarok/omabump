"""The check of a release tag: release_tag (trusted_signers and verify),
which Update and CI share, and CI's walk of the releases before the tag,
tests/release-tag.py, run as CI runs it in a clone of a local repository.
The tags are signed with keys made here. test_own_row.Plan has the same
check through Update."""

import contextlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from omabump import env as envmod, procs, release_tag
from unit_helpers import ROOT, Scratch, git_env, quiet_stderr, read, ssh_key, tgit, write

SIGNERS = "keys/release-signers"
SCRIPT = os.path.join(ROOT, "tests", "release-tag.py")


@unittest.skipIf(any(shutil.which(t) is None for t in ("git", "ssh-keygen")), "needs git and ssh-keygen")
class Releases(Scratch):
    """A repository whose release tags are signed with the keys "old" and
    "new"."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        keys = tempfile.TemporaryDirectory()
        cls.addClassCleanup(keys.cleanup)
        cls.keys = {k: os.path.join(keys.name, k) for k in ("old", "new")}
        cls.pub = {k: ssh_key(path) for k, path in cls.keys.items()}

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, git_env(self.dir), clear=True)
        p.start()
        self.addCleanup(p.stop)
        self.work = self.path("work")
        tgit("init", "-q", self.work)

    def pins(self, *keys):
        return "".join(f'k namespaces="git" {self.pub[k]}\n' for k in keys)

    def release(self, version, key="old", pins=("old",), at="HEAD", **files):
        """A commit at version whose signers file pins those keys (None: no
        such file), and its tag signed with key. files (path: text, bytes,
        JSON value, None for no file, a 1-tuple for a link) go over both."""
        manifest = {"id": envmod.PLUGIN_ID, "version": version}
        signers = None if pins is None else self.pins(*pins)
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
        self.tag(f"v{version}", key, at)
        return self.commit()

    def tag(self, tag, key, at="HEAD"):
        sign = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={self.keys[key]}"] if key else []
        tgit("-C", self.work, *sign, "tag", "-f", "-s" if key else "-a", "-m", tag, tag, at)

    def commit(self, rev="HEAD"):
        return tgit("-C", self.work, "rev-parse", f"{rev}^{{commit}}")

    def trust(self, repo, *keys):
        """The repository's own git config trusting those keys."""
        tgit("-C", repo, "config", "gpg.ssh.allowedSignersFile", self.put("mine", self.pins(*keys)))
        tgit("-C", repo, "config", "gpg.minTrustLevel", "undefined")


class Verify(Releases):
    """release_tag.verify of v0.8.3 against the keys v0.8.2 pins."""

    def setUp(self):
        super().setUp()
        self.first = self.release("0.8.2")
        self.scratch = self.path("scratch")

    def verify(self, version="0.8.3"):
        signers = release_tag.trusted_signers(self.work, self.first)
        with quiet_stderr():
            return release_tag.verify(self.work, f"refs/tags/v{version}", version, signers, self.scratch)

    def refused(self, why, version="0.8.3"):
        with self.assertRaises(release_tag.NotVerified) as got:
            self.verify(version)
        self.assertEqual(str(got.exception), why)
        self.assertEqual(os.listdir(self.scratch), [], "the signers' copy is gone")

    def test_the_commit_the_tag_names(self):
        commit = self.release("0.8.3")
        self.release("0.8.4")
        self.assertEqual(self.verify(), commit)
        self.assertEqual(os.listdir(self.scratch), [])
        self.assertEqual(os.stat(self.scratch).st_mode & 0o777, 0o700)

    def test_no_signature_by_a_trusted_key(self):
        why = f"the tag v0.8.3 is not signed by a release key in {SIGNERS}"
        # Its own signers file lists the key: that does not count.
        self.release("0.8.3", key="new", pins=("old", "new"))
        self.refused(why)
        with self.subTest("a git config that trusts the key"):
            self.trust(self.work, "new")
            tgit("-C", self.work, "verify-tag", "v0.8.3")
            self.refused(why)
        with self.subTest("unsigned"):
            self.tag("v0.8.3", None)
            self.refused(why)
        with self.subTest("lightweight"):
            tgit("-C", self.work, "tag", "-f", "v0.8.3", "HEAD")
            self.refused(why)

    def test_a_signature_that_is_not_one_for_git(self):
        why = f"the tag v0.8.3 is not signed by a release key in {SIGNERS}"
        self.release("0.8.3")
        good = tgit("-C", self.work, "cat-file", "tag", "v0.8.3") + "\n"
        text = good[:good.index("-----BEGIN SSH")]
        message = self.put("message", text)
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-n", "file", "-f", self.keys["old"], message], check=True,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        armor = good[len(text):].split("\n")
        for name, body in (("changed since", good.replace("tag v0.8.3\n", "tag v0.8.4\n", 1)),
                           ("another namespace", text + read(message + ".sig")),
                           ("cut short", text + "\n".join(armor[:2]) + "\n"),
                           ("another's armor", text + "\n".join([armor[0], "A" * 70, *armor[2:]])),
                           ("PGP", text + "-----BEGIN PGP SIGNATURE-----\n\nabcd\n-----END PGP SIGNATURE-----\n")):
            with self.subTest(name):
                oid = tgit("-C", self.work, "hash-object", "-w", "-t", "tag", self.put("object", body))
                tgit("-C", self.work, "update-ref", "refs/tags/v0.8.3", oid)
                self.refused(why)

    def test_what_the_tag_names(self):
        for at in ("v0.8.2", "HEAD^{tree}"):
            with self.subTest(at):
                self.tag("v0.8.3", "old", at)
                self.refused("the tag v0.8.3 does not name a commit")
        with self.subTest("an older release's tag under the new name"):
            tgit("-C", self.work, "update-ref", "refs/tags/v0.8.3", "refs/tags/v0.8.2")
            self.refused("the tag fetched as v0.8.3 was signed as v0.8.2")

    def test_no_such_tag(self):
        os.mkdir(self.scratch)
        with self.assertRaises(release_tag.CannotCheck) as got:
            self.verify("0.8.3")
        self.assertEqual(str(got.exception), "cannot verify the release: could not read the fetched tag v0.8.3")
        self.assertEqual(os.listdir(self.scratch), [], "the signers' copy is gone")

    def test_the_manifest(self):
        good = {"id": envmod.PLUGIN_ID, "version": "0.8.3"}
        text = '{"id": "%s", "version": "0.8.3", "x": %%s}' % envmod.PLUGIN_ID
        for name, doc in (("id", dict(good, id="io.github.evil.omabump")), ("version", dict(good, version="0.8.2")),
                          ("number", dict(good, version=0.8)), ("list", [envmod.PLUGIN_ID, "0.8.3"]),
                          ("not JSON", "{"), ("two documents", 2 * json.dumps(good)), ("NaN", text % "NaN"),
                          ("Infinity", text % "Infinity"), ("-Infinity", text % "-Infinity"),
                          ("not UTF-8", (text % '"?"').encode().replace(b"?", b"\xff")), ("empty", ""),
                          ("over 64 KiB", dict(good, x="x" * 65536)), ("link", ("other.json",)), ("none", None)):
            with self.subTest(name):
                commit = self.release("0.8.3", **{"manifest.json": doc, "other.json": good})
                self.refused(f"manifest.json in the tag v0.8.3 ({commit[:12]}) is not {envmod.PLUGIN_ID} 0.8.3")

    def test_a_replace_ref_does_not_stand_in_for_the_commit(self):
        bad = self.release("0.8.3", **{"manifest.json": {"id": "io.github.evil.omabump", "version": "0.8.3"}})
        good = self.release("0.8.3")
        self.tag("v0.8.3", "old", bad)
        tgit("-C", self.work, "replace", bad, good)
        self.assertIn(envmod.PLUGIN_ID, tgit("-C", self.work, "show", f"{bad}:manifest.json"))
        self.refused(f"manifest.json in the tag v0.8.3 ({bad[:12]}) is not {envmod.PLUGIN_ID} 0.8.3")

    def test_a_scratch_directory_that_takes_no_file(self):
        self.release("0.8.3")
        self.put("scratch", "a file")
        with self.assertRaisesRegex(release_tag.CannotCheck, "^cannot verify the release: "):
            self.verify()

    def test_a_git_that_does_not_end_is_no_answer(self):
        self.release("0.8.3")
        real = release_tag.repo_git
        for sub in ("ls-tree", "cat-file", "rev-parse", "verify-tag"):
            def git(repo, *args, sub=sub, **kw):
                return procs.Result(124, b"", b"", timed_out=True) if sub in args else real(repo, *args, **kw)
            with self.subTest(sub), mock.patch.object(release_tag, "repo_git", git), \
                    self.assertRaises(release_tag.CannotCheck) as got:
                self.verify()
            self.assertEqual(str(got.exception), "cannot verify the release: git took too long")

    def cannot(self, why, git=release_tag.repo_git):
        with mock.patch.object(release_tag, "repo_git", git), self.assertRaises(release_tag.CannotCheck) as got:
            self.verify()
        self.assertRegex(str(got.exception), f"^cannot verify the release: {why}")

    def test_an_ssh_keygen_that_gives_no_verdict_is_no_answer(self):
        # git exits 1 for each, as for a tag no release key signed.
        self.release("0.8.3", key="new")
        real, why = release_tag.repo_git, "git verify-tag failed on the tag v0.8.3 without saying"
        for name, script in (("silent", "exit 1"), ("killed", "kill -KILL $$"), ("not there", None),
                             ("no signers read", """echo 'Unable to open allowed keys file "x": Input/output error'
                                                    echo 'No principal matched.'; exit 255""")):
            program = self.path("none") if script is None else self.program("keygen", script + "\n")

            def git(repo, *args, program=program, **kw):
                return real(repo, *(a.replace("/usr/bin/ssh-keygen", program) for a in args), **kw)
            with self.subTest(name):
                self.cannot(why, git)

    def test_a_git_that_fails_is_no_answer(self):
        self.release("0.8.3")
        real = release_tag.repo_git
        for sub in ("ls-tree", "cat-file", "rev-parse", "verify-tag"):
            for rc in (128, 137):
                def git(repo, *args, sub=sub, rc=rc, **kw):
                    return procs.Result(rc, b"", b"") if sub in args else real(repo, *args, **kw)
                with self.subTest(sub, rc=rc):
                    self.cannot(rf"git {sub} failed \(exit {rc}\)", git)
        with self.subTest("a short read"):
            def short(repo, *args, **kw):
                r = real(repo, *args, **kw)
                return procs.Result(0, r.out[:-1], b"") if "blob" in args else r
            self.cannot(f"git cannot read {SIGNERS} in ", short)
        with self.subTest("the object is gone"):
            oid = tgit("-C", self.work, "rev-parse", "v0.8.3:manifest.json")
            os.unlink(os.path.join(self.work, ".git", "objects", oid[:2], oid[2:]))
            self.cannot("git cannot read manifest.json in ")

    def test_trusted_signers_needs_a_key_that_can_sign_a_release(self):
        kind, key = self.pub["old"].split()
        line = f'k namespaces="git" {kind} {key}\n'
        for name, text, ok in (
                ("the shipped file", read(os.path.join(ROOT, SIGNERS)), True),
                ("a comment after the key", f"# who\n\n{line.rstrip()} someone\n", True),
                ("beside one that is none", f"k {kind}\n{line}", True),
                ("comments and blank lines", f"# {line}\n\n", False),
                ("another namespace", line.replace('"git"', '"file"'), False),
                ("no namespace", f"k {kind} {key}\n", False),
                ("no principal", line[2:], False),
                ("a certificate authority", line.replace('"git"', '"git",cert-authority'), False),
                ("a key cut short", f'k namespaces="git" {kind} {key[:-8]}\n', False),
                ("no base64", f'k namespaces="git" {kind} AAA\n', False),
                ("a key of another type", line.replace("ssh-ed25519 ", "sk-ssh-ed25519@openssh.com "), False)):
            with self.subTest(name):
                commit = self.release("0.8.3", **{SIGNERS: text})
                if ok:
                    self.assertEqual(release_tag.trusted_signers(self.work, commit), text.encode())
                    continue
                with self.assertRaises(release_tag.NotVerified) as got:
                    release_tag.trusted_signers(self.work, commit)
                self.assertNotIsInstance(got.exception, release_tag.CannotCheck)
                self.assertEqual(str(got.exception), f"commit {commit[:12]} names no key that can sign a release in "
                                                     f'{SIGNERS} (<name> namespaces="git" ssh-ed25519 <key>)')

    def test_trusted_signers(self):
        self.assertEqual(release_tag.trusted_signers(self.work, self.first), self.pins("old").encode())
        for name, text in (("none", None), ("link", ("../elsewhere",)), ("empty", ""),
                           ("over 64 KiB", self.pins("old") + "#" * 65536)):
            with self.subTest(name):
                commit = self.release("0.8.3", **{SIGNERS: text, "elsewhere": self.pins("old")})
                with self.assertRaises(release_tag.NotVerified) as got:
                    release_tag.trusted_signers(self.work, commit)
                self.assertEqual(str(got.exception),
                                 f"commit {commit[:12]} has no regular file {SIGNERS} of at most 64 KiB")


class Chain(Releases):
    """tests/release-tag.py: whose keys a pushed tag is checked against."""

    def check(self, tag, at=None, trusts=()):
        """The script's exit, output and last line on stderr for the tag,
        as after a checkout that left the tag's commit under its name (at:
        another commit checked out)."""
        clone = tempfile.mkdtemp(dir=self.dir)
        tgit("clone", "-q", self.work, clone)
        tgit("-C", clone, "checkout", "-q", "--detach", at or f"{tag}^{{commit}}")
        tgit("-C", clone, "tag", "-f", tag, "HEAD")
        if trusts:
            self.trust(clone, *trusts)
        r = subprocess.run([sys.executable, "-I", SCRIPT, tag], cwd=clone, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60, env=dict(os.environ, TMPDIR=self.dir))
        return r.returncode, r.stdout, r.stderr.rstrip("\n").split("\n")[-1]

    def passes(self, tag, by):
        rc, out, err = self.check(tag)
        self.assertEqual((rc, out), (0, f"{tag} is commit {self.commit(tag)}, signed by a key in {by}'s {SIGNERS}\n"), err)

    def fails(self, tag, why, by=None, **kw):
        self.assertEqual(self.check(tag, **kw), (1, "", why + (f" (checked against {by}'s {SIGNERS})" if by else "")))

    def not_signed(self, tag, by, **kw):
        self.fails(tag, f"the tag {tag} is not signed by a release key in {SIGNERS}", by, **kw)

    def test_ci_runs_it(self):
        self.assertIn('run: python3 -I tests/release-tag.py "$GITHUB_REF_NAME"\n',
                      read(os.path.join(ROOT, ".github", "workflows", "ci.yml")))

    def test_the_first_signed_release_is_checked_against_its_own_signers(self):
        self.release("0.8.1", key=None, pins=None)
        self.release("0.8.2")
        self.passes("v0.8.2", by="v0.8.2")
        for key in ("new", None):
            self.tag("v0.8.2", key)
            self.not_signed("v0.8.2", by="v0.8.2")

    def test_no_other_release_is_checked_against_its_own(self):
        self.release("0.8.1", key=None, pins=None)
        self.release("0.8.3")
        self.fails("v0.8.3", f"no release before v0.8.3 has {SIGNERS}")

    def test_a_tag_sorted_before_the_first_signed_release_starts_no_chain(self):
        # Each is signed by the key its own signers file lists.
        self.release("0.8.1", key="new", pins=("new",))
        self.release("0.8.2")
        self.release("0.8.3", key="new", pins=("new",))
        self.not_signed("v0.8.3", by="v0.8.2")
        tgit("-C", self.work, "tag", "-d", "v0.8.2")
        self.fails("v0.8.3", f"no release before v0.8.3 has {SIGNERS}")

    def test_a_first_signed_release_that_fails_starts_no_chain(self):
        self.release("0.8.2", key="new")
        self.release("0.8.3")
        self.fails("v0.8.3", f"no release before v0.8.3 has {SIGNERS}")

    def test_a_later_release_is_checked_against_the_one_before_it(self):
        self.release("0.8.2")
        self.release("0.8.3")
        self.passes("v0.8.3", by="v0.8.2")
        # A new key may not bring itself; signed by the old one it may come.
        self.release("0.8.4", key="new", pins=("old", "new"))
        self.not_signed("v0.8.4", by="v0.8.3")
        self.not_signed("v0.8.4", by="v0.8.3", trusts=("new",))
        self.tag("v0.8.4", "old")
        self.passes("v0.8.4", by="v0.8.3")
        # The old key may sign the release that drops it, and none after.
        self.release("0.8.10", pins=("new",))
        self.passes("v0.8.10", by="v0.8.4")
        self.release("0.8.11", pins=("new",))
        self.not_signed("v0.8.11", by="v0.8.10")
        # A run again, with later releases there, checks as the first did.
        self.passes("v0.8.10", by="v0.8.4")

    def test_a_rejected_release_on_the_way_authorizes_no_key(self):
        # Each v0.8.3 pins the new key, and fails its own check.
        evil = {"id": "io.github.evil.omabump", "version": "0.8.3"}
        for name, key, files in (("wrong key", "new", {}), ("unsigned", None, {}),
                                 ("manifest", "old", {"manifest.json": evil})):
            with self.subTest(name):
                self.release("0.8.2")
                self.release("0.8.3", key=key, pins=("old", "new"), **files)
                self.assertEqual(self.check("v0.8.3")[0], 1)
                self.release("0.8.4", key="new", pins=("new",))
                self.not_signed("v0.8.4", by="v0.8.2")

    def test_a_release_on_the_way_that_could_not_be_checked_ends_the_run(self):
        # Passed over, v0.8.3 would leave the old key it drops trusted.
        self.release("0.8.2")
        self.release("0.8.3", pins=("new",))
        self.release("0.8.4", key="old", pins=("new",))
        script = runpy.run_path(SCRIPT)
        real = release_tag.repo_git
        oid = tgit("-C", self.work, "rev-parse", "refs/tags/v0.8.3")

        def git(repo, *args, **kw):
            if "verify-tag" in args and args[-1] == oid:
                return procs.Result(124, b"", b"", timed_out=True)
            return real(repo, *args, **kw)
        with mock.patch.object(release_tag, "repo_git", git), quiet_stderr(), contextlib.chdir(self.work), \
                self.assertRaises(release_tag.CannotCheck):
            script["signers_before"](self.work, "v0.8.4", self.path("scratch"))

    def test_a_release_on_the_way_git_cannot_read_ends_the_run(self):
        self.release("0.8.2")
        self.release("0.8.3", pins=("new",))
        oid = tgit("-C", self.work, "rev-parse", f"v0.8.3:{SIGNERS}")
        self.release("0.8.4", key="old", pins=("new",), other="x")
        os.unlink(os.path.join(self.work, ".git", "objects", oid[:2], oid[2:]))
        with quiet_stderr(), contextlib.chdir(self.work), self.assertRaises(release_tag.CannotCheck):
            runpy.run_path(SCRIPT)["signers_before"](self.work, "v0.8.4", self.path("scratch"))

    def test_a_tag_on_the_way_that_is_no_release_authorizes_no_key(self):
        self.release("0.8.2")
        self.release("0.8.3-beta", pins=("new",))
        self.release("0.8.4", key="new", pins=("new",))
        self.not_signed("v0.8.4", by="v0.8.2")

    def test_a_tag_that_is_gone_from_the_origin(self):
        self.release("0.8.2")
        clone = self.path("clone")
        tgit("clone", "-q", self.work, clone)
        tgit("-C", self.work, "tag", "-d", "v0.8.2")
        r = subprocess.run([sys.executable, "-I", SCRIPT, "v0.8.2"], cwd=clone, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertNotIn("Traceback", r.stderr)

    def test_its_own_signers_file_must_be_one_the_next_can_be_checked_against(self):
        self.release("0.8.2")
        for name, text in (("link", ("../elsewhere",)), ("over 64 KiB", self.pins("old") + "#" * 65536), ("none", None)):
            with self.subTest(name):
                commit = self.release("0.8.3", **{SIGNERS: text})
                self.fails("v0.8.3", f"commit {commit[:12]} has no regular file {SIGNERS} of at most 64 KiB")
        commit = self.release("0.8.3", **{SIGNERS: "# none yet\n"})
        self.fails("v0.8.3", f"commit {commit[:12]} names no key that can sign a release in {SIGNERS} "
                             '(<name> namespaces="git" ssh-ed25519 <key>)')
        self.release("0.8.4", key="new")
        self.not_signed("v0.8.4", by="v0.8.2")

    def test_the_check_is_updates_own(self):
        self.release("0.8.2")
        commit = self.release("0.8.3", **{"manifest.json": {"id": envmod.PLUGIN_ID, "version": "0.8.2"}})
        self.fails("v0.8.3", f"manifest.json in the tag v0.8.3 ({commit[:12]}) is not {envmod.PLUGIN_ID} 0.8.3", by="v0.8.2")
        self.tag("v0.8.3", "old", "v0.8.2")
        self.fails("v0.8.3", "the tag v0.8.3 does not name a commit", by="v0.8.2")
        tgit("-C", self.work, "update-ref", "refs/tags/v0.8.3", "refs/tags/v0.8.2")
        self.fails("v0.8.3", "the tag fetched as v0.8.3 was signed as v0.8.2", by="v0.8.2")

    def test_the_commit_checked_out_is_the_tags(self):
        self.release("0.8.2")
        self.release("0.8.3")
        self.fails("v0.8.3", "v0.8.3 is not the commit checked out", at="v0.8.2^{commit}")

    def test_a_release_on_the_way_deleted_before_resolve_ends_the_run(self):
        self.release("0.8.2")
        self.release("0.8.3", pins=("new",))
        self.release("0.8.4", key="old", pins=("new",))
        script = runpy.run_path(SCRIPT)
        real = release_tag.repo_git

        def git(repo, *args, **kw):
            if "rev-parse" in args and args[-1] == "refs/tags/v0.8.3":
                tgit("-C", self.work, "tag", "-d", "v0.8.3")
            return real(repo, *args, **kw)
        with mock.patch.object(release_tag, "repo_git", git), quiet_stderr(), contextlib.chdir(self.work), \
                self.assertRaises(release_tag.CannotCheck):
            script["signers_before"](self.work, "v0.8.4", self.path("scratch"))

    def test_security_key_application_rejects_empty_or_nul(self):
        import base64
        kt = b"sk-ssh-ed25519@openssh.com"
        def s(b):
            return len(b).to_bytes(4) + b
        for app, ok in ((b"ssh:", True), (b"", False), (b"ssh:\x00extra", False)):
            blob = base64.b64encode(s(kt) + s(b"\x01" * 32) + s(app))
            line = b'release namespaces="git" ' + kt + b" " + blob
            self.assertEqual(release_tag._usable_signer(line), ok, app)

    def test_a_tag_that_is_no_release(self):
        self.release("0.8.2")
        self.tag("v0.8-3", "old")
        self.fails("v0.8-3", "'v0.8-3' is not a release tag")


if __name__ == "__main__":
    unittest.main()
