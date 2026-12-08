"""A json feed's path: the part of jq's syntax apps.json documents for it
(.name, ."name", .["name"], .[N], .[], each optionally with ?, chained, and
joined with |), read and run on the feed's document (values). Anything
else is a syntax error, as jq has for a filter it cannot parse: the feed
then fails with "the feed path fails on this feed".

The feed's body is read by documents: every JSON document in it, so that
the feed can say how many it holds, with a number kept as its literal (a
version 1.10 stays 1.10, as jq printed it).
"""

import json
from decimal import Decimal

_decoder = json.JSONDecoder(parse_float=Decimal)
_WS = " \t\n\r"


class PathError(Exception):
    """A path that fails on the document, or that this does not read."""


def jtype(v):
    """jq's name of the value's type, for an error."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, (int, float, Decimal)):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, list):
        return "array"
    return "object"


def documents(text):
    """Every JSON document of the text, in order; PathError when any of it
    is not JSON."""
    out = []
    i, n = 0, len(text)
    while True:
        while i < n and text[i] in _WS:
            i += 1
        if i >= n:
            return out
        try:
            v, i = _decoder.raw_decode(text, i)
        except (ValueError, RecursionError) as e:
            raise PathError(str(e)) from None
        out.append(v)


def text(v):
    """A value the path gave, as the feed's version text: a string as it
    is, anything else as one line of JSON (a number as its literal)."""
    if isinstance(v, str):
        return v
    if isinstance(v, Decimal):
        return str(v)
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), default=str)


def index(v, key):
    """jq's .[key] on v: null on null, an error on a type that cannot be
    indexed that way."""
    if v is None:
        return None
    if isinstance(key, str):
        if isinstance(v, dict):
            return v.get(key)
        raise PathError(f"Cannot index {jtype(v)} with string ({json.dumps(key)})")
    if isinstance(v, list):
        k = int(key)
        if k < 0:
            k += len(v)
        return v[k] if 0 <= k < len(v) else None
    raise PathError(f"Cannot index {jtype(v)} with number ({key})")


class PathSyntaxError(PathError):
    pass


# jq's identifiers and indexes are ASCII only.
_DIGITS = frozenset("0123456789")
_IDENT_START = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_")
_IDENT = _IDENT_START | _DIGITS


def _parse_path(src):
    pos = 0
    n = len(src)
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
                    # A lone ".": the identity, with or without ?.
                    opt()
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
    return steps


def values(path, doc):
    """The values the jq path gives on doc, in order. PathSyntaxError for a
    path this does not read; PathError when the path fails on the doc."""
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
                    raise PathError(f"Cannot iterate over {jtype(v)}")
            except PathError:
                if not optional:
                    raise
        vals = nxt
    return vals
