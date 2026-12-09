---
status: accepted
date: 2026-10-01
---

# The background check runs no fetched code

**Context.** The check runs every hour without a click. Before 0.1.0 shipped, it ran omarchy-pkgs' `bin/sync-upstream` to learn each app's newest version, which runs recipe hooks and sources PKGBUILDs from a moving branch (3cd5f4b).

**Decision.** The check reads each app's newest version from a feed named in `apps.json` and parses it as data. It reads omarchy-pkgs recipes only as text, with `git show` at the pin, and reads a self-updating AppImage with 7z without running it. Downloaded code runs only in a visible terminal after the user presses a button, and the only such code is the pinned recipe that Build now runs. A `command` feed is accepted only from the user's own `apps.json`, since it is the user's own code.

**Consequences.** Every app needs a feed type the checker can parse. An app whose version can only be computed by running code (`cursor-cli`, `muse-code`, `deepseek-dsh`) has no feed and is never ahead. Don't simplify version discovery by running a recipe's sync or a vendor's script from the check. The security model in docs/internals.md states this guarantee and what it leaves out (the user's own mise plugins and command feeds).
