"""Notes as parts and notifications in the user's language: say, part,
parts_cat and say_parts."""

import os
import re
import stat
import time

from . import jsonio
from .text import SPACE, clean_text

I18N_MAX_BYTES = 262144
_CODE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2})?")
_HOLE = re.compile(r"%([0-9]+)")

NOT_CHECKED = [{"key": "note.notChecked", "args": []}]


def part(key, *args):
    """One clause of a note: [{key, args}], each argument clean_text'ed."""
    return [{"key": key, "args": [clean_text(a) for a in args]}]


def parts_cat(*parts):
    """The clauses of several notes in order, as one note."""
    return [p for clauses in parts for p in clauses]


def language(path):
    """The language code, as Commons.I18n reads it, else en."""
    code = ""
    try:
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode) and st.st_size <= 64:
            with open(path, "rb") as f:
                code = f.read(64).replace(b"\0", b"").decode("utf-8", "surrogateescape")
    except OSError:
        code = ""
    code = code.rstrip("\n").strip(SPACE)
    return code if _CODE.fullmatch(code) else "en"


def catalog(i18n_dir, code):
    path = os.path.join(i18n_dir, code + ".json")
    try:
        st = os.lstat(path)
    except OSError:
        return {}
    if not stat.S_ISREG(st.st_mode) or st.st_size > I18N_MAX_BYTES:
        return {}
    try:
        doc = jsonio.read(path, I18N_MAX_BYTES)
    except jsonio.JsonError:
        return {}
    if not isinstance(doc, dict):
        return {}
    return {k: v for k, v in doc.items() if isinstance(v, str) and v != ""}


def fill(s, args):
    """The holes %1..%n filled in one pass; a hole with no argument stays."""
    def sub(m):
        i = int(m.group(1))
        if 1 <= i <= len(args):
            return str(args[i - 1])
        return "%" + m.group(1)
    return _HOLE.sub(sub, s)


class Catalog:
    """The strings say reads: the language's over its base language's
    over English's, loaded on first use."""

    def __init__(self, i18n_dir, language_file):
        self.i18n_dir = i18n_dir
        self.language_file = language_file
        self._strings = None

    @property
    def strings(self):
        if self._strings is None:
            code = language(self.language_file)
            base = code.split("-", 1)[0]
            s = dict(catalog(self.i18n_dir, "en"))
            if base != code and base != "en":
                s.update(catalog(self.i18n_dir, base))
            if code != "en":
                s.update(catalog(self.i18n_dir, code))
            self._strings = s
        return self._strings

    def say(self, key, *args):
        s = self.strings.get(key, key)
        return fill(s, list(args))[:1000]

    def say_parts(self, parts):
        """The note in the language, its clauses joined by "; ". An
        argument is a string, {date: epoch seconds} or {parts: [...]}, a
        whole note (as the rows' views have them, lib/omabump/view.py)."""
        out = []
        for p in parts:
            k = p.get("key")
            args = []
            for a in p.get("args") or []:
                if isinstance(a, dict) and isinstance(a.get("parts"), list):
                    args.append(self.say_parts(a["parts"]))
                elif isinstance(a, dict):
                    args.append(time.strftime("%b %-d %H:%M", time.localtime(int(a.get("date")))))
                else:
                    args.append(a)
            out.append(fill(self.strings.get(k, k) if isinstance(k, str) else jsonio.compact(k), args))
        return "; ".join(out)
