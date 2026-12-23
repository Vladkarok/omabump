"""Omabump's own row: its version from manifest.json, its newest release
from GitHub (feeds.Net.latest_tag through a github-release feed), and
its Update (env.self_git_managed, route_self.plan with the release tag's
signature, origin_ok and self_git). test_release_tag.py has the check of
the tag on its own."""

import contextlib
import errno
import io
import json
import os
import shutil
import tempfile
import signal
import subprocess
import sys
import types
import unittest
from unittest import mock

from omabump import apps, env as envmod, feeds, installed, output, pkgs, procs, release_tag, route_self
from unit_helpers import ROOT, Scratch, ServedNet, git_env, quiet_stderr, ssh_key, tgit, write

REPO = "vladkarok/omabump"
WEB = f"https://github.com/{REPO}/releases/latest"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RATE = "https://api.github.com/rate_limit"


def rate(left):
    return '{"resources": {"core": {"limit": 60, "remaining": %s, "used": 0}}}\n200' % left


class Installed(unittest.TestCase):
    def test_the_self_row_reads_manifest_json(self):
        with open(os.path.join(ROOT, "manifest.json")) as f:
            version = json.load(f)["version"]
        i = installed.Installed(types.SimpleNamespace(plugin_dir=ROOT, home="/nonexistent"), {})
        self.assertEqual(i.of(apps.SELF_APP), ("omabump", version))

    def test_a_manifest_without_a_version_is_not_installed(self):
        for text in ('{"name": "x"}', '{"version": "1 0"}', '{"version": 1}', "not json"):
            with tempfile.TemporaryDirectory() as d:
                with open(os.path.join(d, "manifest.json"), "w") as f:
                    f.write(text)
                i = installed.Installed(types.SimpleNamespace(plugin_dir=d, home="/nonexistent"), {})
                self.assertIsNone(i.of(apps.SELF_APP), text)


class GithubRelease(unittest.TestCase):
    """The self row's feed, github-release, on github.com's redirect and,
    when github.com fails, on the API within what it has left."""

    def net(self, web=None, api=None, rate_doc=rate(47), api_left=None):
        served = {}
        for url, v in ((WEB, web), (API, api), (RATE, rate_doc)):
            if v is not None:
                served[url] = v
        return ServedNet(served, api_left=api_left)

    def version(self, net, tag_out=None):
        return feeds.feed_version(apps.SELF_APP, net, tag_out)

    def error(self, net):
        with self.assertRaises(feeds.FeedError) as e:
            self.version(net)
        return str(e.exception)

    def test_the_newest_version_from_the_release_redirect(self):
        net = self.net(f"302 https://github.com/{REPO}/releases/tag/v0.2.0")
        self.assertEqual(self.version(net), "0.2.0")
        self.assertEqual(len(net.calls), 1)

    def test_no_release_and_the_api_is_not_asked(self):
        for web in ("404 ", f"302 https://github.com/{REPO}/releases"):
            net = self.net(web, '{"tag_name": "v0.3.0"}\n200')
            self.assertEqual(self.error(net), f"github.com/{REPO} has no latest release", web)
            self.assertEqual(len(net.calls), 1)

    def test_github_com_failing_the_apis_tag(self):
        for web in ("504 ", "500 ", "403 ", "429 ", None):
            net = self.net(web, '{"tag_name": "v0.3.0"}\n200')
            self.assertEqual(self.version(net), "0.3.0", web)
            # The API's answer is read whatever its status: no -f.
            self.assertEqual(net.calls[-1], f"-sS -H Accept: application/vnd.github+json -w \n%{{http_code}} {API}")

    def test_the_api_reserve(self):
        net = self.net("504 ", '{"tag_name": "v0.3.0"}\n200', rate(feeds.GITHUB_API_RESERVE))
        self.assertEqual(self.version(net), "0.3.0")
        n = feeds.GITHUB_API_RESERVE - 1
        net = self.net("504 ", '{"tag_name": "v0.3.0"}\n200', rate(n))
        self.assertEqual(self.error(net), f"github.com answered 504 for {REPO}'s latest release; api.github.com has "
                                          f"{n} of its 60 calls an hour left here, which Omabump leaves to you")
        self.assertEqual(net.calls[-1].split()[-1], RATE)

    def test_no_count_from_rate_limit_the_api_is_not_asked(self):
        for doc in ('{"resources": {"core": {"limit": 60}}}\n200', '{"resources": {"core": {"limit": 60, '
                    '"remaining": "47"}}}\n200', '{"resources": {"core": {"limit": 60, "remaining": -1}}}\n200',
                    '{"resources": null}\n200', "[]\n200", "not json\n200",
                    '{"resources": {"core": {"limit": 60, "remaining": 47}}}\n403', None):
            net = self.net("504 ", '{"tag_name": "v0.3.0"}\n200', doc)
            self.assertEqual(self.error(net), f"github.com answered 504 for {REPO}'s latest release, and "
                                              "api.github.com did not say how many calls it has left, so Omabump did "
                                              "not ask it", doc)
            self.assertEqual(net.calls[-1].split()[-1], RATE)

    def test_any_other_answer_from_github_com_is_an_error_without_the_api(self):
        for web in (f"301 https://github.com/other/omabump/releases/latest", "200 ", "400 "):
            net = self.net(web, '{"tag_name": "v0.3.0"}\n200')
            code = web.split(" ")[0]
            self.assertEqual(self.error(net), f"github.com answered {code} for {REPO}'s latest release")
            self.assertEqual(len(net.calls), 1)

    def test_both_failing_the_error_names_both_answers(self):
        net = self.net("504 ", '{"message": "API rate limit exceeded"}\n403')
        self.assertEqual(self.error(net),
                         f"github.com answered 504 and api.github.com answered 403 for {REPO}'s latest release")

    def test_the_apis_404_is_no_release(self):
        self.assertEqual(self.error(self.net("504 ", '{"message": "Not Found"}\n404')),
                         f"github.com/{REPO} has no latest release")

    def test_no_tag_from_the_api(self):
        for doc in ('{"name": "v0.3.0"}', '{"tag_name": 3}', '["v0.3.0"]', "not json", ""):
            self.assertEqual(self.error(self.net("504 ", doc + "\n200")),
                             f"github.com answered 504 and api.github.com named no tag for {REPO}'s latest release", doc)

    def test_a_tag_on_two_lines_is_no_version(self):
        self.assertEqual(self.error(self.net("504 ", '{"tag_name": "v0.3.0\\nv0.4.0"}\n200')),
                         "feed returned an odd version '0.3.0 v0.4.0'")

    def test_no_answer_from_the_api_either(self):
        self.assertEqual(self.error(self.net("504 ")), f"github.com answered 504 and api.github.com could not be "
                                                       f"reached (curl exit 22) for {REPO}'s latest release")

    def test_one_check_reads_rate_limit_once_and_counts_each_fallback(self):
        net = self.net("504 ", '{"tag_name": "v0.3.0"}\n200')
        self.assertEqual([self.version(net), self.version(net)], ["0.3.0", "0.3.0"])
        self.assertEqual(len([c for c in net.calls if c.endswith("rate_limit")]), 1)
        self.assertEqual(net._api_left, "45 60")

    def test_with_20_left_one_fallback_then_the_reserve(self):
        net = self.net("504 ", '{"tag_name": "v0.3.0"}\n200', rate(20))
        self.assertEqual(self.version(net), "0.3.0")
        self.assertEqual(self.error(net), f"github.com answered 504 for {REPO}'s latest release; api.github.com has 19 "
                                          "of its 60 calls an hour left here, which Omabump leaves to you")

    def test_no_answer_from_rate_limit_is_kept_too_asked_once(self):
        net = self.net("504 ", '{"tag_name": "v0.3.0"}\n200', None)
        self.error(net)
        self.error(net)
        self.assertEqual(len([c for c in net.calls if c.endswith("rate_limit")]), 1)

    def test_the_version_less_a_v_the_tag_as_it_is(self):
        for tag in ("v0.4.0", "0.4.0"):
            out = []
            self.assertEqual(self.version(self.net(f"302 https://github.com/{REPO}/releases/tag/{tag}"), out), "0.4.0")
            self.assertEqual(out, [tag])


class GitManaged(Scratch):
    """self_git_managed: Omabump's plugin directory is a git clone of its
    own, and the one this code runs from."""

    def env(self, plugin_dir):
        e = envmod.Env(plugin_dir=plugin_dir)
        e.plugins_dir = self.path("plugins")
        return e

    def test_the_forms_of_the_plugin_directory(self):
        os.makedirs(self.path("plugins"))
        d = self.path("plugins", envmod.PLUGIN_ID)
        os.symlink(ROOT, d)
        self.assertFalse(self.env(d).self_git_managed(), "a symlinked checkout is local")
        os.unlink(d)
        os.mkdir(d)
        self.assertFalse(self.env(d).self_git_managed(), "a copy without .git is local")
        os.mkdir(os.path.join(d, ".git"))
        self.assertTrue(self.env(d).self_git_managed(), "a git clone omarchy plugin add made")
        self.assertFalse(self.env(ROOT).self_git_managed(), "only when it is the copy running")


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class Plan(Scratch):
    """route_self.plan and origin_ok on a clone of a local bare repository,
    whose release tags are signed with SSH keys made here: v0.1.0, installed,
    pins "release" and "recovery" in keys/release-signers, and v0.2.0 is one
    commit after it. "foreign" is a key no release pins. Production git
    allows only https; here file:// too, nothing else changes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        keys = tempfile.TemporaryDirectory()
        cls.addClassCleanup(keys.cleanup)
        cls.keys = {k: os.path.join(keys.name, k) for k in ("release", "recovery", "foreign")}
        cls.pub = {k: ssh_key(path) for k, path in cls.keys.items()}

    def signers(self, *keys):
        return "".join(f'omabump-{k} namespaces="git" {self.pub[k]}\n' for k in keys)

    def commit(self, name, version, **files):
        """A commit in the work tree: the file name, manifest.json at
        version, and files (path: text)."""
        manifest = json.dumps({"id": envmod.PLUGIN_ID, "version": version}) + "\n"
        for path, text in {name: name + "\n", "manifest.json": manifest, **files}.items():
            os.makedirs(os.path.dirname(os.path.join(self.work, path)), exist_ok=True)
            write(os.path.join(self.work, path), text)
        tgit("-C", self.work, "add", "-A")
        tgit("-C", self.work, "commit", "-q", "-m", f"feat: {name}")

    def tag(self, tag, at="HEAD", key="release"):
        """An annotated tag, over one of that name, signed with key (None:
        not signed)."""
        sign = ["-c", "gpg.format=ssh", "-c", f"user.signingkey={self.keys[key]}"] if key else []
        tgit("-C", self.work, *sign, "tag", "-f", "-s" if key else "-a", "-m", tag, tag, at)

    def push(self, *refs):
        tgit("-C", self.work, "push", "-q", "-f", "origin", *refs)

    def refused(self, why, version="0.2.0"):
        """plan refuses with why, and the clone has not moved."""
        before = tgit("-C", self.clone, "rev-parse", "HEAD")
        self.errs.clear()
        self.assertIsNone(self.plan(version))
        self.assertIn(why, self.errs[-1])
        self.assertEqual(tgit("-C", self.clone, "rev-parse", "HEAD"), before)
        self.assertEqual(tgit("-C", self.clone, "status", "--porcelain"), "")

    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, git_env(self.dir), clear=True)
        p.start()
        self.addCleanup(p.stop)
        for name, value in (("_GIT_ENV", dict(release_tag._GIT_ENV, GIT_ALLOW_PROTOCOL="https:file")),
                            ("GIT_SAFE", pkgs.GIT_SAFE + ["-c", "protocol.file.allow=always"])):
            q = mock.patch.object(release_tag, name, value)
            q.start()
            self.addCleanup(q.stop)
        bare, work, self.clone = self.path("self.git"), self.path("self-work"), self.path("self-clone")
        tgit("init", "-q", "--bare", bare)
        tgit("clone", "-q", bare, work)
        self.work = work
        self.commit("one", "0.1.0", **{"keys/release-signers": self.signers("release", "recovery")})
        self.tag("v0.1.0")
        self.commit("two", "0.2.0")
        self.tag("v0.2.0")
        self.commit("three", "0.2.0")
        self.push("main", "v0.1.0", "v0.2.0")
        tgit("clone", "-q", bare, self.clone)
        tgit("-C", self.clone, "reset", "-q", "--hard", "v0.1.0^{commit}")
        self.errs = []
        self.cache = self.path("cache", "omabump")
        self.run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir=self.clone, cache_dir=self.cache),
                                         io=types.SimpleNamespace(err=self.errs.append))

    def plan(self, version):
        with quiet_stderr():
            return route_self.plan(self.run, version, route_self.head_commit(self.run))

    def test_the_target_is_the_tagged_commit_and_nothing_moved(self):
        target = self.plan("0.2.0")
        self.assertEqual(target, tgit("-C", self.work, "rev-parse", "v0.2.0^{commit}"))
        self.assertEqual(tgit("-C", self.clone, "log", "--format=%s", f"HEAD..{target}"), "feat: two")
        with open(os.path.join(self.clone, ".git", "FETCH_HEAD")) as f:
            self.assertEqual(len([x for x in f.read().split("\n") if x]), 1, "only the tag was fetched")
        self.assertEqual(tgit("-C", self.clone, "rev-parse", "HEAD"),
                         tgit("-C", self.work, "rev-parse", "v0.1.0^{commit}"))
        self.assertEqual(self.errs, [])
        self.assertEqual(os.listdir(self.cache), [], "the signers' copy is gone")

    def test_the_signers_reach_ssh_keygen_in_a_private_file(self):
        seen, real = [], release_tag.repo_git

        def git(repo, *args, **kw):
            if "verify-tag" in args:
                path = next(a for a in args if a.startswith("gpg.ssh.allowedSignersFile=")).split("=", 1)[1]
                with open(path) as f:
                    seen.append((os.path.dirname(path), os.stat(path).st_mode & 0o777, f.read()))
            return real(repo, *args, **kw)
        with mock.patch.object(release_tag, "repo_git", git):
            self.assertIsNotNone(self.plan("0.2.0"))
        self.assertEqual(seen, [(self.cache, 0o600, self.signers("release", "recovery"))])
        self.assertEqual(os.stat(self.cache).st_mode & 0o777, 0o700)

    def test_a_cache_directory_that_takes_no_file(self):
        self.put("cache", "a file")
        self.refused("cannot verify the release: ")

    def test_a_git_that_does_not_end_is_said_once(self):
        # Before the fetch (the signers) and after it (the tag).
        real = release_tag.repo_git
        for sub in ("ls-tree", "verify-tag"):
            def git(repo, *args, sub=sub, **kw):
                return procs.Result(124, b"", b"", timed_out=True) if sub in args else real(repo, *args, **kw)
            with self.subTest(sub), mock.patch.object(release_tag, "repo_git", git):
                self.refused("cannot verify the release: git took too long")
                self.assertEqual(self.errs[-1], "cannot verify the release: git took too long")

    def test_local_changes_refuse(self):
        with open(os.path.join(self.clone, "one"), "w") as f:
            f.write("dirty\n")
        self.assertIsNone(self.plan("0.2.0"))
        self.assertIn("local changes", self.errs[-1])

    def test_an_untracked_file_refuses_though_git_status_hides_it(self):
        tgit("-C", self.clone, "config", "status.showUntrackedFiles", "no")
        with open(os.path.join(self.clone, "mine"), "w") as f:
            f.write("mine\n")
        self.assertIsNone(self.plan("0.2.0"))
        self.assertIn("local changes", self.errs[-1])

    def test_a_tag_that_does_not_exist(self):
        self.assertIsNone(self.plan("0.9.0"))
        self.assertEqual(self.errs[-1], "could not fetch the tag v0.9.0")

    def test_a_tag_behind_the_installed_commit_is_not_a_fast_forward(self):
        tgit("-C", self.clone, "reset", "-q", "--hard", "main")
        tgit("-C", self.clone, "merge", "-q", "--ff-only", "origin/main")
        self.assertIsNone(self.plan("0.2.0"))
        self.assertIn("not a fast-forward", self.errs[-1])

    NOT_SIGNED = "the tag v0.2.0 is not signed by a release key in keys/release-signers"

    def test_a_tag_signed_by_a_second_pinned_key(self):
        self.tag("v0.2.0", "HEAD~1", key="recovery")
        self.push("v0.2.0")
        self.assertEqual(self.plan("0.2.0"), tgit("-C", self.work, "rev-parse", "HEAD~1"))
        self.assertEqual(self.errs, [])

    def test_an_annotated_tag_with_no_signature(self):
        self.tag("v0.2.0", "HEAD~1", key=None)
        self.push("v0.2.0")
        self.refused(self.NOT_SIGNED)

    def test_a_lightweight_tag(self):
        tgit("-C", self.work, "tag", "-f", "v0.2.0", "HEAD~1")
        self.push("v0.2.0")
        self.refused(self.NOT_SIGNED)

    def test_a_tag_signed_by_a_key_no_release_pins(self):
        self.tag("v0.2.0", "HEAD~1", key="foreign")
        self.push("v0.2.0")
        self.refused(self.NOT_SIGNED)
        # Nor when your own git config trusts that key.
        mine = self.put("mine", self.signers("foreign"))
        tgit("-C", self.clone, "config", "gpg.ssh.allowedSignersFile", mine)
        tgit("-C", self.clone, "config", "gpg.minTrustLevel", "undefined")
        tgit("-C", self.clone, "verify-tag", tgit("-C", self.clone, "rev-parse", "FETCH_HEAD"))
        self.refused(self.NOT_SIGNED)

    def test_a_signed_tag_changed_after_it_was_signed(self):
        raw = tgit("-C", self.work, "cat-file", "tag", "v0.2.0") + "\n"
        old, new = (tgit("-C", self.work, "rev-parse", c) for c in ("v0.2.0^{commit}", "HEAD"))
        self.assertIn(old, raw)
        forged = tgit("-C", self.work, "hash-object", "-t", "tag", "-w", self.put("forged", raw.replace(old, new)))
        self.push(f"{forged}:refs/tags/v0.2.0")
        self.refused(self.NOT_SIGNED)

    def test_an_older_releases_tag_served_under_the_new_name(self):
        self.push("refs/tags/v0.1.0:refs/tags/v0.2.0")
        self.refused("the tag fetched as v0.2.0 was signed as v0.1.0")

    def test_a_signed_tag_that_names_no_commit(self):
        # A tag of a tag, and a tag of a tree, each signed by the release key.
        for at in ("v0.1.0", "HEAD~1^{tree}"):
            with self.subTest(at):
                self.tag("v0.2.0", at)
                self.push("v0.2.0")
                self.refused("the tag v0.2.0 does not name a commit")

    @unittest.skipIf(shutil.which("gpg") is None, "gpg is not installed")
    def test_a_pgp_signature_by_a_key_your_own_keyring_trusts(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        with mock.patch.dict(os.environ, {"GNUPGHOME": home.name}):
            self.addCleanup(subprocess.run, ["gpgconf", "--homedir", home.name, "--kill", "all"],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "",
                            "--quick-generate-key", "t@example.com", "ed25519", "sign", "never"], check=True,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            tgit("-C", self.work, "-c", "gpg.format=openpgp", "tag", "-f", "-s", "-u", "t@example.com", "-m", "v0.2.0",
                 "v0.2.0", "HEAD~1")
            self.push("v0.2.0")
            # git alone takes it.
            tgit("-C", self.work, "-c", "gpg.minTrustLevel=fully", "verify-tag", "v0.2.0")
            self.refused(self.NOT_SIGNED)

    def test_a_release_that_pins_its_own_key(self):
        self.commit("four", "0.3.0", **{"keys/release-signers": self.signers("release", "recovery", "foreign")})
        self.tag("v0.3.0", key="foreign")
        self.push("v0.3.0")
        self.refused("the tag v0.3.0 is not signed by a release key in keys/release-signers", "0.3.0")
        # Signed by a key the installed release pins, it may add one.
        self.tag("v0.3.0")
        self.push("v0.3.0")
        self.assertEqual(self.plan("0.3.0"), tgit("-C", self.work, "rev-parse", "HEAD"))

    def test_a_manifest_that_is_not_this_plugin_at_that_version(self):
        for name, text in (("version", {"id": envmod.PLUGIN_ID, "version": "0.2.0"}),
                           ("id", {"id": "io.github.evil.omabump", "version": "0.3.0"}),
                           ("list", [envmod.PLUGIN_ID, "0.3.0"]), ("not JSON", "{")):
            with self.subTest(name):
                self.commit("four", "0.3.0", **{"manifest.json": text})
                self.tag("v0.3.0")
                self.push("v0.3.0")
                self.refused(f"is not {envmod.PLUGIN_ID} 0.3.0", "0.3.0")
        tgit("-C", self.work, "rm", "-q", "manifest.json")
        tgit("-C", self.work, "commit", "-q", "-m", "no manifest")
        self.tag("v0.3.0")
        self.push("v0.3.0")
        self.refused(f"is not {envmod.PLUGIN_ID} 0.3.0", "0.3.0")

    def test_a_manifest_that_is_no_regular_utf8_json_file(self):
        good = json.dumps({"id": envmod.PLUGIN_ID, "version": "0.3.0"})
        doc = f'{{"id": "{envmod.PLUGIN_ID}", "version": "0.3.0", "x": %s}}'
        for name, data in (("over 64 KiB", doc % ('"' + "x" * 65536 + '"')), ("NaN", doc % "NaN"),
                           ("-Infinity", doc % "-Infinity"), ("not UTF-8", (doc % '"?"').encode().replace(b"?", b"\xff")),
                           ("empty", "")):
            with self.subTest(name):
                self.commit("four", "0.3.0", **{"manifest.json": data})
                self.tag("v0.3.0")
                self.push("v0.3.0")
                self.refused(f"is not {envmod.PLUGIN_ID} 0.3.0", "0.3.0")
        # What the link names is a good manifest, and so is the link's own
        # target string: neither is read.
        for name, to in (("link", "real.json"), ("link that reads as one", good)):
            with self.subTest(name):
                self.commit("four", "0.3.0", **{"real.json": good})
                os.unlink(os.path.join(self.work, "manifest.json"))
                os.symlink(to, os.path.join(self.work, "manifest.json"))
                tgit("-C", self.work, "add", "-A")
                tgit("-C", self.work, "commit", "-q", "-m", "a link")
                self.tag("v0.3.0")
                self.push("v0.3.0")
                self.refused(f"is not {envmod.PLUGIN_ID} 0.3.0", "0.3.0")
                os.unlink(os.path.join(self.work, "manifest.json"))

    def test_a_signers_file_changed_where_git_status_does_not_look(self):
        signers = os.path.join(self.clone, "keys", "release-signers")
        for flag in ("assume-unchanged", "skip-worktree"):
            with self.subTest(flag):
                tgit("-C", self.clone, "update-index", f"--{flag}", "keys/release-signers")
                write(signers, self.signers("foreign"))
                self.assertEqual(tgit("-C", self.clone, "status", "--porcelain"), "")
                self.tag("v0.2.0", "HEAD~1", key="foreign")
                self.push("v0.2.0")
                self.refused(self.NOT_SIGNED)
                # The installed commit's own keys still count.
                self.tag("v0.2.0", "HEAD~1")
                self.push("v0.2.0")
                self.assertIsNotNone(self.plan("0.2.0"))
                tgit("-C", self.clone, "update-index", f"--no-{flag}", "keys/release-signers")
                tgit("-C", self.clone, "checkout", "-q", "--", "keys/release-signers")

    def test_no_signers_file_a_link_in_its_place_or_above_it(self):
        why = " has no regular file keys/release-signers of at most 64 KiB"
        keys = os.path.join(self.clone, "keys")
        signers = os.path.join(keys, "release-signers")

        def commit(message):
            tgit("-C", self.clone, "add", "-A")
            tgit("-C", self.clone, "commit", "-q", "-m", message)
        self.put("elsewhere/release-signers", self.signers("release"))
        write(signers, self.signers("release") + "#" * 65536)
        commit("over 64 KiB")
        self.refused(why)
        self.assertFalse(os.path.exists(os.path.join(self.clone, ".git", "FETCH_HEAD")), "nothing was fetched")
        os.unlink(signers)
        commit("no signers")
        self.refused(why)
        self.assertIn("cannot verify the release: the installed commit ", self.errs[-1])
        os.makedirs(keys, exist_ok=True)
        os.symlink(self.path("elsewhere", "release-signers"), signers)
        commit("a link")
        self.refused(why)
        shutil.rmtree(keys)
        os.symlink(self.path("elsewhere"), keys)
        commit("a link above it")
        self.assertTrue(os.path.isfile(signers))
        self.refused(why)

    def test_no_ssh_keygen(self):
        with mock.patch.object(release_tag.os, "access", return_value=False) as access:
            self.refused("cannot verify the release: /usr/bin/ssh-keygen is missing (install openssh)")
        access.assert_called_with("/usr/bin/ssh-keygen", os.X_OK)

    def test_prepare_and_update_fail_on_a_tag_with_no_signature(self):
        self.tag("v0.2.0", "HEAD~1", key=None)
        self.push("v0.2.0")

        class Died(Exception):
            pass
        for prepare in (True, False):
            with self.subTest(prepare=prepare):
                io_ = mock.Mock(err=self.errs.append, prepare=prepare)
                io_.die.side_effect = Died
                run = types.SimpleNamespace(env=self.run.env, io=io_, app=None, net=None, installed="0.1.0",
                                            now=mock.Mock())
                with mock.patch.object(route_self, "feed_version", return_value="0.2.0"), \
                        mock.patch.object(route_self, "origin_ok", return_value=True), \
                        mock.patch.object(route_self, "ask") as ask, mock.patch.object(route_self, "merge") as merge, \
                        mock.patch.object(route_self.shutil, "which", return_value="/usr/bin/true"), \
                        quiet_stderr(), self.assertRaises(Died):
                    route_self.install(run)
                io_.die.assert_called_once_with("not updating to v0.2.0; nothing changed")
                for never in (io_.prepare_stop, ask, merge):
                    never.assert_not_called()

    def test_another_origin_is_refused_with_what_to_check(self):
        class Refused(Exception):
            pass
        io_ = mock.Mock()
        io_.refuse.side_effect = Refused
        run = types.SimpleNamespace(env=self.run.env, io=io_, app=None, net=None, installed="0.1.0", now=mock.Mock())
        with mock.patch.object(route_self, "feed_version", return_value="0.2.0"), \
                mock.patch.object(route_self.shutil, "which", return_value="/usr/bin/true"), \
                mock.patch.object(route_self, "plan") as plan, self.assertRaises(Refused):
            route_self.install(run)
        io_.refuse.assert_called_once_with(
            "the plugin clone's origin is not https://github.com/vladkarok/omabump; check the clone's remote and git "
            "url.insteadOf settings, then run Update again")
        plan.assert_not_called()

    def test_an_odd_version_never_reaches_git(self):
        with mock.patch.object(release_tag, "repo_git") as git:
            self.assertIsNone(route_self.plan(self.run, "0.2.0:refs/heads/x", "a" * 40))
        git.assert_not_called()
        self.assertEqual(self.errs[-1], "'0.2.0:refs/heads/x' is not a release version")

    def test_origin_ok(self):
        for url in ("https://github.com/vladkarok/omabump", "https://GitHub.com/VladKarok/Omabump.git"):
            tgit("-C", self.clone, "remote", "set-url", "origin", url)
            self.assertTrue(route_self.origin_ok(self.run), url)
        for url in ("https://github.com/evil/omabump", "git@github.com:vladkarok/omabump.git",
                    "https://github.com/vladkarok/omabump.git.evil", self.path("self.git")):
            tgit("-C", self.clone, "remote", "set-url", "origin", url)
            self.assertFalse(route_self.origin_ok(self.run), url)

    def test_an_insteadof_that_redirects_the_canonical_url(self):
        tgit("-C", self.clone, "remote", "set-url", "origin", "https://github.com/vladkarok/omabump")
        tgit("-C", self.clone, "config", "url.https://example.com/.insteadOf", "https://github.com/")
        self.assertFalse(route_self.origin_ok(self.run))

    def test_no_origin(self):
        tgit("-C", self.clone, "remote", "remove", "origin")
        self.assertFalse(route_self.origin_ok(self.run))


class NewReleaseStarts(Scratch):
    """route_self.merge: the release it merged is started once, its checker
    and its installer through their launchers, before the clone is left at
    it. The clone holds this checkout's bin/ and lib/, the release one
    commit more; git and the launchers are the real ones."""

    def setUp(self):
        super().setUp()
        self.clone = self.path("clone")
        tgit("init", "-q", "-b", "main", self.clone)
        for d in ("bin", "lib"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.clone, d), ignore=shutil.ignore_patterns("__pycache__"))
        self.put("clone/.gitignore", "__pycache__/\n")
        self.before = self.commit("the installed release")

    def commit(self, message):
        tgit("-C", self.clone, "add", "-A")
        tgit("-C", self.clone, "commit", "-q", "-m", message)
        return self.head()

    def head(self):
        try:
            return tgit("-C", self.clone, "rev-parse", "--verify", "-q", "HEAD").strip()
        except subprocess.CalledProcessError:
            return ""

    def merge(self, held=None, **files):
        """merge() of a release that changes files (None: removed), its git
        calls through held when given: the error it died with, or None, and
        where the clone ends."""
        for name, text in files.items():
            path = os.path.join(self.clone, name)
            if text is None:
                os.unlink(path)
            else:
                write(path, text)
        target = self.commit("the new release")
        tgit("-C", self.clone, "reset", "-q", "--hard", self.before)

        # As output.Stop is one: merge's own except must not take it.
        class Died(BaseException):
            pass

        def die(msg):
            raise Died(msg)
        run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir=self.clone), io=types.SimpleNamespace(die=die))
        saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        try:
            with mock.patch.object(procs, "fg", return_value=0) as self.validated, \
                    mock.patch.object(route_self, "start_error", wraps=route_self.start_error) as self.started, \
                    mock.patch.object(route_self, "_held_git", held or route_self._held_git), \
                    mock.patch.dict(os.environ, {"HOME": self.dir}):
                route_self.merge(run, self.before, target, True)
            said = None
        except Died as e:
            said = str(e)
        finally:
            for s, h in saved.items():
                signal.signal(s, h)
            procs._armed = False
        return said, "new" if self.head() == target else "old" if self.head() == self.before else "?"

    def test_a_release_that_starts_stays(self):
        self.assertEqual(self.merge(**{"new.txt": "new\n"}), (None, "new"))

    def nothing_ran(self):
        self.validated.assert_not_called()
        self.started.assert_not_called()

    def test_a_branch_whose_merge_options_squash(self):
        tgit("-C", self.clone, "config", "branch.main.mergeOptions", "--squash")
        self.assertEqual(self.merge(**{"new.txt": "new\n"}), (None, "new"))
        self.assertEqual(tgit("-C", self.clone, "status", "--porcelain"), "")

    def test_a_merge_that_left_the_release_staged_only_rolls_back(self):
        # The same options, were --no-squash not given: git merge exits 0,
        # HEAD stays and the index and the work tree are the release's.
        tgit("-C", self.clone, "config", "branch.main.mergeOptions", "--squash")
        real = route_self._held_git
        said, at = self.merge(lambda run, *args: real(run, *(a for a in args if a != "--no-squash")),
                              **{"new.txt": "new\n"})
        self.assertRegex(said, r"^git merge --ff-only [0-9a-f]{40} did not leave the clone at that commit; rolled back to "
                         + self.before[:12])
        self.assertEqual((at, tgit("-C", self.clone, "status", "--porcelain")), ("old", ""))
        self.nothing_ran()

    def test_a_change_beside_the_merged_release_rolls_back(self):
        real = route_self._held_git

        def held(run, *args):
            rc = real(run, *args)
            if args[0] == "merge":
                self.put("clone/new.txt", "changed\n")
            return rc
        said, at = self.merge(held, **{"new.txt": "new\n"})
        self.assertEqual((said, at), ("the merge left local changes in the clone; rolled back to "
                                      f"{self.before[:12]}, the old version is still installed", "old"))
        self.nothing_ran()

    def test_a_clone_moved_to_a_later_commit_before_the_merge_is_left_there(self):
        # A checkout between the last look at the clone and git merge, which
        # then has nothing to do and exits 0: that commit is no release, so
        # nothing of it runs, and a reset would discard someone's checkout.
        real, later, calls = route_self._held_git, [], []

        def held(run, *args):
            calls.append(args[0])
            if args[0] == "merge":
                tgit("-C", self.clone, "reset", "-q", "--hard", args[-1])
                self.put("clone/bin/omabump-check", "#!/bin/bash\ntouch ran\n")
                later.append(self.commit("not a release"))
            return real(run, *args)
        said, at = self.merge(held, **{"new.txt": "new\n"})
        self.assertEqual((calls, at, self.head()), (["merge"], "?", later[0]))
        self.assertIn(f"; the plugin clone moved to {later[0][:12]} meanwhile, so it was not rolled back; see git -C ", said)
        self.nothing_ran()

    def test_an_orphan_branch_checked_out_meanwhile_is_not_rolled_back(self):
        # R2-F1: unborn HEAD (head_commit == "") must never be reset or cleaned.
        real = route_self._held_git

        def held(run, *args):
            rc = real(run, *args)
            if args[0] == "merge":
                tgit("-C", self.clone, "checkout", "-q", "--orphan", "draft")
                tgit("-C", self.clone, "rm", "-rfq", ".")
                self.put("clone/draft.txt", "keep me\n")
            return rc
        said, _ = self.merge(held, **{"new.txt": "new\n"})
        self.assertIn("moved to an unreadable or unborn commit meanwhile, so it was not rolled back", said)
        self.assertTrue(os.path.isfile(os.path.join(self.clone, "draft.txt")))
        self.nothing_ran()

    def test_a_checkout_during_validation_stops_before_running_launchers(self):
        # R2-F2: a concurrent checkout during omarchy-plugin-validate must not
        # run the moved commit's launchers or report success.
        later = []

        def validate_and_move(*_a, **_kw):
            self.put("clone/bin/omabump-check", "#!/bin/bash\ntouch ran\n")
            later.append(self.commit("not a release"))
            return 0
        target_text = {"new.txt": "new\n"}
        for name, text in target_text.items():
            write(os.path.join(self.clone, name), text)
        target = self.commit("the new release")
        tgit("-C", self.clone, "reset", "-q", "--hard", self.before)

        class Died(BaseException):
            pass
        run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir=self.clone),
                                    io=types.SimpleNamespace(die=lambda m: (_ for _ in ()).throw(Died(m))))
        saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        try:
            with mock.patch.object(procs, "fg", side_effect=validate_and_move), \
                    mock.patch.object(route_self, "start_error", wraps=route_self.start_error) as started, \
                    mock.patch.dict(os.environ, {"HOME": self.dir}):
                with self.assertRaises(Died) as got:
                    route_self.merge(run, self.before, target, True)
        finally:
            for s, h in saved.items():
                signal.signal(s, h)
            procs._armed = False
        self.assertIn("so it was not rolled back", str(got.exception))
        started.assert_not_called()
        self.assertFalse(os.path.exists(os.path.join(self.clone, "ran")))

    def test_a_local_file_created_during_validation_is_not_deleted(self):
        # Concurrent local work created during validation must stop without
        # running launchers AND without resetting or cleaning the clone.
        write(os.path.join(self.clone, "new.txt"), "new\n")
        target = self.commit("the new release")
        tgit("-C", self.clone, "reset", "-q", "--hard", self.before)

        class Died(BaseException):
            pass
        run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir=self.clone),
                                    io=types.SimpleNamespace(die=lambda m: (_ for _ in ()).throw(Died(m))))
        saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        try:
            with mock.patch.object(procs, "fg", side_effect=lambda *a, **kw: (self.put("clone/draft.txt", "keep\n"), 0)[1]), \
                    mock.patch.object(route_self, "start_error", wraps=route_self.start_error) as started, \
                    mock.patch.dict(os.environ, {"HOME": self.dir}):
                with self.assertRaises(Died) as got:
                    route_self.merge(run, self.before, target, True)
        finally:
            for s, h in saved.items():
                signal.signal(s, h)
            procs._armed = False
        self.assertIn("so it was not rolled back", str(got.exception))
        started.assert_not_called()
        self.assertEqual(self.head(), target)
        with open(os.path.join(self.clone, "draft.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")

    def test_an_exception_during_startup_beside_local_edits_is_not_rolled_back(self):
        # A concurrent edit during start_error causing an exception (e.g.
        # ETXTBSY) must not reset or clean tracked or untracked local edits.
        write(os.path.join(self.clone, "new.txt"), "new\n")
        target = self.commit("the new release")
        tgit("-C", self.clone, "reset", "-q", "--hard", self.before)

        def edit_and_fail(_run, _check=None):
            self.put("clone/new.txt", "edited\n")
            self.put("clone/draft.txt", "keep\n")
            raise OSError(errno.ETXTBSY, "Text file busy")

        class Died(BaseException):
            pass
        run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir=self.clone),
                                    io=types.SimpleNamespace(die=lambda m: (_ for _ in ()).throw(Died(m))))
        saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        try:
            with mock.patch.object(procs, "fg", return_value=0), \
                    mock.patch.object(route_self, "start_error", side_effect=edit_and_fail), \
                    mock.patch.dict(os.environ, {"HOME": self.dir}):
                with self.assertRaises(Died) as got:
                    route_self.merge(run, self.before, target, True)
        finally:
            for s, h in saved.items():
                signal.signal(s, h)
            procs._armed = False
        self.assertIn("so it was not rolled back", str(got.exception))
        self.assertEqual(self.head(), target)
        with open(os.path.join(self.clone, "new.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "edited\n")
        with open(os.path.join(self.clone, "draft.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep\n")

    def test_a_module_that_does_not_import_rolls_back(self):
        for name, files, why in (
                ("missing", {"lib/omabump/mise.py": None}, "omabump-check --help exited 1: ModuleNotFoundError: "),
                # One only the installer imports.
                ("syntax", {"lib/omabump/route_build.py": "def f(:\n"},
                 "omabump-install --help exited 1: SyntaxError: "),
                ("launcher", {"bin/omabump-install": "#!/bin/bash\nif then\n"}, "omabump-install --help exited 2: ")):
            with self.subTest(name):
                said, at = self.merge(**files)
                self.assertEqual(at, "old")
                self.assertTrue(said.startswith(f"the new version does not start ({why}"), said)
                self.assertTrue(said.endswith(f"; rolled back to {self.before[:12]}, the old version is still installed"),
                                said)


class SelfGit(unittest.TestCase):
    def test_hardened_like_the_clones_git_https_only_bounded_no_replace_refs(self):
        run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir="/p"))
        with mock.patch.object(procs, "run") as r:
            route_self.self_git(run, "status")
        argv, kw = r.call_args[0][0], r.call_args[1]
        self.assertEqual(argv, ["git", *pkgs.GIT_SAFE, "-C", "/p", "status"])
        self.assertIn("protocol.allow=never", argv)
        self.assertIn("protocol.https.allow=always", argv)
        self.assertEqual((kw["timeout"], kw["kill_after"]), (120, 10))
        for k, v in (("GIT_NO_REPLACE_OBJECTS", "1"), ("GIT_ALLOW_PROTOCOL", "https"), ("GIT_TERMINAL_PROMPT", "0")):
            self.assertEqual(kw["env"][k], v)


class SavedSignals(unittest.TestCase):
    """The test process's TERM, INT and HUP put back after each test."""

    def setUp(self):
        saved = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
        self.addCleanup(lambda: [signal.signal(s, h) for s, h in saved.items()])
        self.addCleanup(setattr, procs, "_armed", False)


class Rollback(SavedSignals):
    """self_undo with a signal sent by the installer to itself between the
    reset and git clean, no command running: the bash test's own kill,
    which no contract case can time (their stop fires as git clean's stub
    starts, install/self-int-clean and self-hup-clean)."""

    def undo(self, sig):
        calls, said = [], []

        def held(run, *args):
            calls.append(args[0])
            if args[0] == "reset":
                os.kill(os.getpid(), sig)
            return 0

        class Died(Exception):
            pass

        def die(msg):
            said.append(msg)
            raise Died
        run = types.SimpleNamespace(env=types.SimpleNamespace(plugin_dir="/p"), io=types.SimpleNamespace(die=die))
        procs.stop_on_signals()
        with mock.patch.object(route_self, "_held_git", held), \
                mock.patch.object(route_self, "head_commit", return_value="b" * 40), self.assertRaises(Died):
            route_self.self_undo(run, "a" * 40, "b" * 40, "the new version failed validation")
        return calls, said

    def test_a_signal_between_the_reset_and_git_clean_waits_for_both(self):
        for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
            with self.subTest(sig=sig.name):
                calls, said = self.undo(sig)
                self.assertEqual(calls, ["reset", "clean"])
                self.assertEqual(said, ["the new version failed validation; rolled back to aaaaaaaaaaaa, "
                                        "the old version is still installed"])


class Signals(SavedSignals):
    """How the installer's signals end a run (procs.stop_on_signals): a
    signal raises Signalled once and sets the run's end, so that a second
    one cannot cut its cleanup short; one held during a step that must not
    be cut short (signals_held) is noted, not raised."""

    def test_the_first_signal_raises_and_the_next_are_ignored(self):
        procs.stop_on_signals()
        with self.assertRaises(procs.Signalled) as cm:
            os.kill(os.getpid(), signal.SIGTERM)
        self.assertEqual(cm.exception.signum, signal.SIGTERM)
        self.assertEqual([signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)],
                         [procs._on_ending_signal] * 3)

    def test_an_exit_sets_the_end_too(self):
        procs.stop_on_signals()
        with self.assertRaises(output.Stop), contextlib.redirect_stderr(io.StringIO()):
            output.Output().die("no")
        self.assertEqual(signal.getsignal(signal.SIGHUP), procs._on_ending_signal)

    def test_held_signals_are_noted_and_raise_again_once_the_step_completes(self):
        procs.stop_on_signals()
        with procs.signals_held() as held:
            os.kill(os.getpid(), signal.SIGHUP)
            os.kill(os.getpid(), signal.SIGINT)
        self.assertEqual(held, [signal.SIGHUP, signal.SIGINT])
        with self.assertRaises(procs.Signalled):
            os.kill(os.getpid(), signal.SIGINT)

    def test_a_cleanup_failing_under_a_signal_still_ends_by_it(self):
        # install.main with a run whose sudo block fails to clean up (the
        # terminal gone): under a signal the process still dies of it;
        # alone, the failure exits 1.
        def main_ending(on):
            with tempfile.TemporaryDirectory() as home:
                env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home,
                       **{v: os.path.join(home, v) for v in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME")}}
                r = subprocess.run([sys.executable, "-I", "-c", MAIN_CLEANUP_FAILS, os.path.join(ROOT, "lib"), on],
                                   env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
            return r.returncode
        self.assertEqual(main_ending("SIGHUP"), -signal.SIGHUP)
        self.assertEqual(main_ending(""), 1)


MAIN_CLEANUP_FAILS = """
import contextlib, signal, sys, types
sys.path.insert(0, sys.argv[1])
from omabump import install, procs


@contextlib.contextmanager
def sudo():
    try:
        yield
    finally:
        raise OSError("the terminal is gone")


def run_install():
    if sys.argv[2]:
        raise procs.Signalled(getattr(signal, sys.argv[2]))


install.Run = lambda env, pins: types.SimpleNamespace(sudo=sudo(), setup=lambda argv: None, install=run_install)
sys.exit(install.main([]))
"""


if __name__ == "__main__":
    unittest.main()
