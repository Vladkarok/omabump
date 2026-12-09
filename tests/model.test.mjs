// Tests for Model.js, the panel's own part: the words, in English,
// Ukrainian and Russian; what the settings change between checks (mute,
// skip, Show CLI tools, Build now); status.json as the panel reads it; the
// layout, the keys and this shell's checks. What a row shows and offers
// is the checker's (lib/omabump/view.py, tests/py/test_view.py): the rows
// here are views as it writes them. Prints TAP, which tests/model.sh hands
// to tests/run; exits non-zero when any test fails.
import assert from "node:assert/strict"
import fs from "node:fs"
import path from "node:path"
import { loadModel, root } from "./model.mjs"
import { translator, shipped, catalog, category, categories, loadPlural } from "./strings.mjs"

const m = loadModel()
// English, as the panel words it on a shell without Commons.Translations:
// Model.catalogTranslator over en.json.
const tr = translator(m, "en")
// And Ukrainian and Russian, as Commons.Translations words them.
const uk = translator(m, "uk")
const ru = translator(m, "ru")

let total = 0, failed = 0
function test(name, fn) {
  total++
  try {
    fn()
    console.log(`ok ${total} - ${name}`)
  } catch (e) {
    failed++
    console.log(`not ok ${total} - ${name}`)
    for (const line of String(e && e.message || e).split("\n").slice(0, 20)) console.log(`#   ${line}`)
  }
}
// Objects made inside the model's context have its prototypes, which
// deepStrictEqual tells apart from this file's: compare them as JSON.
function same(actual, expected) {
  assert.deepStrictEqual(actual === undefined ? undefined : JSON.parse(JSON.stringify(actual)), expected)
}

// A row's card (Model.rowCard and the buttons' cards) as lines of text:
// the title with its tag, each version as "label value (tone)" and its
// tag, each sentence after its key.
function cardText(c) {
  if (!c) return c
  const out = []
  if (c.title !== "") out.push(c.tag !== "" ? `${c.title} [${c.tag}]` : c.title)
  for (const v of c.versions) out.push(`${v.label} ${v.value} (${v.tone})` + (v.tag !== "" ? ` · ${v.tag}` : ""))
  for (const l of c.lines) out.push(l.key !== "" ? `${l.key} ${l.text}` : l.text)
  return out
}

// A part, as the checker writes them: {key, args}.
const P = (key, ...args) => ({ key, args })
// A row as Model.parseStatus hands it on: the view the checker wrote for
// it (lib/omabump/view.py), with its pkg.
function view(fields) {
  return Object.assign({
    pkg: "app", label: "App", section: "desktop", listed: true, icon: "", iconLight: "", installed: "1.0.0",
    latest: "1.0.0", newer: "", checking: false, stale: false, unchecked: false, error: "", skipped: false,
    skipOver: "", line: [], actions: [], tips: {}, notes: "", card: { versions: [], lines: [] }
  }, fields)
}
// QML hands lists over as QVariantList: indexable, with a length, not an Array.
function variantList(items) {
  const list = { length: items.length }
  items.forEach((item, i) => { list[i] = item })
  return list
}
// A version on a card, as the checker writes it.
const V = (label, value, tone, newest) => ({ label, value, tone, newest: !!newest })
const L = (key, ...parts) => ({ key, text: parts })

// Views of rows, as a check writes them.
const update = view({ pkg: "claude-desktop", label: "Claude", latest: "1.1.0", newer: "update",
  actions: ["update"], tips: { update: P("row.updateTip", "1.0.0", "1.1.0") } })
const miseUpdate = view({ pkg: "mise:claude", label: "Claude Code", section: "cli", installed: "2.0.0", latest: "2.0.1",
  newer: "update", actions: ["update"] })
const indicator = view({ pkg: "kimi", latest: "2.0", newer: "waiting", line: [P("row.noRoute")] })
const ahead = view({ pkg: "a", label: "Codex", latest: "2.0", newer: "ahead", actions: ["build"] })
const sameVersion = view({ pkg: "z-code", installed: "2.0", latest: "2.0", line: [P("row.installedAs", "z-code-bin")],
  actions: ["switch"], tips: { switch: P("row.switchTip", "z-code-bin", "z-code") } })
const appImage = view({ pkg: "t3code-bin", label: "T3 Code", installed: "0.1.0", latest: "0.1.1", newer: "waiting",
  line: [P("note.updatesItselfOpen", "T3 Code")] })
// The rows of the owner's panel on 2026-12-06: Codex ahead of the repo
// with Build now, a current repo row, the same with an Update, and a
// vendor package whose feed failed.
const codex = view({ pkg: "openai-codex-desktop", label: "Codex", installed: "26.1123.101703", latest: "26.1201.41126",
  newer: "ahead", line: [P("note.notInRepo")], actions: ["build"],
  card: { versions: [V("tip.labelInstalled", "26.1123.101703-1", "dim"), V("tip.labelRepo", "26.1123.101703-1", "plain"),
    V("tip.labelVendor", "26.1201.41126", "warning", true)],
  lines: [L("", P("note.notInRepo")), L("b", P("tip.buildAt", "cc0fd12"))] } })
const current = view({ pkg: "claude-desktop", label: "Claude Desktop", installed: "18.35363.2", latest: "18.35363.2",
  card: { versions: [V("tip.labelInstalled", "18.35363.2-1", "dim"), V("tip.labelRepo", "18.35363.2-1", "plain"),
    V("tip.labelVendor", "18.35363.2", "plain", true)], lines: [L("", P("tip.repo"))] } })
const repoUpdate = view({ pkg: "claude-desktop", label: "Claude Desktop", installed: "18.35363.1", latest: "18.35363.2",
  newer: "update", actions: ["update"], tips: { update: P("row.updateTip", "18.35363.1-1", "18.35363.2-1") },
  card: { versions: [V("tip.labelInstalled", "18.35363.1-1", "dim"), V("tip.labelRepo", "18.35363.2-1", "urgent"),
    V("tip.labelVendor", "18.35363.2", "plain", true)], lines: [L("Enter", P("tip.updateRepo", "18.35363.2-1"))] } })
const feedFailed = view({ pkg: "zcode", label: "ZCode", installed: "4.1.2", latest: "4.1.3", newer: "update", stale: true,
  error: "feed answered 503", line: [P("row.checkFailed", "feed answered 503")], actions: ["update"],
  tips: { update: P("row.updateTip", "4.1.2", "4.1.3") },
  card: { versions: [V("tip.labelInstalled", "4.1.2-1", "dim"), V("tip.labelVendor", "4.1.3", "latest", true)],
    lines: [L("", P("row.checkFailed", "feed answered 503")), L("Enter", P("tip.updateVendorPkg", "4.1.3"))] } })
// A row with the link to its release notes.
const noted = view({ pkg: "crush-bin", label: "Crush", installed: "0.104.0", latest: "0.105.0", newer: "update",
  actions: ["update"], notes: "https://github.com/charmbracelet/crush/releases/tag/v0.105.0",
  tips: { update: P("row.updateTip", "0.104.0", "0.105.0"), notes: P("row.notesTip", "0.105.0") },
  card: { versions: [V("tip.labelInstalled", "0.104.0-1", "dim"), V("tip.labelVendor", "0.105.0", "latest", true)],
    lines: [L("Enter", P("tip.update", "0.105.0")), L("n", P("row.notesTip", "0.105.0"))] } })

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

test("setting: the value, else the fallback for missing and null", () => {
  same([m.setting({ a: 0 }, "a", 5), m.setting({ a: null }, "a", 5), m.setting({}, "a", 5), m.setting(null, "a", 5)],
    [0, 5, 5, 5])
})

test("boolSetting: booleans, and true/false strings in any case and padding", () => {
  const s = { t: true, f: false, st: " TRUE ", sf: "False", junk: "maybe", one: 1 }
  same(["t", "f", "st", "sf"].map(k => m.boolSetting(s, k, null)), [true, false, true, false])
})

test("boolSetting: anything else, or nothing, is the fallback", () => {
  const s = { junk: "maybe", one: 1, nul: null }
  same(["junk", "one", "nul", "none"].map(k => m.boolSetting(s, k, true)), [true, true, true, true])
  same(m.boolSetting(s, "junk", false), false)
})

test("showCli on by default, showMise (its name until 0.1.19) not read; buildAhead off by default", () => {
  same([m.showCli({}), m.showCli({ showMise: false }), m.showCli({ showMise: "false", showCli: true }), m.showCli({ showCli: "FALSE" }),
    m.buildAhead({}), m.buildAhead({ buildAhead: "true" }), m.buildAhead({ buildAhead: 1 })], [true, true, true, false, false, true, false])
})

test("refreshIntervalSec: between five minutes and a day, 3600 for anything unusable", () => {
  same([{}, { refreshIntervalSec: 60 }, { refreshIntervalSec: 999999 }, { refreshIntervalSec: "900" },
    { refreshIntervalSec: "abc" }, { refreshIntervalSec: 0 }].map(s => m.refreshIntervalSec(s)),
    [3600, 300, 86400, 900, 3600, 3600])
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

test("skippedVersions: versions Omabump stores only; whether one applies is the checker's", () => {
  same(m.skippedVersions({ skippedVersions: { a: "1.0", "mise:b": "2.0-beta.1", d: 3, e: null, f: "", g: "1..2" } }),
    { a: "1.0", "mise:b": "2.0-beta.1" })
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

test("appFor and appName: the listed row, else null and the pkg", () => {
  const apps = [update, miseUpdate]
  same([m.appFor(apps, "mise:claude").label, m.appFor(apps, "x"), m.appName(apps, "claude-desktop"), m.appName(apps, "x")],
    ["Claude Code", null, "Claude", "x"])
})

test("isMuted and skippedVersion: by pkg", () => {
  same([m.isMuted(["claude-desktop"], update), m.isMuted(["claude-desktop"], miseUpdate), m.isMuted(["x"], null)],
    [true, false, false])
  same([m.skippedVersion({ "claude-desktop": "1.1.0" }, update), m.skippedVersion({}, update), m.skippedVersion({ toString: "1" }, view({ pkg: "x" }))],
    ["1.1.0", "", ""])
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
  same([m.isSkipped(skipped, update), m.isSkipped(skipped, view({})), m.isSkipped(skipped, null),
    m.isSkipped({}, Object.assign({}, update, { skipped: true }))], [true, false, false, false])
  same([m.isQuiet([], skipped, update), m.isQuiet(["mise:claude"], {}, miseUpdate), m.isQuiet([], {}, update)], [true, true, false])
})

test("skipKept: kept until a run found that very skip over", () => {
  const apps = [Object.assign({}, update, { skipOver: "1.0.5" }), view({ pkg: "stale" })]
  same([m.skipKept(apps, "claude-desktop", "1.0.5"), m.skipKept(apps, "claude-desktop", "1.1.0"),
    m.skipKept(apps, "stale", "1.0"), m.skipKept(apps, "unlisted", "1.0")], [false, true, true, true])
})

test("liveSkips: drops the skips a run found over", () => {
  same(m.liveSkips([Object.assign({}, update, { skipOver: "1.0.5" }), Object.assign({}, miseUpdate, { latest: "2.0.2", skipOver: "2.0.1" })],
    { "claude-desktop": "1.0.5", "mise:claude": "2.0.1", other: "3.0" }), { other: "3.0" })
  same(m.liveSkips([update], { "claude-desktop": "1.2.0" }), { "claude-desktop": "1.2.0" })
})

test("mutedToggled: m mutes, and unmutes", () => {
  same([m.mutedToggled(["x"], update), m.mutedToggled(["x", "claude-desktop"], update)], [["x", "claude-desktop"], ["x"]])
})

test("skipToggled: K skips the newest version, and unskips", () => {
  same(m.skipToggled({ x: "1" }, update), { skips: { x: "1", "claude-desktop": "1.1.0" } })
  same(m.skipToggled({ x: "1", "claude-desktop": "1.1.0" }, update), { skips: { x: "1" } })
})

test("skipToggled: nothing without a newer version, a note for a version Omabump does not store", () => {
  same(m.skipToggled({}, view({})), null)
  const refused = m.skipToggled({}, view({ latest: "1..2", newer: "update" }))
  same(refused, { note: P("row.skipRefused", "1..2") })
  same(m.skipToggled({}, view({ pkg: "e", latest: "1:2.0-1", newer: "update" })), { skips: { e: "1:2.0-1" } })
  same([m.partText(tr, refused.note), m.partText(uk, refused.note)],
    ["Cannot skip 1..2: not a version Omabump stores", "Не вдається пропустити 1..2: Omabump не зберігає таку версію"])
})

test("quietText: listed rows only, and skips the settings keep", () => {
  const apps = [update, miseUpdate, view({ pkg: "old", label: "Old", skipOver: "1.5" })]
  same(m.quietText(tr, apps, ["mise:claude", "unlisted"], { "claude-desktop": "1.1.0", old: "1.5", gone: "1.0" }),
    "Muted: Claude Code · Skipped: Claude 1.1.0")
  same(m.quietText(tr, apps, [], {}), "")
})

test("quietCleared: Clear keeps what the line leaves out", () => {
  same(m.quietCleared([update], ["claude-desktop", "hidden"], { "claude-desktop": "1.1.0", "mise:x": "1" }),
    { mutedApps: ["hidden"], skippedVersions: { "mise:x": "1" } })
})

test("settingsEntry: the whole entry, id first, changes merged, dead skips dropped", () => {
  same(m.settingsEntry("w", { id: "w", notify: true, skippedVersions: { "claude-desktop": "1.0.5" } }, { notify: false },
    [Object.assign({}, update, { skipOver: "1.0.5" })], { "claude-desktop": "1.0.5" }), { id: "w", notify: false, skippedVersions: {} })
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

const rows = [
  update,                                                                        // update
  view({ pkg: "muted", latest: "2.0", newer: "update" }),                        // quiet (muted)
  view({ pkg: "skip", latest: "2.0", newer: "update" }),        // quiet (skipped)
  view({ pkg: "waiting", latest: "3.0", newer: "waiting" }),                     // waiting
  view({ pkg: "failed", error: "feed down", stale: true }),                      // error, stale
  view({ pkg: "mutedfail", error: "feed down", stale: true }),                   // muted error
  view({ pkg: "mise:u", section: "cli", unchecked: true, latest: "" }),          // unchecked
  view({ pkg: "a", latest: "2.0", newer: "ahead" }),                             // ahead
  view({ pkg: "b", latest: "2.0", newer: "ahead" })                              // ahead, muted
]
const muted = ["muted", "mutedfail", "b"], skipped = { skip: "2.0" }

test("updateCount, aheadCount, waitingCount and quietCount: by the newer version, quiet rows apart", () => {
  same([m.updateCount(rows, muted, skipped), m.aheadCount(rows, muted, skipped), m.waitingCount(rows, muted, skipped),
    m.quietCount(rows, muted, skipped)], [1, 1, 1, 3])
})

test("errorCount and mutedErrorCount split failures on mute", () => {
  same([m.errorCount(rows, muted), m.mutedErrorCount(rows, muted)], [1, 1])
})

test("uncheckedCount and staleCount read their fields, staleCount leaves muted rows out", () => {
  same([m.uncheckedCount(rows), m.staleCount(rows, muted)], [1, 1])
})

test("barIconShown: always, unless only with updates; then for an update, a release ahead, a failure or an open panel", () => {
  const s = (fields) => Object.assign({ updateCount: 0, aheadCount: 0, checkFailed: false, errorCount: 0 }, fields)
  same([m.barIconShown(s({}), false, false), m.barIconShown(s({}), true, false),
    m.barIconShown(s({ updateCount: 1 }), true, false), m.barIconShown(s({ aheadCount: 1 }), true, false),
    m.barIconShown(s({ checkFailed: true }), true, false), m.barIconShown(s({ errorCount: 1 }), true, false),
    m.barIconShown(s({}), true, true)], [true, false, true, true, true, true, true])
})

test("barIconShown: quiet updates and muted failures do not show it (the counts leave them out)", () => {
  const apps = [view({ pkg: "a", newer: "update", latest: "2.0.0" }), view({ pkg: "b", error: "feed down" })]
  const s = { updateCount: m.updateCount(apps, ["a", "b"], {}), aheadCount: 0, checkFailed: false, errorCount: m.errorCount(apps, ["a", "b"]) }
  same([m.barIconShown(s, true, false), m.barIconShown(Object.assign({}, s, { updateCount: m.updateCount(apps, [], {}) }), true, false)],
    [false, true])
})

test("barIconLevel: urgent for an update, warning for releases only the vendor has", () => {
  const s = { updateCount: 0, aheadCount: 0 }
  same([m.barIconLevel(s), m.barIconLevel(Object.assign({}, s, { aheadCount: 1 })),
    m.barIconLevel(Object.assign({}, s, { updateCount: 1, aheadCount: 1 }))], ["", "warning", "urgent"])
})

// --- status.json -------------------------------------------------------------------------

// A status.json of this schema with these rows (views) and fields.
function statusFile(apps, fields) {
  return JSON.stringify(Object.assign({ schemaVersion: m.schemaVersion,
    apps: apps.map(a => { const { pkg, ...rest } = a; return { pkg: pkg, installed: "facts the panel does not read", view: rest } }) }, fields))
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
    current: true, apps: [{ ...empty, label: "App", pkg: "app" }, { ...empty, label: "X", section: "cli", pkg: "mise:x" }], failures: failures,
    checkedAt: "2026-10-07T10:00:00+00:00", checking: true, startedMs: Date.parse("2026-10-07T09:59:00+00:00"),
    inventoryMs: Date.parse("2026-10-07T10:04:00+00:00"), pkgsFollowing: true, pkgsNoteParts: [P("note.pkgsBusy")], runError: "r"
  })
})

test("parseStatus: a file of an older schema is no check, which Main.qml then starts; a newer one is none either", () => {
  const empty = { current: false, apps: [], failures: [], checkedAt: "", checking: false, startedMs: 0, inventoryMs: 0,
    pkgsFollowing: false, pkgsNoteParts: [], runError: "" }
  const older = JSON.stringify({ schemaVersion: 1, checkedAt: "2026-10-07T10:00:00+00:00", apps: [{ pkg: "a", label: "A" }] })
  same([m.parseStatus(older, true), m.parseStatus("{}", true), m.parseStatus('{"schemaVersion": "2"}', true),
    m.parseStatus(JSON.stringify({ schemaVersion: m.schemaVersion + 1 }), true)],
  [Object.assign({ older: true }, empty), Object.assign({ older: true }, empty), Object.assign({ older: true }, empty),
    Object.assign({ older: false }, empty)])
})

test("parseStatus: Show CLI tools off hides the CLI section, a pacman package in it included, and the CLI failures", () => {
  const apps = [view({}), view({ pkg: "mise:x", section: "cli" }), view({ pkg: "claude-code", section: "cli" })]
  const failures = [{ text: "m", rows: ["mise:x"], cli: true }, { text: "r", rows: [], cli: false }]
  const read = (show) => m.parseStatus(statusFile(apps, { failures: failures }), show)
  same([read(true).apps.map(a => a.pkg), read(false).apps.map(a => a.pkg), read(false).failures.map(f => f.text)],
    [["app", "mise:x", "claude-code"], ["app"], ["r"]])
})

test("parseStatus: a view field missing or of another type reads as empty, so it counts nothing", () => {
  const text = JSON.stringify({ schemaVersion: m.schemaVersion, apps: [
    { pkg: "a", view: { label: "A", listed: true } },
    { pkg: "b", view: { label: "B", listed: true, newer: 1, error: null, actions: "update", line: {}, card: [] } }] })
  const apps = m.parseStatus(text, true).apps
  same(apps.map(a => [a.pkg, a.label, a.newer, a.error, a.actions, a.line, a.card, a.section]),
    [["a", "A", "", "", [], [], { versions: [], lines: [] }, "desktop"],
      ["b", "B", "", "", [], [], { versions: [], lines: [] }, "desktop"]])
  same([m.updateCount(apps, [], {}), m.quietCount(apps, [], {}), m.errorCount(apps, []), m.latestTone(null, false)], [0, 0, 0, "plain"])
})

test("parseStatus: installed may be a part (a self-updating copy's unknown version), worded, not blanked", () => {
  const unknown = P("row.versionUnknown")
  const text = JSON.stringify({ schemaVersion: m.schemaVersion, apps: [
    { pkg: "a", view: { installed: unknown } }, { pkg: "b", view: { installed: { args: [] } } },
    { pkg: "c", view: { installed: "1.0" } }] })
  const apps = m.parseStatus(text, true).apps
  same(apps.map(a => a.installed), [unknown, "", "1.0"])
  same(apps.map(a => m.installedText(tr, a)), ["version unknown", "", "1.0"])
})

test("parseStatus: no inventoryAt, or one that is no time, is 0", () => {
  same([statusFile([]), statusFile([], { inventoryAt: "" }), statusFile([], { inventoryAt: "soon" })]
    .map(text => m.parseStatus(text, true).inventoryMs), [0, 0, 0])
})

test("failureText: this shell's own failure first, then the first of the check's that counts", () => {
  const apps = [view({ pkg: "a" }), view({ pkg: "mise:b", section: "cli" })]
  const run = { text: "r", rows: [], cli: false }, pkgs = { text: "p", rows: ["a"], cli: false }
  const mise = { text: "m", rows: variantList(["mise:b"]), cli: true }
  same([m.failureText("c", [run], apps, []), m.failureText("", [run, pkgs], apps, ["a"]), m.failureText("", [pkgs, mise], apps, []),
    m.failureText("", [pkgs, mise], apps, ["a"]), m.failureText("", [pkgs, mise], apps, ["a", "mise:b"]),
    m.failureText("", [{ text: "x", rows: ["unlisted"], cli: false }], apps, []), m.failureText("", [], apps, [])],
  ["c", "r", "p", "m", "", "", ""])
})

// --- this shell's checks ------------------------------------------------------------

test("checkOutcome: a lock wait that gave up ran nothing, a checker that found the lock taken left, none was due; else the exit code says", () => {
  const busy = m.lockBusyExit
  same([busy, m.notDueExit], [75, 76])
  same([m.checkOutcome(busy, true), m.checkOutcome(busy, false), m.checkOutcome(76, false), m.checkOutcome(0, true),
    m.checkOutcome(0, false), m.checkOutcome(1, false), m.checkOutcome(124, false), m.checkOutcome(124, true)],
    ["notRun", "left", "notDue", "ok", "ok", "failed", "failed", "failed"])
})

test("the checker's protocol: its words, and a deadline that ends a check before anyone stops waiting for it", () => {
  same([m.startedWord, m.dueWord, m.checkDeadlineSec, m.killAfterSec, m.lockWaitSec, m.localDeadlineSec],
    ["started", "due", 600, 10, 660, 120])
  assert.ok(m.checkDeadlineSec + m.killAfterSec <= m.lockWaitSec)
})

test("waitScript: built from lockBusyExit and startedWord, as it was written out", () => {
  same(m.waitScript,
    'flock -E 75 -w "$2" "$1" true 2>/dev/null; (( $? == 75 )) && exit 75; echo started; shift 2; exec "$@"')
})

test("checkCommand: the checker under the deadline, its flags by the settings", () => {
  const o = { wait: false, ifDue: false, intervalSec: 3600, notify: true, showCli: true }
  same(m.checkCommand("/c", "/l", o), ["timeout", "-k", "10", "600", "/c"])
  same(m.checkCommand("/c", "/l", Object.assign({}, o, { notify: false, showCli: false })),
    ["timeout", "-k", "10", "600", "/c", "--no-notify", "--no-cli"])
  same(m.checkCommand("/c", "/l", Object.assign({}, o, { ifDue: true, intervalSec: 900 })),
    ["timeout", "-k", "10", "600", "/c", "--if-due", "--interval", "900"])
})

test("checkCommand: a wait for the lock comes before the deadline, and the checker never gets --wait", () => {
  const o = { wait: true, ifDue: false, intervalSec: 3600, notify: true, showCli: false }
  same(m.checkCommand("/c", "/l", o),
    ["bash", "-c", m.waitScript, "omabump-wait", "/l", "660", "timeout", "-k", "10", "600", "/c", "--no-cli"])
  for (const wait of [false, true]) for (const ifDue of [false, true]) for (const flag of [false, true]) {
    const command = m.checkCommand("/c", "/l", { wait, ifDue, intervalSec: 60, notify: flag, showCli: flag })
    assert.ok(!command.includes("--wait"), JSON.stringify(command))
  }
})

test("localCommand: the local refresh under its own deadline", () => {
  same([m.localCommand("/c", true), m.localCommand("/c", false)],
    [["timeout", "-k", "10", "120", "/c", "--local"], ["timeout", "-k", "10", "120", "/c", "--local", "--no-cli"]])
})

test("queuedRunWaits: not behind a check that completed, behind any other end", () => {
  same(["ok", "failed", "left", "notRun"].map(outcome => m.queuedRunWaits(outcome)), [false, true, true, true])
})

test("checkErrorText: none for a check that ran, else why", () => {
  same([m.checkErrorText(tr, "ok", 0, 660), m.checkErrorText(tr, "failed", 3, 660), m.checkErrorText(tr, "notRun", 75, 660)],
    ["", "Check failed (exit 3), see the shell log", "Check not run: another check held the lock for over 11 min"])
})

test("answersError: a completed run that started after the failure, not one that held the lock before", () => {
  const after = Date.parse("2026-10-07T12:00:05.300Z")
  const status = startedAt => m.parseStatus(statusFile([], { startedAt: startedAt, checking: false, runError: "" }), true)
  same([m.answersError(status("2026-10-07T12:00:06Z"), after), m.answersError(status("2026-10-07T12:00:05Z"), after),
    m.answersError(status("2026-10-07T11:50:00Z"), after),
    m.answersError(Object.assign(status("2026-10-07T12:00:06Z"), { checking: true }), after),
    m.answersError(Object.assign(status("2026-10-07T12:00:06Z"), { runError: "killed" }), after),
    m.answersError(null, after)], [true, false, false, false, false, false])
})

test("ipcRefreshAction: a check on its way answers, whatever else holds", () => {
  same([m.ipcRefreshAction(true, false, false, 1000, 1000), m.ipcRefreshAction(true, true, true, 1000, 1000)],
    ["pending", "pending"])
})

test("ipcRefreshAction: throttled while this shell's Refresh check runs", () => {
  same([m.ipcRefreshAction(false, true, true, 10 * 60000, 0), m.ipcRefreshAction(false, true, false, 10 * 60000, 0)],
    ["throttled", "throttled"])
})

test("ipcRefreshAction: throttled for ipcThrottleMs after the last check ended, with none running", () => {
  const end = 5000000
  same(m.ipcThrottleMs, 60000)
  same([m.ipcRefreshAction(false, false, false, end, end),
    m.ipcRefreshAction(false, false, false, end + m.ipcThrottleMs - 1, end),
    m.ipcRefreshAction(false, false, false, end + m.ipcThrottleMs, end),
    m.ipcRefreshAction(false, false, false, end + m.ipcThrottleMs + 1, end),
    // A clock set back reads as just now.
    m.ipcRefreshAction(false, false, false, end - 1000, end),
    // Never a check yet.
    m.ipcRefreshAction(false, false, false, end, 0)],
    ["throttled", "throttled", "refresh", "refresh", "throttled", "refresh"])
})

test("ipcRefreshAction: during another check it refreshes, inside the window too", () => {
  same(m.ipcRefreshAction(false, false, true, 1000, 1000), "refresh")
})

test("showCliRun: nothing before the first tick, queued behind this shell's check, else a waiting run", () => {
  same([m.showCliRun(false, false, false), m.showCliRun(true, false, false), m.showCliRun(false, true, true),
    m.showCliRun(true, true, true), m.showCliRun(true, true, false)], ["", "", "", "queue", "wait"])
})


// --- local refreshes ----------------------------------------------------------------

test("localOutcome: done, a check wanted (a change, or no status to start from), retry, left, else failed", () => {
  same([m.localFullExit, m.localNoStatusExit, m.localRetryExit, m.localIntervalSec], [80, 81, 82, 300])
  same([0, 80, 81, 82, 75, 1, 2, 124, 143].map(code => m.localOutcome(code)),
    ["done", "full", "full", "retry", "left", "failed", "failed", "failed", "failed"])
})

test("localWantsCheck: a check for a refresh that asked, unless this shell's own check runs", () => {
  same([m.localWantsCheck("full", false), m.localWantsCheck("full", true), m.localWantsCheck("done", false),
    m.localWantsCheck("retry", false), m.localWantsCheck("left", false), m.localWantsCheck("failed", false)],
    [true, false, false, false, false, false])
})

test("localDue: due with no inventory, not within the interval less 30 s, and a future time proves nothing", () => {
  const now = Date.parse("2026-10-07T12:00:00Z")
  same([m.localDue(now, 0, 300), m.localDue(now, Date.parse("2026-10-07T11:57:00Z"), 300),
    m.localDue(now, Date.parse("2026-10-07T11:55:20Z"), 300), m.localDue(now, Date.parse("2026-10-07T11:55:40Z"), 300),
    m.localDue(now, Date.parse("2026-10-07T12:01:00Z"), 300)], [true, false, true, false, true])
})
// --- rows -----------------------------------------------------------------------------------

test("offers, updatable, switchable, hasAction and primaryAction: the row's actions; Enter only updates", () => {
  const both = view({ actions: variantList(["update", "build"]) })
  same([update, ahead, sameVersion, indicator, both, null].map(a => [m.updatable(a), m.switchable(a), m.offers(a, "build"),
    m.hasAction(a), m.primaryAction(a)]),
  [[true, false, false, true, "update"], [false, false, true, true, ""], [false, true, false, true, ""],
    [false, false, false, false, ""], [true, false, true, true, "update"], [false, false, false, false, ""]])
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
  same(["build", "explain", "enable"].map(step => cardText(m.buildCard(tr, ahead, step))),
    [["b Build 2.0 from Omarchy's recipe in a terminal. Not signed by Omarchy"], ["b Build now is off: it builds here, without Omarchy's signature. Press for details"],
      ["b Turn on Build now; the next b builds 2.0. Not signed by Omarchy"]])
  same([m.buildCard(tr, ahead, ""), m.buildCard(tr, null, "build")], [null, null])
})

test("latestTone and versionTone: the row's newer version in its colour, a quiet row's dim", () => {
  same([update, ahead, indicator, view({})].map(a => m.latestTone(a, false)), ["urgent", "warning", "plain", "plain"])
  same(m.latestTone(update, true), "dim")
  same([["latest", false], ["latest", true], ["urgent", false], ["urgent", true], ["warning", true], ["plain", true], ["dim", false]]
    .map(([tone, quiet]) => m.versionTone(ahead, tone, quiet)), ["warning", "dim", "urgent", "dim", "dim", "plain", "dim"])
})

test("installedText: the checker's text, a version or a part", () => {
  same([m.installedText(tr, update), m.installedText(tr, view({ installed: P("row.versionUnknown") })),
    m.installedText(uk, view({ installed: P("row.versionUnknown") })), m.installedText(tr, null)],
  ["1.0.0", "version unknown", "версія невідома", ""])
})

test("extraLine: a check of the row, then the last key's note, then the checker's line", () => {
  const refused = P("row.skipRefused", "1..2")
  const failed = view({ line: [P("row.checkFailed", "e")] })
  same([m.extraLine(tr, Object.assign({}, failed, { checking: true }), refused), m.extraLine(tr, failed, refused),
    m.extraLine(tr, failed, ""), m.extraLine(tr, failed, undefined), m.extraLine(tr, indicator, null), m.extraLine(tr, view({}), ""),
    m.extraLine(tr, null, ""), m.extraLine(uk, appImage, "")],
  ["Checking…", "Cannot skip 1..2: not a version Omabump stores", "Check failed: e", "Check failed: e", "No install route", "", "",
    "Оновлюється сама: відкрийте T3 Code, щоб оновити"])
  const ends = new Date(2026, 10, 13, 14, 5).getTime() / 1000
  same(m.extraLine(tr, view({ line: [P("build.holdShort", { date: ends })] }), ""), "Build now from Nov 13 14:05")
})

test("firstActionIndex: the first row with something to do that is not quiet", () => {
  same([m.firstActionIndex([view({}), update, sameVersion], [], {}), m.firstActionIndex([view({}), update, sameVersion], ["claude-desktop"], {}),
    m.firstActionIndex([view({})], [], {}), m.firstActionIndex([], [], {})], [1, 2, 0, 0])
  // A row with no install route, or a copy that updates itself, has nothing to do.
  same([m.firstActionIndex([indicator, update], [], {}), m.firstActionIndex([appImage, update], [], {}),
    m.firstActionIndex([view({}), indicator], [], {})], [1, 1, 0])
})

test("cursorIndex: the app moved to by hand while listed, else the first row with something to do", () => {
  const plain = view({ pkg: "a" }), moved = [update, plain, indicator]
  same([m.cursorIndex(moved, "a", true, [], {}), m.cursorIndex([plain, indicator, update], "gone", true, [], {}),
    m.cursorIndex([plain, update], "a", false, [], {}), m.cursorIndex([], "a", true, [], {})], [1, 2, 1, 0])
})

// --- the row's card ---------------------------------------------------------------------

test("rowCard: the checker's card in English", () => {
  same(cardText(m.rowCard(tr, codex, [], {})), ["Codex", "Installed 26.1123.101703-1 (dim)", "Omarchy's repo 26.1123.101703-1 (plain)",
    "Vendor 26.1201.41126 (warning)", "Not in Omarchy's repo yet", "b Build now: builds it from Omarchy's recipe (cc0fd12). Not signed by Omarchy"])
  same(cardText(m.rowCard(tr, current, [], {})), ["Claude Desktop", "Installed 18.35363.2-1 (dim)",
    "Omarchy's repo 18.35363.2-1 (plain)", "Vendor 18.35363.2 (plain)", "Updates from Omarchy's repo"])
  same(cardText(m.rowCard(tr, repoUpdate, [], {})), ["Claude Desktop", "Installed 18.35363.1-1 (dim)",
    "Omarchy's repo 18.35363.2-1 (urgent)", "Vendor 18.35363.2 (plain)", "Enter Update: installs 18.35363.2-1 from Omarchy's repo"])
  // The newest version's tone is the row's own; a stale row says so there.
  same(cardText(m.rowCard(tr, feedFailed, [], {})), ["ZCode", "Installed 4.1.2-1 (dim)", "Vendor 4.1.3 (urgent) · last known",
    "Check failed: feed answered 503", "Enter Update: installs the vendor's Arch package of 4.1.3"])
  same(m.rowCard(tr, null, [], {}), null)
})

test("rowCard: a quiet row's update and vendor release dim, its tags on the newest version's line", () => {
  same(cardText(m.rowCard(tr, repoUpdate, ["claude-desktop"], {})).slice(0, 4), ["Claude Desktop [muted]", "Installed 18.35363.1-1 (dim)",
    "Omarchy's repo 18.35363.2-1 (dim)", "Vendor 18.35363.2 (plain)"])
  same(cardText(m.rowCard(tr, codex, ["openai-codex-desktop"], {})).slice(2, 4), ["Omarchy's repo 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (dim)"])
  same(cardText(m.rowCard(tr, feedFailed, [], { zcode: "4.1.3" })).slice(0, 3), ["ZCode", "Installed 4.1.2-1 (dim)",
    "Vendor 4.1.3 (dim) · last known, skipped"])
  // No newest version: a tag has no line to go on.
  same(cardText(m.rowCard(tr, Object.assign({}, feedFailed, { card: { versions: [V("tip.labelInstalled", "4.1.2-1", "dim")], lines: [] } }), [], {})),
    ["ZCode", "Installed 4.1.2-1 (dim)"])
})

test("rowCard: the same rows in Ukrainian and Russian", () => {
  same(cardText(m.rowCard(uk, codex, [], {})), ["Codex",
    "Встановлено 26.1123.101703-1 (dim)", "repo Omarchy 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Ще немає в repo Omarchy", "b Build now: збирає її за рецептом Omarchy (cc0fd12). Без підпису Omarchy"])
  same(cardText(m.rowCard(uk, repoUpdate, [], {})).slice(2), ["repo Omarchy 18.35363.2-1 (urgent)", "Vendor 18.35363.2 (plain)",
    "Enter Оновити: встановлює 18.35363.2-1 з repo Omarchy"])
  same(cardText(m.rowCard(uk, current, [], {})).slice(-1), ["Оновлюється з repo Omarchy"])
  same(cardText(m.rowCard(uk, feedFailed, ["zcode"], {})), ["ZCode [приглушено]", "Встановлено 4.1.2-1 (dim)",
    "Vendor 4.1.3 (dim) · остання відома", "Перевірка не вдалася: feed answered 503",
    "Enter Оновити: встановлює Arch-пакет 4.1.3 від vendor"])
  same(cardText(m.rowCard(ru, codex, [], {})), ["Codex",
    "Установлено 26.1123.101703-1 (dim)", "repo Omarchy 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Ещё нет в repo Omarchy", "b Build now: собирает её по рецепту Omarchy (cc0fd12). Без подписи Omarchy"])
  same(cardText(m.rowCard(ru, repoUpdate, [], {})).slice(-1), ["Enter Обновить: устанавливает 18.35363.2-1 из repo Omarchy"])
  same(cardText(m.rowCard(ru, current, [], {})).slice(-1), ["Обновляется из repo Omarchy"])
  same(cardText(m.rowCard(ru, feedFailed, [], { zcode: "4.1.3" })).slice(2, 4), ["Vendor 4.1.3 (dim) · последняя известная, пропущено",
    "Проверка не удалась: feed answered 503"])
})

test("rowCard: lists from status.json are QML sequences, and the card's are plain arrays", () => {
  const seq = Object.assign({}, codex, { card: { versions: variantList(codex.card.versions),
    lines: variantList(codex.card.lines.map(l => ({ key: l.key, text: variantList(l.text) }))) } })
  const c = m.rowCard(uk, seq, [], {})
  same([Array.isArray(c.versions), Array.isArray(c.lines), c.versions.every(v => typeof v.label === "string" && typeof v.tone === "string"),
    c.lines.every(l => typeof l.key === "string" && typeof l.text === "string"), c.lines[0].text], [true, true, true, true, "Ще немає в repo Omarchy"])
})

test("button cards: one short line each, its key first", () => {
  same([m.updateCard(tr, repoUpdate), m.switchCard(tr, sameVersion), m.skipCard(tr, {}, repoUpdate),
    m.skipCard(tr, { "claude-desktop": "18.35363.2" }, repoUpdate), m.muteCard(tr, [], repoUpdate), m.muteCard(tr, ["claude-desktop"], repoUpdate)]
    .map(cardText), [["Enter 18.35363.1-1 → 18.35363.2-1, in a terminal"], ["w Replace z-code-bin with z-code in a terminal; pacman asks first"],
      ["K Skip 18.35363.2: quiet until a newer version"], ["K Unskip 18.35363.2"], ["m Mute: no badge, no notification"], ["m Unmute"]])
  // No row, or a tip the checker did not write: no card.
  same([m.updateCard(tr, null), m.switchCard(tr, null), m.skipCard(tr, {}, null), m.updateCard(tr, ahead), m.switchCard(tr, update)],
    [null, null, null, null, null])
  // Two lines at most at the card's width: about 90 characters.
  for (const code of shipped()) {
    const t = translator(m, code)
    const texts = [m.buildCard(t, codex, "build"), m.buildCard(t, codex, "explain"), m.buildCard(t, codex, "enable"),
      m.updateCard(t, repoUpdate), m.switchCard(t, sameVersion), m.skipCard(t, {}, repoUpdate), m.muteCard(t, [], repoUpdate),
      m.notesCard(t, noted)].map(c => c.lines[0].text)
    for (const text of texts) assert.ok(text.length <= 90, `${code}: "${text}" is ${text.length} characters`)
    assert.ok(/Omarchy/.test(m.buildCard(t, codex, "build").lines[0].text), `${code}: Build now's card says who has not signed it`)
  }
})

// --- release notes ------------------------------------------------------------------

test("notesUrlOk: https links of plain URL characters only, as notes_url_ok has them", () => {
  same(["https://github.com/o/r/releases/tag/v1.2%2B3", "https://lmstudio.ai/changelog/lmstudio/lmstudio-v0.4.30",
    "https://ex.com", "https://ex.com:8443/a?b=1&c=2#d", "https://github.com/o/r/releases/tag/@scope/pkg@1.0", "https://ex.com/%2e",
    "https://a-b.ex.co/~x/(y)!*,;=:@", "https://ex.com:1/", "https://ex.com:65535"].map(u => m.notesUrlOk(u)), Array(9).fill(true))
  same(["http://ex.com/", "https://localhost/", "https://1.2.3.4/", "https://ex.0x7f/", "https://u@ex.com/", "https://ex.com/a b",
    "https://ex.com/\"x", "https://ex.com/'x", "https://ex.com/<x>", "https://ex.com/\\x", "https://ex.com/\n", "https://ex.com/%",
    "https://ex.com/%zz", "https://ex.com/%25", "https://ex.com/%0a", "https://ex.com/%5c", "https://ex.com/é", "javascript:alert(1)",
    "file:///etc/passwd", "https://ex.com/" + "a".repeat(500), "", null, 5,
    "https://ex.com:0/", "https://ex.com:00", "https://ex.com:65536/", "https://ex.com:99999"].map(u => m.notesUrlOk(u)),
    Array(27).fill(false))
})

test("notesUrl: the checker's link, checked again before the browser gets it", () => {
  same([m.notesUrl(noted), m.notesUrl(Object.assign({}, noted, { notes: "http://x.com/" })),
    m.notesUrl(Object.assign({}, noted, { notes: "https://x.com/<img>" })), m.notesUrl(view({})), m.notesUrl(null)],
  [noted.notes, "", "", "", ""])
})

test("release notes: the row's card says n, the button's card the version; the full footer does not", () => {
  const lines = cardText(m.rowCard(tr, noted, [], {}))
  same(lines.slice(-2), ["Enter Update: installs 0.105.0", "n Release notes for 0.105.0, in the browser"])
  same([cardText(m.notesCard(tr, noted)), m.notesCard(tr, view({})), m.notesCard(tr, null),
    m.notesCard(tr, Object.assign({}, noted, { notes: "http://x.com/" }))],
  [["n Release notes for 0.105.0, in the browser"], null, null, null])
  same([m.notesCard(uk, noted).lines[0].text, m.notesCard(ru, noted).lines[0].text],
    ["Що нового у 0.105.0: відкрити в браузері", "Что нового в 0.105.0: открыть в браузере"])
  same(m.hintText(tr, false, noted, 2, [], {}, ""), "Enter update · K skip · m mute · Esc close")
})

test("release notes: a link to a changelog page is worded as the changelog", () => {
  const changelog = Object.assign({}, noted, { tips: Object.assign({}, noted.tips, { notes: P("row.changelogTip") }) })
  same([cardText(m.notesCard(tr, changelog)), m.notesCard(uk, changelog).lines[0].text, m.notesCard(ru, changelog).lines[0].text],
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

test("iconPathOk: relative paths inside the plugin only", () => {
  same(["assets/a.svg", "", "/etc/a.svg", "file:a", "a\\b", "assets/../../a.svg", "..a/b.svg"].map(p => m.iconPathOk(p)),
    [true, false, false, false, false, false, true])
})

test("iconPath: the light twin on a light surface, nothing unsafe", () => {
  const app = view({ icon: "assets/codex.svg", iconLight: "assets/codex-light.svg" })
  same([m.iconPath(app, false), m.iconPath(app, true), m.iconPath(view({ icon: "/x.svg" }), false), m.iconPath(null, true)],
    ["assets/codex.svg", "assets/codex-light.svg", "", ""])
})

// The QML calls luminance and clamp itself; no other function here does.
test("luminance: black is 0, white is 1", () => {
  same([m.luminance({ r: 0, g: 0, b: 0 }), m.luminance({ r: 1, g: 1, b: 1 }), m.luminance({ r: 0.5, g: 0.5, b: 0.5 }) < 0.5], [0, 1, true])
})

// --- the panel's layout ----------------------------------------------------------------------

const self = (fields) => view(Object.assign({ pkg: "self:omabump", label: "Omabump", section: "plugin", listed: false }, fields))
const mise = (pkg) => view({ pkg: pkg, section: "cli" })
const pkgsOf = (list) => list.map(app => app.pkg)
function sections(layout) {
  return { desktop: pkgsOf(layout.desktop), cli: pkgsOf(layout.cli), plugin: pkgsOf(layout.plugin),
    rows: pkgsOf(layout.rows), offsets: layout.offsets }
}

test("panelLayout: desktop apps, then CLI tools, then Omabump's own row, each in the order the check listed", () => {
  const apps = [mise("mise:a"), view({ pkg: "b" }), self({ listed: true }), view({ pkg: "c" }), mise("mise:d"),
    view({ pkg: "e", section: "plugin", listed: true })]
  same(sections(m.panelLayout(apps)), {
    desktop: ["b", "c"], cli: ["mise:a", "mise:d"], plugin: ["self:omabump", "e"],
    rows: ["b", "c", "mise:a", "mise:d", "self:omabump", "e"], offsets: { desktop: 0, cli: 2, plugin: 4 }
  })
})

test("panelLayout: a row the checker does not list is left out of every section", () => {
  same(sections(m.panelLayout([view({ pkg: "b" }), self({}), mise("mise:a"), view({ pkg: "z", listed: "true" })])), {
    desktop: ["b"], cli: ["mise:a"], plugin: [], rows: ["b", "mise:a"], offsets: { desktop: 0, cli: 1, plugin: 2 }
  })
})

test("panelLayout: with Show CLI tools off (parseStatus drops the CLI rows) the CLI section is empty", () => {
  const text = statusFile([mise("mise:a"), view({ pkg: "b" }), self({ listed: true })])
  same(sections(m.panelLayout(m.parseStatus(text, false).apps)), {
    desktop: ["b"], cli: [], plugin: ["self:omabump"], rows: ["b", "self:omabump"], offsets: { desktop: 0, cli: 1, plugin: 1 }
  })
})

test("panelLayout: no rows, and a QVariantList of rows", () => {
  same(sections(m.panelLayout([])), { desktop: [], cli: [], plugin: [], rows: [], offsets: { desktop: 0, cli: 0, plugin: 0 } })
  same(sections(m.panelLayout(variantList([mise("mise:a"), view({ pkg: "b" })]))),
    { desktop: ["b"], cli: ["mise:a"], plugin: [], rows: ["b", "mise:a"], offsets: { desktop: 0, cli: 1, plugin: 2 } })
})

test("rowPlace: each section's edges, with all three sections", () => {
  const layout = m.panelLayout([view({ pkg: "a" }), view({ pkg: "b" }), mise("mise:c"), mise("mise:d"), self({ listed: true })])
  same([0, 1, 2, 3, 4].map(i => m.rowPlace(layout, i)), [
    { section: "desktop", index: 0, first: true }, { section: "desktop", index: 1, first: false },
    { section: "cli", index: 0, first: true }, { section: "cli", index: 1, first: false },
    { section: "plugin", index: 0, first: true }])
})

test("rowPlace: empty sections are passed over", () => {
  // No desktop apps: row 0 is the first CLI.
  const noDesktop = m.panelLayout([mise("mise:c"), self({ listed: true })])
  same([0, 1].map(i => m.rowPlace(noDesktop, i)),
    [{ section: "cli", index: 0, first: true }, { section: "plugin", index: 0, first: true }])
  // No CLIs: the self row follows the desktop apps.
  const noCli = m.panelLayout([view({ pkg: "a" }), self({ listed: true })])
  same([0, 1].map(i => m.rowPlace(noCli, i)),
    [{ section: "desktop", index: 0, first: true }, { section: "plugin", index: 0, first: true }])
  // Only the self row.
  same(m.rowPlace(m.panelLayout([self({ listed: true })]), 0), { section: "plugin", index: 0, first: true })
})

test("rowPlace: past the last row, or with no rows, no section's first row", () => {
  const layout = m.panelLayout([view({ pkg: "a" }), mise("mise:c")])
  same(m.rowPlace(layout, 2), { section: "plugin", index: 0, first: false })
  same(m.rowPlace(layout, 3), { section: "plugin", index: 1, first: false })
  same(m.rowPlace(m.panelLayout([]), 0), { section: "plugin", index: 0, first: false })
})

test("hintText: the keys the cursor's row takes", () => {
  same([m.hintText(tr, true, update, 3, [], {}), m.hintText(tr, false, update, 3, [], {}),
    m.hintText(tr, false, update, 3, ["claude-desktop"], { "claude-desktop": "1.1.0" }),
    m.hintText(tr, false, indicator, 3, [], {}), m.hintText(tr, false, sameVersion, 3, [], {}), m.hintText(tr, false, view({}), 3, [], {}),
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
    ["settings", "settings", "", "refresh", "refresh", "", "", "switch", "switch", "mute", "mute", "", "", "notes", "notes"])
  same(keys.map(k => m.keyAction(k, 0, true, true)), ["settings", "settings", "back", "", "", "", "", "", "", "", "", "", "", "", ""])
  same(keys.map(k => m.keyAction(k, 0, false, false)), ["settings", "settings", "", "refresh", "refresh", "", "", "", "", "", "", "", "", "", ""])
  same([m.keyAction("b", 0, false, true), m.keyAction("B", 0x02000000, false, true), m.keyAction("b", 0, true, true), m.keyAction("b", 0, false, false)],
    ["build", "build", "", ""])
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

test("intervalLabel and intervalOptions: a hand-set value stays selectable", () => {
  same([m.intervalLabel(tr, 7200), m.intervalLabel(tr, 300), m.intervalLabel(tr, 90)], ["2 h", "5 min", "90 s"])
  same(m.intervalOptions(tr, [300, 3600], 3600), [{ value: "300", label: "5 min" }, { value: "3600", label: "1 h" }])
  same(m.intervalOptions(tr, [300, 3600], 90), [{ value: "90", label: "90 s" }, { value: "300", label: "5 min" }, { value: "3600", label: "1 h" }])
})

// The checker's state as Main.qml's summary holds it.
function summary(fields) {
  return Object.assign({
    checking: false, checkFailed: false, checkedAt: "2026-10-07T11:00:00Z", appCount: 3, updateCount: 0, waitingCount: 0,
    quietCount: 0, errorCount: 0, mutedErrorCount: 0, uncheckedCount: 0, staleCount: 0, pkgsFollowing: false
  }, fields)
}

test("quietNote: muted and skipped updates, and with failures a muted row's failure", () => {
  const s = summary({ quietCount: 2, mutedErrorCount: 1 })
  same([m.quietNote(tr, s, false), m.quietNote(tr, s, true), m.quietNote(tr, summary({ mutedErrorCount: 2 }), true), m.quietNote(tr, summary({}), true)],
    ["+2 muted/skipped", "+2 muted/skipped, check failed for 1 muted app", "check failed for 2 muted apps", ""])
})

test("heroState: one state, the most pressing", () => {
  same([summary({ checkFailed: true, updateCount: 2 }), summary({ updateCount: 1 }), summary({ updateCount: 2, waitingCount: 1 }),
    summary({ waitingCount: 2 }), summary({ waitingCount: 1, staleCount: 1 }),
    summary({ staleCount: 1, errorCount: 1 }), summary({ errorCount: 1 }), summary({ checkedAt: "" }), summary({ uncheckedCount: 2 }),
    summary({}), summary({ appCount: 0 })].map(s => m.heroState(tr, s, "checked 5 min ago").text),
    ["Check failed", "1 update", "2 updates", "2 newer, no Update here", "1 newer, no Update here",
      "Last known, checked 5 min ago", "Check failed", "Not checked yet",
      "All checked current, 2 unchecked", "All current", ""])
})

test("heroMeta: Settings, Checking…, or the state and what quiet rows hold back", () => {
  same([m.heroMeta(tr, summary({ checking: true }), true, ""), m.heroMeta(tr, summary({ checking: true }), false, ""),
    m.heroMeta(tr, summary({ quietCount: 1, mutedErrorCount: 1 }), false, ""), m.heroMeta(tr, summary({ checkedAt: "", quietCount: 1 }), false, ""),
    m.heroMeta(tr, summary({ appCount: 0 }), false, "")], ["Settings", "Checking…", "All current (+1 muted/skipped)", "Not checked yet", ""])
})

test("summaryText: the full count for the tooltip and IPC status", () => {
  same([summary({ updateCount: 2, waitingCount: 1, errorCount: 1, staleCount: 1, uncheckedCount: 1, quietCount: 1 }),
    summary({ checkFailed: true, errorCount: 1 }), summary({ errorCount: 2 }), summary({ uncheckedCount: 1 }),
    summary({ mutedErrorCount: 1 }), summary({ checkedAt: "" }), summary({ appCount: 0 })].map(s => m.summaryText(tr, s)), [
    "2 updates, 1 newer without an install path, check failed for 1 app, last known for 1 app, 1 unchecked (+1 muted/skipped)",
    "check failed", "check failed for 2 apps", "All checked current, 1 unchecked", "All current (check failed for 1 muted app)", "", ""])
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
test("heroState and summaryText: updates, then ahead of the repo", () => {
  const s = { checking: false, checkFailed: false, checkedAt: "x", appCount: 3, updateCount: 2, aheadCount: 1, waitingCount: 0,
    quietCount: 0, errorCount: 0, mutedErrorCount: 0, uncheckedCount: 0, staleCount: 0, pkgsFollowing: false }
  same([m.heroState(tr, s, "").text, m.heroState(tr, Object.assign({}, s, { updateCount: 0 }), "").text, m.summaryText(tr, s),
    m.tooltipText(tr, Object.assign({}, s, { updateCount: 0 }))],
    ["2 updates · 1 ahead of the repo", "1 ahead of the repo", "2 updates, 1 ahead of the repo", "Omabump: 1 ahead of the repo"])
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
  same([1, 2, 5, 21].map(n => m.heroState(uk, summary({ updateCount: n }), "").text),
    ["1 оновлення", "2 оновлення", "5 оновлень", "21 оновлення"])
  same([1, 2, 5, 21].map(n => m.summaryText(uk, summary({ errorCount: n }))),
    ["перевірка не вдалася для 1 програми", "перевірка не вдалася для 2 програм", "перевірка не вдалася для 5 програм",
      "перевірка не вдалася для 21 програми"])
})

test("uk: the header's two counts, each in its own form", () => {
  same(m.heroMeta(uk, summary({ updateCount: 2, aheadCount: 5, quietCount: 1 }), false, ""),
    "2 оновлення · 5 новіших, ніж у repo (+1 приглушено/пропущено)")
  same(m.heroState(uk, summary({ updateCount: 21, aheadCount: 1 }), "").text, "21 оновлення · 1 новіша, ніж у repo")
})

test("ru: counts take the plural form of the count (1, 2, 5, 11, 22)", () => {
  same([1, 2, 5, 11, 22].map(n => m.heroState(ru, summary({ updateCount: n }), "").text),
    ["1 обновление", "2 обновления", "5 обновлений", "11 обновлений", "22 обновления"])
  same(m.tooltipText(ru, summary({ updateCount: 3, aheadCount: 1 })), "Omabump: 3 обновления, 1 новее, чем в repo")
})

test("a language Omabump has no catalog for, or a key its catalog lacks, reads English", () => {
  const pt = m.catalogTranslator([{ strings: {}, plural: () => "other" }, { strings: english, plural: m.englishPlural }], String)
  same(m.heroState(pt, summary({ updateCount: 1 }), "").text, "1 update")
  const partial = m.catalogTranslator([{ strings: { "count.updates": { other: "%1 x" } }, plural: () => "one" },
    { strings: english, plural: m.englishPlural }], String)
  // The form the translation lacks is its other form, as Plural.pick has it.
  same([m.heroState(partial, summary({ updateCount: 1 }), "").text, m.heroMeta(partial, summary({}), true, "")], ["1 x", "Settings"])
})

// --- rules the checker applies too ---------------------------------------------------

// tests/shared-rules.json, which tests/py/test_shared_rules.py holds the
// checker to.
const shared = JSON.parse(fs.readFileSync(path.join(root, "tests", "shared-rules.json"), "utf8"))

test("skipVersionOk: the skips a settings write may hold, as skip_version_ok has them", () => {
  same(shared.skipVersion.map(([v]) => [v, m.skipVersionOk(v)]), shared.skipVersion)
})

test("mutedApps and skippedVersions: what load_quiet keeps of the widget's entry", () => {
  for (const c of shared.quiet)
    same({ name: c.name, muted: m.mutedApps(c.entry).slice().sort(), skipped: m.skippedVersions(c.entry) },
      { name: c.name, muted: c.muted, skipped: c.skipped })
})

test("failureText: a failure of the check counts as failure_counts has it", () => {
  for (const c of shared.failures) {
    const apps = c.shown.map(pkg => view({ pkg: pkg, section: pkg.startsWith("mise:") ? "cli" : "desktop" }))
    const read = m.parseStatus(statusFile(apps, { failures: [c.failure] }), c.showCli)
    same({ name: c.name, counts: m.failureText("", read.failures, read.apps, c.muted) !== "" },
      { name: c.name, counts: c.counts })
  }
})

test("localDue: due unless run_recent has the last inventory recent", () => {
  same(shared.recent.map(c => m.localDue(c.nowSec * 1000, c.lastSec !== null ? c.lastSec * 1000 : 0, c.intervalSec)),
    shared.recent.map(c => !c.recent))
})

console.log(`1..${total}`)
process.exitCode = failed > 0 ? 1 : 0
