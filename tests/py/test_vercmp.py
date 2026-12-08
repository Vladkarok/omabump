"""omabump.vercmp against pacman's own vercmp."""

import itertools
import random
import shutil
import subprocess
import unittest

from omabump.vercmp import newer, vercmp

KNOWN = [
    ("1.0", "1.0", 0), ("1.0", "1.1", -1), ("1.1", "1.0", 1), ("1.0a", "1.0", -1), ("1.0", "1.0.1", -1),
    ("1:1.0", "2.0", 1), ("1.0-1", "1.0-2", -1), ("1.0-2", "1.0", 0), ("2.0rc1", "2.0", -1),
    ("1.0.0-beta.1", "1.0.0", 0), ("v1.0", "1.0", -1), ("0:1.0", "1.0", 0), ("1..0", "1.0", 1),
    ("1.0_1", "1.0.1", 0), ("10", "9", 1), ("010", "10", 0), ("1.a", "1.1", -1), ("é1", "1", 1),
]

PIECES = ["", "0", "1", "2", "10", "01", "a", "b", "rc", "alpha", ".", "..", "-", ":", "_", "+", "~", "1:", "é"]


def pairs(n, seed):
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        a = "".join(rnd.choice(PIECES) for _ in range(rnd.randint(1, 5)))
        b = "".join(rnd.choice(PIECES) for _ in range(rnd.randint(1, 5)))
        out.append((a, b))
    return out


class Known(unittest.TestCase):
    def test_known_pairs(self):
        for a, b, want in KNOWN:
            self.assertEqual(vercmp(a, b), want, (a, b))

    def test_newer_is_strict(self):
        self.assertTrue(newer("1.1", "1.0"))
        self.assertFalse(newer("1.0", "1.0"))
        self.assertFalse(newer("1.0", "1.1"))


@unittest.skipIf(shutil.which("vercmp") is None, "no vercmp on this machine")
class AgainstPacman(unittest.TestCase):
    def test_many_pairs_agree_with_vercmp(self):
        cases = pairs(400, 7) + [(a, b) for a, b, _ in KNOWN] + list(itertools.product(["1.0", "1:1.0", "1.0-1"],
                                                                                        repeat=2))
        script = "".join(f"vercmp {_q(a)} {_q(b)}\n" for a, b in cases)
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True,
                             stdin=subprocess.DEVNULL, timeout=120).stdout.split()
        bad = [(a, b, int(o), vercmp(a, b)) for (a, b), o in zip(cases, out) if max(-1, min(1, int(o))) != vercmp(a, b)]
        self.assertEqual(len(out), len(cases))
        self.assertEqual(bad, [])


def _q(s):
    return "'" + s.replace("'", "'\\''") + "'"
