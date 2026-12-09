#!/usr/bin/env -S python3 -I
"""status.json as the checker writes it, from a check's facts: what
tests/model.test.mjs hands Model.js, so the views the panel reads in its
tests are lib/omabump/view.py's own, never made by hand.

    python3 -I tests/status-file.py <docs.json >files.json

reads a JSON list of status.json documents of facts (schemaVersion 2,
each row without its view) and prints the list of the files a write of
each makes (state.Status.to_json), each as its text. A row's facts are
those tests/py/test_view.py starts from (FACTS below) unless it names
them; its section and switchRoute follow its source, as Row.to_json
writes them."""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

from omabump import state  # noqa: E402

# Each route's section and whether Switch applies (apps.ROUTES).
ROUTES = {"repo": ("desktop", True), "vendor-pkg": ("desktop", True), "indicator": ("desktop", False),
          "mise": ("cli", False), "self": ("plugin", False)}

FACTS = {"label": "App", "source": "repo", "installed": "1.0.0-1", "latest": "1.0.0",
         "versionFrom": "feed", "updateAvailable": False, "installable": True, "error": "", "noteParts": [],
         "buildNoteParts": [], "stale": False, "switchable": False, "skipped": False, "skipEnded": "",
         "unchecked": False, "held": False, "omarchyUpdate": False, "blocked": False, "selfUpdating": False,
         "icon": "", "iconLight": ""}


def row(fields):
    section, switch = ROUTES.get(fields.get("source", "repo"), ("desktop", False))
    # Installed under its own name unless the row says another.
    return {**FACTS, "installedName": fields["pkg"], "section": section, "switchRoute": switch, **fields}


def main():
    files = []
    for doc in json.load(sys.stdin):
        doc = {"schemaVersion": state.STATUS_SCHEMA, **doc}
        doc["apps"] = [row(r) for r in doc.get("apps", [])]
        status = state.Status.from_json(doc)
        if status is None:
            sys.exit(f"status-file.py: not a status.json of facts: {json.dumps(doc)[:200]}")
        files.append(json.dumps(status.to_json(), ensure_ascii=False))
    json.dump(files, sys.stdout)


if __name__ == "__main__":
    main()
