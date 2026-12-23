"""What the panel shows of each row: its view, made from the facts
status.json holds when it is written (state.Status.to_json). The check's
failures, which the checker retries by, are state's.

The checker, the local refresh and the installer read a row's facts
(installed, latest, updateAvailable, ...); the panel reads its view and
nothing else of it, so every decision about a row is made here, once: its
section, the actions it offers, its second line, its card and what each
of its buttons says. A text is a string, or a part ({key, args}, as
i18n.part makes them) that the panel words in the user's language; a
list of parts reads as its clauses joined by "; ". An argument is a
string, {date: epoch seconds}, or {parts: [...]} for a whole note.

What the user's settings change between checks (mute, skip, Show CLI
tools, Build now's setting) stays the panel's: the view says what each
needs (newer, skipped, skipOver)."""

import re

from .apps import SECTIONS, route
from .i18n import part
from .row import Stored
from .text import notes_url_ok, skip_version_ok


class _Row:
    """A row's facts as the view reads them (a Stored), and what follows
    from them."""

    def __init__(self, s):
        self.s = s
        self.pkg = s.pkg
        self.route = route(s.source)
        self.name = s.installed_name
        self.installed = s.installed
        self.latest = s.latest
        self.error = s.error
        self.repo = s.repo_version
        self.itself = s.self_updating
        self.update = s.update
        # A copy that updates itself has no Update, Switch or Build now,
        # whatever else the row says.
        self.updatable = self.update and s.installable and not self.itself
        self.ahead = s.ahead and not self.itself
        self.ahead_only = self.ahead and not self.updatable
        self.buildable = self.ahead and s.buildable
        self.switchable = s.switchable and not self.itself and not self.updatable
        self.rollback = s.rollback_version if (not self.itself and s.rollback_version) else ""
        # Update and Build now both: Update installs the repo's version,
        # older than the row's newest, the vendor's.
        self.both = self.updatable and self.ahead and self.repo != ""
        self.offered = self._offered()
        # Version K stores when Update installs from the repo (matches
        # row_quiet and Rollback's skip_left); "" otherwise so the panel
        # falls back to latest.
        self.skip = self.repo if self.updatable and self.repo != "" else ""
        # The newest version is Omarchy's repo's: the card names the
        # repo's and the vendor's apart.
        self.repo_route = self.repo != "" or self.ahead
        self.note = s.note_parts
        self.build_note = s.build_note_parts
        self.switch_clause = self._switch_clause()

    def _offered(self):
        """The newer version the row shows, the one latest_tone colours:
        the row's newest, or, with the vendor ahead of the repo Update
        installs from, the repo's, with no pkgrel unless it is the only
        difference from the installed one."""
        if not self.both:
            return self.latest
        return self.repo if _short_version(self.repo) == _short_version(self.installed) else _short_version(self.repo)

    def _switch_clause(self):
        """Installed under another package name that the route installs by
        the row's pkg: Update switches, or Switch does at the same version."""
        if not self.s.switch_route or self.name in ("", self.pkg):
            return []
        if self.updatable:
            return part("row.switchClauseUpdate", self.name, self.pkg)
        if self.switchable:
            return part("row.switchClause", self.name, self.pkg)
        return []

    @property
    def newer(self):
        """What the newer version is: one Update installs, one only the
        vendor has (Build now's), one with no install path here, or none."""
        if not self.update:
            return ""
        if self.updatable:
            return "update"
        return "ahead" if self.ahead else "waiting"

    @property
    def latest_tone(self):
        """The colour of the newer version the row shows (offered): urgent
        for one Update installs, warning for one only the vendor has, else
        plain."""
        return {"update": "urgent", "ahead": "warning"}.get(self.newer, "plain")

    @property
    def section(self):
        s = self.s.section
        return s if s in SECTIONS else "desktop"

    @property
    def no_route(self):
        """A newer version the plugin cannot install (an indicator, a feed
        that failed with a newer version known), or a mise tool its request
        holds below a newer release. Not a row that has a way: one held for
        Omarchy's repo, ahead of it, updated by omarchy update or by itself,
        with Update off, or not checked yet."""
        s = self.s
        if (s.installable or self.route.own or s.held or self.ahead or s.omarchy_update or s.blocked or s.unchecked
                or self.itself):
            return False
        if self.update:
            return True
        return self.route.newest == "mise" and self.error == "" and self.latest not in ("", self.installed)

    def installed_text(self):
        """The installed version as the row shows it: no pkgrel, unless it
        is the only difference from the newer version (1.0.0-1 → 1.0.0-2);
        one that is no package's (a mise tool's, Omabump's own) as it is;
        a self-updating copy's as it is, or unknown."""
        if self.itself:
            return self.installed if self.installed else part("row.versionUnknown")[0]
        if not self.route.packaged:
            return self.installed
        short = _short_version(self.installed)
        return self.installed if self.update and short == _short_version(self.offered) else short

    def full_note(self):
        """The row's whole note: the switch clause, then the checker's."""
        return self.switch_clause + self.note

    def line(self):
        """The row's second line: its exception, if any. A release only
        the vendor has says why Build now cannot run for it (a release-age
        hold by its end alone), else the note's first clause, of a switch
        only the name it is installed as, else that the vendor is ahead of
        the version Update installs."""
        if self.error:
            return part("row.checkFailed", self.error)
        if self.ahead_only and not self.buildable and self.build_note:
            return [_short(p) for p in self.build_note]
        if self.switch_clause:
            return part("row.installedAs", self.name)
        if self.note:
            return self.note[:1]
        if self.both:
            return part("row.vendorAhead", self.latest)
        if self.no_route:
            return part("row.noRoute")
        if self.s.stale:
            return part("row.lastKnown")
        return []

    def versions(self):
        """The card's versions, the installed one first. A tone is the
        row's own colour for the version: dim, plain, urgent (Update
        installs it), warning (only the vendor has it), or latest (as the
        row's "→ newest" reads, the view's latestTone; a panel of 0.6.0
        reads it so). newest marks the newest version's line."""
        out = []

        def add(label, value, tone):
            out.append({"label": label, "value": value, "tone": tone, "newest": False})
        installed = self.installed_text() if self.itself else self.installed
        # Installed under another package name: said here unless the
        # note's switch clause says it. A mise tool's or Omabump's own is
        # no package.
        as_other = (not self.itself and self.route.packaged and self.name not in ("", self.pkg)
                    and not self.switch_clause)
        if installed != "":
            add("tip.labelInstalled", part("tip.installedAs", installed, self.name)[0] if as_other else installed,
                "dim")
        if self.itself and self.name:
            add("tip.labelLocation", self.name, "dim")
        latest = self.latest
        if self.repo_route:
            vendor = self.s.vendor_version or (latest if self.s.version_from == "feed" else "")
            if self.repo:
                add("tip.labelRepo", self.repo, "urgent" if self.updatable else "plain")
            if vendor:
                add("tip.labelVendor", vendor, "warning" if self.ahead else "plain")
            if not self.repo and not vendor and latest:
                add("tip.labelNewest", latest, "latest")
        elif latest:
            frm = "" if self.route.own else self.s.version_from
            add({"mise": "tip.labelMise", "feed": "tip.labelVendor", "repo": "tip.labelRepo"}.get(frm, "tip.labelNewest"),
                latest, "latest")
        for v in reversed(out[1:]):
            if latest and v["value"] == latest:
                v["newest"] = True
                break
        return out

    def update_sentence(self):
        """What Update does on the row, by its route: of the version it
        names, the row's newest or the repo's."""
        key, version = self.route.update_tip
        if version == "repo" and not self.repo:
            key, version = "tip.update", "latest"
        return part(key, *({"latest": [self.latest], "repo": [self.repo]}.get(version, [])))

    def card_lines(self, pkgs_commit, notes_tip):
        """The card's sentences: why the check failed, the row's note once,
        then what each of the row's keys does, then, on a row with no
        Update, that there is none, or, on a current row with nothing else
        to say, how it updates."""
        lines = []

        def add(key, text):
            lines.append({"key": key, "text": text})
        if self.error:
            add("", part("row.checkFailed", self.error))
        # Switch says itself what it replaces.
        note = self.note if self.switchable else self.full_note()
        if note:
            add("", note)
        if self.updatable:
            add("Enter", self.update_sentence())
        if self.buildable:
            add("b", part("tip.buildAt", pkgs_commit[:7]) if pkgs_commit else part("tip.build"))
        if self.switchable:
            add("w", part("tip.switch", self.name, self.pkg))
        if notes_tip:
            add("n", notes_tip)
        if self.rollback:
            add("u", part("tip.rollback", self.rollback))
        if self.ahead and not self.buildable:
            # A reason the note already gives, every clause of it, is not
            # given twice.
            told = all(p in note for p in self.build_note)
            add("", part("tip.noBuild") if told else [{"key": "tip.noBuildWhy", "args": [{"parts": self.build_note}]}])
        if self.updatable:
            return lines
        s = self.s
        plain = []
        if self.itself:
            plain = [] if note else part("tip.self")
        elif self.route.own:
            plain = [] if s.installable else part("tip.pluginNoUpdate")
        elif self.update:
            plain = part("tip.noUpdate") if not s.held else [] if note else part("tip.noUpdateYet")
        elif not note and not self.error and not self.switchable:
            # A repo row tells it only while the repo has the app.
            tip = self.route.plain_tip
            plain = part(tip) if tip and (self.route.newest != "repo" or self.repo_route) else []
        if plain:
            add("", plain)
        return lines

    def notes(self):
        """The link to the release notes of the newer version the row
        offers, "" without one."""
        url = self.s.release_notes
        version = self.s.release_notes_version
        if not self.update or version == "" or version != self.latest or not notes_url_ok(url):
            return ""
        return url


def _short_version(version):
    """A package's version with no pkgrel."""
    return re.sub(r"-[0-9.]+\Z", "", version)


def _short(p):
    """A build note's clause on the row's second line: a release-age hold
    by its end alone, so the date fits; the card keeps it whole."""
    if isinstance(p, dict) and p.get("key") == "build.hold":
        args = p.get("args")
        if isinstance(args, list):
            return {"key": "build.holdShort", "args": args[1:2]}
    return p


# Each field of a view and what it holds: "string", "text" (a string or
# one part), "bool", "list" (line: parts; actions: strings) or "object"
# (tips: each a part; card). tests/py/test_view.py checks every view it
# makes against it. The panel takes a field of the kind of its own
# default (Model.emptyView), and a part in a text field (Model.textFields,
# worded by partText): tests/qml.sh holds both to this table.
VIEW_TYPES = {
    "label": "string", "section": "string", "listed": "bool", "icon": "string", "iconLight": "string",
    "installed": "text", "latest": "string", "newer": "string", "checking": "bool", "stale": "bool",
    "unchecked": "bool", "error": "string", "skipped": "bool", "skipOver": "string", "line": "list",
    "actions": "list", "tips": "object", "notes": "string", "rollback": "string", "card": "object",
    "latestTone": "string", "skippable": "bool", "offered": "string", "skip": "string",
}


def row_view(row, pkgs_commit=""):
    """The view of a status.json row (a dict of its facts), the panel's
    whole reading of it. pkgs_commit is the omarchy-pkgs commit Build now
    builds at."""
    s = Stored.read(row)
    v = _Row(s)
    # The buttons the row offers, in the order they show.
    actions = [a for a, on in (("update", v.updatable), ("build", v.buildable), ("switch", v.switchable)) if on]
    tips = {}
    if v.updatable:
        # On a repo row Update installs the repo's version, which a vendor
        # ahead of the repo makes other than the row's newest.
        if v.repo_route and v.repo:
            tips["update"] = part("row.updateTip", v.installed, v.repo)[0]
        else:
            tips["update"] = part("row.updateTip", v.installed_text(), v.latest)[0]
    if v.switchable:
        tips["switch"] = part("row.switchTip", v.name, v.pkg)[0]
    notes = v.notes()
    if notes:
        tips["notes"] = (part("row.changelogTip") if s.release_notes_changelog
                         else part("row.notesTip", v.latest))[0]
    if v.rollback:
        tips["rollback"] = part("row.rollbackTip", v.rollback)[0]
    checking, stale, unchecked = s.checking, s.stale, s.unchecked
    # A skip the last check could judge: not while it failed, is stale, is
    # being checked, was not checked or has no newest version.
    judged = not (checking or stale or unchecked or v.error or not v.latest)
    return {
        "label": s.label or v.pkg,
        "section": v.section,
        # Omabump's own row shows while a newer release exists or its
        # check failed.
        "listed": v.section != "plugin" or v.update or v.error != "",
        "icon": s.icon,
        "iconLight": s.icon_light,
        "installed": v.installed_text(),
        "latest": v.latest,
        "newer": v.newer,
        "checking": checking,
        "stale": stale,
        "unchecked": unchecked,
        "error": v.error,
        "skipped": s.skipped and v.update,
        "skipOver": s.skip_ended if judged else "",
        "line": v.line(),
        "actions": actions,
        "tips": tips,
        "notes": notes,
        "rollback": v.rollback,
        "card": {"versions": v.versions(), "lines": v.card_lines(pkgs_commit, [tips["notes"]] if notes else [])},
        # Added within schema 2, after 0.6.0: a panel of 0.6.0 ignores
        # them.
        "latestTone": v.latest_tone,
        # K may store the skip target version: one load_quiet reads.
        "skippable": skip_version_ok(v.skip or v.latest),
        # Added within schema 2, after 0.8.0: offered is the version Update
        # installs (shown on the row); skip is the repo full version K
        # stores whenever Update installs from the repo ("" otherwise,
        # falling back to latest).
        "offered": v.offered,
        "skip": v.skip,
    }
