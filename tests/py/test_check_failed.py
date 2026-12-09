"""omabump.state's failures of a check (failures, written into
status.json) and check_failed, by which the checker retries a failed
check: the failures and row errors that count, as the panel counts them
(tests/shared-rules.json holds the two to the same cases)."""

import unittest

from omabump import state


def status(apps, **fields):
    """A Status of these rows, each an object with a pkg as status_load
    keeps them."""
    return state.Status(apps=apps, **fields)


class Failures(unittest.TestCase):
    A = {"pkg": "a", "source": "repo", "ahead": True}
    B = {"pkg": "b", "source": "repo", "ahead": True}
    S = {"pkg": "s", "source": "mise", "selfUpdating": True}
    M = {"pkg": "mise:m", "source": "mise", "section": "cli"}
    V = {"pkg": "v", "source": "vendor-pkg"}
    ROWS = [A, B, S, M, V]

    def test_the_runs_then_omarchy_pkgs_then_mises(self):
        s = status(self.ROWS, run_error="r", omarchy_pkgs=state.OmarchyPkgs(error="p"), mise_error="m")
        self.assertEqual(state.failures(s), [{"text": "r", "rows": [], "cli": False},
                                             {"text": "p", "rows": ["a", "b"], "cli": False},
                                             {"text": "m", "rows": ["mise:m"], "cli": True}])

    def test_omarchy_pkgs_only_with_a_row_it_was_read_for(self):
        self.assertEqual(state.failures(status([self.V, self.M], omarchy_pkgs=state.OmarchyPkgs(error="p"))), [])
        self.assertEqual(state.failures(status([{"pkg": "a", "ahead": "true"}], omarchy_pkgs=state.OmarchyPkgs(error="p"))), [])

    def test_counts_unless_every_row_it_names_is_muted_or_hidden(self):
        f = {"text": "p", "rows": ["a", "b"], "cli": False}
        self.assertEqual([state.failure_counts(f, {"a", "b"}, [], True), state.failure_counts(f, {"a", "b"}, ["a"], True),
                          state.failure_counts(f, {"a", "b"}, ["a", "b"], True), state.failure_counts(f, {"c"}, [], True),
                          state.failure_counts({"text": "r", "rows": [], "cli": False}, set(), [], False),
                          state.failure_counts({"text": "m", "rows": [], "cli": True}, set(), [], False)],
                         [True, True, False, False, True, False])


class CheckFailed(unittest.TestCase):
    """check_failed, by which the checker retries a failed check: the
    failures and the row errors the panel counts, with these mutes and
    Show CLI tools."""

    def failed(self, apps=Failures.ROWS, muted=(), cli=True, **fields):
        return state.check_failed(status(list(apps), **fields), list(muted), cli)

    def test_nothing_failed(self):
        self.assertEqual([self.failed(), self.failed(apps=[])], [False, False])

    def test_the_runs_error_whatever_is_muted(self):
        self.assertEqual([self.failed(run_error="x"), self.failed(run_error="x", muted=["a", "b", "s", "mise:m", "v"])],
                         [True, True])

    def test_omarchy_pkgs_while_an_ahead_row_is_not_muted(self):
        pkgs = state.OmarchyPkgs(error="Could not fetch omarchy-pkgs")
        self.assertEqual([self.failed(omarchy_pkgs=pkgs), self.failed(omarchy_pkgs=pkgs, muted=["a"]), self.failed(omarchy_pkgs=pkgs, muted=["a", "b"]),
                          self.failed(omarchy_pkgs=pkgs, muted=["s"]), self.failed(omarchy_pkgs=pkgs, apps=[Failures.V]),
                          self.failed(omarchy_pkgs=pkgs, apps=[{"pkg": "c", "section": "cli", "ahead": True}], cli=False)],
                         [True, True, False, True, False, False])

    def test_mises_while_cli_tools_show_and_a_mise_row_is_not_muted(self):
        self.assertEqual([self.failed(mise_error="m"), self.failed(mise_error="m", cli=False),
                          self.failed(mise_error="m", muted=["mise:m"]), self.failed(mise_error="m", apps=[Failures.A])],
                         [True, False, False, True])

    def test_a_shown_unmuted_rows_error(self):
        def err(pkg, **kw):
            return self.failed(apps=[{**r, "error": "the feed timed out"} if r["pkg"] == pkg else r for r in Failures.ROWS], **kw)
        self.assertEqual([err("a"), err("a", muted=["a"]), err("s"), err("mise:m", cli=False), err("mise:m")],
                         [True, False, True, False, True])

    def test_an_error_that_is_no_string_or_empty(self):
        self.assertEqual([self.failed(apps=[{"pkg": "a", "error": e}]) for e in (5, False, [], "")],
                         [False, False, False, False])

    def test_a_check_still_marked_as_running(self):
        """Under the checker's lock no check runs, so the mark is a killed
        run's and earns a retry; the panel, which reads the file while
        checks run, shows a check running."""
        self.assertTrue(self.failed(checking=True))


if __name__ == "__main__":
    unittest.main()
