"""JSON as jq reads and writes it.

The state files (status.json, notified.json, seen.json) and the panel's
reads of them follow jq 1.8's rules, which the checker had when it was a
bash script: a number keeps the text of its literal (1.10 stays 1.10, 1e2
is 1E+2, as decNumber writes it), a string escapes DEL and the C0 controls
as \\u00XX, `jq -r` prints a string raw and anything else as indented JSON,
`jq -s` reads every document of a file. These helpers keep those rules, so
a file reads and writes the same from one release to the next.

A number is read as a Decimal, whatever its literal: Decimal's string is
decNumber's (the General Decimal Arithmetic spec), which is what jq prints.
"""

import json
from decimal import Decimal

_decoder = json.JSONDecoder(parse_float=Decimal, parse_int=Decimal, parse_constant=Decimal)
_WS = " \t\n\r"


class JqError(Exception):
    """A jq filter that fails (jq's own exit 5), or input it cannot parse."""


def is_number(v):
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def jtype(v):
    """jq's `type`."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if is_number(v):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "object"


def truthy(v):
    """jq's truth: everything but null and false."""
    return v is not None and v is not False


def loads_all(text):
    """Every JSON document of the text, as `jq -s` reads them. Raises
    JqError when any of it is not JSON."""
    out = []
    i, n = 0, len(text)
    while True:
        while i < n and text[i] in _WS:
            i += 1
        if i >= n:
            return out
        try:
            v, i = _decoder.raw_decode(text, i)
        except ValueError as e:
            raise JqError(str(e)) from None
        out.append(v)


def loads_one(text):
    """The one JSON document of the text, or JqError."""
    docs = loads_all(text)
    if len(docs) != 1:
        raise JqError("not one JSON document")
    return docs[0]


def decode(data):
    """Bytes as jq reads them: UTF-8, an invalid sequence as U+FFFD."""
    if isinstance(data, str):
        return data
    return data.decode("utf-8", "replace")


def read_file(path, limit=None):
    """A file's text as jq reads it, at most limit bytes; None when it
    cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read() if limit is None else f.read(limit)
    except OSError:
        return None
    return decode(data)


def _esc(s):
    out = ['"']
    for ch in s:
        c = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif c < 32 or c == 127:
            out.append({8: "\\b", 9: "\\t", 10: "\\n", 12: "\\f", 13: "\\r"}.get(c, "\\u%04x" % c))
        elif 0xD800 <= c <= 0xDFFF:
            out.append("�")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def num_text(v):
    if isinstance(v, Decimal):
        if v.is_nan():
            return "null"
        if v.is_infinite():
            return "1.7976931348623157e+308" if v > 0 else "-1.7976931348623157e+308"
        return str(v)
    if isinstance(v, float):
        if v != v:
            return "null"
        if v == int(v) and abs(v) < 1e17:
            return str(int(v))
        return repr(v)
    return str(int(v))


def dumps(v, indent=None, _level=0):
    """jq's JSON text of a value: compact (jq -c) without indent, else
    jq's indented form."""
    if v is None:
        return "null"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if is_number(v):
        return num_text(v)
    if isinstance(v, str):
        return _esc(v)
    if isinstance(v, (list, tuple)):
        if not v:
            return "[]"
        if indent is None:
            return "[" + ",".join(dumps(x) for x in v) + "]"
        pad = " " * (indent * (_level + 1))
        end = " " * (indent * _level)
        return "[\n" + ",\n".join(pad + dumps(x, indent, _level + 1) for x in v) + "\n" + end + "]"
    if isinstance(v, dict):
        if not v:
            return "{}"
        if indent is None:
            return "{" + ",".join(_esc(str(k)) + ":" + dumps(x) for k, x in v.items()) + "}"
        pad = " " * (indent * (_level + 1))
        end = " " * (indent * _level)
        return "{\n" + ",\n".join(pad + _esc(str(k)) + ": " + dumps(x, indent, _level + 1)
                                  for k, x in v.items()) + "\n" + end + "}"
    raise TypeError(f"not JSON: {type(v).__name__}")


def pretty(v):
    """`jq .`: indented, with a final newline."""
    return dumps(v, 2) + "\n"


def tostring(v):
    """jq's tostring: a string as it is, anything else as compact JSON."""
    return v if isinstance(v, str) else dumps(v)


def raw(v):
    """What `jq -r` prints for a value (without the final newline): a
    string raw, anything else indented."""
    return v if isinstance(v, str) else dumps(v, 2)


def subst(text):
    """What bash's $(...) makes of a command's output: trailing newlines
    dropped."""
    return text.rstrip("\n")


def field_text(v):
    """status.json's field_text: none "", a string as it is, else JSON."""
    if v is None or v is False:
        return ""
    return tostring(v)


def utf8len(v):
    return len(dumps(v).encode("utf-8", "surrogatepass"))


def index(v, key):
    """jq's .[key] on v: null on null, an error on a type that cannot be
    indexed that way."""
    if v is None:
        return None
    if isinstance(key, str):
        if isinstance(v, dict):
            return v.get(key)
        raise JqError(f"Cannot index {jtype(v)} with string ({_esc(key)})")
    if isinstance(v, list):
        k = int(key)
        if k < 0:
            k += len(v)
        return v[k] if 0 <= k < len(v) else None
    raise JqError(f"Cannot index {jtype(v)} with number ({key})")


def get(v, *keys):
    """A chain of indexes that never fails: a key that cannot be indexed
    gives None, as `.a.b?` would, but None where jq's ? gives empty."""
    for k in keys:
        try:
            v = index(v, k)
        except JqError:
            return None
    return v


def merge_deep(a, b):
    """jq's `a * b`: objects merged recursively, anything else b."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = dict(a)
        for k, v in b.items():
            out[k] = merge_deep(out[k], v) if k in out else v
        return out
    return b


# --- a path into a JSON document (the json feed) ------------------------------
#
# A json feed's "path" is a jq filter. Omabump's own apps.json uses .version
# alone; a user's may use more. This reads the path filters of jq: . and
# .name, ."name", .["name"], .[N], .[] (each optionally with ?), chained,
# and joined with |. Anything else is a compile error, as jq has for a filter
# it cannot parse (the feed then fails with "the feed path fails on this
# feed", jq's own answer to a compile error).


class PathSyntaxError(JqError):
    pass


# jq's identifiers and indexes are ASCII only.
_DIGITS = frozenset("0123456789")
_IDENT_START = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_")
_IDENT = _IDENT_START | _DIGITS


def _parse_path(src):
    pos = 0
    n = len(src)
    pipeline = []
    steps = []

    def skip():
        nonlocal pos
        while pos < n and src[pos] in _WS:
            pos += 1

    def string():
        nonlocal pos
        try:
            s, end = json.JSONDecoder().raw_decode(src, pos)
        except ValueError:
            raise PathSyntaxError("bad string") from None
        if not isinstance(s, str):
            raise PathSyntaxError("not a string")
        pos = end
        return s

    def opt():
        nonlocal pos
        skip()
        if pos < n and src[pos] == "?":
            pos += 1
            return True
        return False

    def bracket():
        nonlocal pos
        pos += 1
        skip()
        if pos < n and src[pos] == "]":
            pos += 1
            return ("iter", None)
        if pos < n and src[pos] == '"':
            key = string()
        else:
            start = pos
            if pos < n and src[pos] == "-":
                pos += 1
            while pos < n and src[pos] in _DIGITS:
                pos += 1
            if start == pos or src[start:pos] == "-":
                raise PathSyntaxError("bad index")
            key = int(src[start:pos])
        skip()
        if pos >= n or src[pos] != "]":
            raise PathSyntaxError("no ]")
        pos += 1
        return ("index", key)

    skip()
    while True:
        skip()
        if pos >= n or src[pos] != ".":
            raise PathSyntaxError("a path starts with .")
        pos += 1
        term = []
        first = True
        while True:
            if first:
                first = False
                if pos < n and src[pos] in _IDENT_START:
                    start = pos
                    while pos < n and src[pos] in _IDENT:
                        pos += 1
                    term.append(["index", src[start:pos], opt()])
                elif pos < n and src[pos] == '"':
                    term.append(["index", string(), opt()])
                elif pos < n and src[pos] == "[":
                    kind, key = bracket()
                    term.append([kind, key, opt()])
                else:
                    # A lone ".": the identity.
                    if opt():
                        pass
            skip()
            if pos < n and src[pos] == "[":
                kind, key = bracket()
                term.append([kind, key, opt()])
                continue
            if pos + 1 < n and src[pos] == "." and (src[pos + 1] in _IDENT_START or src[pos + 1] in '"['):
                pos += 1
                if src[pos] == "[":
                    kind, key = bracket()
                    term.append([kind, key, opt()])
                elif src[pos] == '"':
                    term.append(["index", string(), opt()])
                else:
                    start = pos
                    while pos < n and src[pos] in _IDENT:
                        pos += 1
                    term.append(["index", src[start:pos], opt()])
                continue
            break
        steps.extend(term)
        skip()
        if pos >= n:
            break
        if src[pos] == "|":
            pos += 1
            continue
        raise PathSyntaxError(f"unexpected {src[pos]!r}")
    pipeline.append(steps)
    return steps


def path_values(path, doc):
    """The values the jq path gives on doc, in order. PathSyntaxError for a
    path this does not read; JqError when the path fails on the doc."""
    steps = _parse_path(path)
    vals = [doc]
    for kind, key, optional in steps:
        nxt = []
        for v in vals:
            try:
                if kind == "index":
                    nxt.append(index(v, key))
                elif isinstance(v, list):
                    nxt.extend(v)
                elif isinstance(v, dict):
                    nxt.extend(v.values())
                else:
                    raise JqError(f"Cannot iterate over {jtype(v)}")
            except JqError:
                if not optional:
                    raise
        vals = nxt
    return vals
