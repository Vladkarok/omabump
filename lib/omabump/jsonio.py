"""JSON at the boundary: a file or a command's answer read as one JSON
document, and a value written as text. What a document means is its
model's (state.Status, apps.App, settings.Settings, ...): this only reads
and writes."""

import json
import re

_SURROGATE = re.compile("[\ud800-\udfff]")


class JsonError(ValueError):
    """Not one JSON document, or a file that cannot be read."""


def loads(text):
    """The one JSON document of the text, or JsonError."""
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as e:
        raise JsonError(str(e)) from None


def _no_constant(name):
    raise ValueError(f"{name} is not JSON")


def loads_strict(data):
    """The one JSON document of the bytes, which must be UTF-8 and hold no
    NaN or Infinity (Python reads both), or JsonError."""
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError) as e:
        raise JsonError(str(e)) from None


def decode(data):
    """Bytes as text: UTF-8, an invalid sequence as U+FFFD."""
    return data.decode("utf-8", "replace")


def read(path, limit=None):
    """The one JSON document in the file (its first limit bytes), or
    JsonError when it cannot be read or holds anything else."""
    try:
        with open(path, "rb") as f:
            data = f.read() if limit is None else f.read(limit)
    except OSError as e:
        raise JsonError(e.strerror or str(e)) from None
    return loads(decode(data))


def read_object(path):
    """read, for a file that must hold one object: {} when it is missing,
    unreadable or holds anything else."""
    try:
        doc = read(path)
    except JsonError:
        return {}
    return doc if isinstance(doc, dict) else {}


def compact(value):
    """One line of JSON, for a message."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def pretty(value):
    """Indented JSON with a final newline, as the state files are written.
    A lone surrogate (from bytes that were no UTF-8) is written as U+FFFD,
    so the file is always UTF-8."""
    return _SURROGATE.sub("�", json.dumps(value, ensure_ascii=False, indent=2)) + "\n"
