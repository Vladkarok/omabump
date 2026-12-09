---
status: accepted
date: 2026-12-09
---

# status.json is the contract: the checker decides each row, the panel renders it

**Context.** Before schema 2, `Model.js` worked out each row's section, buttons, second line and card again from the row's facts. The same rules lived in both Python and JavaScript, and cross-checks kept the two equal.

**Decision.** Since schema 2 (ea987cd), every write of status.json adds each row's `view` (`lib/omabump/view.py`) beside the row's facts, along with the check's `failures`. The panel reads a row's `pkg` and `view` and nothing else of it. Only `state.py` reads and writes the file. Fields are added within a schema version, never removed or renamed.

The panel keeps only what the user changes between checks: mute, skip, Show CLI tools and the Build now setting. It also keeps the words in the user's language, the layout, the keys and its own checks. Where both sides apply the same rule (what each keeps of the quiet settings, whether a failure counts), `tests/shared-rules.json` gives both the same cases. A rule only the checker needs to apply stays the checker's, and the view carries its answer: the colour of the newest version (`latestTone`), whether K may skip it (`skippable`), the release notes link (`notes`, by `notes_url_ok`).

**Consequences.** A presentation change is a Python change, tested in `tests/py/test_view.py`, and no change in `view.py` can change when the checker retries. A file of schema 1 counts as no check, so the panel starts one, which writes the file again. A field that comes to hold a part is declared in both `view.VIEW_TYPES` and `Model.textFields`, which the panel words with `partText`; the panel takes every other field by the kind of its default (`Model.emptyView`), and `tests/qml.sh` holds both to the table. Don't move row decisions back into `Model.js`, and don't make the panel read facts.
