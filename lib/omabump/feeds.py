"""Version feeds (feed_version) and release notes links
(release_notes_url).

Every download is curl's (Net.fetch): HTTPS
only, redirects included, a connect and a total time limit and a size
limit. Feeds are data: nothing fetched is run. A command feed is the
user's own code, accepted only from the user's apps.json.
"""

import os
import re

from . import feedpath, jsonio, procs
from .apps import Feed, per_arch
from .text import (SPACE, deb_version_ok, term_safe_bytes, trim, upstream_part,
                   url_encode, notes_url_ok, version_ok)
from .vercmp import newer

GITHUB_API_RESERVE = 20
# The most downloads Net.prefetch runs at once.
PREFETCH_AT_ONCE = 16
_TAG_REDIRECT = re.compile(r"302 https://github\.com/.*/releases/tag/.*", re.S)
_API_CODE = re.compile(r"5[0-9][0-9]|403|429")
_LEFT = re.compile(r"[0-9]+ [0-9]+")
_REPO = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
# The feeds that download their url (per_arch) and read the document.
URL_FEEDS = ("apt-index", "zcode-manifest", "latest-yml", "regex", "json")
# curl's options on every download: HTTPS only, redirects included, no
# insecure TLS, a connect time limit (Net.fetch, Net.prefetch).
CURL_SAFE = ("--no-insecure", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "15")


def repo_ok(repo):
    """A GitHub repo named as owner/name, and nothing more: no path, no
    query, no dot-dot, at most 200 characters."""
    return (len(repo) <= 200 and _REPO.fullmatch(repo) is not None and ".." not in repo and not repo.startswith(".")
            and "/." not in repo)


class FeedError(Exception):
    """A feed that gave no version; the message says why (one or more
    lines)."""


class Net:
    """curl, and what one run knows of GitHub's API budget."""

    def __init__(self, arch=None):
        self._arch = arch
        self._api_left = None  # None: not asked yet; "": no answer
        # prefetch's answers, by (args, max_time, max_size): each serves
        # one fetch of those arguments.
        self._ready = {}

    @property
    def arch(self):
        """The machine's architecture, as `uname -m` names it."""
        if self._arch is None:
            self._arch = os.uname().machine
        return self._arch

    def fetch(self, args, max_time=30, max_size="8M", stdout_file=None):
        """curl with these arguments: its Result, prefetch's when it
        downloaded the same arguments (and nothing fetched them since)."""
        if stdout_file is None:
            ready = self._ready.get((tuple(args), max_time, max_size))
            if ready:
                return ready.pop(0)
        return procs.run(["curl", *CURL_SAFE, "--max-time", str(max_time), "--max-filesize", max_size] + args,
                         group=False, capture_err=False, stdout_file=stdout_file)

    def prefetch(self, requests, max_time=30):
        """Downloads side by side now what fetch will be asked for: each
        request (args, max_size) is one curl, started at once with the
        others and read under one selector (procs.collect), and its Result
        is the answer of the next fetch of the same arguments, PREFETCH_AT_ONCE
        at a time. Each request must be one that a fetch then makes: a
        request that no fetch takes is a download made for nothing
        (Fresh.prefetch says which are)."""
        for at in range(0, len(requests), PREFETCH_AT_ONCE):
            batch = requests[at:at + PREFETCH_AT_ONCE]
            started = []
            try:
                for args, max_size in batch:
                    started.append(procs.start(["curl", *CURL_SAFE, "--max-time", str(max_time), "--max-filesize",
                                                max_size] + args, group=False, capture_err=False))
            except BaseException:
                # A signal (or a fork that failed) between two starts: the
                # ones started go with it, as collect's would.
                procs.stop(started)
                raise
            for (args, max_size), result in zip(batch, procs.collect(started)):
                self._ready.setdefault((tuple(args), max_time, max_size), []).append(result)

    def get(self, url):
        """fetch -fsSL url: (rc, body with its trailing newlines dropped)."""
        r = self.fetch(["-fsSL", url])
        return r.rc, r.line

    # --- GitHub's API ---------------------------------------------------------

    def api_left(self):
        """"<left> <limit>" from /rate_limit, asked once a run; None when
        GitHub does not say."""
        if self._api_left is None:
            r = self.fetch(["-sS", "-H", "Accept: application/vnd.github+json", "-w", "\n%{http_code}",
                            "https://api.github.com/rate_limit"])
            left = ""
            out = r.line
            if r.rc == 0 and out.rsplit("\n", 1)[-1] == "200":
                body = out.rsplit("\n", 1)[0] if "\n" in out else ""
                left = _rate_left(body)
            if not _LEFT.fullmatch(left):
                left = ""
            self._api_left = left
        return self._api_left or None

    def api_spend(self, n):
        if not self._api_left:
            return
        left, limit = self._api_left.split(" ")
        left = int(left)
        self._api_left = f"{left - n if left > n else 0} {limit}"

    def latest_tag(self, repo):
        """The tag of the GitHub repo's latest release, or FeedError."""
        r = self.fetch(latest_web_args(repo))
        out = r.line
        if r.rc == 0:
            if _TAG_REDIRECT.fullmatch(out):
                return out.rsplit("/releases/tag/", 1)[1]
            code = out.split(" ", 1)[0]
            if code in ("404", "302"):
                raise FeedError(f"github.com/{repo} has no latest release")
            if not _API_CODE.fullmatch(code):
                raise FeedError(f"github.com answered {code} for {repo}'s latest release")
            web = f"github.com answered {code}"
        else:
            web = f"github.com could not be reached (curl exit {r.rc})"
        left = self.api_left()
        if left is None:
            raise FeedError(f"{web} for {repo}'s latest release, and api.github.com did not say how many calls "
                            "it has left, so Omabump did not ask it")
        n, limit = left.split(" ")
        if int(n) < GITHUB_API_RESERVE:
            raise FeedError(f"{web} for {repo}'s latest release; api.github.com has {n} of its {limit} calls "
                            "an hour left here, which Omabump leaves to you")
        self.api_spend(1)
        r = self.fetch(["-sS", "-H", "Accept: application/vnd.github+json", "-w", "\n%{http_code}",
                        f"https://api.github.com/repos/{repo}/releases/latest"])
        if r.rc != 0:
            raise FeedError(f"{web} and api.github.com could not be reached (curl exit {r.rc}) for "
                            f"{repo}'s latest release")
        out = r.line
        code = out.rsplit("\n", 1)[-1]
        body = out.rsplit("\n", 1)[0] if "\n" in out else out
        if code == "200":
            tag = _tag_name(body)
            if tag is None:
                raise FeedError(f"{web} and api.github.com named no tag for {repo}'s latest release")
            return tag
        if code == "404":
            raise FeedError(f"github.com/{repo} has no latest release")
        raise FeedError(f"{web} and api.github.com answered {code} for {repo}'s latest release")


def latest_web_args(repo):
    """curl's arguments for github.com's answer to a repo's latest release
    (a redirect to its tag), Net.latest_tag's first download."""
    return ["-sS", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}", f"https://github.com/{repo}/releases/latest"]


def aur_url(name):
    """The AUR RPC's info on the package name."""
    return f"https://aur.archlinux.org/rpc/v5/info?arg%5B%5D={url_encode(name)}"


def _json(body):
    try:
        return jsonio.loads(body)
    except jsonio.JsonError:
        return None


def _get(doc, *keys):
    """doc[k1][k2]..., None where a key or an index is not there."""
    for k in keys:
        if isinstance(k, int):
            doc = doc[k] if isinstance(doc, list) and len(doc) > k else None
        else:
            doc = doc.get(k) if isinstance(doc, dict) else None
    return doc


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _rate_left(body):
    """"<remaining> <limit>" of /rate_limit's core resource, "" when it
    does not say."""
    core = _get(_json(body), "resources", "core")
    if isinstance(core, dict) and _count(core.get("remaining")) and _count(core.get("limit")):
        return f"{core['remaining']} {core['limit']}"
    return ""


def _tag_name(body):
    """The tag_name of a release, or None."""
    tag = _get(_json(body), "tag_name")
    return tag if isinstance(tag, str) else None


def apt_newest(index, want):
    """The newest upstream version of package want in a Debian Packages
    index, or None."""
    found = []
    p = v = ""
    for line in (index + "\n").split("\n")[:-1]:
        if line.endswith("\r"):
            line = line[:-1]
        if line.startswith("Package:"):
            f = line.split()
            p = f[1] if len(f) > 1 else ""
        if line.startswith("Version:"):
            f = line.split()
            v = f[1] if len(f) > 1 else ""
        if line == "":
            if p == want and v != "":
                found.append(v)
            p = v = ""
    if p == want and v != "":
        found.append(v)
    best = ""
    for v in found[-500:]:
        if not deb_version_ok(v):
            continue
        if not best or newer(v, best):
            best = v
    return upstream_part(best) if best else None


def regex_first(pattern, body):
    """regex_first: the first capture group of a Python regex over the page
    (and over it with \\" read as "). None for a bad pattern, or a match
    of a pattern without a group; "" for no match."""
    try:
        rx = re.compile(pattern)
        for text in (body, body.replace('\\"', '"')):
            m = rx.search(text)
            if m:
                if rx.groups < 1:
                    return None
                if m.group(1) is not None:
                    return m.group(1)
    except (re.error, TypeError, ValueError, OverflowError, RecursionError, IndexError):
        return None
    return ""


def feed_version(app, net, tag_out=None, body_out=None):
    """The newest version the app's feed names, or FeedError with the
    reason. tag_out, a list, gets a github-release feed's tag; body_out, a
    list, the document a feed fetched by its url (the vendor's checksum may
    be in it)."""
    errs = []
    feed = app.feed or Feed()

    def fail(msg):
        raise FeedError(("".join(errs) + msg).rstrip("\n"))

    if feed.error:
        fail(feed.error)
    ftype = feed.type
    url = per_arch(feed.url, net.arch)

    body = ""
    if ftype in URL_FEEDS:
        if not url.startswith("https://"):
            fail(f"no https feed url for {net.arch}")
        rc, body = net.get(url)
        if rc != 0:
            fail(f"could not fetch {url} (curl exit {rc})")
        if body_out is not None:
            body_out.append(body)
    if ftype == "apt-index":
        want = feed.package or app.pkg
        v = apt_newest(body, want)
        if v is None:
            fail(f"no {want} in the apt index")
    elif ftype in ("zcode-manifest", "latest-yml"):
        v = ""
        for line in body.split("\n"):
            if line.startswith("version:"):
                v = line[len("version:"):].removesuffix("\r").lstrip(" ")
                break
    elif ftype == "regex":
        v = regex_first(feed.pattern, body + "\n")
        if v is None:
            fail("bad feed pattern")
    elif ftype == "json":
        try:
            docs = feedpath.documents(body)
        except feedpath.PathError:
            fail("feed is not JSON")
        if not docs:
            fail("the feed is empty")
        if len(docs) > 1:
            fail(f"the feed holds {len(docs)} JSON documents, not one")
        try:
            vals = [x for x in feedpath.values(feed.path or ".version", docs[0]) if x is not None and x is not False]
        except feedpath.PathError:
            fail("the feed path fails on this feed")
        if len(vals) > 1:
            fail(f"the feed path gives {len(vals)} values, not one")
        v = feedpath.text(vals[0]) if vals else ""
    elif ftype == "aur-rpc":
        want = feed.name or app.pkg
        rc, body = net.get(aur_url(want))
        if rc != 0:
            fail(f"could not reach the AUR (curl exit {rc})")
        v = _aur_version(body)
        if not v:
            fail(f"the AUR has no {want}")
        v = upstream_part(v)
    elif ftype == "github-release":
        if not repo_ok(feed.repo):
            fail(f"the feed's repo {jsonio.compact(feed.repo)} is not a GitHub owner/name")
        try:
            v = net.latest_tag(feed.repo).rstrip("\n")
        except FeedError as e:
            fail(str(e))
        if tag_out is not None:
            tag_out.append(v)
        v = v.removeprefix("v")
    elif ftype == "command":
        if not app.user_feed:
            fail("command feeds are allowed only from ~/.config/omarchy/omabump/apps.json")
        r = procs.run(["bash", "-c", feed.command], timeout=60, kill_after=10)
        if r.err:
            errs.append(r.etext)
        if r.rc != 0:
            fail("feed command failed")
        v = r.text.split("\n", 1)[0]
    elif ftype == "":
        fail("no feed declared")
    else:
        fail(f"unknown feed type '{ftype}'")
    v = trim(v)
    if not v:
        fail("feed returned no version")
    if not version_ok(v):
        shown = "".join(" " if c in SPACE else c for c in v).encode("utf-8", "surrogateescape")[:200]
        shown = term_safe_bytes(shown).decode("utf-8", "replace")
        fail(f"feed returned an odd version '{shown}'")
    return v


def feed_request(app, arch):
    """The curl arguments of the first download feed_version(app) makes on
    this arch, which it makes whatever the answer, or None when it makes
    none: a command feed, or one it refuses before it downloads anything.
    Fresh.prefetch downloads them side by side ahead of the rows."""
    feed = app.feed or Feed()
    if feed.error:
        return None
    if feed.type in URL_FEEDS:
        url = per_arch(feed.url, arch)
        return ["-fsSL", url] if url.startswith("https://") else None
    if feed.type == "aur-rpc":
        return ["-fsSL", aur_url(feed.name or app.pkg)]
    if feed.type == "github-release":
        return latest_web_args(feed.repo) if repo_ok(feed.repo) else None
    return None


def _aur_version(body):
    """The Version of the AUR's first result, "" when it names none."""
    v = _get(_json(body), "results", 0, "Version")
    return v if isinstance(v, str) else ""


# --- release notes ----------------------------------------------------------------


def release_notes_url(app, version, tag="", prev=""):
    """("notes"|"changelog", link) for the app's feed version, or None:
    the entry's own link, else a github-release feed's release page (by
    the tag the feed read, or the link the last check found for this
    version when the feed was not read)."""
    if not version_ok(version):
        return None
    notes = app.release_notes
    if notes is not None:
        if notes == "" or any(ord(c) < 32 or ord(c) == 127 for c in notes):
            return None
        mode = "notes" if "{version}" in notes else "changelog"
        url = notes.replace("{version}", url_encode(version))
        return (mode, url) if notes_url_ok(url) else None
    feed = app.feed
    if feed is None or feed.error or feed.type != "github-release":
        return None
    given = feed.repo.split("\n", 1)[0]
    if not repo_ok(given):
        return None
    base = f"https://github.com/{given}/releases/tag/"
    if tag:
        if tag != version and tag != "v" + version:
            return None
        return "notes", base + url_encode(tag)
    if prev and (prev == base + url_encode(version) or prev == base + url_encode("v" + version)):
        return "notes", prev
    return None
