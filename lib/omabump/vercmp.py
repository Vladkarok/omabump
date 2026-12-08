"""pacman's version comparison, alpm_pkg_vercmp, in process.

The bash checker runs `vercmp` for every comparison (about 130 processes a
check). This is libalpm's algorithm (lib/libalpm/version.c: parseEVR and
rpmvercmp) on the strings' bytes, with C's isdigit, isalpha and isalnum:
ASCII only, so a byte of a multibyte character is a separator, as in C.
tests/py/test_vercmp.py holds it to the real vercmp over many pairs.
"""


def _isdigit(c):
    return 48 <= c <= 57


def _isalpha(c):
    return 65 <= c <= 90 or 97 <= c <= 122


def _isalnum(c):
    return _isdigit(c) or _isalpha(c)


def _rpmvercmp(a, b):
    if a == b:
        return 0
    la, lb = len(a), len(b)
    one = two = 0
    ptr1 = ptr2 = 0
    while one < la and two < lb:
        while one < la and not _isalnum(a[one]):
            one += 1
        while two < lb and not _isalnum(b[two]):
            two += 1
        if not (one < la and two < lb):
            break
        # Separators of different lengths decide.
        if one - ptr1 != two - ptr2:
            return -1 if one - ptr1 < two - ptr2 else 1
        ptr1, ptr2 = one, two
        if _isdigit(a[ptr1]):
            while ptr1 < la and _isdigit(a[ptr1]):
                ptr1 += 1
            while ptr2 < lb and _isdigit(b[ptr2]):
                ptr2 += 1
            isnum = True
        else:
            while ptr1 < la and _isalpha(a[ptr1]):
                ptr1 += 1
            while ptr2 < lb and _isalpha(b[ptr2]):
                ptr2 += 1
            isnum = False
        if one == ptr1:
            return -1
        if two == ptr2:
            return 1 if isnum else -1
        s1, s2 = a[one:ptr1], b[two:ptr2]
        if isnum:
            s1 = s1.lstrip(b"0")
            s2 = s2.lstrip(b"0")
            if len(s1) > len(s2):
                return 1
            if len(s2) > len(s1):
                return -1
        if s1 != s2:
            return -1 if s1 < s2 else 1
        one, two = ptr1, ptr2
    if one >= la and two >= lb:
        return 0
    c1 = a[one] if one < la else None
    c2 = b[two] if two < lb else None
    if (c1 is None and not (c2 is not None and _isalpha(c2))) or (c1 is not None and _isalpha(c1)):
        return -1
    return 1


def _parse_evr(s):
    i = 0
    n = len(s)
    while i < n and _isdigit(s[i]):
        i += 1
    dash = s.rfind(b"-", i)
    if i < n and s[i] == 58:  # ":"
        epoch = s[:i] or b"0"
        start = i + 1
    else:
        epoch = b"0"
        start = 0
    if dash >= 0:
        version = s[start:dash]
        release = s[dash + 1:]
    else:
        version = s[start:]
        release = None
    return epoch, version, release


def _bytes(s):
    if isinstance(s, bytes):
        return s
    return s.encode("utf-8", "surrogateescape")


def vercmp(a, b):
    """-1, 0 or 1: a older than, the same as, or newer than b."""
    a, b = _bytes(a), _bytes(b)
    # C strings end at the first NUL, as vercmp's arguments do.
    a, b = a.split(b"\0", 1)[0], b.split(b"\0", 1)[0]
    if a == b:
        return 0
    e1, v1, r1 = _parse_evr(a)
    e2, v2, r2 = _parse_evr(b)
    ret = _rpmvercmp(e1, e2)
    if ret == 0:
        ret = _rpmvercmp(v1, v2)
        if ret == 0 and r1 is not None and r2 is not None:
            ret = _rpmvercmp(r1, r2)
    return ret


def newer(a, b):
    """True when a is newer than b (omabump-common's newer)."""
    return vercmp(a, b) > 0
