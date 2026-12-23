// Tests for Model.js, the panel's own part, through the functions the QML
// calls: the words, in English, Ukrainian and Russian; what the settings
// change between checks (mute, skip, Show CLI tools, Build now);
// status.json as the panel reads it; the layout, the keys and why this
// shell's check failed (when it runs one is tests/scheduler.test.mjs's).
// What a row shows and offers is the checker's (lib/omabump/view.py,
// tests/py/test_view.py): the rows here are read from status.json as the
// checker writes it from their facts (tests/status-file.py), never made by
// hand. Prints TAP, which tests/model.sh hands to tests/run; exits
// non-zero when any test fails.
import assert from "node:assert/strict"
import { execFileSync } from "node:child_process"
import fs from "node:fs"
import path from "node:path"
import { loadModel, root } from "./model.mjs"
import { test, same, done } from "./tap.mjs"
import { translator, shipped, catalog, category, categories, loadPlural } from "./strings.mjs"

const m = loadModel()
// English, as the panel words it on a shell without Commons.Translations:
// Model.catalogTranslator over en.json.
const tr = translator(m, "en")
// And Ukrainian and Russian, as Commons.Translations words them.
const uk = translator(m, "uk")
const ru = translator(m, "ru")

// A card (Model.card) as lines of text: the title with its tag, each
// version as "label value (tone)" and its tag, each sentence after its key.
function cardText(c) {
  if (!c) return c
  const out = []
  if (c.title !== "") out.push(c.tag !== "" ? `${c.title} [${c.tag}]` : c.title)
  for (const v of c.versions) out.push(`${v.label} ${v.value} (${v.tone})` + (v.tag !== "" ? ` · ${v.tag}` : ""))
  for (const l of c.lines) out.push(l.key !== "" ? `${l.key} ${l.text}` : l.text)
  return out
}
// The card of the row (button ""), or of one of its buttons.
const cardOf = (t, app, button, muted = [], skipped = {}, step = "") => m.card(t, app, button, muted, skipped, step)

// A part, as the checker writes them: {key, args}.
const P = (key, ...args) => ({ key, args })
// QML hands lists over as QVariantList: indexable, with a length, not an Array.
function variantList(items) {
  const list = { length: items.length }
  items.forEach((item, i) => { list[i] = item })
  return list
}

// The commit Build now builds at, as a check writes it.
const commit = "cc0fd12aabbccddeeff00112233445566778899a"
// The text of status.json as a check writes it from each document of
// facts (tests/status-file.py: each row's view made by view.row_view).
function checkerFiles(docs) {
  const out = execFileSync("python3", ["-I", path.join(root, "tests", "status-file.py")],
    { input: JSON.stringify(docs), timeout: 60000, stdio: ["pipe", "pipe", "inherit"] })
  return JSON.parse(out)
}
// One status.json of these rows' facts, as its text.
const checkerFile = (rows, fields) => checkerFiles([Object.assign({ apps: rows, omarchyPkgs: { commit: commit } }, fields)])[0]
// The row of each name's facts as Model.parseStatus hands it on (its view,
// with its pkg), each from a check of its own.
function rowsOf(facts) {
  const names = Object.keys(facts)
  const files = checkerFiles(names.map(name => ({ apps: [facts[name]], omarchyPkgs: { commit: commit } })))
  return Object.fromEntries(names.map((name, i) => [name, m.parseStatus(files[i], true).apps[0]]))
}

// The facts of each row as a check writes them (lib/omabump/row.py): an
// update, a mise tool's, an indicator app's newer release, a release only
// the vendor has, the same app under another name, a self-updating copy,
// a current row, and the owner's panel on 2026-12-06: Codex ahead of the
// repo with Build now, a current repo row, the same with an Update, and a
// vendor package whose feed failed; a row with the link to its release
// notes, and one whose newest version no skip may hold.
const R = rowsOf({
  update: { pkg: "claude-desktop", label: "Claude", latest: "1.1.0", updateAvailable: true },
  miseUpdate: { pkg: "mise:claude", label: "Claude Code", source: "mise", installed: "2.0.0", latest: "2.0.1",
    versionFrom: "mise", updateAvailable: true },
  indicator: { pkg: "kimi", source: "indicator", installable: false, latest: "2.0", updateAvailable: true },
  ahead: { pkg: "a", label: "Codex", latest: "2.0", ahead: true, buildable: true, updateAvailable: true,
    installable: false, held: true, noteParts: [P("note.notInRepo")] },
  sameVersion: { pkg: "z-code", source: "vendor-pkg", installedName: "z-code-bin", installed: "2.0-1", latest: "2.0",
    switchable: true },
  appImage: { pkg: "t3code-bin", label: "T3 Code", installedName: "~/.local/share/t3code/T3-Code.AppImage",
    installed: "0.1.0", latest: "0.1.1", updateAvailable: true, installable: false, selfUpdating: true,
    noteParts: [P("note.updatesItselfOpen", "T3 Code")] },
  unknown: { pkg: "t3code-bin", label: "T3 Code", installedName: "~/.local/share/t3code/T3-Code.AppImage",
    installed: "", latest: "", installable: false, selfUpdating: true, unchecked: true },
  plain: { pkg: "app" },
  codex: { pkg: "openai-codex-desktop", label: "Codex", installed: "26.1123.101703-1", repoVersion: "26.1123.101703-1",
    vendorVersion: "26.1201.41126", latest: "26.1201.41126", ahead: true, buildable: true, updateAvailable: true,
    installable: false, held: true, noteParts: [P("note.notInRepo")] },
  current: { pkg: "claude-desktop", label: "Claude Desktop", installed: "18.35363.2-1", repoVersion: "18.35363.2-1",
    vendorVersion: "18.35363.2", latest: "18.35363.2" },
  repoUpdate: { pkg: "claude-desktop", label: "Claude Desktop", installed: "18.35363.1-1", repoVersion: "18.35363.2-1",
    vendorVersion: "18.35363.2", latest: "18.35363.2", updateAvailable: true },
  both: { pkg: "openai-codex-desktop", label: "Codex", installed: "26.1123.101703-1", repoVersion: "26.1130.90210-1",
    vendorVersion: "26.1201.41126", latest: "26.1201.41126", ahead: true, buildable: true, updateAvailable: true,
    rollbackVersion: "26.1120.1-1" },
  rollback: { pkg: "app", rollbackVersion: "0.9.0-1" },
  feedFailed: { pkg: "zcode", label: "ZCode", source: "vendor-pkg", installed: "4.1.2-1", latest: "4.1.3",
    updateAvailable: true, stale: true, error: "feed answered 503" },
  noted: { pkg: "crush-bin", label: "Crush", installed: "0.104.0-1", latest: "0.105.0", updateAvailable: true,
    releaseNotes: "https://github.com/charmbracelet/crush/releases/tag/v0.105.0", releaseNotesVersion: "0.105.0" },
  changelog: { pkg: "crush-bin", label: "Crush", installed: "0.104.0-1", latest: "0.105.0", updateAvailable: true,
    releaseNotes: "https://charm.sh/changelog", releaseNotesVersion: "0.105.0", releaseNotesChangelog: true },
  unskippable: { pkg: "e", latest: "1..2", updateAvailable: true },
  epoch: { pkg: "e", latest: "1:2.0-1", updateAvailable: true },
  failed: { pkg: "app", error: "e", stale: true },
  held: { pkg: "a", label: "Codex", latest: "2.0", ahead: true, updateAvailable: true, installable: false, held: true,
    buildNoteParts: [P("build.hold", "48", { date: new Date(2026, 10, 13, 14, 5).getTime() / 1000 })] }
})
const { update, miseUpdate, indicator, ahead, sameVersion, appImage, plain, codex, current, repoUpdate, feedFailed,
  noted, both } = R

// --- the checker's words -----------------------------------------------------------

test("partText: a string as it is, a part in the language, its arguments a string, a date or a whole note", () => {
  const ends = new Date(2026, 10, 13, 14, 5).getTime() / 1000
  same([m.partText(tr, "1.0.0"), m.partText(tr, P("row.checkFailed", "e")), m.partText(uk, P("row.checkFailed", "e")),
    m.partText(tr, P("build.holdShort", { date: ends })),
    m.partText(tr, P("tip.noBuildWhy", { parts: [P("note.updateOff", "x"), P("note.missing", "sudo")] }))],
  ["1.0.0", "Check failed: e", "Перевірка не вдалася: e", "Build now from Nov 13 14:05", "No Build now: Update off: x; Missing: sudo"])
})

test("partText: an argument's own %1 stays, a hole with no argument stays, a key no catalog has is itself", () => {
  same([m.partText(tr, P("note.misePinned", "%2", "1.0")), m.partText(tr, P("note.misePinned", "1.0")),
    m.partText(tr, P("note.fromTheFuture"))], ["Pinned to %2, 1.0 exists", "Pinned to 1.0, %2 exists", "note.fromTheFuture"])
})

test("partText: nothing for what is no part, and QML sequences as lists", () => {
  same([m.partText(tr, null), m.partText(tr, 5), m.partText(tr, { args: [] }), m.partText(tr, { key: "row.checkFailed" })],
    ["", "", "", "Check failed: %1"])
  same(m.partText(tr, { key: "note.misePinned", args: variantList(["0.97", "0.97.1"]) }), "Pinned to 0.97, 0.97.1 exists")
})

test("partsText: a note's clauses joined, none for no list", () => {
  same([m.partsText(tr, [P("note.updateOff", "broken; see #1"), P("note.missing", "sudo")]), m.partsText(tr, []),
    m.partsText(tr, null), m.partsText(tr, variantList([P("note.notInRepo")]))],
  ["Update off: broken; see #1; Missing: sudo", "", "", "Not in Omarchy's repo yet"])
})

// --- settings -------------------------------------------------------------------

test("boolSetting: booleans, and true/false strings in any case and padding", () => {
  const s = { t: true, f: false, st: " TRUE ", sf: "False", junk: "maybe", one: 1 }
  same(["t", "f", "st", "sf"].map(k => m.boolSetting(s, k, null)), [true, false, true, false])
})

test("boolSetting: anything else, or nothing, is the fallback", () => {
  const s = { junk: "maybe", one: 1, nul: null }
  same(["junk", "one", "nul", "none"].map(k => m.boolSetting(s, k, true)), [true, true, true, true])
  same([m.boolSetting(s, "junk", false), m.boolSetting(null, "x", false)], [false, false])
})

test("showCli on by default, showMise (its name until 0.1.19) not read; buildAhead off by default", () => {
  same([m.showCli({}), m.showCli({ showMise: false }), m.showCli({ showMise: "false", showCli: true }), m.showCli({ showCli: "FALSE" }),
    m.buildAhead({}), m.buildAhead({ buildAhead: "true" }), m.buildAhead({ buildAhead: 1 })], [true, true, true, false, false, true, false])
})

test("refreshIntervalSec: between five minutes and a day, 3600 for anything unusable", () => {
  same([{}, { refreshIntervalSec: 60 }, { refreshIntervalSec: 999999 }, { refreshIntervalSec: "900" },
    { refreshIntervalSec: "abc" }, { refreshIntervalSec: 0 }, { refreshIntervalSec: null }].map(s => m.refreshIntervalSec(s)),
    [3600, 300, 86400, 900, 3600, 3600, 3600])
})

// --- mute and skip settings ------------------------------------------------------------

test("mutedApps: strings only, once each, from a QVariantList too", () => {
  const list = ["a", 1, "mise:x", "a", "self:omabump", null]
  same(m.mutedApps({ mutedApps: list }), ["a", "mise:x", "self:omabump"])
  same(m.mutedApps({ mutedApps: variantList(list) }), ["a", "mise:x", "self:omabump"])
})

test("mutedApps: a setting that is not a list is nothing", () => {
  same([m.mutedApps({ mutedApps: "a,b" }), m.mutedApps({ mutedApps: { a: 1 } }), m.mutedApps({})], [[], [], []])
})

test("skippedVersions: every string; which versions a skip may hold is the checker's", () => {
  same(m.skippedVersions({ skippedVersions: { a: "1.0", "mise:b": "2.0-beta.1", d: 3, e: null, f: "", g: "1..2" } }),
    { a: "1.0", "mise:b": "2.0-beta.1", f: "", g: "1..2" })
})

test("mutedApps and skippedVersions: only the first quietMax strings count", () => {
  same(m.quietMax, 200)
  const ids = Array.from({ length: 250 }, (_, i) => "app" + i)
  same(m.mutedApps({ mutedApps: [7].concat(ids) }).length, 200)
  same(m.mutedApps({ mutedApps: ids }).indexOf("app200"), -1)
  const skips = { n: 1 }
  ids.forEach(id => { skips[id] = "1.0" })
  const kept = m.skippedVersions({ skippedVersions: skips })
  same([Object.keys(kept).length, kept.app199, "app200" in kept], [200, "1.0", false])
})

test("skippedVersions: a list or a string is nothing", () => {
  same([m.skippedVersions({ skippedVersions: ["x"] }), m.skippedVersions({ skippedVersions: variantList(["x"]) }),
    m.skippedVersions({ skippedVersions: "x" }), m.skippedVersions({})], [{}, {}, {}, {}])
})

// --- mute and skip -------------------------------------------------------------------

test("isMuted: by pkg", () => {
  same([m.isMuted(["claude-desktop"], update), m.isMuted(["claude-desktop"], miseUpdate), m.isMuted(["x"], null)],
    [true, false, false])
})

test("isSkipped: K shows at once, unskipping ends it at once, a newer release ends it", () => {
  // K stores the row's newest version: skipped before any check reads it.
  const k = m.skipToggled({}, update).skips
  same(m.isSkipped(k, update), true)
  // The check that read it says skipped; unskipping still ends it at once.
  const checked = Object.assign({}, update, { skipped: true })
  same([m.isSkipped(k, checked), m.isSkipped(m.skipToggled(k, checked).skips, checked)], [true, false])
  // A newer release: the checker writes skipped false and another newest.
  same(m.isSkipped(k, Object.assign({}, update, { latest: "1.2.0", skipped: false })), false)
  // That version installed: no newer version, so no skip.
  same(m.isSkipped(k, Object.assign({}, update, { installed: "1.1.0", newer: "" })), false)
  // A pacman rollback below the skip: only the checker can tell, and says so.
  same(m.isSkipped(k, Object.assign({}, update, { latest: "1.0.9", skipped: true })), true)
})

test("isSkipped and isQuiet: a skip counts only on a row with a newer version", () => {
  const skipped = { "claude-desktop": "1.1.0", app: "1.0.0" }
  same([m.isSkipped(skipped, update), m.isSkipped(skipped, plain), m.isSkipped(skipped, null),
    m.isSkipped({}, Object.assign({}, update, { skipped: true }))], [true, false, false, false])
  same([m.isQuiet([], skipped, update), m.isQuiet(["mise:claude"], {}, miseUpdate), m.isQuiet([], {}, update)], [true, true, false])
})

test("isSkipped: a skip of a version no skip may hold applies only once the checker says so", () => {
  // Set by hand: the checker ignores it (load_quiet), and so does the panel.
  same([m.isSkipped({ e: "1..2" }, R.unskippable), m.isSkipped({ e: "1..2" }, Object.assign({}, R.unskippable, { skipped: true })),
    m.isSkipped({ e: "1:2.0-1" }, R.epoch)], [false, true, true])
})

test("mutedToggled: m mutes, and unmutes", () => {
  same([m.mutedToggled(["x"], update), m.mutedToggled(["x", "claude-desktop"], update)], [["x", "claude-desktop"], ["x"]])
})

test("skipToggled: K skips the newest version, and unskips", () => {
  same(m.skipToggled({ x: "1" }, update), { skips: { x: "1", "claude-desktop": "1.1.0" } })
  same(m.skipToggled({ x: "1", "claude-desktop": "1.1.0" }, update), { skips: { x: "1" } })
})

test("skipToggled: nothing without a newer version, a note for a version no skip may hold (the row's skippable)", () => {
  same(m.skipToggled({}, plain), null)
  const refused = m.skipToggled({}, R.unskippable)
  same(refused, { note: P("row.skipRefused", "1..2") })
  same(m.skipToggled({}, R.epoch), { skips: { e: "1:2.0-1" } })
  same([m.partText(tr, refused.note), m.partText(uk, refused.note)],
    ["Cannot skip 1..2: not a version Omabump stores", "Не вдається пропустити 1..2: Omabump не зберігає таку версію"])
})

test("quietText: listed rows only, and skips the settings keep (until a run found one over)", () => {
  const old = rowsOf({ old: { pkg: "old", label: "Old", latest: "2.0", updateAvailable: true, skipEnded: "1.5" } }).old
  const apps = [update, miseUpdate, old]
  same(m.quietText(tr, apps, ["mise:claude", "unlisted"], { "claude-desktop": "1.1.0", old: "1.5", gone: "1.0" }),
    "Muted: Claude Code · Skipped: Claude 1.1.0")
  same([m.quietText(tr, apps, [], { old: "1.0" }), m.quietText(tr, apps, [], {})], ["Skipped: Old 1.0", ""])
})

test("quietCleared: Clear keeps what the line leaves out", () => {
  same(m.quietCleared([update], ["claude-desktop", "hidden"], { "claude-desktop": "1.1.0", "mise:x": "1" }),
    { mutedApps: ["hidden"], skippedVersions: { "mise:x": "1" } })
})

test("settingsEntry: the whole entry, id first, changes merged, skips a run found over dropped", () => {
  const over = rowsOf({ over: { pkg: "claude-desktop", latest: "1.1.0", updateAvailable: true, skipEnded: "1.0.5" },
    mise: { pkg: "mise:claude", source: "mise", installed: "2.0.0", latest: "2.0.2", updateAvailable: true, skipEnded: "2.0.1" } })
  same(m.settingsEntry("w", { id: "w", notify: true, skippedVersions: { "claude-desktop": "1.0.5" } }, { notify: false },
    [over.over], { "claude-desktop": "1.0.5" }), { id: "w", notify: false, skippedVersions: {} })
  same(m.settingsEntry("w", {}, { notify: false }, [over.over, over.mise], { "claude-desktop": "1.0.5", "mise:claude": "2.0.1", other: "3.0" }),
    { id: "w", notify: false, skippedVersions: { other: "3.0" } })
  // A hand-set skip no check has read survives a write of another setting.
  same(m.settingsEntry("w", { skippedVersions: { "claude-desktop": "1.2.0" } }, { mutedApps: ["a"] }, [update],
    { "claude-desktop": "1.2.0" }), { id: "w", skippedVersions: { "claude-desktop": "1.2.0" }, mutedApps: ["a"] })
  same(m.settingsEntry("w", { showCli: true }, { mutedApps: ["a"] }, [update], {}), { id: "w", showCli: true, mutedApps: ["a"] })
  // showMise, the old name of showCli, is no setting now: kept as any key,
  // never moved to showCli.
  same(m.settingsEntry("w", { showMise: false }, { notify: true }, [update], {}), { id: "w", showMise: false, notify: true })
  same(m.settingsEntry("w", {}, { skippedVersions: { "claude-desktop": "1.1.0" } }, [update], {}),
    { id: "w", skippedVersions: { "claude-desktop": "1.1.0" } })
})

// --- counts ----------------------------------------------------------------------------

const counted = rowsOf({
  update: { pkg: "claude-desktop", label: "Claude", latest: "1.1.0", updateAvailable: true },
  muted: { pkg: "muted", latest: "2.0", updateAvailable: true },
  skip: { pkg: "skip", latest: "2.0", updateAvailable: true },
  waiting: { pkg: "waiting", source: "indicator", installable: false, latest: "3.0", updateAvailable: true },
  failed: { pkg: "failed", error: "feed down", stale: true },
  mutedfail: { pkg: "mutedfail", error: "feed down", stale: true },
  unchecked: { pkg: "mise:u", source: "mise", unchecked: true, latest: "" },
  ahead: { pkg: "a", latest: "2.0", ahead: true, updateAvailable: true, installable: false, buildable: true },
  aheadMuted: { pkg: "b", latest: "2.0", ahead: true, updateAvailable: true, installable: false, buildable: true }
})
const rows = Object.values(counted)
const muted = ["muted", "mutedfail", "b"], skipped = { skip: "2.0" }

test("summary: the rows counted by their newer version, quiet rows apart, failures split on mute", () => {
  same(m.summary({ checkedAt: "x", appCount: 9 }, rows, muted, skipped), {
    updateCount: 1, aheadCount: 1, waitingCount: 1, quietCount: 3, errorCount: 1, mutedErrorCount: 1,
    uncheckedCount: 1, staleCount: 1, checkedAt: "x", appCount: 9 })
  same(m.summary({}, variantList(rows), [], {}), {
    updateCount: 3, aheadCount: 2, waitingCount: 1, quietCount: 0, errorCount: 2, mutedErrorCount: 0,
    uncheckedCount: 1, staleCount: 2 })
})

test("barIconShown: always, unless only with updates; then for an update, a release ahead, a failure or an open panel", () => {
  const s = (fields) => Object.assign({ updateCount: 0, aheadCount: 0, checkFailed: false, errorCount: 0 }, fields)
  same([m.barIconShown(s({}), false, false), m.barIconShown(s({}), true, false),
    m.barIconShown(s({ updateCount: 1 }), true, false), m.barIconShown(s({ aheadCount: 1 }), true, false),
    m.barIconShown(s({ checkFailed: true }), true, false), m.barIconShown(s({ errorCount: 1 }), true, false),
    m.barIconShown(s({}), true, true)], [true, false, true, true, true, true, true])
})

test("barIconShown: quiet updates and muted failures do not show it (the counts leave them out)", () => {
  const apps = [counted.update, counted.failed]
  same([m.barIconShown(m.summary({}, apps, ["claude-desktop", "failed"], {}), true, false),
    m.barIconShown(m.summary({}, apps, ["failed"], {}), true, false)], [false, true])
})

test("barIconLevel: urgent for an update, warning for releases only the vendor has", () => {
  const s = { updateCount: 0, aheadCount: 0 }
  same([m.barIconLevel(s), m.barIconLevel(Object.assign({}, s, { aheadCount: 1 })),
    m.barIconLevel(Object.assign({}, s, { updateCount: 1, aheadCount: 1 }))], ["", "warning", "urgent"])
})

// --- status.json -------------------------------------------------------------------------

// A status.json of this schema with these rows and fields, made by hand:
// what a damaged or hand-made file holds.
function handFile(apps, fields) {
  return JSON.stringify(Object.assign({ schemaVersion: m.schemaVersion, apps: apps }, fields))
}

test("parseStatus: an empty file is null, a broken one throws", () => {
  same([m.parseStatus("", true), m.parseStatus("  \n", true), m.parseStatus(null, true)], [null, null, null])
  assert.throws(() => m.parseStatus("{", true))
})

test("parseStatus: the fields the panel reads, each row its view with its pkg", () => {
  const failures = [{ text: "r", rows: [], cli: false }, { text: "m", rows: ["mise:x"], cli: true }]
  const status = m.parseStatus(JSON.stringify({
    schemaVersion: 2, checkedAt: "2026-10-07T10:00:00+00:00", startedAt: "2026-10-07T09:59:00+00:00", checking: true,
    inventoryAt: "2026-10-07T10:04:00+00:00", runError: "r", miseError: "m",
    omarchyPkgs: { commit: "abc", following: true, error: "e", note: "n", noteParts: [P("note.pkgsBusy")] },
    failures: failures.concat([5, null, { text: 3 }]),
    apps: [{ pkg: "app", view: { label: "App" } }, null, 5, { pkg: "noview" }, { pkg: "x", view: 5 }, { view: { label: "nopkg" } },
      { pkg: "mise:x", view: { label: "X", section: "cli" } }]
  }), true)
  const empty = JSON.parse(JSON.stringify(m.emptyView))
  same(status, {
    current: true, apps: [{ ...empty, label: "App", pkg: "app" }, { ...empty, label: "X", section: "cli", pkg: "mise:x" }],
    hiddenCliCount: 0, failures: failures,
    checkedAt: "2026-10-07T10:00:00+00:00", checking: true, startedMs: Date.parse("2026-10-07T09:59:00+00:00"),
    inventoryMs: Date.parse("2026-10-07T10:04:00+00:00"), pkgsFollowing: true, pkgsNoteParts: [P("note.pkgsBusy")], runError: "r"
  })
})

test("parseStatus: every field of a view the checker writes, as it wrote it", () => {
  const text = checkerFile([{ pkg: "crush-bin", installed: "0.104.0-1", latest: "0.105.0", updateAvailable: true,
    releaseNotes: "https://github.com/charmbracelet/crush/releases/tag/v0.105.0", releaseNotesVersion: "0.105.0" }])
  const written = JSON.parse(text).apps[0].view
  same([Object.keys(written).sort(), m.parseStatus(text, true).apps[0]], [Object.keys(m.emptyView).sort(),
    Object.assign({}, written, { pkg: "crush-bin" })])
})

test("parseStatus: a file of an older schema is no check, which Main.qml then starts; a newer one is none either", () => {
  const empty = { current: false, apps: [], hiddenCliCount: 0, failures: [], checkedAt: "", checking: false, startedMs: 0,
    inventoryMs: 0, pkgsFollowing: false, pkgsNoteParts: [], runError: "" }
  const older = JSON.stringify({ schemaVersion: 1, checkedAt: "2026-10-07T10:00:00+00:00", apps: [{ pkg: "a", label: "A" }] })
  same([m.parseStatus(older, true), m.parseStatus("{}", true), m.parseStatus('{"schemaVersion": "2"}', true),
    m.parseStatus(JSON.stringify({ schemaVersion: m.schemaVersion + 1 }), true)],
  [Object.assign({ older: true }, empty), Object.assign({ older: true }, empty), Object.assign({ older: true }, empty),
    Object.assign({ older: false }, empty)])
})

test("parseStatus: Show CLI tools off hides the CLI section, a pacman package in it included, and the CLI failures", () => {
  const text = checkerFile([{ pkg: "app" }, { pkg: "mise:x", source: "mise" }, { pkg: "claude-code", section: "cli" }],
    { miseError: "mise ls failed", runError: "stopped" })
  const read = (show) => m.parseStatus(text, show)
  same([read(true).apps.map(a => a.pkg), read(false).apps.map(a => a.pkg), read(false).hiddenCliCount,
    read(true).failures.length, read(false).failures.map(f => f.cli)],
    [["app", "mise:x", "claude-code"], ["app"], 2, 2, [false]])
})

test("parseStatus: a view field missing or of another kind reads as empty, so it counts nothing", () => {
  const apps = m.parseStatus(handFile([
    { pkg: "a", view: { label: "A", listed: true } },
    { pkg: "b", view: { label: "B", listed: "true", newer: 1, error: null, actions: "update", line: {}, card: [], tips: null,
      latestTone: 5, skippable: "true" } }]), true).apps
  same(apps.map(a => [a.pkg, a.label, a.listed, a.newer, a.error, a.actions, a.line, a.card, a.tips, a.section, a.latestTone,
    a.skippable]),
  [["a", "A", true, "", "", [], [], { versions: [], lines: [] }, {}, "desktop", "plain", true],
    ["b", "B", false, "", "", [], [], { versions: [], lines: [] }, {}, "desktop", "plain", true]])
  const s = m.summary({}, apps, [], {})
  same([s.updateCount, s.quietCount, s.errorCount, m.latestTone(apps[1], false), m.panelLayout(apps).rows.length], [0, 0, 0, "plain", 1])
})

test("parseStatus: a part in a text field (installed), worded, not blanked; in any other, nothing", () => {
  const unknown = P("row.versionUnknown")
  const apps = m.parseStatus(handFile([
    { pkg: "a", view: { installed: unknown } }, { pkg: "b", view: { installed: { args: [] } } },
    { pkg: "c", view: { installed: "1.0" } },
    { pkg: "d", view: { listed: true, error: unknown, newer: unknown, latest: unknown, label: unknown, icon: unknown } }]),
  true).apps
  same(apps.map(a => a.installed), [unknown, "", "1.0", ""])
  same(apps.map(a => m.installedText(tr, a)), ["version unknown", "", "1.0", ""])
  same([apps[3].error, apps[3].newer, apps[3].latest, apps[3].label, apps[3].icon], ["", "", "", "", ""])
  const s = m.summary({}, apps, [], {})
  same([s.errorCount, s.quietCount, s.updateCount], [0, 0, 0])
})

test("parseStatus: a view an older checker wrote (0.6.0's) reads its newest version plain, and K stores it", () => {
  const view = JSON.parse(JSON.stringify(update))
  delete view.latestTone
  delete view.skippable
  const old = m.parseStatus(handFile([{ pkg: "claude-desktop", view: view }]), true).apps[0]
  same([m.latestTone(old, false), m.skipToggled({}, old), m.isSkipped({ "claude-desktop": "1.1.0" }, old)],
    ["plain", { skips: { "claude-desktop": "1.1.0" } }, true])
})

test("parseStatus: no inventoryAt, or one that is no time, is 0", () => {
  same([handFile([]), handFile([], { inventoryAt: "" }), handFile([], { inventoryAt: "soon" })]
    .map(text => m.parseStatus(text, true).inventoryMs), [0, 0, 0])
})

test("failureText: this shell's own failure first, then the first of the check's that counts", () => {
  const apps = [R.plain, Object.assign({}, R.plain, { pkg: "mise:b", section: "cli" })]
  const run = { text: "r", rows: [], cli: false }, pkgs = { text: "p", rows: ["app"], cli: false }
  const mise = { text: "m", rows: variantList(["mise:b"]), cli: true }
  same([m.failureText("c", [run], apps, []), m.failureText("", [run, pkgs], apps, ["app"]), m.failureText("", [pkgs, mise], apps, []),
    m.failureText("", [pkgs, mise], apps, ["app"]), m.failureText("", [pkgs, mise], apps, ["app", "mise:b"]),
    m.failureText("", [{ text: "x", rows: ["unlisted"], cli: false }], apps, []), m.failureText("", [], apps, [])],
  ["c", "r", "p", "m", "", "", ""])
})

// --- this shell's checks ------------------------------------------------------------

test("checkErrorText: none for a check that ran, else why", () => {
  same([m.checkErrorText(tr, "", 0, 660), m.checkErrorText(tr, "ok", 0, 660), m.checkErrorText(tr, "failed", 3, 660),
    m.checkErrorText(tr, "notRun", 75, 660)],
    ["", "", "Check failed (exit 3), see the shell log", "Check not run: another check held the lock for over 11 min"])
})

// --- rows -----------------------------------------------------------------------------------

test("updatable, switchable and primaryAction: the row's actions; Enter only updates", () => {
  const both = Object.assign({}, update, { actions: variantList(["update", "build"]) })
  same([update, ahead, sameVersion, indicator, appImage, both, null].map(a => [m.updatable(a), m.switchable(a),
    m.primaryAction(a)]),
  [[true, false, "update"], [false, false, ""], [false, true, ""], [false, false, ""], [false, false, ""],
    [true, false, "update"], [false, false, ""]])
})

test("buildStep: Build now runs with the setting on; off, it explains first, then turns the setting on", () => {
  same([m.buildStep(ahead, true, ""), m.buildStep(ahead, false, ""), m.buildStep(ahead, false, "a"), m.buildStep(ahead, false, "x"),
    m.buildStep(indicator, true, ""), m.buildStep(null, true, ""), m.buildStep(update, true, "")],
  ["build", "explain", "enable", "explain", "", "", ""])
  same([m.partText(tr, m.buildOffNote(ahead)), m.buildOffNote(null)],
    ["Builds it here from Omarchy's recipe: minutes, not signed by Omarchy. Off; b turns it on.", null])
  for (const code of shipped()) {
    const note = m.partText(translator(m, code), m.buildOffNote(ahead))
    assert.ok(note.length <= 100, `the ${code} note fits the row's five lines beside the button: ${note.length} characters`)
  }
  same(["build", "explain", "enable"].map(step => m.buildButtonText(tr, step)), ["Build now", "Build now", "Turn on"])
  same(["build", "explain", "enable"].map(step => cardText(cardOf(tr, ahead, "build", [], {}, step))),
    [["b Build 2.0 from Omarchy's recipe in a terminal. Not signed by Omarchy"], ["b Build now is off: it builds here, without Omarchy's signature. Press for details"],
      ["b Turn on Build now; the next b builds 2.0. Not signed by Omarchy"]])
  same([cardOf(tr, ahead, "build", [], {}, ""), cardOf(tr, null, "build", [], {}, "build")], [null, null])
})

test("latestTone: the colour the checker gave the row's newest version, a quiet row's dim", () => {
  same([update, ahead, indicator, plain, null].map(a => m.latestTone(a, false)), ["urgent", "warning", "plain", "plain", "plain"])
  same([m.latestTone(update, true), m.latestTone(null, true)], ["dim", "dim"])
})

test("offeredVersion: the version Update installs, though the vendor is ahead of it; K skips the repo's, Build now names the vendor's", () => {
  same([both, codex, update, plain, null].map(m.offeredVersion), ["26.1130.90210", "26.1201.41126", "1.1.0", "1.0.0", ""])
  same([m.latestTone(both, false), m.updatable(both), m.buildStep(both, true, "")], ["urgent", true, "build"])
  same([m.skipToggled({}, both), m.isSkipped({ "openai-codex-desktop": "26.1130.90210-1" }, both),
    m.isSkipped({ "openai-codex-desktop": "26.1201.41126" }, both),
    cardText(cardOf(tr, both, "skip", [], {}, "")),
    cardText(cardOf(tr, both, "build", [], {}, "build"))],
    [{ skips: { "openai-codex-desktop": "26.1130.90210-1" } }, true, false,
      ["K Skip 26.1130.90210-1: quiet until a newer version"],
      ["b Build 26.1201.41126 from Omarchy's recipe in a terminal. Not signed by Omarchy"]])
  same([tr, uk, ru].map(t => m.extraLine(t, both, null)), Array(3).fill("Vendor: 26.1201.41126"))
  // A view 0.8.0 wrote, which has no offered.
  const view = JSON.parse(JSON.stringify(both))
  delete view.offered
  same(m.offeredVersion(m.parseStatus(handFile([{ pkg: "a", view: view }]), true).apps[0]), "26.1201.41126")
})

test("installedText: the checker's text, a version or a part", () => {
  same([m.installedText(tr, update), m.installedText(tr, R.unknown), m.installedText(uk, R.unknown), m.installedText(tr, null)],
    ["1.0.0", "version unknown", "версія невідома", ""])
})

test("extraLine: a check of the row, then the last key's note, then the checker's line", () => {
  const refused = P("row.skipRefused", "1..2")
  const failed = R.failed
  same([m.extraLine(tr, Object.assign({}, failed, { checking: true }), refused), m.extraLine(tr, failed, refused),
    m.extraLine(tr, failed, ""), m.extraLine(tr, failed, undefined), m.extraLine(tr, indicator, null), m.extraLine(tr, plain, ""),
    m.extraLine(tr, null, ""), m.extraLine(uk, appImage, "")],
  ["Checking…", "Cannot skip 1..2: not a version Omabump stores", "Check failed: e", "Check failed: e", "No install route", "", "",
    "Оновлюється сама: відкрийте T3 Code, щоб оновити"])
  same(m.extraLine(tr, R.held, ""), "Build now from Nov 13 14:05")
})

test("firstActionIndex: the first row with something to do that is not quiet", () => {
  same([m.firstActionIndex([plain, update, sameVersion], [], {}), m.firstActionIndex([plain, update, sameVersion], ["claude-desktop"], {}),
    m.firstActionIndex([plain], [], {}), m.firstActionIndex([], [], {})], [1, 2, 0, 0])
  // A row with no install route, or a copy that updates itself, has nothing to do.
  same([m.firstActionIndex([indicator, update], [], {}), m.firstActionIndex([appImage, update], [], {}),
    m.firstActionIndex(variantList([plain, indicator]), [], {})], [1, 1, 0])
})

test("cursorIndex: the app moved to by hand while listed, else the first row with something to do", () => {
  const moved = [update, plain, indicator]
  same([m.cursorIndex(moved, "app", true, [], {}), m.cursorIndex([plain, indicator, update], "gone", true, [], {}),
    m.cursorIndex([plain, update], "app", false, [], {}), m.cursorIndex([], "app", true, [], {})], [1, 2, 1, 0])
})

// --- the row's card ---------------------------------------------------------------------

// Which versions and sentences a card holds is the checker's
// (tests/py/test_view.py); the panel words them, titles the card, gives
// the newest version the row's colour and tags it.
test("card: the checker's card of the row, worded, its title first, the newest version in the row's colour", () => {
  same(cardText(cardOf(tr, feedFailed, "")), ["ZCode", "Installed 4.1.2-1 (dim)", "Vendor 4.1.3 (urgent) · last known",
    "Check failed: feed answered 503", "Enter Update: installs the vendor's Arch package of 4.1.3"])
  same([cardText(cardOf(tr, codex, ""))[0], cardOf(tr, null, "")], ["Codex", null])
})

test("card: a quiet row's update and vendor release dim, its tags on the newest version's line", () => {
  same(cardText(cardOf(tr, repoUpdate, "", ["claude-desktop"])).slice(0, 4), ["Claude Desktop [muted]", "Installed 18.35363.1-1 (dim)",
    "Omarchy's repo 18.35363.2-1 (dim)", "Vendor 18.35363.2 (plain)"])
  same(cardText(cardOf(tr, codex, "", ["openai-codex-desktop"])).slice(2, 4), ["Omarchy's repo 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (dim)"])
  same(cardText(cardOf(tr, feedFailed, "", [], { zcode: "4.1.3" })).slice(0, 3), ["ZCode", "Installed 4.1.2-1 (dim)",
    "Vendor 4.1.3 (dim) · last known, skipped"])
  // No newest version: a tag has no line to go on.
  same(cardText(cardOf(tr, Object.assign({}, feedFailed, { card: { versions: [feedFailed.card.versions[0]], lines: [] } }), "")),
    ["ZCode", "Installed 4.1.2-1 (dim)"])
})

test("card: the same rows in Ukrainian and Russian", () => {
  same(cardText(cardOf(uk, codex, "")), ["Codex",
    "Встановлено 26.1123.101703-1 (dim)", "repo Omarchy 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Ще немає в repo Omarchy", "b Build now: збирає її за рецептом Omarchy (cc0fd12). Без підпису Omarchy"])
  same(cardText(cardOf(uk, repoUpdate, "")).slice(2), ["repo Omarchy 18.35363.2-1 (urgent)", "Vendor 18.35363.2 (plain)",
    "Enter Оновити: встановлює 18.35363.2-1 з repo Omarchy"])
  same(cardText(cardOf(uk, current, "")).slice(-1), ["Оновлюється з repo Omarchy"])
  same(cardText(cardOf(uk, feedFailed, "", ["zcode"])), ["ZCode [приглушено]", "Встановлено 4.1.2-1 (dim)",
    "Vendor 4.1.3 (dim) · остання відома", "Перевірка не вдалася: feed answered 503",
    "Enter Оновити: встановлює Arch-пакет 4.1.3 від vendor"])
  same(cardText(cardOf(ru, codex, "")), ["Codex",
    "Установлено 26.1123.101703-1 (dim)", "repo Omarchy 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Ещё нет в repo Omarchy", "b Build now: собирает её по рецепту Omarchy (cc0fd12). Без подписи Omarchy"])
  same(cardText(cardOf(ru, repoUpdate, "")).slice(-1), ["Enter Обновить: устанавливает 18.35363.2-1 из repo Omarchy"])
  same(cardText(cardOf(ru, current, "")).slice(-1), ["Обновляется из repo Omarchy"])
  same(cardText(cardOf(ru, feedFailed, "", [], { zcode: "4.1.3" })).slice(2, 4), ["Vendor 4.1.3 (dim) · последняя известная, пропущено",
    "Проверка не удалась: feed answered 503"])
})

test("card: lists from status.json are QML sequences, and the card's are plain arrays", () => {
  const seq = Object.assign({}, codex, { card: { versions: variantList(codex.card.versions),
    lines: variantList(codex.card.lines.map(l => ({ key: l.key, text: variantList(l.text) }))) } })
  const c = cardOf(uk, seq, "")
  same([Array.isArray(c.versions), Array.isArray(c.lines), c.versions.every(v => typeof v.label === "string" && typeof v.tone === "string"),
    c.lines.every(l => typeof l.key === "string" && typeof l.text === "string"), c.lines[0].text], [true, true, true, true, "Ще немає в repo Omarchy"])
})

test("card: a button's is one short line, its key first", () => {
  same([cardOf(tr, repoUpdate, "update"), cardOf(tr, sameVersion, "switch"), cardOf(tr, repoUpdate, "skip"),
    cardOf(tr, repoUpdate, "skip", [], { "claude-desktop": "18.35363.2-1" }), cardOf(tr, repoUpdate, "mute"),
    cardOf(tr, repoUpdate, "mute", ["claude-desktop"])]
    .map(cardText), [["Enter 18.35363.1-1 → 18.35363.2-1, in a terminal"], ["w Replace z-code-bin with z-code in a terminal; pacman asks first"],
      ["K Skip 18.35363.2-1: quiet until a newer version"], ["K Unskip 18.35363.2-1"], ["m Mute: no badge, no notification"], ["m Unmute"]])
  // No row, or a tip the checker did not write: no card.
  same([cardOf(tr, null, "update"), cardOf(tr, null, "switch"), cardOf(tr, null, "skip"), cardOf(tr, ahead, "update"),
    cardOf(tr, update, "switch")], [null, null, null, null, null])
  // Two lines at most at the card's width: about 90 characters.
  for (const code of shipped()) {
    const t = translator(m, code)
    const texts = [cardOf(t, codex, "build", [], {}, "build"), cardOf(t, codex, "build", [], {}, "explain"),
      cardOf(t, codex, "build", [], {}, "enable"), cardOf(t, repoUpdate, "update"), cardOf(t, sameVersion, "switch"),
      cardOf(t, repoUpdate, "skip"), cardOf(t, repoUpdate, "mute"), cardOf(t, noted, "notes")].map(c => c.lines[0].text)
    for (const text of texts) assert.ok(text.length <= 90, `${code}: "${text}" is ${text.length} characters`)
    assert.ok(/Omarchy/.test(cardOf(t, codex, "build", [], {}, "build").lines[0].text), `${code}: Build now's card says who has not signed it`)
  }
})

// --- release notes ------------------------------------------------------------------

test("notesUrl: the checker's link; nothing but an https one reaches the browser", () => {
  same([m.notesUrl(noted), m.notesUrl(Object.assign({}, noted, { notes: "http://x.com/" })),
    m.notesUrl(Object.assign({}, noted, { notes: "file:///etc/passwd" })), m.notesUrl(plain), m.notesUrl(null)],
  [noted.notes, "", "", "", ""])
})

test("release notes: the button's card says the version; the full footer does not say n", () => {
  same([cardText(cardOf(tr, noted, "notes")), cardOf(tr, plain, "notes"), cardOf(tr, null, "notes"),
    cardOf(tr, Object.assign({}, noted, { notes: "http://x.com/" }), "notes")],
  [["n Release notes for 0.105.0, in the browser"], null, null, null])
  same([cardOf(uk, noted, "notes").lines[0].text, cardOf(ru, noted, "notes").lines[0].text],
    ["Що нового у 0.105.0: відкрити в браузері", "Что нового в 0.105.0: открыть в браузере"])
  same(m.hintText(tr, false, noted, 2, [], {}, ""), "Enter update · K skip · m mute · Esc close")
})

test("release notes: a link to a changelog page is worded as the changelog", () => {
  same([cardText(cardOf(tr, R.changelog, "notes")), cardOf(uk, R.changelog, "notes").lines[0].text,
    cardOf(ru, R.changelog, "notes").lines[0].text],
  [["n Changelog, in the browser"], "Журнал змін: відкрити в браузері", "Список изменений: открыть в браузере"])
})

test("release notes: the note when the browser could not be asked to open the link", () => {
  same([m.partText(tr, m.notesFailedNote(noted)), m.partText(uk, m.notesFailedNote(noted)), m.partText(ru, m.notesFailedNote(noted))],
    ["Could not open the browser", "Не вдалося відкрити браузер", "Не удалось открыть браузер"])
  same(m.notesFailedNote(null), null)
})

test("cardPlace: beside the panel on the side with room, level with the row; below it when neither side has room", () => {
  const g = { screenWidth: 1920, margin: 6, gap: 8, cardLeft: 1500, cardRight: 1910, contentLeft: 1520, contentRight: 1890,
    rowTop: 300, rowBottom: 360, natural: 500, maxWidth: 340, minWidth: 220 }
  same(m.cardPlace(g), { side: "left", x: 1152, y: 300, width: 340 })
  same(m.cardPlace(Object.assign({}, g, { natural: 200 })), { side: "left", x: 1292, y: 300, width: 200 })
  same(m.cardPlace(Object.assign({}, g, { cardLeft: 4, cardRight: 414 })), { side: "right", x: 422, y: 300, width: 340 })
  // Less room than it wants but at least minWidth: narrower.
  same(m.cardPlace(Object.assign({}, g, { cardLeft: 264 })), { side: "left", x: 6, y: 300, width: 250 })
  same(m.cardPlace(Object.assign({}, g, { screenWidth: 600, cardLeft: 100, cardRight: 500, contentLeft: 120, contentRight: 480 })),
    { side: "below", x: 120, y: 368, width: 340 })
  same(m.cardPlace(Object.assign({}, g, { screenWidth: 400, cardLeft: 5, cardRight: 395, contentLeft: 25, contentRight: 375 })).width, 340)
  same(m.cardPlace(Object.assign({}, g, { screenWidth: 300, cardLeft: 5, cardRight: 295, contentLeft: 25, contentRight: 275 })).width, 250)
})

test("iconPath: the light twin on a light surface, relative paths inside the plugin only", () => {
  const app = Object.assign({}, plain, { icon: "assets/codex.svg", iconLight: "assets/codex-light.svg" })
  same([m.iconPath(app, false), m.iconPath(app, true), m.iconPath(null, true)], ["assets/codex.svg", "assets/codex-light.svg", ""])
  same(["assets/a.svg", "", "/etc/a.svg", "file:a", "a\\b", "assets/../../a.svg", "..a/b.svg"]
    .map(p => m.iconPath(Object.assign({}, plain, { icon: p }), false)), ["assets/a.svg", "", "", "", "", "", "..a/b.svg"])
})

// The QML calls luminance and clamp itself; no other function here does.
test("luminance: black is 0, white is 1", () => {
  same([m.luminance({ r: 0, g: 0, b: 0 }), m.luminance({ r: 1, g: 1, b: 1 }), m.luminance({ r: 0.5, g: 0.5, b: 0.5 }) < 0.5], [0, 1, true])
})

// --- the panel's layout ----------------------------------------------------------------------

const L = rowsOf({
  self: { pkg: "self:omabump", label: "Omabump", source: "self", installed: "0.6.0", latest: "0.6.0" },
  selfListed: { pkg: "self:omabump", label: "Omabump", source: "self", installed: "0.6.0", latest: "0.6.1", updateAvailable: true },
  a: { pkg: "a" }, b: { pkg: "b" }, c: { pkg: "c" },
  miseA: { pkg: "mise:a", source: "mise" }, miseC: { pkg: "mise:c", source: "mise" }, miseD: { pkg: "mise:d", source: "mise" },
  e: { pkg: "e", section: "plugin", latest: "2.0", updateAvailable: true }
})
const pkgsOf = (list) => list.map(app => app.pkg)
function sections(layout) {
  return { desktop: pkgsOf(layout.desktop), cli: pkgsOf(layout.cli), plugin: pkgsOf(layout.plugin),
    rows: pkgsOf(layout.rows), offsets: layout.offsets }
}

test("panelLayout: desktop apps, then CLI tools, then Omabump's own row, each in the order the check listed", () => {
  same(sections(m.panelLayout([L.miseA, L.b, L.selfListed, L.c, L.miseD, L.e])), {
    desktop: ["b", "c"], cli: ["mise:a", "mise:d"], plugin: ["self:omabump", "e"],
    rows: ["b", "c", "mise:a", "mise:d", "self:omabump", "e"], offsets: { desktop: 0, cli: 2, plugin: 4 }
  })
})

test("panelLayout: a row the checker does not list is left out of every section", () => {
  same(sections(m.panelLayout([L.b, L.self, L.miseA])), {
    desktop: ["b"], cli: ["mise:a"], plugin: [], rows: ["b", "mise:a"], offsets: { desktop: 0, cli: 1, plugin: 2 }
  })
})

test("panelLayout: with Show CLI tools off (parseStatus drops the CLI rows) the CLI section is empty", () => {
  const text = checkerFile([{ pkg: "mise:a", source: "mise" }, { pkg: "b" },
    { pkg: "self:omabump", source: "self", installed: "0.6.0", latest: "0.6.1", updateAvailable: true }])
  same(sections(m.panelLayout(m.parseStatus(text, false).apps)), {
    desktop: ["b"], cli: [], plugin: ["self:omabump"], rows: ["b", "self:omabump"], offsets: { desktop: 0, cli: 1, plugin: 1 }
  })
})

test("panelLayout: no rows, and a QVariantList of rows", () => {
  same(sections(m.panelLayout([])), { desktop: [], cli: [], plugin: [], rows: [], offsets: { desktop: 0, cli: 0, plugin: 0 } })
  same(sections(m.panelLayout(variantList([L.miseA, L.b]))),
    { desktop: ["b"], cli: ["mise:a"], plugin: [], rows: ["b", "mise:a"], offsets: { desktop: 0, cli: 1, plugin: 2 } })
})

test("rowPlace: each section's edges, with all three sections", () => {
  const layout = m.panelLayout([L.a, L.b, L.miseC, L.miseD, L.selfListed])
  same([0, 1, 2, 3, 4].map(i => m.rowPlace(layout, i)), [
    { section: "desktop", index: 0, first: true }, { section: "desktop", index: 1, first: false },
    { section: "cli", index: 0, first: true }, { section: "cli", index: 1, first: false },
    { section: "plugin", index: 0, first: true }])
})

test("rowPlace: empty sections are passed over", () => {
  // No desktop apps: row 0 is the first CLI.
  const noDesktop = m.panelLayout([L.miseC, L.selfListed])
  same([0, 1].map(i => m.rowPlace(noDesktop, i)),
    [{ section: "cli", index: 0, first: true }, { section: "plugin", index: 0, first: true }])
  // No CLIs: the self row follows the desktop apps.
  const noCli = m.panelLayout([L.a, L.selfListed])
  same([0, 1].map(i => m.rowPlace(noCli, i)),
    [{ section: "desktop", index: 0, first: true }, { section: "plugin", index: 0, first: true }])
  // Only the self row.
  same(m.rowPlace(m.panelLayout([L.selfListed]), 0), { section: "plugin", index: 0, first: true })
})

test("rowPlace: past the last row, or with no rows, no section's first row", () => {
  const layout = m.panelLayout([L.a, L.miseC])
  same(m.rowPlace(layout, 2), { section: "plugin", index: 0, first: false })
  same(m.rowPlace(layout, 3), { section: "plugin", index: 1, first: false })
  same(m.rowPlace(m.panelLayout([]), 0), { section: "plugin", index: 0, first: false })
})

test("hintText: the keys the cursor's row takes", () => {
  same([m.hintText(tr, true, update, 3, [], {}), m.hintText(tr, false, update, 3, [], {}),
    m.hintText(tr, false, update, 3, ["claude-desktop"], { "claude-desktop": "1.1.0" }),
    m.hintText(tr, false, indicator, 3, [], {}), m.hintText(tr, false, sameVersion, 3, [], {}), m.hintText(tr, false, plain, 3, [], {}),
    m.hintText(tr, false, appImage, 3, [], {}), m.hintText(tr, false, null, 3, [], {}), m.hintText(tr, false, null, 0, [], {})], [
    "Space change · Esc back", "Enter update · K skip · m mute · Esc close", "Enter update · K unskip · m unmute · Esc close",
    "↑↓ select · r refresh · s settings · K skip · m mute", "w switch package · m mute · Esc close",
    "↑↓ select · r refresh · s settings · m mute", "↑↓ select · r refresh · s settings · K skip · m mute",
    "↑↓ select · r refresh · s settings", "r refresh · s settings"])
})

test("hintText: b only on a row that offers Build now, by its step", () => {
  same([m.hintText(tr, false, ahead, 2, [], {}, "build"), m.hintText(tr, false, ahead, 2, [], {}, "enable"),
    m.hintText(tr, false, ahead, 2, [], {}, ""), m.hintText(tr, false, update, 2, [], {}, "")],
  ["b build now · K skip · m mute · Esc close", "b turn on Build now · K skip · m mute · Esc close",
    "↑↓ select · r refresh · s settings · K skip · m mute", "Enter update · K skip · m mute · Esc close"])
})

test("hintText: a while the header has Update all, u on a row with a version to roll back to", () => {
  const hint = (app, count, step = "") => m.hintText(tr, false, app, 3, [], {}, step, count)
  same([hint(update, 1), hint(update, 2), hint(both, 2, "build"), hint(R.rollback, 0), hint(R.rollback, 2), hint(null, 2),
    hint(sameVersion, 2), hint(codex, 2, "build"), m.hintText(tr, true, both, 3, [], {}, "build", 2)], [
    "Enter update · K skip · m mute · Esc close", "Enter update · a update all · K skip · m mute · Esc close",
    // Six keys at most: Esc is the one left out.
    "Enter update · b build now · a update all · u roll back · K skip · m mute",
    "↑↓ select · u roll back · r refresh · s settings · m mute",
    "↑↓ select · a update all · u roll back · r refresh · s settings · m mute",
    "↑↓ select · a update all · r refresh · s settings",
    "w switch package · a update all · m mute · Esc close",
    "b build now · a update all · K skip · m mute · Esc close", "Space change · Esc back"])
  same([0, 1, 2, 3].map(m.updateAllShown), [false, false, true, true])
  same(m.hintWrapped("w switch package · Esc close"), "w\u00a0switch\u00a0package\u00a0· Esc\u00a0close")
})

test("keyAction: CapsLock J and K move the cursor, Shift+K skips", () => {
  const shift = m.shiftModifier
  same(shift, 0x02000000)
  same([m.keyAction("K", 0, false, true), m.keyAction("J", 0, false, true), m.keyAction("K", shift, false, true),
    m.keyAction("J", shift, false, true), m.keyAction("K", shift | 0x04000000, false, true), m.keyAction("K", undefined, false, true),
    m.keyAction("K", shift, false, false), m.keyAction("K", shift, true, true), m.keyAction("K", 0, true, true)],
    ["up", "down", "skip", "", "skip", "skip", "", "", "up"])
})

test("keyAction: the panel's letter keys, in the settings view and without a cursor", () => {
  const keys = ["s", "S", "\b", "r", "R", "c", "C", "w", "W", "m", "M", "x", "k", "n", "N"]
  same(keys.map(k => m.keyAction(k, 0, false, true)),
    ["settings", "settings", "", "refresh", "refresh", "", "", "switch", "switch", "mute", "mute", "", "up", "notes", "notes"])
  same(keys.map(k => m.keyAction(k, 0, true, true)), ["settings", "settings", "back", "", "", "", "", "", "", "", "", "", "up", "", ""])
  same(keys.map(k => m.keyAction(k, 0, false, false)), ["settings", "settings", "", "refresh", "refresh", "", "", "", "", "", "", "", "up", "", ""])
  same([m.keyAction("b", 0, false, true), m.keyAction("B", 0x02000000, false, true), m.keyAction("b", 0, true, true), m.keyAction("b", 0, false, false)],
    ["build", "build", "", ""])
})

test("keyAction: Russian/Ukrainian JCUKEN keys, Cyrillic CapsLock+Shift+л, and Alt modifier guard", () => {
  const shift = m.shiftModifier
  same(["о", "л", "к", "ы", "і", "ь", "и", "ц", "т"].map(k => m.keyAction(k, 0, false, true)),
    ["down", "up", "refresh", "settings", "settings", "mute", "build", "switch", "notes"])
  same([m.keyAction("Л", shift, false, true), m.keyAction("л", shift, false, true)],
    ["skip", "skip"])
  same([m.keyAction("r", m.altModifier, false, true), m.keyAction("s", m.metaModifier, false, true)], ["", ""])
})

test("installedAppCount: counts user apps/CLIs without the hidden plugin row", () => {
  same(m.installedAppCount([{ pkg: "self:omabump", section: "plugin" }]), 0)
  same(m.installedAppCount([{ pkg: "claude-desktop", section: "desktop" }, { pkg: "self:omabump", section: "plugin" }]), 1)
})

test("clamp", () => {
  same([m.clamp(5, 0, 3), m.clamp(-1, 0, 3), m.clamp(2, 0, 3)], [3, 0, 2])
})

test("settingsLayout: the interval, the toggles, then the quiet line while it lists any", () => {
  same([m.settingsLayout(0, false), m.settingsLayout(0, true), m.settingsLayout(3, false), m.settingsLayout(3, true)], [
    { intervalRow: 0, toggleOffset: 1, quietRow: 1, lastRow: 0 },
    { intervalRow: 0, toggleOffset: 1, quietRow: 1, lastRow: 1 },
    { intervalRow: 0, toggleOffset: 1, quietRow: 4, lastRow: 3 },
    { intervalRow: 0, toggleOffset: 1, quietRow: 4, lastRow: 4 }])
})

// --- panel text ----------------------------------------------------------------------------

test("checkedText: how long ago the last check ended", () => {
  const now = Date.parse("2026-10-07T12:00:00Z")
  same([m.checkedText(tr, true, "", now), m.checkedText(tr, false, "", now), m.checkedText(tr, false, "nonsense", now),
    m.checkedText(tr, false, "2026-10-07T11:59:30Z", now), m.checkedText(tr, false, "2026-10-07T11:15:00Z", now),
    m.checkedText(tr, false, "2026-10-07T07:00:00Z", now), m.checkedText(tr, false, "2026-10-04T12:00:00Z", now),
    m.checkedText(tr, false, "2026-10-07T13:00:00Z", now)],
    ["checking", "not checked yet", "", "checked just now", "checked 45 min ago", "checked 5 h ago", "checked 3 d ago", "checked just now"])
})

test("intervalOptions: each in hours, minutes or seconds; a hand-set value stays selectable", () => {
  same(m.intervalOptions(tr, [300, 3600], 3600), [{ value: "300", label: "5 min" }, { value: "3600", label: "1 h" }])
  same(m.intervalOptions(tr, [300, 3600, 7200], 90), [{ value: "90", label: "90 s" }, { value: "300", label: "5 min" },
    { value: "3600", label: "1 h" }, { value: "7200", label: "2 h" }])
})

// The checker's state as Main.qml's summary holds it.
function summary(fields) {
  return Object.assign({
    checking: false, checkFailed: false, checkedAt: "2026-10-07T11:00:00Z", appCount: 3, updateCount: 0, aheadCount: 0,
    waitingCount: 0, quietCount: 0, errorCount: 0, mutedErrorCount: 0, uncheckedCount: 0, staleCount: 0, pkgsFollowing: false
  }, fields)
}
// The hero's state, without what quiet rows hold back.
const hero = (t, s, checked = "") => m.heroMeta(t, Object.assign({}, s, { quietCount: 0 }), false, checked)

test("heroMeta: one state, the most pressing", () => {
  same([summary({ checkFailed: true, updateCount: 2 }), summary({ updateCount: 1 }), summary({ updateCount: 2, waitingCount: 1 }),
    summary({ waitingCount: 2 }), summary({ waitingCount: 1, staleCount: 1 }),
    summary({ staleCount: 1, errorCount: 1 }), summary({ errorCount: 1 }), summary({ checkedAt: "" }), summary({ uncheckedCount: 2 }),
    summary({}), summary({ appCount: 0 })].map(s => hero(tr, s, "checked 5 min ago")),
    ["Check failed", "1 update", "2 updates", "2 newer, no Update here", "1 newer, no Update here",
      "Last known, checked 5 min ago", "Check failed", "Not checked yet",
      "All checked current, 2 unchecked", "All current", ""])
})

test("heroMeta: Settings, Checking…, or the state and what quiet rows hold back (not a muted row's failure)", () => {
  same([m.heroMeta(tr, summary({ checking: true }), true, ""), m.heroMeta(tr, summary({ checking: true }), false, ""),
    m.heroMeta(tr, summary({ quietCount: 1, mutedErrorCount: 1 }), false, ""), m.heroMeta(tr, summary({ checkedAt: "", quietCount: 1 }), false, ""),
    m.heroMeta(tr, summary({ appCount: 0 }), false, ""), m.heroMeta(tr, summary({ updateCount: 1, quietCount: 2 }), false, "")],
  ["Settings", "Checking…", "All current (+1 muted/skipped)", "Not checked yet", "", "1 update (+2 muted/skipped)"])
})

test("tooltipText: the full count, as IPC status says it too, and a muted row's failure", () => {
  same([summary({ updateCount: 2, waitingCount: 1, errorCount: 1, staleCount: 1, uncheckedCount: 1, quietCount: 1 }),
    summary({ checkFailed: true, errorCount: 1 }), summary({ errorCount: 2 }), summary({ uncheckedCount: 1 }),
    summary({ mutedErrorCount: 1 }), summary({ quietCount: 2, mutedErrorCount: 1 }), summary({ mutedErrorCount: 2 })]
    .map(s => m.tooltipText(tr, s)), [
    "Omabump: 2 updates, 1 newer without an install path, check failed for 1 app, last known for 1 app, 1 unchecked (+1 muted/skipped)",
    "Omabump: check failed", "Omabump: check failed for 2 apps", "Omabump: All checked current, 1 unchecked",
    "Omabump up to date (check failed for 1 muted app)", "Omabump up to date (+2 muted/skipped, check failed for 1 muted app)",
    "Omabump up to date (check failed for 2 muted apps)"])
})

test("followingText: the footer line", () => {
  same([m.followingText(tr, summary({ pkgsFollowing: true })), m.followingText(tr, summary({}))],
    ["omarchy-pkgs: following master (unpinned)", ""])
})

test("tooltipText: the bar icon's tooltip and IPC status", () => {
  same([summary({}), summary({ quietCount: 1 }), summary({ updateCount: 1 }), summary({ checkedAt: "" }), summary({ appCount: 0 }),
    summary({ pkgsFollowing: true })].map(s => m.tooltipText(tr, s)), [
    "Omabump up to date", "Omabump up to date (+1 muted/skipped)", "Omabump: 1 update", "Omabump: not checked yet",
    "Omabump: none installed", "Omabump up to date\nomarchy-pkgs: following master (unpinned)"])
})

test("emptyText: none installed only once a check said so, not before one or after a failed one", () => {
  const empty = (fields, hidden = 0, t = tr) => Object.values(m.emptyText(t, summary(Object.assign({ appCount: 0 }, fields)), hidden))
  const none = ["No agent desktop apps or CLIs installed", "Install from the Omarchy menu, AI"]
  const never = ["Not checked yet", "Press r to look for installed apps"]
  const failed = ["Could not check what is installed", "Press r to check again"]
  const hidden = ["CLI tools are hidden", "Turn on Show CLI tools in Settings (s)"]
  same([empty({}), empty({ checkedAt: "" }), empty({ checkedAt: "", checkFailed: true }), empty({ checkFailed: true }),
    empty({ checkedAt: "", checking: true, checkFailed: true }), empty({}, 2), empty({ checkFailed: true }, 2)],
  [none, never, failed, failed, ["Checking for new versions…", ""], hidden, hidden])
  same([uk, ru].map(t => [empty({ checkedAt: "" }, 0, t)[0], empty({ checkFailed: true }, 0, t)[0]]),
    [["Ще не перевірено", "Не вдалося перевірити, що встановлено"], ["Ещё не проверено", "Не удалось проверить, что установлено"]])
})

test("emptyText: a first check that could not read what is installed, as the checker writes it", () => {
  const status = m.parseStatus(checkerFile([], { checkedAt: "2026-12-22T10:00:00Z", runError: "pacman -Q failed" }), true)
  const failure = m.failureText("", status.failures, status.apps, [])
  const s = m.summary({ checking: false, checkFailed: failure !== "", checkedAt: status.checkedAt }, status.apps, [], {})
  same([failure, m.emptyText(tr, s, 0).title], ["pacman -Q failed", "Could not check what is installed"])
})

test("heroMeta and tooltipText: updates, then ahead of the repo", () => {
  const s = summary({ checkedAt: "x", updateCount: 2, aheadCount: 1 })
  same([hero(tr, s), hero(tr, Object.assign({}, s, { updateCount: 0 })), m.tooltipText(tr, s),
    m.tooltipText(tr, Object.assign({}, s, { updateCount: 0 }))],
    ["2 updates · 1 ahead of the repo", "1 ahead of the repo", "Omabump: 2 updates, 1 ahead of the repo", "Omabump: 1 ahead of the repo"])
})

// --- the catalogs ------------------------------------------------------------------

// Where keys are used: Model.js picks most of them, the QML the labels,
// and the checker (lib/omabump) the notes it writes parts for and the
// notifications.
const keySources = ["Model.js", ...fs.readdirSync(root).filter(f => f.endsWith(".qml")).sort(),
  ...fs.readdirSync(path.join(root, "lib/omabump")).filter(f => f.endsWith(".py")).sort().map(f => `lib/omabump/${f}`)]
  .map(f => [f, fs.readFileSync(path.join(root, f), "utf8")])
const english = catalog("en")
const namespaces = [...new Set(Object.keys(english).map(k => k.split(".")[0]))]
const escape = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
// A key as a word of its own: not part of a longer name or path.
const keyPattern = key => new RegExp(`(^|[^A-Za-z0-9_./-])${escape(key)}($|[^A-Za-z0-9_.-])`)
const forms = v => typeof v === "string" ? [v] : Object.values(v)
const holes = s => [...new Set(s.match(/%[0-9]+/g) || [])].sort().join(" ")

test("catalogs: every file in i18n/ is a flat JSON object of strings and plural entries", () => {
  for (const code of shipped()) {
    const c = catalog(code)
    assert.ok(c && typeof c === "object" && !Array.isArray(c), `${code}.json is an object`)
    for (const [key, v] of Object.entries(c)) {
      assert.ok(/^[a-z]+\.[A-Za-z0-9]+$/.test(key), `${code}: ${key} is a flat key`)
      assert.ok(typeof v === "string" && v !== "" || v && typeof v === "object" && !Array.isArray(v)
        && Object.values(v).every(f => typeof f === "string" && f !== ""), `${code}: ${key} is a string or plural forms`)
    }
  }
})

// A key in the code: quoted, or the first word after part or say.
test("catalogs: every key the code uses is in en.json", () => {
  const key = `((?:${namespaces.join("|")})\\.[a-z][A-Za-z0-9]*)`
  // And by the shape of the call, whatever the namespace: a key of a new
  // one, which en.json does not have yet, is a key in use all the same.
  const anyKey = "([a-z]+\\.[a-z][A-Za-z0-9]*)"
  const used = [new RegExp(`"${key}"`, "g"), new RegExp(`\\b(?:part|say) ${key}(?![A-Za-z0-9_.-])`, "g"),
    new RegExp(`\\b(?:t|tn|say|sayCount)\\((?:tr, )?"${anyKey}"`, "g"), new RegExp(`^\\s*[^#\\n]*\\b(?:part|say) ${anyKey}(?= |\\)|"|$)`, "gm")]
  const unknown = [], seen = new Set()
  for (const [file, text] of keySources)
    for (const re of used)
      for (const match of text.matchAll(re)) {
        seen.add(match[1])
        if (!(match[1] in english)) unknown.push(`${file}: ${match[1]}`)
      }
  same(unknown, [])
  assert.ok(seen.size > 100, `found the keys in use: ${seen.size}`)
})

test("catalogs: every key in en.json is used", () => {
  same(Object.keys(english).filter(key => !keySources.some(([, text]) => keyPattern(key).test(text))), [])
})

test("catalogs: no English string of the catalog is spelled out in Model.js or the QML", () => {
  const code = keySources.filter(([file]) => !file.startsWith("bin/") && !file.startsWith("lib/")).map(([, text]) => text).join("\n")
  const spelled = []
  for (const [key, v] of Object.entries(english))
    for (const form of forms(v))
      if (/[A-Za-z]{2,} [A-Za-z]/.test(form) && (code.includes(`"${form}"`) || code.includes(`'${form}'`))) spelled.push(key)
  same(spelled, [])
})

test("catalogs: English's plural entries have one and other, and nothing else", () => {
  for (const [key, v] of Object.entries(english))
    if (typeof v !== "string") same([key, Object.keys(v).sort()], [key, ["one", "other"]])
})

for (const code of shipped().filter(c => c !== "en")) {
  test(`catalogs: ${code}.json has exactly en.json's keys, each the same kind`, () => {
    const c = catalog(code)
    same(Object.keys(c).sort(), Object.keys(english).sort())
    same(Object.keys(english).filter(k => (typeof c[k] === "string") !== (typeof english[k] === "string")), [])
  })
  test(`catalogs: ${code}.json fills the same %n holes as English, in every form`, () => {
    const c = catalog(code), wrong = []
    for (const key of Object.keys(english))
      for (const form of c[key] === undefined ? [] : forms(c[key]))
        if (holes(form) !== holes(forms(english[key])[forms(english[key]).length - 1])) wrong.push(`${key}: ${form}`)
    same(wrong, [])
  })
  test(`catalogs: ${code}.json's plural entries have the categories ${code} counts reach`, () => {
    const c = catalog(code)
    for (const key of Object.keys(english))
      if (typeof c[key] === "object") same([key, Object.keys(c[key]).sort()], [key, categories(code).slice().sort()])
  })
}

test("catalogs: tests/plural.js's rules are those of the Omarchy installed here, if any", () => {
  const file = [process.env.OMARCHY_PATH && path.join(process.env.OMARCHY_PATH, "shell/Commons/Plural.js"),
    "/usr/share/omarchy/shell/Commons/Plural.js"].find(f => f && fs.existsSync(f))
  if (!file) return
  const installed = loadPlural(file)
  const locales = [process.env.OMARCHY_PATH && path.join(process.env.OMARCHY_PATH, "default/i18n/locales.json"),
    "/usr/share/omarchy/default/i18n/locales.json"].find(f => f && fs.existsSync(f))
  const codes = locales ? Object.keys(JSON.parse(fs.readFileSync(locales, "utf8"))) : shipped()
  const counts = [...Array(300).keys(), 1000, 1001, 1011, 1021, 1000000]
  for (const code of codes) {
    same([code, counts.map(n => category(code, n))], [code, counts.map(n => installed.category(code, n))])
    same([code, categories(code)], [code, [...installed.categories(code)]])
  }
})

// --- in Ukrainian and Russian -------------------------------------------------------

test("uk: counts take the plural form of the count (1, 2, 5, 11, 21)", () => {
  const at = days => new Date(Date.parse("2026-10-07T12:00:00Z") - days * 86400000).toISOString()
  const now = Date.parse("2026-10-07T12:00:00Z")
  same([1, 2, 5, 11, 21].map(d => m.checkedText(uk, false, at(d), now)),
    ["перевірено 1 день тому", "перевірено 2 дні тому", "перевірено 5 днів тому", "перевірено 11 днів тому", "перевірено 21 день тому"])
  same([1, 2, 5, 21].map(n => hero(uk, summary({ updateCount: n }))),
    ["1 оновлення", "2 оновлення", "5 оновлень", "21 оновлення"])
  same([1, 2, 5, 21].map(n => m.tooltipText(uk, summary({ errorCount: n }))),
    ["Omabump: перевірка не вдалася для 1 програми", "Omabump: перевірка не вдалася для 2 програм",
      "Omabump: перевірка не вдалася для 5 програм", "Omabump: перевірка не вдалася для 21 програми"])
})

test("uk: the header's two counts, each in its own form", () => {
  same(m.heroMeta(uk, summary({ updateCount: 2, aheadCount: 5, quietCount: 1 }), false, ""),
    "2 оновлення · 5 новіших, ніж у repo (+1 приглушено/пропущено)")
  same(hero(uk, summary({ updateCount: 21, aheadCount: 1 })), "21 оновлення · 1 новіша, ніж у repo")
})

test("ru: counts take the plural form of the count (1, 2, 5, 11, 22)", () => {
  same([1, 2, 5, 11, 22].map(n => hero(ru, summary({ updateCount: n }))),
    ["1 обновление", "2 обновления", "5 обновлений", "11 обновлений", "22 обновления"])
  same(m.tooltipText(ru, summary({ updateCount: 3, aheadCount: 1 })), "Omabump: 3 обновления, 1 новее, чем в repo")
})

test("a language Omabump has no catalog for, or a key its catalog lacks, reads English", () => {
  const pt = m.catalogTranslator([{ strings: {}, plural: () => "other" }, { strings: english, plural: m.englishPlural }], String)
  same(hero(pt, summary({ updateCount: 1 })), "1 update")
  const partial = m.catalogTranslator([{ strings: { "count.updates": { other: "%1 x" } }, plural: () => "one" },
    { strings: english, plural: m.englishPlural }], String)
  // The form the translation lacks is its other form, as Plural.pick has it.
  same([hero(partial, summary({ updateCount: 1 })), m.heroMeta(partial, summary({}), true, "")], ["1 x", "Settings"])
})

// --- rules the checker applies too ---------------------------------------------------

// tests/shared-rules.json, which tests/py/test_shared_rules.py holds the
// checker to.
const shared = JSON.parse(fs.readFileSync(path.join(root, "tests", "shared-rules.json"), "utf8"))

test("mutedApps and skippedVersions: what load_quiet keeps of the widget's entry, and every skip of the first 200", () => {
  for (const c of shared.quiet) {
    const skips = m.skippedVersions(c.entry)
    // load_quiet keeps of those only the versions a skip may hold, which
    // the panel leaves to the checker (isSkipped).
    same({ name: c.name, muted: m.mutedApps(c.entry).slice().sort(),
      skipped: Object.fromEntries(Object.entries(skips).filter(([pkg]) => pkg in c.skipped)) },
    { name: c.name, muted: c.muted, skipped: c.skipped })
    const strings = Object.entries(c.entry.skippedVersions).filter(([, v]) => typeof v === "string").slice(0, m.quietMax)
    same({ name: c.name, skips: skips }, { name: c.name, skips: Object.fromEntries(strings) })
  }
})

test("failureText: a failure of the check counts as failure_counts has it", () => {
  const facts = { a: { pkg: "a" }, b: { pkg: "b" }, v: { pkg: "v" }, "mise:m": { pkg: "mise:m", source: "mise" } }
  const files = checkerFiles(shared.failures.map(c => ({ apps: c.shown.map(pkg => facts[pkg]) })))
  shared.failures.forEach((c, i) => {
    const file = JSON.parse(files[i])
    file.failures = [c.failure]
    const read = m.parseStatus(JSON.stringify(file), c.showCli)
    same({ name: c.name, counts: m.failureText("", read.failures, read.apps, c.muted) !== "" },
      { name: c.name, counts: c.counts })
  })
})

test("ensureContrast and dimColor: raise low-contrast light/dark theme colors to >= 4.5:1", () => {
  const rgb = hex => ({
    r: parseInt(hex.slice(1, 3), 16) / 255,
    g: parseInt(hex.slice(3, 5), 16) / 255,
    b: parseInt(hex.slice(5, 7), 16) / 255
  })
  // Rose Pine light: yellow warning (#ea9d34) and dim on #faf4ed previously < 2.8:1
  const rpBg = rgb("#faf4ed"), rpFg = rgb("#575279"), rpWarn = rgb("#ea9d34")
  const rpCur = m.mixRgb(rpBg, rpFg, 0.08)
  const fixedWarn = m.ensureContrast(rpWarn, rpCur, 4.5)
  const fixedDim = m.dimColor(rpFg, rpCur, 4.5)
  same(m.contrastRatio(fixedWarn, rpCur) >= 4.49, true)
  same(m.contrastRatio(fixedDim, rpCur) >= 4.49, true)
  // Miasma dark: urgent (#685742) on #222222 previously 1.94:1
  const miBg = rgb("#222222"), miUrg = rgb("#685742")
  same(m.contrastRatio(m.ensureContrast(miUrg, miBg, 4.5), miBg) >= 4.49, true)
  // Already-compliant color stays unchanged
  const white = rgb("#ffffff"), black = rgb("#000000")
  same(m.ensureContrast(black, white, 4.5), black)
  // Mid-tone background (#787878, luminance ~0.187): black beats white (>= 4.5:1)
  const midBg = rgb("#787878"), red = rgb("#cc3333")
  same(m.contrastRatio(m.ensureContrast(red, midBg, 4.5), midBg) >= 4.49, true)
  // Custom low-contrast theme: dimColor never exceeds primary foreground contrast
  const lowBg = rgb("#333333"), lowFg = rgb("#777777")
  const lowDim = m.dimColor(lowFg, lowBg, 4.5)
  same(m.contrastRatio(lowDim, lowBg) <= m.contrastRatio(lowFg, lowBg) + 1e-6, true)
})

test("checkErrorText: synthetic -1 reports a human-readable start failure", () => {
  same(m.checkErrorText(tr, "failed", -1, 660), tr.t("error.checkNoStart"))
  same(m.checkErrorText(tr, "failed", 2, 660), "Check failed (exit 2), see the shell log")
})

test("buildPress: two-step warning, sliding hold guard, row switch, and immediate build when enabled", () => {
  const rowA = { pkg: "a", actions: ["build"] }
  const rowB = { pkg: "b", actions: ["build"] }
  const plain = { pkg: "c", actions: ["update"] }

  // Non-buildable row does nothing and preserves state
  same(m.buildPress(plain, false, "", 0, 1000), { action: "", explainedPkg: "", explainedAt: 0 })

  // First press when buildAhead is off explains and timestamps
  let st = m.buildPress(rowA, false, "", 0, 1000)
  same(st, { action: "explain", explainedPkg: "a", explainedAt: 1000 })

  // Double-click at +120 ms is ignored and slides the guard timestamp forward
  st = m.buildPress(rowA, false, st.explainedPkg, st.explainedAt, 1120)
  same(st, { action: "ignore", explainedPkg: "a", explainedAt: 1120 })

  // Held `b` auto-repeating every 25 ms from +250 ms to +2000 ms never enables
  st = m.buildPress(rowA, false, "", 0, 1000)
  for (let t = 1250; t <= 3000; t += 25) {
    st = m.buildPress(rowA, false, st.explainedPkg, st.explainedAt, t)
    same(st.action, "ignore")
    same(st.explainedAt, t)
  }

  // Switching to another buildable row explains the new row immediately
  st = m.buildPress(rowB, false, st.explainedPkg, st.explainedAt, 3050)
  same(st, { action: "explain", explainedPkg: "b", explainedAt: 3050 })

  // Deliberate second press after >= 500 ms enables and resets explanation state
  st = m.buildPress(rowB, false, st.explainedPkg, st.explainedAt, 3550)
  same(st, { action: "enable", explainedPkg: "", explainedAt: 0 })

  // With buildAhead already on, builds immediately
  same(m.buildPress(rowA, true, "", 0, 4000), { action: "build", explainedPkg: "", explainedAt: 0 })
})

test("batchUpdatable: non-quiet updatable rows only, excluding plugin and ahead-only", () => {
  const mk = (o) => Object.assign({}, m.emptyView, o)
  const rows = [
    mk({ pkg: "claude-desktop", section: "desktop", actions: ["update"], newer: "update", latest: "2.0" }),
    mk({ pkg: "codex-muted", section: "desktop", actions: ["update"], newer: "update", latest: "2.0" }),
    mk({ pkg: "opencode-skipped", section: "cli", actions: ["update"], newer: "update", latest: "2.5", skipped: true }),
    mk({ pkg: "antigravity-ahead", section: "desktop", actions: ["build"], newer: "ahead", latest: "3.0" }),
    mk({ pkg: "claude-code", section: "cli", actions: ["update"], newer: "update", latest: "2.1" }),
    mk({ pkg: "self:omabump", section: "plugin", actions: ["update"], newer: "update", latest: "0.8.0" }),
  ]
  const batch = m.batchUpdatable(rows, ["codex-muted"], { "opencode-skipped": "2.5" })
  same(batch.map(r => r.pkg), ["claude-desktop", "claude-code"])
})

test("rollbackable and card('rollback'): shows u tip only when cached rollback exists", () => {
  const mk = (o) => Object.assign({}, m.emptyView, o)
  const withRb = mk({
    pkg: "antigravity", label: "Antigravity", rollback: "2.38.0-1",
    tips: { rollback: { key: "row.rollbackTip", args: ["2.38.0-1"] } }
  })
  const withoutRb = mk({ pkg: "antigravity", label: "Antigravity", rollback: "" })
  same(m.rollbackable(withRb), true)
  same(m.rollbackable(withoutRb), false)
  same(m.card(tr, withRb, "rollback", [], {}, ""),
    { title: "", tag: "", versions: [], lines: [{ key: "u", text: "Roll back to 2.38.0-1 in a terminal; pacman asks first" }] })
  same(m.card(tr, withoutRb, "rollback", [], {}, ""), null)
})

test("keyAction: updateAll (a/ф) and rollback (u/г)", () => {
  same(m.keyAction("a", 0, false, false), "updateAll")
  same(m.keyAction("A", 0, false, true), "updateAll")
  same(m.keyAction("ф", 0, false, true), "updateAll")
  same(m.keyAction("a", 0, true, true), "")
  same(m.keyAction("u", 0, false, true), "rollback")
  same(m.keyAction("U", 0, false, true), "rollback")
  same(m.keyAction("г", 0, false, true), "rollback")
  same(m.keyAction("u", 0, false, false), "")
  same(m.keyAction("u", 0, true, true), "")
})

done()
