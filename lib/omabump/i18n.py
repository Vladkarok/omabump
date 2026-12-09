"""Notes as parts and notifications in the user's language: say, part,
parts_cat, say_parts, and english, which words a note's parts as
status.json's English fields and the terminal have them."""

import os
import re
import stat
import time

from . import jsonio
from .text import SPACE, clean_text

I18N_MAX_BYTES = 262144
_CODE = re.compile(r"[a-z]{2,3}(-[A-Za-z]{2})?")
_HOLE = re.compile(r"%([0-9]+)")
# The plugin's own catalogs, beside lib/.
I18N_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))), "i18n")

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
    over English's, loaded on first use. Without a language file, English
    alone."""

    def __init__(self, i18n_dir, language_file=None):
        self.i18n_dir = i18n_dir
        self.language_file = language_file
        self._strings = None

    @property
    def strings(self):
        if self._strings is None:
            code = "en" if self.language_file is None else language(self.language_file)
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
        whole note (as the rows' views have them, lib/omabump/view.py). A
        clause that is no object is left out, and args that are no list
        read as none (a note read back from a status.json written by
        hand)."""
        out = []
        for p in parts:
            if not isinstance(p, dict):
                continue
            k = p.get("key")
            given = p.get("args")
            args = []
            for a in given if isinstance(given, list) else []:
                if isinstance(a, dict) and isinstance(a.get("parts"), list):
                    args.append(self.say_parts(a["parts"]))
                elif isinstance(a, dict):
                    args.append(_date(a.get("date")))
                else:
                    args.append(a)
            out.append(fill(self.strings.get(k, k) if isinstance(k, str) else jsonio.compact(k), args))
        return "; ".join(out)


def _date(at):
    """A {date} argument as a note words it, "" for one that is no time."""
    if isinstance(at, bool) or not isinstance(at, int):
        return ""
    try:
        return time.strftime("%b %-d %H:%M", time.localtime(at))
    except (OverflowError, OSError, ValueError):
        return ""


_ENGLISH = Catalog(I18N_DIR)


def english(parts):
    """A note's parts worded in English (i18n/en.json): status.json's
    English fields (note, buildNote, holdClause, omarchyPkgs.note) and
    what the terminal says of a note."""
    return _ENGLISH.say_parts(parts)
