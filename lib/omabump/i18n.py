"""Notes as parts and notifications in the user's language (the text in
the user's language section of omabump-common: say, part, parts_cat,
say_parts)."""

import os
import re
import stat
import time

from . import jqlike
from .text import SPACE, clean_text

I18N_MAX_BYTES = 262144
_CODE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2})?")
_HOLE = re.compile(r"%([0-9]+)")

NOT_CHECKED = [{"key": "note.notChecked", "args": []}]


def part(key, *args):
    """One clause of a note: [{key, args}], each argument clean_text'ed."""
    return [{"key": key, "args": [clean_text(a) for a in args]}]


def parts_cat(*parts):
    """The clauses in order as one list; None (a note whose parts are not
    known) when any of them is None. "" or [] adds nothing."""
    out = []
    for p in parts:
        if p is None:
            return None
        if p == "":
            continue
        out.extend(p)
    return out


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
        docs = jqlike.loads_all(jqlike.read_file(path, I18N_MAX_BYTES) or "")
    except jqlike.JqError:
        return {}
    if len(docs) != 1 or not isinstance(docs[0], dict):
        return {}
    return {k: v for k, v in docs[0].items() if isinstance(v, str) and v != ""}


def fill(s, args):
    """The holes %1..%n filled in one pass; a hole with no argument stays."""
    def sub(m):
        i = int(m.group(1))
        if 1 <= i <= len(args):
            return jqlike.tostring(args[i - 1])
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
        return jqlike.subst(fill(s, list(args))[:1000])

    def say_parts(self, parts):
        """The note in the language, its clauses joined by "; "."""
        out = []
        for p in parts or []:
            k = p.get("key")
            args = []
            for a in p.get("args") or []:
                if isinstance(a, dict):
                    args.append(time.strftime("%b %-d %H:%M", time.localtime(int(a.get("date")))))
                else:
                    args.append(a)
            out.append(fill(self.strings.get(k, k) if isinstance(k, str) else jqlike.tostring(k), args))
        return jqlike.subst("; ".join(out))
