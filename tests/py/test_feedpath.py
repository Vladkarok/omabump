"""omabump.feedpath: a json feed's documents and its path."""

import unittest

from omabump import feedpath


def one(text):
    docs = feedpath.documents(text)
    assert len(docs) == 1, docs
    return docs[0]


class Documents(unittest.TestCase):
    def test_several_documents(self):
        self.assertEqual(feedpath.documents('1 {"a":2}\n[3]'), [1, {"a": 2}, [3]])
        self.assertEqual(feedpath.documents(" \n"), [])

    def test_not_json(self):
        with self.assertRaises(feedpath.PathError):
            feedpath.documents("{")

    def test_a_number_keeps_its_literal(self):
        doc = one('{"a": 1.10, "b": 100, "c": 1e2, "d": -0.0}')
        self.assertEqual([feedpath.text(doc[k]) for k in "abcd"], ["1.10", "100", "1E+2", "-0.0"])

    def test_text_of_other_values(self):
        self.assertEqual(feedpath.text("1.2"), "1.2")
        self.assertEqual(feedpath.text({"a": 1}), '{"a":1}')
        self.assertEqual(feedpath.text(True), "true")


class Paths(unittest.TestCase):
    def test_forms(self):
        doc = one('{"a": {"b c": [10, 20]}, "v": "1.2"}')
        self.assertEqual(list(feedpath.values(".v", doc)), ["1.2"])
        self.assertEqual(list(feedpath.values('.a."b c"[1]', doc)), [20])
        self.assertEqual(list(feedpath.values('.a["b c"][]', doc)), [10, 20])
        self.assertEqual(list(feedpath.values('.a | ."b c" | .[-1]', doc)), [20])

    def test_index_errors_as_jq(self):
        with self.assertRaisesRegex(feedpath.PathError, r'Cannot index string with string \("url"\)'):
            feedpath.index("x", "url")

    def test_optional_is_per_step(self):
        # jq 1.8: ? covers its own index, not the path before it.
        doc = [{"a": 1}, 2, {"a": 3}]
        self.assertEqual(list(feedpath.values(".[].a?", doc)), [1, 3])
        with self.assertRaises(feedpath.PathError):
            list(feedpath.values(".x.b?", doc))

    def test_ascii_names_only(self):
        for path in (".версія", ".[٠]", ".a.é"):
            with self.assertRaises(feedpath.PathSyntaxError):
                list(feedpath.values(path, {"a": {}}))
        self.assertEqual(list(feedpath.values(".a_1.b2", {"a_1": {"b2": 5}})), [5])

    def test_unsupported_syntax(self):
        with self.assertRaises(feedpath.PathError):
            list(feedpath.values(".a | length", {}))


if __name__ == "__main__":
    unittest.main()
