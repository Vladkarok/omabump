"""A check's notifications: each new version a row has, announced once
per row id and version with notify-send, worded in the user's language,
and recorded in notified.json (`<pkg>` for a row's newer version, on a
repo row the one Update installs; `ahead:<pkg>` for a buildable release
ahead of the repo while Build now's setting is on). A quiet row's version
is recorded without a notification."""

import sys

from . import jsonio, procs, state
from .i18n import Catalog
from .rules import announce_action, self_update_parts
from .text import clean_text, upper_first


class Notifications:
    def __init__(self, env, tmp, build_ahead):
        self.env, self.tmp, self.build_ahead = env, tmp, build_ahead
        # Each version a notification went out for, by key.
        self.notified = jsonio.read_object(env.notified_file)
        self._catalog = None
        self._missing_logged = False

    def row(self, row):
        """Announces what is new on a derived row (row.Row). False when
        notified.json could not be written."""
        ok = True
        # The version Update installs. One it cannot install here (Update
        # off, a tool missing, no install path) is announced too, its body
        # saying why: on a repo row the repo's, never the vendor's alone
        # (ahead:<pkg> is that one's).
        version = row.update_version or (row.repo_version if row.repo_route else row.latest)
        if not row.held and (row.repo_new or not row.repo_route):
            shown = version if row.repo_route and row.ahead else row.latest
            ok = self._announce(row, row.pkg, version, "update", shown, row.update)
        if ok and self.build_ahead and row.buildable and not row.repo_new:
            ok = self._announce(row, f"ahead:{row.pkg}", row.vendor_version, "ahead", row.vendor_version, True,
                                "-u", "low")
        return ok

    def _announce(self, row, key, version, kind, shown, update, *opts):
        announced = self.notified.get(key)
        announced = announced if isinstance(announced, str) else ""
        action = announce_action(row.source, update, row.error, row.quiet, version, announced)
        if not action:
            return True
        if action == "send":
            summary, body = self._text(row, kind, shown)
            r = procs.run(["notify-send", "-a", "Omabump", *opts, "--", clean_text(summary), clean_text(body)])
            if r.rc != 0:
                if r.rc == 127 and not self._missing_logged:
                    self._missing_logged = True
                    try:
                        sys.stderr.write("omabump-check: notify-send not found on PATH; install libnotify for desktop notifications\n")
                    except OSError:
                        pass
                return True
        self.notified[key] = version
        return state.save_json(self.notified, self.env.notified_file, self.tmp)

    def _say(self, key, *args):
        return self._words().say(key, *args)

    def _words(self):
        if self._catalog is None:
            self._catalog = Catalog(self.env.i18n_dir, self.env.language_file)
        return self._catalog

    def _text(self, row, kind, shown):
        if kind == "ahead":
            return self._say("notify.released", row.label, shown), self._say("notify.aheadBody")
        summary = self._say("notify.available", row.label, shown)
        if row.self_updating:
            body = self._say("notify.bodyNote", row.installed,
                             self._words().say_parts(self_update_parts(row.app, row.label)))
        elif row.installable:
            body = self._say("notify.bodyOpen", row.installed)
        else:
            body = self._say("notify.bodyNote", row.installed, upper_first(self._words().say_parts(row.note_parts)))
        return summary, body
