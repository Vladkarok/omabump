---
status: accepted
date: 2026-12-09
---

# A check writes status.json twice and reads its feeds side by side

**Context.** Up to 0.6.0 a check wrote status.json after every row: 18 writes for 16 rows. Each write made every row's view again (ADR 0010), and each made every bar's panel, on every monitor, reread the file. The check read its feeds one curl after another: on the host, about 2.1 s of a 2.6 to 4.3 s check was spent waiting for them in turn.

**Decision.** A check writes status.json at its start, with the last check's rows flagged `checking`, and at its end. A run that stops early writes it once more on its way out, with the rows it read. Nothing is written per row, so a run killed outright (KILL, the OOM killer) keeps none of what it read: the file shows the last check's rows, flagged, until the retry about 5 minutes later, as it shows a run killed before its first row.

Before any row is derived, `check.Fresh.prefetch` downloads side by side the first document each installed app's feed reads (`feeds.feed_request`) and, with a repo row, Omarchy's repo database, once `pacman-conf` has named its server. `Net.prefetch` starts one curl per request with `procs.start`, at most 16 at once, and waits for them with `procs.collect`: one selector, each command under its own deadline, process group and output limit, as `procs.run` has them (`run` is `start` and `collect` of one command). `Net.fetch` hands each answer to the one fetch that asks for it. The requests are the ones the rows would make one after another: the same number, the same kind. Whatever depends on an earlier answer stays in its row's turn: a feed's fallback to GitHub's API and the rate-limit count it reads, a command feed, mise, pacman and bsdtar.

**Consequences.** While a check runs, every row shows as being checked until it ends, about 0.7 s (median of 20 runs on the host, against 3.1 s); each panel reloads twice a check. Two runs in 20 took 2.5 and 4.8 s, when one download was that slow: the slowest feed sets the time. A request that no row then takes would be a download made for nothing, so `feed_request` is held to `feed_version`'s first download by `tests/py/test_prefetch.py`, and `check/feeds-at-once` counts the requests. Don't add threads or `asyncio` for this; don't prefetch the API fallback; a new spawning helper in `procs` goes through `start` and `collect`, with its argv written at the call (`tests/sudo-surface.py`).
