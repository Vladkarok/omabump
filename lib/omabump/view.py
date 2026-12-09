"""What the panel shows: each row's view and the check's failures, made
from the facts status.json holds when it is written (state.Status.to_json).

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
needs (newer, skipped, skipOver, the rows a failure is about)."""

import re

from .i18n import part
from .text import notes_url_ok

SECTIONS = ("desktop", "cli", "plugin")


def _text(row, key):
    v = row.get(key)
    return v if isinstance(v, str) else ""


def _flag(row, key):
    return row.get(key) is True


def _parts(v):
    """A row's parts ({key, args}); anything else in the list is dropped."""
    return [p for p in v if isinstance(p, dict) and isinstance(p.get("key"), str)] if isinstance(v, list) else []


class _Row:
    """A row's facts as the view reads them, and what follows from them."""

    def __init__(self, r):
        self.r = r
        self.pkg = r["pkg"]
        self.source = _text(r, "source")
        self.name = _text(r, "installedName")
        self.installed = _text(r, "installed")
        self.latest = _text(r, "latest")
        self.error = _text(r, "error")
        self.repo = _text(r, "repoVersion")
        self.itself = _flag(r, "selfUpdating")
        self.update = _flag(r, "updateAvailable")
        # A copy that updates itself has no Update, Switch or Build now,
        # whatever else the row says.
        self.updatable = self.update and _flag(r, "installable") and not self.itself
        self.ahead = _flag(r, "ahead") and not self.itself
        self.ahead_only = self.ahead and not self.updatable
        self.buildable = self.ahead and _flag(r, "buildable")
        self.switchable = _flag(r, "switchable") and not self.itself and not self.updatable
        # The newest version is Omarchy's repo's: the card names the
        # repo's and the vendor's apart.
        self.repo_route = self.repo != "" or self.ahead
        self.note = _parts(r.get("noteParts"))
        self.build_note = _parts(r.get("buildNoteParts"))
        self.switch_clause = self._switch_clause()

    def _switch_clause(self):
        """Installed under another package name that the route installs by
        the row's pkg: Update switches, or Switch does at the same version."""
        if not _flag(self.r, "switchRoute") or self.name in ("", self.pkg):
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
    def section(self):
        s = self.r.get("section")
        return s if s in SECTIONS else "desktop"

    @property
    def no_route(self):
        """A newer version the plugin cannot install (an indicator, a feed
        that failed with a newer version known), or a mise tool its request
        holds below a newer release. Not a row that has a way: one held for
        Omarchy's repo, ahead of it, updated by omarchy update or by itself,
        with Update off, or not checked yet."""
        r = self.r
        if (_flag(r, "installable") or self.source == "self" or _flag(r, "held") or self.ahead
                or _flag(r, "omarchyUpdate") or _flag(r, "blocked") or _flag(r, "unchecked") or self.itself):
            return False
        if self.update:
            return True
        return self.source == "mise" and self.error == "" and self.latest not in ("", self.installed)

    def installed_text(self):
        """The installed version as the row shows it: no pkgrel, unless it
        is the only difference; a mise tool's as it is; a self-updating
        copy's as it is, or unknown."""
        if self.itself:
            return self.installed if self.installed else part("row.versionUnknown")[0]
        if self.source == "mise":
            return self.installed
        short = re.sub(r"-[0-9.]+\Z", "", self.installed)
        return self.installed if self.update and short == self.latest else short

    def full_note(self):
        """The row's whole note: the switch clause, then the checker's."""
        return self.switch_clause + self.note

    def line(self):
        """The row's second line: its exception, if any. A release only
        the vendor has says why Build now cannot run for it (a release-age
        hold by its end alone), else the note's first clause, of a switch
        only the name it is installed as."""
        if self.error:
            return part("row.checkFailed", self.error)
        if self.ahead_only and not self.buildable and self.build_note:
            return [_short(p) for p in self.build_note]
        if self.switch_clause:
            return part("row.installedAs", self.name)
        if self.note:
            return self.note[:1]
        if self.no_route:
            return part("row.noRoute")
        if _flag(self.r, "stale"):
            return part("row.lastKnown")
        return []

    def versions(self):
        """The card's versions, the installed one first. A tone is the
        row's own colour for the version: dim, plain, urgent (Update
        installs it), warning (only the vendor has it), or latest (as the
        row's "→ newest" reads). newest marks the newest version's line."""
        out = []

        def add(label, value, tone):
            out.append({"label": label, "value": value, "tone": tone, "newest": False})
        installed = self.installed_text() if self.itself else self.installed
        # Installed under another package name: said here unless the
        # note's switch clause says it. A mise tool's or Omabump's own is
        # no package.
        as_other = (not self.itself and self.source not in ("mise", "self") and self.name not in ("", self.pkg)
                    and not self.switch_clause)
        if installed != "":
            add("tip.labelInstalled", part("tip.installedAs", installed, self.name)[0] if as_other else installed,
                "dim")
        if self.itself and self.name:
            add("tip.labelLocation", self.name, "dim")
        latest = self.latest
        if self.repo_route:
            vendor = _text(self.r, "vendorVersion") or (latest if _text(self.r, "versionFrom") == "feed" else "")
            if self.repo:
                add("tip.labelRepo", self.repo, "urgent" if self.updatable else "plain")
            if vendor:
                add("tip.labelVendor", vendor, "warning" if self.ahead else "plain")
            if not self.repo and not vendor and latest:
                add("tip.labelNewest", latest, "latest")
        elif latest:
            frm = "" if self.source == "self" else _text(self.r, "versionFrom")
            add({"mise": "tip.labelMise", "feed": "tip.labelVendor", "repo": "tip.labelRepo"}.get(frm, "tip.labelNewest"),
                latest, "latest")
        for v in reversed(out[1:]):
            if latest and v["value"] == latest:
                v["newest"] = True
                break
        return out

    def update_sentence(self):
        """What Update does on the row, by its route."""
        if self.source == "self":
            return part("tip.updatePlugin")
        if self.source == "mise":
            return part("tip.updateMise")
        if self.repo_route and self.repo:
            return part("tip.updateRepo", self.repo)
        if self.source == "vendor-pkg":
            return part("tip.updateVendorPkg", self.latest)
        return part("tip.update", self.latest)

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
        if self.ahead and not self.buildable:
            # A reason the note already gives, every clause of it, is not
            # given twice.
            told = all(p in note for p in self.build_note)
            add("", part("tip.noBuild") if told else [{"key": "tip.noBuildWhy", "args": [{"parts": self.build_note}]}])
        if self.updatable:
            return lines
        r = self.r
        plain = []
        if self.itself:
            plain = [] if note else part("tip.self")
        elif self.source == "self":
            plain = [] if _flag(r, "installable") else part("tip.pluginNoUpdate")
        elif self.update:
            plain = part("tip.noUpdate") if not _flag(r, "held") else [] if note else part("tip.noUpdateYet")
        elif not note and not self.error and not self.switchable:
            plain = (part("tip.mise") if self.source == "mise" else part("tip.vendorPkg")
                     if self.source == "vendor-pkg" else part("tip.repo") if self.repo_route else [])
        if plain:
            add("", plain)
        return lines

    def notes(self):
        """The link to the release notes of the newer version the row
        offers, "" without one."""
        url = _text(self.r, "releaseNotes")
        version = _text(self.r, "releaseNotesVersion")
        if not self.update or version == "" or version != self.latest or not notes_url_ok(url):
            return ""
        return url


def _short(p):
    """A build note's clause on the row's second line: a release-age hold
    by its end alone, so the date fits; the card keeps it whole."""
    if p.get("key") == "build.hold":
        args = p.get("args") or []
        return {"key": "build.holdShort", "args": args[1:2]}
    return p


def row_view(row, pkgs_commit=""):
    """The view of a status.json row (a dict of its facts), the panel's
    whole reading of it. pkgs_commit is the omarchy-pkgs commit Build now
    builds at."""
    v = _Row(row)
    r = row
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
        tips["notes"] = (part("row.changelogTip") if _flag(r, "releaseNotesChangelog")
                         else part("row.notesTip", v.latest))[0]
    checking, stale, unchecked = _flag(r, "checking"), _flag(r, "stale"), _flag(r, "unchecked")
    # A skip the last check could judge: not while it failed, is stale, is
    # being checked, was not checked or has no newest version.
    judged = not (checking or stale or unchecked or v.error or not v.latest)
    return {
        "label": _text(r, "label") or v.pkg,
        "section": v.section,
        # Omabump's own row shows while a newer release exists or its
        # check failed.
        "listed": v.section != "plugin" or v.update or v.error != "",
        "icon": _text(r, "icon"),
        "iconLight": _text(r, "iconLight"),
        "installed": v.installed_text(),
        "latest": v.latest,
        "newer": v.newer,
        "checking": checking,
        "stale": stale,
        "unchecked": unchecked,
        "error": v.error,
        "skipped": _flag(r, "skipped") and v.update,
        "skipOver": _text(r, "skipEnded") if judged else "",
        "line": v.line(),
        "actions": actions,
        "tips": tips,
        "notes": notes,
        "card": {"versions": v.versions(), "lines": v.card_lines(pkgs_commit, [tips["notes"]] if notes else [])},
    }


def failures(status):
    """Why the check failed as a whole, first first: each {text, rows,
    cli}. It counts unless every row in rows (none: it is about the whole
    check) is muted or hidden, and, cli, while Show CLI tools is on: the
    run's own error; omarchy-pkgs', about the unmuted rows the vendor is
    ahead on (a check fetches it only for those); mise's, about the mise
    rows (a self-updating copy takes no route of its source)."""
    out = []
    if status.run_error:
        out.append({"text": status.run_error, "rows": [], "cli": False})
    ahead = [r["pkg"] for r in status.apps if r.get("ahead") is True]
    if status.omarchy_pkgs.error and ahead:
        out.append({"text": status.omarchy_pkgs.error, "rows": ahead, "cli": False})
    if status.mise_error:
        mise = [r["pkg"] for r in status.apps if r.get("source") == "mise" and r.get("selfUpdating") is not True]
        out.append({"text": status.mise_error, "rows": mise, "cli": True})
    return out


def failure_counts(failure, shown, muted, with_cli):
    """Whether a failure (failures') counts, with these rows shown (by
    pkg) and these muted. The panel applies the same rule
    (Model.failureCounts)."""
    if failure["cli"] and not with_cli:
        return False
    return not failure["rows"] or any(p in shown and p not in muted for p in failure["rows"])
