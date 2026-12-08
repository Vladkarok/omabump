"""Version feeds (feed_version) and release notes links
(release_notes_url).

Every download is curl's, as bin/omabump-common's fetch runs it: HTTPS
only, redirects included, a connect and a total time limit and a size
limit. Feeds are data: nothing fetched is run. A command feed is the
user's own code, accepted only from the user's apps.json.
"""

import re

from . import jqlike, procs
from .text import (SPACE, deb_version_ok, term_safe_bytes, trim, upstream_part,
                   url_encode, notes_url_ok, version_ok)
from .vercmp import newer

GITHUB_API_RESERVE = 20
_TAG_REDIRECT = re.compile(r"302 https://github\.com/.*/releases/tag/.*", re.S)
_API_CODE = re.compile(r"5[0-9][0-9]|403|429")
_LEFT = re.compile(r"[0-9]+ [0-9]+")
_REPO = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")


class FeedError(Exception):
    """A feed that gave no version; the message is what the bash feed
    printed on stderr (one or more lines)."""


class Net:
    """curl, and what one run knows of GitHub's API budget."""

    def __init__(self, arch=None):
        self._arch = arch
        self._api_left = None  # None: not asked yet; "": no answer

    @property
    def arch(self):
        """`uname -m`, asked once a run on first need."""
        if self._arch is None:
            self._arch = jqlike.subst(procs.run(["uname", "-m"], capture_err=False).text)
        return self._arch

    def fetch(self, args, max_time=30, max_size="8M", stdout_file=None):
        argv = ["curl", "--no-insecure", "--proto", "=https", "--proto-redir", "=https", "--connect-timeout", "15",
                "--max-time", str(max_time), "--max-filesize", max_size] + args
        return procs.run(argv, group=False, capture_err=False, stdout_file=stdout_file)

    def get(self, url):
        """fetch -fsSL url: (rc, body as bash holds it: trailing newlines
        dropped)."""
        r = self.fetch(["-fsSL", url])
        return r.rc, jqlike.subst(r.text)

    # --- GitHub's API ---------------------------------------------------------

    def api_left(self):
        """"<left> <limit>" from /rate_limit, asked once a run; None when
        GitHub does not say."""
        if self._api_left is None:
            r = self.fetch(["-sS", "-H", "Accept: application/vnd.github+json", "-w", "\n%{http_code}",
                            "https://api.github.com/rate_limit"])
            left = ""
            out = jqlike.subst(r.text)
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
        r = self.fetch(["-sS", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}",
                        f"https://github.com/{repo}/releases/latest"])
        out = jqlike.subst(r.text)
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
        out = jqlike.subst(r.text)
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


def _rate_left(body):
    try:
        docs = jqlike.loads_all(body + "\n")
    except jqlike.JqError:
        return ""
    out = []
    for d in docs:
        try:
            core = jqlike.index(jqlike.index(d, "resources"), "core")
        except jqlike.JqError:
            return ""
        if isinstance(core, dict) and jqlike.is_number(core.get("remaining")) and jqlike.is_number(core.get("limit")):
            out.append(f"{jqlike.num_text(core['remaining'])} {jqlike.num_text(core['limit'])}")
    return "\n".join(out)


def _tag_name(body):
    """`jq -er 'if type == "object" then .tag_name | strings else empty
    end'`: the text, or None when jq -e fails."""
    try:
        docs = jqlike.loads_all(body + "\n")
    except jqlike.JqError:
        return None
    out = [d["tag_name"] for d in docs if isinstance(d, dict) and isinstance(d.get("tag_name"), str)]
    if not out:
        return None
    return jqlike.subst("\n".join(out))


def per_arch(value, arch):
    """A value given per architecture: a string, or an object keyed by
    `uname -m`; "" when there is none for this one. As jq -r prints it."""
    if isinstance(value, dict):
        v = value.get(arch)
    else:
        v = value
    if not jqlike.truthy(v):
        return ""
    return jqlike.subst(jqlike.raw(v))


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
    (and over it with \\" read as "). None where the bash one's python
    fails (a bad pattern, or a match of a pattern without a group); "" for
    no match."""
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


def feed_version(app, net, tag_out=None, err_extra=None, body_out=None):
    """The newest version the app's feed names, or FeedError with the
    reason. tag_out, a list, gets a github-release feed's tag; body_out, a
    list, the document a feed fetched by its url (the vendor's checksum may
    be in it)."""
    errs = []
    feed = app.get("feed")
    if feed is not None and not isinstance(feed, dict):
        # The jq reads of .feed.type and .feed.url fail, and say so on
        # stderr, which is the feed's error.
        kind = jqlike.jtype(feed)
        errs.append(f'jq: error (at <stdin>:1): Cannot index {kind} with string ("type")\n')
        errs.append(f'jq: error (at <stdin>:1): Cannot index {kind} with string ("url")\n')
        ftype = url = ""
    else:
        ftype = jqlike.get(feed, "type")
        ftype = jqlike.subst(jqlike.raw(ftype)) if jqlike.truthy(ftype) else ""
        url = per_arch(jqlike.get(feed, "url"), net.arch)

    def fail(msg):
        raise FeedError(jqlike.subst("".join(errs) + msg + "\n"))

    body = ""
    if ftype in ("apt-index", "zcode-manifest", "latest-yml", "regex", "json"):
        if not url.startswith("https://"):
            fail(f"no https feed url for {net.arch}")
        rc, body = net.get(url)
        if rc != 0:
            fail(f"could not fetch {url} (curl exit {rc})")
        if body_out is not None:
            body_out.append(body)
    if ftype == "apt-index":
        want = _field_text(feed, "package", app.get("pkg"))
        v = apt_newest(body, want)
        if v is None:
            fail(f"no {want} in the apt index")
    elif ftype in ("zcode-manifest", "latest-yml"):
        v = ""
        for line in (body + "\n").split("\n")[:-1]:
            if line.endswith("\r"):
                line = line[:-1]
            if line.startswith("version:"):
                v = line[len("version:"):].lstrip(" ")
                break
    elif ftype == "regex":
        pattern = jqlike.get(feed, "pattern")
        pattern = jqlike.subst(jqlike.raw(pattern)) if jqlike.truthy(pattern) else ""
        v = regex_first(pattern, body + "\n")
        if v is None:
            fail("bad feed pattern")
        v = jqlike.subst(v)
    elif ftype == "json":
        try:
            docs = jqlike.loads_all(body + "\n")
        except jqlike.JqError:
            fail("feed is not JSON")
        if not docs:
            fail("the feed is empty")
        if len(docs) > 1:
            fail(f"the feed holds {len(docs)} JSON documents, not one")
        path = jqlike.get(feed, "path")
        path = jqlike.subst(jqlike.raw(path)) if jqlike.truthy(path) else ".version"
        try:
            vals = [x for x in jqlike.path_values(path, docs[0]) if jqlike.truthy(x)]
        except jqlike.JqError:
            fail("the feed path fails on this feed")
        if len(vals) > 1:
            fail(f"the feed path gives {len(vals)} values, not one")
        v = jqlike.tostring(vals[0]) if vals else ""
    elif ftype == "aur-rpc":
        want = _field_text(feed, "name", app.get("pkg"))
        rc, body = net.get(f"https://aur.archlinux.org/rpc/v5/info?arg%5B%5D={want}")
        if rc != 0:
            fail(f"could not reach the AUR (curl exit {rc})")
        v = _aur_version(body)
        if not v:
            fail(f"the AUR has no {want}")
        v = upstream_part(v)
    elif ftype == "github-release":
        repo = jqlike.get(feed, "repo")
        repo = jqlike.subst(jqlike.raw(repo)) if jqlike.truthy(repo) else ""
        try:
            v = jqlike.subst(net.latest_tag(repo))
        except FeedError as e:
            fail(str(e))
        if tag_out is not None:
            tag_out.append(v)
        if v.startswith("v"):
            v = v[1:]
    elif ftype == "command":
        if app.get("_userFeed") is not True:
            fail("command feeds are allowed only from ~/.config/omarchy/omabump/apps.json")
        cmd = jqlike.get(feed, "command")
        cmd = jqlike.subst(jqlike.raw(cmd)) if jqlike.truthy(cmd) else ""
        r = procs.run(["bash", "-c", cmd], timeout=60, kill_after=10)
        if r.err:
            errs.append(r.etext)
        if r.rc != 0:
            fail("feed command failed")
        out = jqlike.subst(r.text)
        v = (out + "\n").split("\n", 1)[0]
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


def _field_text(feed, key, default):
    v = jqlike.get(feed, key)
    if not jqlike.truthy(v):
        v = default
    return jqlike.subst(jqlike.raw(v)) if v is not None else "null"


def _aur_version(body):
    try:
        docs = jqlike.loads_all(body + "\n")
    except jqlike.JqError:
        return ""
    out = []
    for d in docs:
        try:
            v = jqlike.index(jqlike.index(jqlike.index(d, "results"), 0), "Version")
        except jqlike.JqError:
            return ""
        out.append(jqlike.raw(v if jqlike.truthy(v) else ""))
    return jqlike.subst("\n".join(out))


# --- release notes ----------------------------------------------------------------


def release_notes_url(app, version, tag="", prev=""):
    """("notes"|"changelog", link) for the app's feed version, or None."""
    if not version_ok(version):
        return None
    notes = app.get("releaseNotes", None)
    feed = app.get("feed")
    if notes == "":
        return None
    if isinstance(notes, str):
        if any(ord(c) < 32 or ord(c) == 127 for c in notes):
            return None
        mode = "notes" if "{version}" in notes else "changelog"
        url = notes.replace("{version}", url_encode(version))
        return (mode, url) if notes_url_ok(url) else None
    if notes is None:
        if feed is not None and not isinstance(feed, dict):
            return None
        if not (isinstance(feed, dict) and feed.get("type") == "github-release"):
            return None
        given = feed.get("repo")
        if not isinstance(given, str):
            return None
        given = given.split("\n", 1)[0]
        if not (len(given) <= 200 and _REPO.fullmatch(given) and ".." not in given and not given.startswith(".")
                and "/." not in given):
            return None
        base = f"https://github.com/{given}/releases/tag/"
        if tag:
            if tag != version and tag != "v" + version:
                return None
            return "notes", base + url_encode(tag)
        if prev and (prev == base + url_encode(version) or prev == base + url_encode("v" + version)):
            return "notes", prev
        return None
    return None
