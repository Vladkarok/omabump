"""Names, versions and text, by the rules bin/omabump-common holds them to.

Each function here is one of omabump-common's tests (pkg_name_ok,
version_ok, clean_text, ...), with the same answer. bash runs them in the
C.UTF-8 locale, so a character class means its ASCII letters and a length
counts characters.
"""

import re

# [[:space:]] in glibc's C.UTF-8: the ASCII blanks and Unicode's spaces but
# no-break ones (U+00A0, U+2007, U+202F).
SPACE = " \t\n\v\f\r              　"

_PKG = re.compile(r"[a-z0-9@_+][a-z0-9@._+-]*")
_TOOL = re.compile(r"[A-Za-z0-9@_+:][A-Za-z0-9@._+:/-]*")
_REF = re.compile(r"refs/[A-Za-z0-9._/-]+")
_HOME = re.compile(r"~(/[A-Za-z0-9._+-]+)+")
_VERSION = re.compile(r"[0-9A-Za-z][A-Za-z0-9._+~]*")
_SKIP = re.compile(r"[0-9A-Za-z][A-Za-z0-9._+~-]*")
_REL = re.compile(r"[0-9]+(\.[0-9]+)?")
_EPOCH = re.compile(r"[0-9]{1,9}")
_DEBREV = re.compile(r"[0-9][A-Za-z0-9.+~]{0,31}")

SELF_PKG = "self:omabump"


def _full(rx, s):
    return isinstance(s, str) and rx.fullmatch(s) is not None


def pkg_name_ok(s):
    return _full(_PKG, s)


def app_id_ok(s):
    return pkg_name_ok(s) or (isinstance(s, str) and s.startswith("mise:") and pkg_name_ok(s[5:])) or s == SELF_PKG


def tool_name_ok(s):
    return _full(_TOOL, s) and ".." not in s


def ref_ok(s):
    return _full(_REF, s) and ".." not in s


def home_path_ok(s):
    return (isinstance(s, str) and len(s) <= 200 and _full(_HOME, s) and ".." not in s
            and not s.endswith("/.") and "/./" not in s)


def version_ok(s):
    """An upstream version as a feed gives it."""
    return isinstance(s, str) and len(s) <= 64 and _full(_VERSION, s) and ".." not in s


def full_version_ok(v):
    """[epoch:]pkgver-pkgrel."""
    if not isinstance(v, str):
        return False
    if ":" in v:
        epoch, v = v.split(":", 1)
        if not _full(_EPOCH, epoch):
            return False
    if "-" not in v:
        return False
    head, rel = v.rsplit("-", 1)
    return _full(_REL, rel) and version_ok(head)


def skip_version_ok(s):
    return (isinstance(s, str) and len(s) <= 64 and _full(_SKIP, s) and ".." not in s) or full_version_ok(s)


def deb_version_ok(v):
    if ":" in v:
        epoch, v = v.split(":", 1)
        if not _full(_EPOCH, epoch):
            return False
    if "-" in v:
        head, rev = v.rsplit("-", 1)
        if not _full(_DEBREV, rev):
            return False
        v = head
    return version_ok(v)


def upstream_part(v):
    """No epoch, no pkgrel: ${v#*:} then ${v%-*}."""
    if ":" in v:
        v = v.split(":", 1)[1]
    if "-" in v:
        v = v.rsplit("-", 1)[0]
    return v


def is_cntrl(c):
    """[[:cntrl:]] in glibc's C.UTF-8."""
    o = ord(c)
    return o < 32 or 127 <= o <= 159 or o in (0x2028, 0x2029)


def root_path_ok(p):
    """A plain absolute path (paths.json)."""
    if not (isinstance(p, str) and len(p) >= 2 and p.startswith("/") and len(p) <= 4096):
        return False
    if "//" in p or any(is_cntrl(c) for c in p):
        return False
    w = "/" + (p[:-1] if p.endswith("/") else p) + "/"
    return "/./" not in w and "/../" not in w


_CLEAN = {c: None for c in list(range(0, 32)) + [127]}
_CLEAN.update({ord("<"): "‹", ord(">"): "›", ord("&"): "＆"})


def clean_text(s):
    """Text bound for status.json and notifications, made inert: control
    characters dropped, < > & replaced."""
    return s.translate(_CLEAN)


def term_safe_bytes(b):
    """term_safe on bytes: ESC as ^[, a UTF-8 C1 control as ?, other C0
    controls but tab and newline, and DEL, dropped."""
    b = b.replace(b"\x1b", b"^[")
    b = re.sub(rb"\xc2[\x80-\x9f]", b"?", b)
    return bytes(c for c in b if not (c <= 8 or 11 <= c <= 31 or c == 127))


def term_safe(s):
    return term_safe_bytes(s.encode("utf-8", "surrogateescape")).decode("utf-8", "replace")


def trim(s):
    """Leading and trailing [[:space:]] gone."""
    return s.strip(SPACE)


def url_encode(s):
    """Every byte but a letter, a digit and . _ ~ - percent-encoded."""
    out = []
    for c in s.encode("utf-8", "surrogateescape"):
        ch = chr(c)
        if ch.isascii() and (ch.isalnum() or ch in "._~-"):
            out.append(ch)
        else:
            out.append("%%%02X" % c)
    return "".join(out)


_NOTES_URL = re.compile(
    r"https://[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+"
    r"(?::[0-9]{1,5})?(?:[/?#][A-Za-z0-9._~%!$&()*+,;=:@/?#-]*)?\Z")
_NOTES_IP = re.compile(r"https://[^:/?#]*\.(?:[0-9]+|0[Xx][0-9A-Fa-f]*)(?:[:/?#]|\Z)")
_NOTES_PORT = re.compile(r"https://[^:/?#]*:(?P<p>[0-9]+)")
_NOTES_ESC = re.compile(r"%(?![0-9A-Fa-f]{2})|%(?:[01][0-9A-Fa-f]|7[Ff]|25|5[Cc])")


def notes_url_ok(u):
    """The rule for a release notes link (jq_name_rules' notes_url_ok)."""
    if not isinstance(u, str) or len(u) > 512:
        return False
    if not _NOTES_URL.match(u) or _NOTES_IP.match(u):
        return False
    m = _NOTES_PORT.match(u)
    port = int(m.group("p")) if m else 443
    if not 1 <= port <= 65535:
        return False
    return _NOTES_ESC.search(u) is None


def notes_ok(v):
    return isinstance(v, str) and notes_url_ok(v.replace("{version}", "0"))


def bash_split(line):
    """`read -r a b c` with the default IFS: fields split on runs of
    blanks, the last one the rest with its outer blanks gone. As a list of
    every word; callers take what they need with bash_read."""
    return line.split()


def bash_read(line, n):
    """`read -r v1 .. vn <<<line` with the default IFS: the first line,
    the first n-1 words, then the rest of it."""
    line = line.split("\n", 1)[0]
    s = line.lstrip(" \t")
    out = []
    for _ in range(n - 1):
        if not s:
            out.append("")
            continue
        i = 0
        while i < len(s) and s[i] not in " \t":
            i += 1
        out.append(s[:i])
        s = s[i:].lstrip(" \t")
    out.append(s.rstrip(" \t"))
    return out


def upper_first(s):
    """${s^}: the first character upper case, when that is one character."""
    if not s:
        return s
    u = s[0].upper()
    return (u if len(u) == 1 else s[0]) + s[1:]
