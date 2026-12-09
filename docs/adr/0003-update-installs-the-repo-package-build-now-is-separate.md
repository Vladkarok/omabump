---
status: accepted
date: 2026-11-28
---

# Update installs the repo's signed package; Build now is separate, opt-in and pinned

**Context.** Up to 0.1.19, Update on an Omarchy app built Omarchy's recipe on the user's machine. Omarchy's signed repo `[omarchy]` usually follows a vendor release within the hour, but some apps lag by hours (Claude Code about 3.5, Codex about 16, Pi about 25). A build runs the recipe's code as the user, takes minutes, and produces a package Omarchy did not sign.

**Decision.** Since 0.2.0, Update on a repo row installs the package that Omarchy's repo publishes: the one `omarchy update` would install next. Before installing, it checks the package's sha256, its signature by a key pacman trusts fully or ultimately, and its name and version. Update never builds.

Building is a separate action, Build now, offered only while the vendor is ahead of the repo. It is off until the user turns on `buildAhead`, and only allowed for apps with `"build": true`. It builds at a pinned omarchy-pkgs commit (`pins.json`), never at a moving branch. Since 0.3.2, the pin moves only when Build now stops building at it, through the live canary's pull request and a release, not every time omarchy-pkgs changes. Also since 0.3.2, a repo that cannot be read does not count as "the repo lacks the package", so it never makes a row ahead.

**Consequences.** The counts, colours and notifications show two levels of news: an update and a release ahead of the repo. A row for an app the repo does not have can never be ahead, and Build now refuses once the repo has the release. Following master is an explicit user opt-in. Don't merge Update and Build now, and don't make Build now track omarchy-pkgs' master by default.
