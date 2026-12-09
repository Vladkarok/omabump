"""TAP output: numbered ok / not ok lines, a failure's diagnostics indented
under it as "#   " comments, and TODO lines that never fail."""


def head(text, n):
    return "\n".join(text.split("\n")[:n]).rstrip("\n")


def tail(text, n):
    return "\n".join(text.split("\n")[-n:])


class Tap:
    def __init__(self):
        self.n = 0
        print("TAP version 13")

    def line(self, ok, what, detail="", *, todo=False):
        """One test line. A failure prints the first lines of detail under it
        (fewer for a TODO, a suspected plugin bug that fails nothing)."""
        self.n += 1
        if todo:
            print(f"ok {self.n} - {what} # TODO plugin: passes now" if ok else f"not ok {self.n} - {what} # TODO plugin")
        else:
            print(f"{'ok' if ok else 'not ok'} {self.n} - {what}")
        if not ok and detail:
            for line in head(detail, 8 if todo else 15).split("\n"):
                print(f"#   {line}")

    def plan(self):
        print(f"1..{self.n}")
