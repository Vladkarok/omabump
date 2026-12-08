"""vercmp, as pacman's libalpm compares versions (alpm_pkg_vercmp).

The runner installs this as vercmp only where the host has no vercmp of
its own (pacman's): prints -1, 0 or 1 for <a> against <b>.
"""
import sys


def _rpmvercmp(a, b):
    if a == b:
        return 0
    one = two = 0
    p1 = p2 = 0
    while one < len(a) and two < len(b):
        while one < len(a) and not a[one].isalnum():
            one += 1
        while two < len(b) and not b[two].isalnum():
            two += 1
        if one >= len(a) or two >= len(b):
            break
        if one - p1 != two - p2:
            return -1 if one - p1 < two - p2 else 1
        p1, p2 = one, two
        if a[p1].isdigit():
            while p1 < len(a) and a[p1].isdigit():
                p1 += 1
            while p2 < len(b) and b[p2].isdigit():
                p2 += 1
            isnum = True
        else:
            while p1 < len(a) and a[p1].isalpha():
                p1 += 1
            while p2 < len(b) and b[p2].isalpha():
                p2 += 1
            isnum = False
        s1, s2 = a[one:p1], b[two:p2]
        if not s2:
            return 1 if isnum else -1
        if isnum:
            s1, s2 = s1.lstrip("0"), s2.lstrip("0")
            if len(s1) != len(s2):
                return 1 if len(s1) > len(s2) else -1
        if s1 != s2:
            return -1 if s1 < s2 else 1
        one, two = p1, p2
    if one >= len(a) and two >= len(b):
        return 0
    rest1 = a[one] if one < len(a) else ""
    rest2 = b[two] if two < len(b) else ""
    if (not rest1 and not rest2.isalpha()) or rest1.isalpha():
        return -1
    return 1


def _evr(s):
    i = 0
    while i < len(s) and s[i].isdigit():
        i += 1
    dash = s.rfind("-", i)
    release = None
    if dash >= 0:
        release = s[dash + 1:]
        s = s[:dash]
    if i < len(s) and s[i] == ":":
        epoch, version = s[:i] or "0", s[i + 1:]
    else:
        epoch, version = "0", s
    return epoch, version, release


def vercmp(a, b):
    if a == b:
        return 0
    e1, v1, r1 = _evr(a)
    e2, v2, r2 = _evr(b)
    ret = _rpmvercmp(e1, e2)
    if ret == 0:
        ret = _rpmvercmp(v1, v2)
        if ret == 0 and r1 is not None and r2 is not None:
            ret = _rpmvercmp(r1, r2)
    return ret


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("usage: vercmp <ver1> <ver2>", file=sys.stderr)
        sys.exit(1)
    print(vercmp(sys.argv[1], sys.argv[2]))
