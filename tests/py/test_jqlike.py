"""omabump.jqlike: JSON read and written as jq 1.8 does."""

import shutil
import subprocess
import unittest

from omabump import jqlike


class Numbers(unittest.TestCase):
    def test_literals_keep_their_form(self):
        doc = jqlike.loads_one('{"a": 1.10, "b": 100, "c": 1e2, "d": -0.0}')
        self.assertEqual(jqlike.dumps(doc), '{"a":1.10,"b":100,"c":1E+2,"d":-0.0}')

    def test_tostring_of_a_number(self):
        self.assertEqual(jqlike.tostring(jqlike.loads_one("1.50")), "1.50")


class Writing(unittest.TestCase):
    def test_escapes(self):
        self.assertEqual(jqlike.dumps("a\x7f\x01\n\t\"\\é"), '"a\\u007f\\u0001\\n\\t\\"\\\\é"')

    def test_pretty_is_jq_dot(self):
        self.assertEqual(jqlike.pretty({"a": [1, {}], "b": []}), '{\n  "a": [\n    1,\n    {}\n  ],\n  "b": []\n}\n')

    def test_raw(self):
        self.assertEqual(jqlike.raw("x"), "x")
        self.assertEqual(jqlike.raw([1]), "[\n  1\n]")

    @unittest.skipIf(shutil.which("jq") is None, "no jq")
    def test_pretty_matches_jq(self):
        text = '{"x": [1, 2.50, "é\\u0001", {"y": null, "z": true}], "w": {}, "v": 1e100}'
        want = subprocess.run(["jq", "."], input=text, capture_output=True, text=True, check=True).stdout
        self.assertEqual(jqlike.pretty(jqlike.loads_one(text)), want)


class Reading(unittest.TestCase):
    def test_several_documents(self):
        self.assertEqual(jqlike.loads_all('1 {"a":2}\n[3]'), [1, {"a": 2}, [3]])

    def test_not_json(self):
        with self.assertRaises(jqlike.JqError):
            jqlike.loads_all("{")

    def test_index_errors_as_jq(self):
        with self.assertRaisesRegex(jqlike.JqError, r'Cannot index string with string \("url"\)'):
            jqlike.index("x", "url")


class Paths(unittest.TestCase):
    def test_forms(self):
        doc = jqlike.loads_one('{"a": {"b c": [10, 20]}, "v": "1.2"}')
        self.assertEqual(list(jqlike.path_values(".v", doc)), ["1.2"])
        self.assertEqual(list(jqlike.path_values('.a."b c"[1]', doc)), [20])
        self.assertEqual(list(jqlike.path_values('.a["b c"][]', doc)), [10, 20])

    def test_optional_is_per_step(self):
        # jq 1.8: ? covers its own index, not the path before it.
        doc = [{"a": 1}, 2, {"a": 3}]
        self.assertEqual(list(jqlike.path_values(".[].a?", doc)), [1, 3])
        with self.assertRaises(jqlike.JqError):
            list(jqlike.path_values(".x.b?", doc))

    def test_ascii_names_only(self):
        for path in (".\u0432\u0435\u0440\u0441\u0456\u044f", ".[\u0660]", ".a.\u00e9"):
            with self.assertRaises(jqlike.PathSyntaxError):
                list(jqlike.path_values(path, {"a": {}}))
        self.assertEqual(list(jqlike.path_values(".a_1.b2", {"a_1": {"b2": 5}})), [5])

    def test_unsupported_syntax(self):
        with self.assertRaises(jqlike.JqError):
            list(jqlike.path_values(".a | length", {}))
