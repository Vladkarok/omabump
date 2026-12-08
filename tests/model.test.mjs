// Tests for Model.js, the widget's rules. Run by tests/model.sh when node is
// installed: one line per test, "ok<TAB>name" or "not ok<TAB>name<TAB>why",
// then "done<TAB>count". Exits non-zero when any test fails.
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
    console.log(`ok\t${name}`)
  } catch (e) {
    failed++
    console.log(`not ok\t${name}\t${String(e && e.message || e).replace(/\s+/g, " ").slice(0, 400)}`)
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

// A row as bin/omabump-check writes it: section and switchRoute as its
// route table has them for the row's source (ROUTES in lib/omabump/apps.py),
// unless the fields say otherwise.
const routeFields = {
  repo: ["desktop", true], "vendor-pkg": ["desktop", true], indicator: ["desktop", false],
  mise: ["cli", false], self: ["plugin", false]
}
function row(fields) {
  const source = fields && "source" in fields ? fields.source : "repo"
  const route = routeFields[source] || ["desktop", false]
  return Object.assign({
    pkg: "app", label: "App", source: "repo", installedName: "app", installed: "1.0.0-1",
    latest: "1.0.0", versionFrom: "feed", updateAvailable: false, installable: true, error: "", note: "",
    stale: false, switchable: false, skipped: false, skipEnded: "",
    unchecked: false, held: false, omarchyUpdate: false, blocked: false, selfUpdating: false, icon: "", iconLight: "",
    section: route[0], switchRoute: route[1]
  }, fields)
}
// QML hands lists over as QVariantList: indexable, with a length, not an Array.
function variantList(items) {
  const list = { length: items.length }
  items.forEach((item, i) => { list[i] = item })
  return list
}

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

test("refreshIntervalSec: between five minutes and a day, 3600 for anything unusable", () => {
  same([{}, { refreshIntervalSec: 60 }, { refreshIntervalSec: 999999 }, { refreshIntervalSec: "900" },
    { refreshIntervalSec: "abc" }, { refreshIntervalSec: 0 }].map(s => m.refreshIntervalSec(s)),
    [3600, 300, 86400, 900, 3600, 3600])
})

// --- mute and skip settings ------------------------------------------------------------

test("skipVersionOk: what skip_version_ok allows", () => {
  same(["1.0.0-beta.1", "v1", "1.0~rc1", "1+2_3", "1".repeat(64), "1".repeat(65), "-1", ".1", "1..2", "1:2",
    "1 0", "", "1é", 1].map(v => m.skipVersionOk(v)),
    [true, true, true, true, true, false, false, false, false, false, false, false, false, false])
})

test("mutedApps: strings only, once each, from a QVariantList too", () => {
  const list = ["a", 1, "mise:x", "a", "self:omabump", null]
  same(m.mutedApps({ mutedApps: list }), ["a", "mise:x", "self:omabump"])
  same(m.mutedApps({ mutedApps: variantList(list) }), ["a", "mise:x", "self:omabump"])
})

test("mutedApps: a setting that is not a list is nothing", () => {
  same([m.mutedApps({ mutedApps: "a,b" }), m.mutedApps({ mutedApps: { a: 1 } }), m.mutedApps({})], [[], [], []])
})

test("skippedVersions: string versions only, and only ones load_quiet keeps", () => {
  same(m.skippedVersions({ skippedVersions: { a: "1.0", "mise:b": "2.0-beta.1", d: 3, e: null, f: "1:2", g: "1".repeat(65) } }),
    { a: "1.0", "mise:b": "2.0-beta.1" })
})

test("mutedApps and skippedVersions: only the first quietMax strings count", () => {
  const ids = Array.from({ length: 250 }, (_, i) => "app" + i)
  same(m.mutedApps({ mutedApps: [7].concat(ids) }).length, 200)
  same(m.mutedApps({ mutedApps: ids }).indexOf("app200"), -1)
  const skips = {}
  ids.forEach((id, i) => { skips[id] = i < 10 ? "1..2" : "1.0" })
  const kept = m.skippedVersions({ skippedVersions: skips })
  same([Object.keys(kept).length, kept.app10, kept.app199, "app200" in kept], [190, "1.0", "1.0", false])
})

test("skippedVersions: a list or a string is nothing", () => {
  same([m.skippedVersions({ skippedVersions: ["x"] }), m.skippedVersions({ skippedVersions: variantList(["x"]) }),
    m.skippedVersions({ skippedVersions: "x" }), m.skippedVersions({})], [{}, {}, {}, {}])
})

// --- mute and skip -------------------------------------------------------------------

const update = row({ pkg: "claude-desktop", label: "Claude", installed: "1.0.0-1", latest: "1.1.0", updateAvailable: true })
// A row with a newer version and the link to its release notes, as
// release_notes_url in lib/omabump/feeds.py writes it.
const noted = row({ pkg: "crush-bin", label: "Crush", installed: "0.104.0-1", latest: "0.105.0", updateAvailable: true,
  releaseNotes: "https://github.com/charmbracelet/crush/releases/tag/v0.105.0", releaseNotesVersion: "0.105.0" })
const miseUpdate = row({ pkg: "mise:claude", label: "Claude Code", source: "mise", installed: "2.0.0", latest: "2.0.1", versionFrom: "mise", updateAvailable: true })

test("appFor and appName: the listed row, else null and the pkg", () => {
  const apps = [update, miseUpdate]
  same([m.appFor(apps, "mise:claude").label, m.appFor(apps, "x"), m.appName(apps, "claude-desktop"), m.appName(apps, "x")],
    ["Claude Code", null, "Claude", "x"])
})

test("isMuted and skippedVersion: by pkg", () => {
  same([m.isMuted(["claude-desktop"], update), m.isMuted(["claude-desktop"], miseUpdate), m.isMuted(["x"], null)],
    [true, false, false])
  same([m.skippedVersion({ "claude-desktop": "1.1.0" }, update), m.skippedVersion({}, update), m.skippedVersion({ toString: "1" }, row({ pkg: "x" }))],
    ["1.1.0", "", ""])
})

test("skipHolds: the checker's skipped, or before a check has read the skip, the newest version being it", () => {
  // A pacman rollback below the skip: only the checker can tell, and says so.
  const rolledBack = Object.assign({}, update, { latest: "1.0.9", skipped: true })
  same([m.skipHolds(update, "1.1.0"), m.skipHolds(miseUpdate, "2.0.1"), m.skipHolds(rolledBack, "1.1.0"),
    m.skipHolds(update, "1.2.0"), m.skipHolds(update, ""), m.skipHolds(Object.assign({}, rolledBack, { updateAvailable: false }), "1.1.0")],
    [true, true, true, false, false, false])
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
  // That version installed: no update, so no skip.
  same(m.isSkipped(k, row({ pkg: "claude-desktop", installed: "1.1.0-1", latest: "1.1.0" })), false)
})

test("isSkipped and isQuiet: a skip counts only on a row with an update", () => {
  const skipped = { "claude-desktop": "1.1.0", app: "1.0.0" }
  same([m.isSkipped(skipped, update), m.isSkipped(skipped, row({ installed: "0.9-1", latest: "1.0.0" })), m.isSkipped(skipped, null),
    m.isSkipped({}, Object.assign({}, update, { skipped: true }))], [true, false, false, false])
  same([m.isQuiet([], skipped, update), m.isQuiet(["mise:claude"], {}, miseUpdate), m.isQuiet([], {}, update)], [true, true, false])
})

test("skipKept: kept until a run found that very skip over, and while the last check cannot tell", () => {
  const ended = { skipEnded: "1.1.0" }
  const apps = [update, row(Object.assign({ pkg: "failed", error: "boom", latest: "2.0" }, ended)), row(Object.assign({ pkg: "stale", stale: true }, ended)),
    row(Object.assign({ pkg: "busy", checking: true }, ended)), row(Object.assign({ pkg: "mise:u", source: "mise", unchecked: true, latest: "" }, ended)),
    row(Object.assign({ pkg: "nolatest", latest: "" }, ended)), row({ pkg: "rolled", latest: "1.0.9", updateAvailable: true, skipped: true })]
  same(["claude-desktop", "failed", "stale", "busy", "mise:u", "nolatest", "unlisted", "rolled"].map(p => m.skipKept(apps, p, "1.1.0")),
    [true, true, true, true, true, true, true, true])
  // A newer release than the skip, or the skipped version installed: the
  // run that read the skip says so.
  same([m.skipKept([Object.assign({}, update, { skipEnded: "1.0.5" })], "claude-desktop", "1.0.5"),
    m.skipKept([row({ installed: "1.1.0-1", latest: "1.1.0", skipEnded: "1.1.0" })], "app", "1.1.0")], [false, false])
  // A skip set by hand that no run has read yet stays, whatever its
  // version: one vercmp calls equal to the newest, or one still to come.
  // So does one set after the run that ended another.
  const feed = row({ pkg: "grok-bot", installed: "0.65-1", latest: "0.66", updateAvailable: true })
  same([m.skipKept([feed], "grok-bot", "0.66.0"), m.skipKept([row({ pkg: "grok-bot", installed: "0.65.0-1", latest: "0.65.0" })], "grok-bot", "0.66.0"),
    m.skipKept([Object.assign({}, feed, { skipEnded: "0.65" })], "grok-bot", "0.66.0")], [true, true, true])
})

test("liveSkips: drops the skips a run found over", () => {
  same(m.liveSkips([Object.assign({}, update, { skipEnded: "1.0.5" }), Object.assign({}, miseUpdate, { latest: "2.0.2", skipEnded: "2.0.1" })],
    { "claude-desktop": "1.0.5", "mise:claude": "2.0.1", other: "3.0" }), { other: "3.0" })
  same(m.liveSkips([update], { "claude-desktop": "1.2.0" }), { "claude-desktop": "1.2.0" })
})

test("allMuted: every listed row of the source, and at least one", () => {
  const apps = [update, row({ pkg: "b" }), miseUpdate]
  same([m.allMuted(apps, ["claude-desktop", "b"], "repo"), m.allMuted(apps, ["claude-desktop"], "repo"), m.allMuted(apps, [], "vendor-pkg")],
    [true, false, false])
})

test("mutedToggled: m mutes, and unmutes", () => {
  same([m.mutedToggled(["x"], update), m.mutedToggled(["x", "claude-desktop"], update)], [["x", "claude-desktop"], ["x"]])
})

test("skipToggled: K skips the newest version, and unskips", () => {
  same(m.skipToggled({ x: "1" }, update), { skips: { x: "1", "claude-desktop": "1.1.0" } })
  same(m.skipToggled({ x: "1", "claude-desktop": "1.1.0" }, update), { skips: { x: "1" } })
})

test("skipToggled: nothing without an update, a note for a version Omabump does not store", () => {
  same(m.skipToggled({}, row({})), null)
  const refused = m.skipToggled({}, row({ latest: "1..2", updateAvailable: true }))
  same(refused, { note: { key: "row.skipRefused", args: ["1..2"] } })
  same(m.noteText(tr, refused.note), "Cannot skip 1..2: not a version Omabump stores")
})

test("quietText: listed rows only, and skips the settings keep", () => {
  const apps = [update, miseUpdate, row({ pkg: "old", installed: "2.0-1", latest: "2.0", label: "Old", skipEnded: "1.5" })]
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
    [Object.assign({}, update, { skipEnded: "1.0.5" })], { "claude-desktop": "1.0.5" }), { id: "w", notify: false, skippedVersions: {} })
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
  row({ pkg: "muted", latest: "2.0", updateAvailable: true }),                   // quiet (muted)
  row({ pkg: "skip", latest: "2.0", updateAvailable: true }),                    // quiet (skipped)
  row({ pkg: "waiting", source: "indicator", latest: "3.0", updateAvailable: true, installable: false }), // waiting
  row({ pkg: "failed", error: "feed down", stale: true, latest: "1.0.0" }),      // error, stale
  row({ pkg: "mutedfail", error: "feed down", stale: true }),                    // muted error
  row({ pkg: "mise:u", source: "mise", unchecked: true, installable: false, latest: "" }) // unchecked
]
const muted = ["muted", "mutedfail"], skipped = { skip: "2.0" }

test("updateCount, waitingCount and quietCount leave quiet rows out", () => {
  same([m.updateCount(rows, muted, skipped), m.waitingCount(rows, muted, skipped), m.quietCount(rows, muted, skipped)], [1, 1, 2])
})

test("errorCount and mutedErrorCount split failures on mute", () => {
  same([m.errorCount(rows, muted), m.mutedErrorCount(rows, muted)], [1, 1])
})

test("uncheckedCount reads the unchecked field, not the note", () => {
  same([m.uncheckedCount(rows), m.uncheckedCount([row({ source: "mise", note: "Update check skipped" })])], [1, 0])
})

test("staleCount leaves muted rows out", () => {
  same(m.staleCount(rows, muted), 1)
})

test("barIconShown: always, unless only with updates; then for an update, a failure or an open panel", () => {
  const s = (fields) => Object.assign({ updateCount: 0, checkFailed: false, errorCount: 0 }, fields)
  same([m.barIconShown(s({}), false, false), m.barIconShown(s({}), true, false),
    m.barIconShown(s({ updateCount: 1 }), true, false), m.barIconShown(s({ checkFailed: true }), true, false),
    m.barIconShown(s({ errorCount: 1 }), true, false), m.barIconShown(s({}), true, true)],
    [true, false, true, true, true, true])
})

test("barIconShown: quiet updates and muted failures do not show it (the counts leave them out)", () => {
  const apps = [row({ pkg: "a", updateAvailable: true, latest: "2.0.0" }), row({ pkg: "b", error: "feed down" })]
  const s = { updateCount: m.updateCount(apps, ["a", "b"], {}), checkFailed: false, errorCount: m.errorCount(apps, ["a", "b"]) }
  same([m.barIconShown(s, true, false), m.barIconShown(Object.assign({}, s, { updateCount: m.updateCount(apps, [], {}) }), true, false)],
    [false, true])
})

// --- status.json -------------------------------------------------------------------------

test("parseStatus: an empty file is null, a broken one throws", () => {
  same([m.parseStatus("", true), m.parseStatus("  \n", true), m.parseStatus(null, true)], [null, null, null])
  assert.throws(() => m.parseStatus("{", true))
})

test("parseStatus: the fields the widget reads", () => {
  const status = m.parseStatus(JSON.stringify({
    schemaVersion: 1, checkedAt: "2026-10-07T10:00:00+00:00", startedAt: "2026-10-07T09:59:00+00:00", checking: true,
    inventoryAt: "2026-10-07T10:04:00+00:00",
    omarchyPkgs: { commit: "abc", following: true, error: "e", note: "n" }, miseError: "m", runError: "r",
    apps: [row({}), null, 5, row({ pkg: "mise:x", source: "mise" })]
  }), true)
  same(status, {
    apps: [row({}), row({ pkg: "mise:x", source: "mise" })], checkedAt: "2026-10-07T10:00:00+00:00",
    checking: true, startedMs: Date.parse("2026-10-07T09:59:00+00:00"), inventoryMs: Date.parse("2026-10-07T10:04:00+00:00"),
    pkgsCommit: "abc", pkgsFollowing: true, pkgsError: "e", pkgsNote: "n", pkgsNoteParts: null, miseError: "m", runError: "r"
  })
})

test("parseStatus: Show CLI tools off hides the CLI section, a pacman package in it included", () => {
  const apps = [row({}), row({ pkg: "mise:x", source: "mise" }), row({ pkg: "claude-code", source: "repo", section: "cli" })]
  const pkgs = (show) => m.parseStatus(JSON.stringify({ schemaVersion: 1, apps }), show).apps.map((a) => a.pkg)
  same([pkgs(true).length, pkgs(false)], [3, [row({}).pkg]])
})

test("parseStatus: no inventoryAt (a file from before it), or one that is no time, is 0", () => {
  same([m.parseStatus("{}", true).inventoryMs, m.parseStatus('{"inventoryAt": ""}', true).inventoryMs,
    m.parseStatus('{"inventoryAt": "soon"}', true).inventoryMs], [0, 0, 0])
})

test("parseStatus: Show CLI tools off drops mise rows and mise's error", () => {
  const status = m.parseStatus(JSON.stringify({ miseError: "m", apps: [row({}), row({ pkg: "mise:x", source: "mise" })] }), false)
  same([status.apps.length, status.miseError, status.checkedAt, status.startedMs], [1, "", "", 0])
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
  const status = startedAt => m.parseStatus(JSON.stringify({ startedAt: startedAt, checking: false, runError: "" }), true)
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

test("failureText: the checker's error first, a source failure only while not all muted", () => {
  const f = { checkError: "", runError: "", pkgsError: "", miseError: "" }
  // An omarchy-pkgs error counts while a row it was read for (ahead) is not muted.
  const apps = [row({ pkg: "a", ahead: true }), row({ pkg: "mise:b", source: "mise" })]
  same([m.failureText(Object.assign({}, f, { checkError: "c", runError: "r" }), apps, []),
    m.failureText(Object.assign({}, f, { runError: "r", pkgsError: "p" }), apps, []),
    m.failureText(Object.assign({}, f, { pkgsError: "p", miseError: "m" }), apps, []),
    m.failureText(Object.assign({}, f, { pkgsError: "p", miseError: "m" }), apps, ["a"]),
    m.failureText(Object.assign({}, f, { pkgsError: "p", miseError: "m" }), apps, ["a", "mise:b"]),
    m.failureText(f, apps, [])], ["c", "r", "p", "m", "", ""])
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

const indicator = row({ pkg: "kimi", installedName: "kimi", source: "indicator", installable: false, latest: "2.0", updateAvailable: true })
const pinned = row({ pkg: "mise:codex", source: "mise", installed: "1.0", latest: "1.2", installable: true, updateAvailable: false })
const pinnedNoRoute = Object.assign({}, pinned, { installable: false })

test("updatable: an update the plugin installs", () => {
  same([m.updatable(update), m.updatable(indicator), m.updatable(row({})), m.updatable(null)], [true, false, false, false])
})

test("noRoute: an update with no install path, or a mise tool held below a newer release", () => {
  same([m.noRoute(indicator), m.noRoute(update), m.noRoute(pinnedNoRoute), m.noRoute(Object.assign({}, pinnedNoRoute, { error: "x" })),
    m.noRoute(row({ source: "self", installable: false, updateAvailable: true })), m.noRoute(Object.assign({}, indicator, { held: true })),
    m.noRoute(Object.assign({}, indicator, { omarchyUpdate: true })), m.noRoute(Object.assign({}, indicator, { blocked: true })), m.noRoute(null)],
    [true, false, true, false, false, false, false, false, false])
})

test("noRoute: not a mise row a local refresh found at another version, with no check of it yet", () => {
  same([m.noRoute(Object.assign({}, pinnedNoRoute, { installed: "1.1", unchecked: true })),
    m.noRoute(Object.assign({}, pinnedNoRoute, { installed: "1.1" }))], [false, true])
})

test("hasAction and primaryAction: Update or Switch; a row with no install route has none", () => {
  const sw = row({ installedName: "app-bin", switchable: true })
  same([update, indicator, pinnedNoRoute, sw, row({})].map(a => m.hasAction(a)), [true, false, false, true, false])
  same([update, indicator, sw, null].map(a => m.primaryAction(a)), ["update", "", "", ""])
})

// An app installed as its self-updating AppImage, as the checker writes it:
// installedName is the file, as apps.json names it.
const appImage = row({ pkg: "t3code-bin", label: "T3 Code", installedName: "~/.local/share/t3code/T3-Code.AppImage", installed: "0.1.0",
  latest: "0.1.1", updateAvailable: true, installable: false, selfUpdating: true, note: "Updates itself: open T3 Code to update" })

test("selfUpdating: the checker's flag, nothing else", () => {
  same([m.selfUpdating(appImage), m.selfUpdating(row({})), m.selfUpdating(row({ selfUpdating: "true" })), m.selfUpdating(null)],
    [true, false, false, false])
})

test("switchable: the checker's switchable, never for a self-updating app", () => {
  same([m.switchable(row({ installedName: "app-bin", switchable: true })), m.switchable(row({})),
    m.switchable(Object.assign({}, appImage, { switchable: true })), m.switchable(null)], [true, false, false, false])
})

test("a self-updating app: no Update or Switch, whatever else the row says", () => {
  const odd = Object.assign({}, appImage, { installable: true, switchable: true })
  same([appImage, odd, Object.assign({}, appImage, { updateAvailable: false, latest: "0.1.0" })]
    .map(a => [m.updatable(a), m.noRoute(a), m.hasAction(a), m.primaryAction(a)]),
    [[false, false, false, ""], [false, false, false, ""], [false, false, false, ""]])
  same(m.firstActionIndex([appImage, update], [], {}), 1)
})

test("a self-updating app's update counts as one without an install path, and skips and mutes as any row", () => {
  same([m.updateCount([appImage], [], {}), m.waitingCount([appImage], [], {}), m.waitingCount([appImage], ["t3code-bin"], {}),
    m.quietCount([appImage], [], { "t3code-bin": "0.1.1" })], [0, 1, 0, 1])
  same([m.hintText(tr, false, appImage, 1, [], {}), m.hintText(tr, false, Object.assign({}, appImage, { updateAvailable: false, switchable: true }), 1, [], {})],
    ["↑↓ select · r refresh · s settings · K skip · m mute", "↑↓ select · r refresh · s settings · m mute"])
})

test("installedText: a self-updating app's version as it is, or unknown", () => {
  same([m.installedText(tr, appImage), m.installedText(tr, Object.assign({}, appImage, { installed: "0.1.1-nightly.20261019.1", updateAvailable: false })),
    m.installedText(tr, Object.assign({}, appImage, { installed: "" })), m.installedText(tr, Object.assign({}, appImage, { installed: "1.0-1", updateAvailable: false }))],
    ["0.1.0", "0.1.1-nightly.20261019.1", "version unknown", "1.0-1"])
})

test("rowCard: a self-updating app says where its copy is, and that it updates itself once", () => {
  same(cardText(m.rowCard(tr, appImage, [], {}, "")), ["T3 Code", "Installed 0.1.0 (dim)",
    "Location ~/.local/share/t3code/T3-Code.AppImage (dim)", "Vendor 0.1.1 (plain)", "Updates itself: open T3 Code to update"])
  const unknown = Object.assign({}, appImage, { installed: "", updateAvailable: false, unchecked: true, error: "e", stale: true,
    note: "Version unknown: install 7zip to read it; Updates itself: open T3 Code to update" })
  same(cardText(m.rowCard(tr, unknown, ["t3code-bin"], {}, "")), ["T3 Code [muted]", "Installed version unknown (dim)",
    "Location ~/.local/share/t3code/T3-Code.AppImage (dim)", "Vendor 0.1.1 (dim) · last known", "Check failed: e",
    "Version unknown: install 7zip to read it; Updates itself: open T3 Code to update"])
  // With no note, the card says it.
  same(cardText(m.rowCard(tr, Object.assign({}, appImage, { installedName: "", latest: "", note: "" }), [], { "t3code-bin": "0.1.1" }, "")),
    ["T3 Code", "Installed 0.1.0 (dim)", "No Update here: the app updates itself"])
  same(m.extraLine(tr, appImage, ""), "Updates itself: open T3 Code to update")
})

test("allMuted: a self-updating app takes no route of its source, so it never keeps a failure of one showing", () => {
  const apps = [appImage, row({ pkg: "b" })]
  same([m.allMuted(apps, ["b"], "repo"), m.allMuted([appImage], [], "repo"),
    m.failureText({ checkError: "", runError: "", pkgsError: "p", miseError: "" }, apps, ["b"])], [true, false, ""])
})

test("firstActionIndex: the first row with something to do that is not quiet", () => {
  const sw = row({ pkg: "sw", installedName: "sw-bin", switchable: true })
  same([m.firstActionIndex([row({}), update, sw], [], {}), m.firstActionIndex([row({}), update, sw], ["claude-desktop"], {}),
    m.firstActionIndex([row({})], [], {}), m.firstActionIndex([], [], {})], [1, 2, 0, 0])
  // A row with no install route has nothing to do.
  same([m.firstActionIndex([indicator, update], [], {}), m.firstActionIndex([row({}), indicator], [], {})], [1, 0])
})

test("cursorIndex: the app moved to by hand while listed, else the first row with something to do", () => {
  const plain = row({ pkg: "a" }), moved = [update, plain, indicator]
  same([m.cursorIndex(moved, "a", true, [], {}), m.cursorIndex([plain, indicator, update], "gone", true, [], {}),
    m.cursorIndex([plain, update], "a", false, [], {}), m.cursorIndex([], "a", true, [], {})], [1, 2, 1, 0])
})

const renamed = row({ pkg: "chatgpt", installedName: "chatgpt-desktop", installed: "1.0.0-1", latest: "1.1.0", updateAvailable: true, note: "Recipe at abc" })
const sameVersion = row({ pkg: "z-code", source: "vendor-pkg", installedName: "z-code-bin", installed: "2.0-1", latest: "2.0", switchable: true })

test("switchClause: Update switches when newer, switch at the same version", () => {
  same([m.switchClause(tr, renamed), m.switchClause(tr, sameVersion)],
    ["Installed as chatgpt-desktop, Update switches to chatgpt", "Installed as z-code-bin, switch to z-code"])
})

test("switchClause: none for mise, an indicator, no install path, the same name or nothing to switch", () => {
  same([m.switchClause(tr, Object.assign({}, renamed, { source: "mise", switchRoute: false })),
    m.switchClause(tr, Object.assign({}, renamed, { source: "indicator", switchRoute: false })),
    m.switchClause(tr, Object.assign({}, renamed, { installable: false })), m.switchClause(tr, Object.assign({}, renamed, { installedName: "chatgpt" })),
    m.switchClause(tr, Object.assign({}, sameVersion, { switchable: false })), m.switchClause(tr, null)], ["", "", "", "", "", ""])
})

test("fullNote: the clause, then the checker's note", () => {
  same([m.fullNote(tr, renamed), m.fullNote(tr, sameVersion), m.fullNote(tr, row({ note: "n" }))],
    ["Installed as chatgpt-desktop, Update switches to chatgpt; Recipe at abc", "Installed as z-code-bin, switch to z-code", "n"])
})

test("shortNote: the name it is installed as, else the note's first clause", () => {
  same([m.shortNote(tr, renamed), m.shortNote(tr, row({ note: "a; b" })),
    m.shortNote(tr, row({ note: "Installed as x, switch to app; b" }))], ["Installed as chatgpt-desktop", "a", "Installed as x, switch to app"])
})

test("installedText: no pkgrel, unless it is the only difference; mise as is", () => {
  same([m.installedText(tr, update), m.installedText(tr, row({ installed: "1.0.0-2", latest: "1.0.0", updateAvailable: true })),
    m.installedText(tr, row({ source: "mise", installed: "2.0-1" })), m.installedText(tr, null)], ["1.0.0", "1.0.0-2", "2.0-1", ""])
})

test("extraLine: the row's exception, in order", () => {
  const refused = { key: "row.skipRefused", args: ["1..2"] }
  same([m.extraLine(tr, row({ checking: true, error: "e" }), refused), m.extraLine(tr, row({ error: "e" }), refused),
    m.extraLine(tr, row({ error: "e", note: "x" }), ""), m.extraLine(tr, renamed, undefined), m.extraLine(tr, indicator, ""),
    m.extraLine(tr, row({ stale: true }), ""), m.extraLine(tr, row({}), ""), m.extraLine(tr, null, "")],
    ["Checking…", "Cannot skip 1..2: not a version Omabump stores", "Check failed: e", "Installed as chatgpt-desktop", "No install route", "Last known version", "", ""])
})

test("extraLine: a recipe's release-age hold on Build now says only until when", () => {
  const ends = new Date(2026, 10, 13, 14, 5).getTime() / 1000
  const held = row({ held: true, installable: false, updateAvailable: true, ahead: true, buildable: false, latest: "2.0",
    note: "Not in Omarchy's repo yet", noteParts: [{ key: "note.notInRepo", args: [] }],
    buildNote: "omarchy-pkgs holds new releases for 24 h, Build now from Nov 13 14:05",
    buildNoteParts: [{ key: "build.hold", args: ["24", { date: ends }] }] })
  same([m.extraLine(tr, held, ""), cardText(m.rowCard(tr, held, [], {}, "")).slice(2)],
    ["Build now from Nov 13 14:05", ["Vendor 2.0 (warning)", "Not in Omarchy's repo yet",
      "No Build now: omarchy-pkgs holds new releases for 24 h, Build now from Nov 13 14:05"]])
  // From a checker before the parts, the English note as it is: nothing
  // reads its words to shorten it.
  const old = Object.assign({}, held, { noteParts: undefined, buildNoteParts: undefined })
  same(m.extraLine(tr, old, ""), "omarchy-pkgs holds new releases for 24 h, Build now from Nov 13 14:05")
})

test("parts: the panel words a note from its parts, else from the English field", () => {
  const parts = [{ key: "note.updateOff", args: ["broken; see #1"] }, { key: "note.missing", args: ["sudo"] }]
  const app = row({ note: "English as written", noteParts: parts, installable: false })
  same([m.checkerNote(tr, app), m.shortNote(tr, app)], ["Update off: broken; see #1; Missing: sudo", "Update off: broken; see #1"])
  // No parts (an older checker), parts of the wrong shape, or a key this
  // panel does not know (a newer checker): the English field.
  const english = row({ note: "Update off: x; Missing: sudo" })
  same([english, Object.assign({}, english, { noteParts: "x" }), Object.assign({}, english, { noteParts: [{ key: "note.fromTheFuture", args: [] }] }),
    Object.assign({}, english, { noteParts: [{ key: "note.missing", args: [5] }] }), Object.assign({}, english, { noteParts: [{ key: "note.missing" }] })]
    .map(a => [m.checkerNote(tr, a), m.shortNote(tr, a)]),
    Array(5).fill(["Update off: x; Missing: sudo", "Update off: x"]))
  // omarchyPkgs' note, through parseStatus, the same way.
  const pkgs = m.parseStatus(JSON.stringify({ omarchyPkgs: { note: "English", noteParts: [{ key: "note.pkgsBusy", args: [] }] } }), true)
  same([m.pkgsNoteText(uk, { note: pkgs.pkgsNote, noteParts: pkgs.pkgsNoteParts }),
    m.pkgsNoteText(uk, { note: "English", noteParts: m.parseStatus('{"omarchyPkgs": {"note": "English"}}', true).pkgsNoteParts })],
    ["Клон omarchy-pkgs зайнятий оновленням; Build now прочитає рецепт, коли попросите", "English"])
  // An empty list is a note with nothing in it, not an unknown one.
  same(m.checkerNote(tr, row({ note: "", noteParts: [] })), "")
  // An argument's own %1 stays as it is.
  same(m.checkerNote(tr, row({ noteParts: [{ key: "note.misePinned", args: ["%2", "1.0"] }] })), "Pinned to %2, 1.0 exists")
})

test("ahead rows: the second level, apart from updates", () => {
  const ahead = row({ pkg: "a", ahead: true, buildable: true, updateAvailable: true, installable: false, held: true, latest: "2.0",
    vendorVersion: "2.0", note: "Not in Omarchy's repo yet", holdClause: "Not in Omarchy's repo yet" })
  const both = row({ pkg: "b", installedName: "b", ahead: true, buildable: true, updateAvailable: true, installable: true, latest: "3.0",
    vendorVersion: "3.0", repoVersion: "2.0-1" })
  const off = row({ pkg: "c", ahead: true, buildable: false, updateAvailable: true, installable: false, latest: "2.0",
    buildNote: "Not in Omarchy's repo yet", note: "Not in Omarchy's repo yet" })
  const apps = [ahead, both, off, update]
  same([m.updateCount(apps, [], {}), m.aheadCount(apps, [], {}), m.waitingCount(apps, [], {}), m.aheadCount(apps, ["a"], {}),
    m.aheadCount(apps, [], { a: "2.0" })], [2, 2, 0, 1, 1])
  same([m.latestTone(ahead, false), m.latestTone(both, false), m.latestTone(update, false), m.latestTone(ahead, true),
    m.latestTone(row({ updateAvailable: true, installable: false }), false)], ["warning", "urgent", "urgent", "dim", "plain"])
  same([m.noRoute(ahead), m.noRoute(off), m.hasAction(ahead), m.hasAction(off)], [false, false, true, false])
  // Update installs the repo's version, in the row's urgent colour; the
  // vendor's newer one is in the warning colour, and Build now builds it.
  same(cardText(m.rowCard(tr, both, [], {}, "0123456789")), ["App", "Installed 1.0.0-1 (dim)", "Omarchy's repo 2.0-1 (urgent)",
    "Vendor 3.0 (warning)", "Enter Update: installs 2.0-1 from Omarchy's repo",
    "b Build now: builds it from Omarchy's recipe (0123456). Not signed by Omarchy"])
  // Quiet, both dim, as the row's own version is.
  same(cardText(m.rowCard(tr, both, ["b"], {}, "")).slice(0, 4), ["App [muted]", "Installed 1.0.0-1 (dim)", "Omarchy's repo 2.0-1 (dim)",
    "Vendor 3.0 (dim)"])
  // Held, Build now off for the entry: its reason is the note's, said once.
  same(cardText(m.rowCard(tr, Object.assign({}, off, { installedName: "c", repoVersion: "1.0.0-1", held: true }), [], {}, "")),
    ["App", "Installed 1.0.0-1 (dim)", "Omarchy's repo 1.0.0-1 (plain)", "Vendor 2.0 (warning)", "Not in Omarchy's repo yet", "No Build now"])
  same([m.extraLine(tr, ahead, ""), m.extraLine(tr, off, "")], ["Not in Omarchy's repo yet", "Not in Omarchy's repo yet"])
  // A self-updating copy is never ahead, whatever its row says.
  same([m.ahead(Object.assign({}, ahead, { selfUpdating: true })), m.buildable(Object.assign({}, ahead, { selfUpdating: true }))], [false, false])
})

test("barIconLevel and barIconShown: urgent for an update, warning for releases only the vendor has", () => {
  const s = { updateCount: 0, aheadCount: 0, checkFailed: false, errorCount: 0 }
  same([m.barIconLevel(s), m.barIconLevel(Object.assign({}, s, { aheadCount: 1 })),
    m.barIconLevel(Object.assign({}, s, { updateCount: 1, aheadCount: 1 }))], ["", "warning", "urgent"])
  same([m.barIconShown(s, true, false), m.barIconShown(Object.assign({}, s, { aheadCount: 1 }), true, false),
    m.barIconShown(Object.assign({}, s, { updateCount: 1 }), true, false)], [false, true, true])
})

test("heroState and summaryText: updates, then ahead of the repo", () => {
  const s = { checking: false, checkFailed: false, checkedAt: "x", appCount: 3, updateCount: 2, aheadCount: 1, waitingCount: 0,
    quietCount: 0, errorCount: 0, mutedErrorCount: 0, uncheckedCount: 0, staleCount: 0, pkgsFollowing: false }
  same([m.heroState(tr, s, "").text, m.heroState(tr, Object.assign({}, s, { updateCount: 0 }), "").text, m.summaryText(tr, s),
    m.tooltipText(tr, Object.assign({}, s, { updateCount: 0 }))],
    ["2 updates · 1 ahead of the repo", "1 ahead of the repo", "2 updates, 1 ahead of the repo", "Omabump: 1 ahead of the repo"])
})

test("buildStep: Build now runs with the setting on; off, it explains first, then turns the setting on", () => {
  const ahead = row({ pkg: "a", label: "Codex", ahead: true, buildable: true, updateAvailable: true, installable: false, latest: "2.0" })
  const no = row({ pkg: "n", ahead: true, buildable: false, updateAvailable: true, installable: false, latest: "2.0" })
  same([m.buildStep(ahead, true, ""), m.buildStep(ahead, false, ""), m.buildStep(ahead, false, "a"), m.buildStep(ahead, false, "x"),
    m.buildStep(no, true, ""), m.buildStep(no, false, "n"), m.buildStep(null, true, ""), m.buildStep(update, true, "")],
    ["build", "explain", "enable", "explain", "", "", "", ""])
  same(m.noteText(tr, m.buildOffNote(ahead)), "Builds it here from Omarchy's recipe: minutes, not signed by Omarchy. Off; b turns it on.")
  same(m.buildOffNote(null), null)
  for (const code of shipped()) {
    const note = m.noteText(translator(m, code), m.buildOffNote(ahead))
    assert.ok(note.length <= 100, `the ${code} note fits the row's five lines beside the button: ${note.length} characters`)
  }
  same(["build", "explain", "enable"].map(step => m.buildButtonText(tr, step)), ["Build now", "Build now", "Turn on"])
  same(["build", "explain", "enable"].map(step => cardText(m.buildCard(tr, ahead, step))),
    [["b Build 2.0 from Omarchy's recipe in a terminal. Not signed by Omarchy"], ["b Build now is off: it builds here, without Omarchy's signature. Press for details"],
      ["b Turn on Build now; the next b builds 2.0. Not signed by Omarchy"]])
  same([m.buildCard(tr, ahead, ""), m.buildCard(tr, null, "build")], [null, null])
  // The footer lists b only on a row that offers it.
  same([m.hintText(tr, false, ahead, 2, [], {}, "build"), m.hintText(tr, false, ahead, 2, [], {}, "enable"), m.hintText(tr, false, ahead, 2, [], {}, ""),
    m.hintText(tr, false, update, 2, [], {}, "")],
    ["b build now · K skip · m mute · Esc close", "b turn on Build now · K skip · m mute · Esc close",
      "↑↓ select · r refresh · s settings · K skip · m mute", "Enter update · K skip · m mute · Esc close"])
  same([m.keyAction("b", 0, false, true), m.keyAction("B", 0x02000000, false, true), m.keyAction("b", 0, true, true), m.keyAction("b", 0, false, false)],
    ["build", "build", "", ""])
  // Enter never builds.
  same(m.primaryAction(ahead), "")
})

test("showCli on by default, showMise (its name until 0.1.19) not read; buildAhead off by default", () => {
  same([m.showCli({}), m.showCli({ showMise: false }), m.showCli({ showMise: "false", showCli: true }), m.showCli({ showCli: "FALSE" }),
    m.buildAhead({}), m.buildAhead({ buildAhead: "true" }), m.buildAhead({ buildAhead: 1 })], [true, true, true, false, false, true, false])
})

test("skipToggled: a repo row's full version, with a pkgrel or an epoch, can be skipped", () => {
  same([m.skipVersionOk("1:2.0-1"), m.skipVersionOk("1.2-2"), m.skipVersionOk("1:2.0"), m.skipVersionOk("a:1-1")], [true, true, false, false])
  same(m.skipToggled({}, row({ updateAvailable: true, latest: "1:2.0-1" })), { skips: { app: "1:2.0-1" } })
})

// Rows as the host's status.json had them on 2026-12-06: Codex ahead of
// the repo with Build now, a current repo row, and the same with an Update.
const codex = row({ pkg: "openai-codex-desktop", label: "Codex", installedName: "openai-codex-desktop", installed: "26.1123.101703-1",
  latest: "26.1201.41126", updateAvailable: true, installable: false, held: true, ahead: true, buildable: true,
  repoVersion: "26.1123.101703-1", vendorVersion: "26.1201.41126", note: "Not in Omarchy's repo yet",
  noteParts: variantList([{ key: "note.notInRepo", args: variantList([]) }]), buildNoteParts: variantList([]) })
const current = row({ pkg: "claude-desktop", label: "Claude Desktop", installedName: "claude-desktop", installed: "18.35363.2-1",
  latest: "18.35363.2", installable: false, repoVersion: "18.35363.2-1", vendorVersion: "18.35363.2", noteParts: [] })
const repoUpdate = Object.assign({}, current, { installed: "18.35363.1-1", updateAvailable: true, installable: true })
const feedFailed = row({ pkg: "zcode", label: "ZCode", source: "vendor-pkg", installedName: "zcode", installed: "4.1.2-1", latest: "4.1.3",
  updateAvailable: true, error: "feed answered 503", stale: true })

test("rowCard: the rows of the owner's panel, in English", () => {
  same(cardText(m.rowCard(tr, codex, [], {}, "cc0fd12b5248adb797b090d2b111c4d46d124c75")), ["Codex",
    "Installed 26.1123.101703-1 (dim)", "Omarchy's repo 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Not in Omarchy's repo yet", "b Build now: builds it from Omarchy's recipe (cc0fd12). Not signed by Omarchy"])
  same(cardText(m.rowCard(tr, current, [], {}, "")), ["Claude Desktop", "Installed 18.35363.2-1 (dim)",
    "Omarchy's repo 18.35363.2-1 (plain)", "Vendor 18.35363.2 (plain)", "Updates from Omarchy's repo"])
  same(cardText(m.rowCard(tr, repoUpdate, [], {}, "")), ["Claude Desktop", "Installed 18.35363.1-1 (dim)",
    "Omarchy's repo 18.35363.2-1 (urgent)", "Vendor 18.35363.2 (plain)", "Enter Update: installs 18.35363.2-1 from Omarchy's repo"])
  same(cardText(m.rowCard(tr, feedFailed, [], {}, "")), ["ZCode", "Installed 4.1.2-1 (dim)", "Vendor 4.1.3 (urgent) · last known",
    "Check failed: feed answered 503", "Enter Update: installs the vendor's Arch package of 4.1.3"])
  // Not one note twice: the old tooltip said "Not in Omarchy's repo yet"
  // in three lines.
  const lines = m.rowCard(tr, codex, [], {}, "").lines.map(l => l.text).join("\n")
  same(lines.split("Not in Omarchy's repo yet").length, 2)
})

test("rowCard: the same rows in Ukrainian and Russian", () => {
  same(cardText(m.rowCard(uk, codex, [], {}, "cc0fd12b")), ["Codex",
    "Встановлено 26.1123.101703-1 (dim)", "repo Omarchy 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Ще немає в repo Omarchy", "b Build now: збирає її за рецептом Omarchy (cc0fd12). Без підпису Omarchy"])
  same(cardText(m.rowCard(uk, repoUpdate, [], {}, "")).slice(2), ["repo Omarchy 18.35363.2-1 (urgent)", "Vendor 18.35363.2 (plain)",
    "Enter Оновити: встановлює 18.35363.2-1 з repo Omarchy"])
  same(cardText(m.rowCard(uk, current, [], {}, "")).slice(-1), ["Оновлюється з repo Omarchy"])
  same(cardText(m.rowCard(uk, feedFailed, ["zcode"], {}, "")), ["ZCode [приглушено]", "Встановлено 4.1.2-1 (dim)",
    "Vendor 4.1.3 (dim) · остання відома", "Перевірка не вдалася: feed answered 503",
    "Enter Оновити: встановлює Arch-пакет 4.1.3 від vendor"])
  same(cardText(m.rowCard(ru, codex, [], {}, "cc0fd12b")), ["Codex",
    "Установлено 26.1123.101703-1 (dim)", "repo Omarchy 26.1123.101703-1 (plain)", "Vendor 26.1201.41126 (warning)",
    "Ещё нет в repo Omarchy", "b Build now: собирает её по рецепту Omarchy (cc0fd12). Без подписи Omarchy"])
  same(cardText(m.rowCard(ru, repoUpdate, [], {}, "")).slice(-1), ["Enter Обновить: устанавливает 18.35363.2-1 из repo Omarchy"])
  same(cardText(m.rowCard(ru, current, [], {}, "")).slice(-1), ["Обновляется из repo Omarchy"])
  same(cardText(m.rowCard(ru, feedFailed, [], { zcode: "4.1.3" }, "")).slice(2, 4), ["Vendor 4.1.3 (dim) · последняя известная, пропущено",
    "Проверка не удалась: feed answered 503"])
})

test("rowCard: a renamed row, Switch, and a row with no Update", () => {
  same(cardText(m.rowCard(tr, renamed, [], {}, "")), ["App", "Installed 1.0.0-1 (dim)", "Vendor 1.1.0 (urgent)",
    "Installed as chatgpt-desktop, Update switches to chatgpt; Recipe at abc", "Enter Update: installs 1.1.0"])
  // Switch says what it replaces; the note does not say it again.
  same(cardText(m.rowCard(tr, sameVersion, [], {}, "")), ["App", "Installed 2.0-1 (dim)", "Vendor 2.0 (plain)",
    "w Switch: puts z-code in place of z-code-bin; pacman asks first"])
  // Installed under another name with no route to switch: the version says it.
  same(cardText(m.rowCard(tr, row({ source: "indicator", installedName: "app-bin", installable: false }), [], {}, "")).slice(1, 2),
    ["Installed 1.0.0-1 as app-bin (dim)"])
  same(cardText(m.rowCard(tr, Object.assign({}, indicator, { note: "No supported install path" }), ["kimi"], {}, "")), ["App [muted]",
    "Installed 1.0.0-1 (dim)", "Vendor 2.0 (dim)", "No supported install path", "No Update here"])
  same(cardText(m.rowCard(tr, indicator, [], {}, "")).slice(2), ["Vendor 2.0 (plain)", "No Update here"])
  // A held row from a checker of 0.2: the note says its Update is yet to
  // come; without a note, the card does.
  same(cardText(m.rowCard(tr, row({ held: true, installable: false, note: "held; b", latest: "2.0", updateAvailable: true }), [], { app: "2.0" }, "")),
    ["App", "Installed 1.0.0-1 (dim)", "Vendor 2.0 (dim) · skipped", "held; b"])
  same(cardText(m.rowCard(tr, row({ held: true, installable: false, latest: "2.0", updateAvailable: true }), [], {}, "")).slice(-1), ["No Update yet"])
})

test("rowCard: mise, Omabump's own row, the repo's own release, and an older checker's row", () => {
  same(cardText(m.rowCard(tr, Object.assign({}, miseUpdate, { installedName: "claude" }), [], {}, "")),
    ["Claude Code", "Installed 2.0.0 (dim)", "mise 2.0.1 (urgent)", "Enter Update: runs mise up"])
  same(cardText(m.rowCard(tr, Object.assign({}, miseUpdate, { latest: "2.0.0", updateAvailable: false }), [], {}, "")).slice(2),
    ["mise 2.0.0 (plain)", "Updates with mise up"])
  same(cardText(m.rowCard(tr, row({ source: "mise", installedName: "x", latest: "", installable: false, unchecked: true,
    note: "Update check skipped: not on a backend Omabump queries" }), [], {}, "")).slice(1),
    ["Installed 1.0.0-1 (dim)", "Update check skipped: not on a backend Omabump queries"])
  same(cardText(m.rowCard(tr, row({ pkg: "self", label: "Omabump", source: "self", installedName: "omabump", installed: "0.3.3",
    latest: "0.3.4", updateAvailable: true }), [], {}, "")),
    ["Omabump", "Installed 0.3.3 (dim)", "Newest 0.3.4 (urgent)", "Enter Update: shows the release's log, asks, then moves to its tagged commit"])
  same(cardText(m.rowCard(tr, row({ source: "self", installable: false, latest: "", note: "Local checkout, update it with git" }), [], {}, "")),
    ["App", "Installed 1.0.0-1 (dim)", "Local checkout, update it with git", "omarchy update does not update plugins"])
  same(cardText(m.rowCard(tr, row({ latest: "1.0.0-2", versionFrom: "repo", updateAvailable: true, repoVersion: "1.0.0-2", vendorVersion: "1.0.0" }), [], {}, "")),
    ["App", "Installed 1.0.0-1 (dim)", "Omarchy's repo 1.0.0-2 (urgent)", "Vendor 1.0.0 (plain)", "Enter Update: installs 1.0.0-2 from Omarchy's repo"])
  // A row from before repoVersion: the newest version by where it is from.
  same(cardText(m.rowCard(tr, row({ latest: "1.1.0", updateAvailable: true }), [], {}, "")).slice(2), ["Vendor 1.1.0 (urgent)", "Enter Update: installs 1.1.0"])
  same(cardText(m.rowCard(tr, row({ latest: "1.0.0-2", versionFrom: "repo", updateAvailable: true }), [], {}, "")).slice(2, 3),
    ["Omarchy's repo 1.0.0-2 (urgent)"])
  same(cardText(m.rowCard(tr, row({ versionFrom: "x" }), [], {}, "")).slice(2), ["Newest 1.0.0 (plain)"])
  same(m.rowCard(tr, null, [], {}, ""), null)
  // Omabump's own row that Update can update, with nothing newer: no word
  // that it cannot be updated.
  same(cardText(m.rowCard(tr, row({ source: "self", latest: "1.0.0-1", error: "e" }), [], {}, "")).slice(2), ["Newest 1.0.0-1 (plain)", "Check failed: e"])
})

test("rowCard: a tag only on the newest version's line, and a Build now reason of several clauses said once", () => {
  // No newest version: "last known" has no line to go on.
  same(cardText(m.rowCard(tr, Object.assign({}, appImage, { latest: "", stale: true }), [], {}, "")).slice(1, 3),
    ["Installed 0.1.0 (dim)", "Location ~/.local/share/t3code/T3-Code.AppImage (dim)"])
  const twice = row({ ahead: true, buildable: false, updateAvailable: true, installable: false, latest: "2.0",
    note: "Update off: x; Missing: sudo", buildNote: "Update off: x; Missing: sudo" })
  same(cardText(m.rowCard(tr, twice, [], {}, "")).slice(-3), ["Update off: x; Missing: sudo", "No Build now", "No Update here"])
  same(cardText(m.rowCard(tr, Object.assign({}, twice, { buildNote: "Update off: x; Missing: curl" }), [], {}, "")).slice(-2, -1),
    ["No Build now: Update off: x; Missing: curl"])
})

test("rowCard: lists from status.json are QML sequences, and the card's are plain arrays", () => {
  const c = m.rowCard(tr, codex, [], {}, "")
  same([Array.isArray(c.versions), Array.isArray(c.lines), c.versions.every(v => typeof v.label === "string" && typeof v.tone === "string"),
    c.lines.every(l => typeof l.key === "string" && typeof l.text === "string")], [true, true, true, true])
  // The note from its parts though they are no array: Ukrainian, not the English field.
  same(m.rowCard(uk, codex, [], {}, "").lines[0].text, "Ще немає в repo Omarchy")
})

test("button cards: one short line each, its key first", () => {
  same([m.updateCard(tr, repoUpdate), m.switchCard(tr, sameVersion), m.skipCard(tr, {}, repoUpdate),
    m.skipCard(tr, { "claude-desktop": "18.35363.2" }, repoUpdate), m.muteCard(tr, [], repoUpdate), m.muteCard(tr, ["claude-desktop"], repoUpdate)]
    .map(cardText), [["Enter 18.35363.1-1 → 18.35363.2-1, in a terminal"], ["w Replace z-code-bin with z-code in a terminal; pacman asks first"],
      ["K Skip 18.35363.2: quiet until a newer version"], ["K Unskip 18.35363.2"], ["m Mute: no badge, no notification"], ["m Unmute"]])
  same([m.updateCard(tr, null), m.switchCard(tr, null), m.skipCard(tr, {}, null)], [null, null, null])
  // Update installs the repo's version, though the vendor is ahead of it,
  // as the row's card says; off the repo, the row's newest.
  const both = row({ ahead: true, buildable: true, updateAvailable: true, installable: true, latest: "3.0", vendorVersion: "3.0", repoVersion: "2.0-1" })
  same([cardText(m.updateCard(tr, both)), cardText(m.updateCard(tr, miseUpdate))],
    [["Enter 1.0.0-1 → 2.0-1, in a terminal"], ["Enter 2.0.0 → 2.0.1, in a terminal"]])
  // Two lines at most at the card's width: about 90 characters.
  for (const code of shipped()) {
    const t = translator(m, code)
    const texts = [m.buildCard(t, codex, "build"), m.buildCard(t, codex, "explain"), m.buildCard(t, codex, "enable"),
      m.updateCard(t, repoUpdate), m.switchCard(t, sameVersion), m.skipCard(t, {}, repoUpdate), m.muteCard(t, [], repoUpdate),
      m.notesCard(t, Object.assign({}, repoUpdate, { releaseNotes: noted.releaseNotes, releaseNotesVersion: repoUpdate.latest }))]
      .map(c => c.lines[0].text)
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

test("notesUrl: the link while the row's newer version is the one it is for", () => {
  same(m.notesUrl(noted), "https://github.com/charmbracelet/crush/releases/tag/v0.105.0")
  // Current, for another version (a newer release than the last link's),
  // without a version, an odd link, or no row: no link.
  same([m.notesUrl(Object.assign({}, noted, { updateAvailable: false })), m.notesUrl(Object.assign({}, noted, { latest: "0.106.0" })),
    m.notesUrl(Object.assign({}, noted, { releaseNotesVersion: "" })), m.notesUrl(Object.assign({}, noted, { releaseNotes: "http://x.com/" })),
    m.notesUrl(Object.assign({}, noted, { releaseNotes: "https://x.com/<img>" })), m.notesUrl(row({ updateAvailable: true })), m.notesUrl(null)],
    ["", "", "", "", "", "", ""])
  // A skipped or muted row keeps it: the version is still newer.
  same(m.notesUrl(Object.assign({}, noted, { skipped: true })), noted.releaseNotes)
})

test("release notes: the row's card says n, the button's card the version; the full footer does not", () => {
  const lines = cardText(m.rowCard(tr, noted, [], {}, ""))
  same([lines[lines.length - 2].startsWith("Enter "), lines[lines.length - 1]], [true, "n Release notes for 0.105.0, in the browser"])
  same(cardText(m.rowCard(tr, Object.assign({}, noted, { releaseNotes: "" }), [], {}, "")).some(l => l.startsWith("n ")), false)
  same([cardText(m.notesCard(tr, noted)), m.notesCard(tr, row({})), m.notesCard(tr, null)],
    [["n Release notes for 0.105.0, in the browser"], null, null])
  same([m.notesCard(uk, noted).lines[0].text, m.notesCard(ru, noted).lines[0].text],
    ["Що нового у 0.105.0: відкрити в браузері", "Что нового в 0.105.0: открыть в браузере"])
  same(m.hintText(tr, false, noted, 2, [], {}, ""), "Enter update · K skip · m mute · Esc close")
})

test("release notes: a link to a changelog page, no version in it, is worded as the changelog", () => {
  const changelog = Object.assign({}, noted, { releaseNotes: "https://claude.com/changelog", releaseNotesChangelog: true })
  const lines = cardText(m.rowCard(tr, changelog, [], {}, ""))
  same(lines[lines.length - 1], "n Changelog, in the browser")
  same([cardText(m.notesCard(tr, changelog)), m.notesCard(uk, changelog).lines[0].text, m.notesCard(ru, changelog).lines[0].text],
    [["n Changelog, in the browser"], "Журнал змін: відкрити в браузері", "Список изменений: открыть в браузере"])
  // Only true says so: a row from an older check has no such field.
  same(cardText(m.notesCard(tr, Object.assign({}, changelog, { releaseNotesChangelog: "true" }))), ["n Release notes for 0.105.0, in the browser"])
})

test("release notes: the note when the browser could not be asked to open the link", () => {
  same([m.noteText(tr, m.notesFailedNote(noted)), m.noteText(uk, m.notesFailedNote(noted)), m.noteText(ru, m.notesFailedNote(noted))],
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
  const app = row({ icon: "assets/codex.svg", iconLight: "assets/codex-light.svg" })
  same([m.iconPath(app, false), m.iconPath(app, true), m.iconPath(row({ icon: "/x.svg" }), false), m.iconPath(null, true)],
    ["assets/codex.svg", "assets/codex-light.svg", "", ""])
})

// The QML calls luminance and clamp itself; no other function here does.
test("luminance: black is 0, white is 1", () => {
  same([m.luminance({ r: 0, g: 0, b: 0 }), m.luminance({ r: 1, g: 1, b: 1 }), m.luminance({ r: 0.5, g: 0.5, b: 0.5 }) < 0.5], [0, 1, true])
})

// --- the panel's layout ----------------------------------------------------------------------

const self = (fields) => row(Object.assign({ pkg: "self:omabump", label: "Omabump", source: "self" }, fields))
const pkgsOf = (list) => list.map(app => app.pkg)
function sections(layout) {
  return { desktop: pkgsOf(layout.desktop), cli: pkgsOf(layout.cli), plugin: pkgsOf(layout.plugin),
    rows: pkgsOf(layout.rows), offsets: layout.offsets }
}

test("selfRowShown: Omabump's own row with a newer release or a failed check, never another row", () => {
  same([self({}), self({ updateAvailable: true }), self({ error: "feed down" }), self({ updateAvailable: false, error: "" }),
    row({ updateAvailable: true }), row({ source: "mise", error: "x" })].map(app => m.selfRowShown(app)),
    [false, true, true, false, false, false])
  same(m.selfRowShown(null), false)
})

test("panelLayout: desktop apps, then mise CLIs, then the self row, each in the order the check listed", () => {
  const apps = [row({ pkg: "mise:a", source: "mise" }), row({ pkg: "b" }), self({ updateAvailable: true }),
    row({ pkg: "c", source: "vendor-pkg" }), row({ pkg: "mise:d", source: "mise" })]
  same(sections(m.panelLayout(apps)), {
    desktop: ["b", "c"], cli: ["mise:a", "mise:d"], plugin: ["self:omabump"],
    rows: ["b", "c", "mise:a", "mise:d", "self:omabump"], offsets: { desktop: 0, cli: 2, plugin: 4 }
  })
})

test("panelLayout: a current self row is left out of every section", () => {
  const apps = [row({ pkg: "b" }), self({}), row({ pkg: "mise:a", source: "mise" })]
  same(sections(m.panelLayout(apps)), {
    desktop: ["b"], cli: ["mise:a"], plugin: [], rows: ["b", "mise:a"], offsets: { desktop: 0, cli: 1, plugin: 2 }
  })
})

test("panelLayout: with Show CLI tools off (parseStatus drops mise rows) the CLI section is empty", () => {
  const text = JSON.stringify({ apps: [row({ pkg: "mise:a", source: "mise" }), row({ pkg: "b" }), self({ error: "x" })] })
  same(sections(m.panelLayout(m.parseStatus(text, false).apps)), {
    desktop: ["b"], cli: [], plugin: ["self:omabump"], rows: ["b", "self:omabump"], offsets: { desktop: 0, cli: 1, plugin: 1 }
  })
})

test("panelLayout: no rows, and a QVariantList of rows", () => {
  same(sections(m.panelLayout([])), { desktop: [], cli: [], plugin: [], rows: [], offsets: { desktop: 0, cli: 0, plugin: 0 } })
  same(sections(m.panelLayout(variantList([row({ pkg: "mise:a", source: "mise" }), row({ pkg: "b" })]))),
    { desktop: ["b"], cli: ["mise:a"], plugin: [], rows: ["b", "mise:a"], offsets: { desktop: 0, cli: 1, plugin: 2 } })
})

test("rowSection: the row's section field, else its source's, as route_section", () => {
  same([row({}), row({ source: "vendor-pkg" }), row({ source: "indicator" }), row({ source: "mise" }), self({})]
    .map(app => m.rowSection(app)), ["desktop", "desktop", "desktop", "cli", "plugin"])
  same([row({ section: "cli" }), row({ source: "mise", section: "desktop" }), self({ section: "plugin" }),
    row({ source: "mise", section: "elsewhere" }), row({ source: "mise", section: 1 }),
    row({ source: "self", section: undefined }), row({ source: "other", section: undefined }), null]
    .map(app => m.rowSection(app)), ["cli", "desktop", "plugin", "cli", "cli", "plugin", "desktop", "desktop"])
})

test("panelLayout: by the rows' section field when they have one", () => {
  const apps = [row({ pkg: "a", section: "cli" }), row({ pkg: "mise:b", source: "mise", section: "desktop" }),
    self({ updateAvailable: true, section: "plugin" }), row({ pkg: "c", section: "plugin", updateAvailable: true })]
  same(sections(m.panelLayout(apps)), {
    desktop: ["mise:b"], cli: ["a"], plugin: ["self:omabump", "c"],
    rows: ["mise:b", "a", "self:omabump", "c"], offsets: { desktop: 0, cli: 1, plugin: 2 }
  })
})

test("switchRoute: the row's field, true alone", () => {
  same([row({}), row({ source: "vendor-pkg" }), row({ source: "indicator" }), row({ source: "mise" }), self({}),
    row({ switchRoute: false }), row({ source: "mise", switchRoute: true }), null]
    .map(app => m.switchRoute(app)), [true, true, false, false, false, false, true, false])
  // Not true is no: the source decides nothing, and nothing is coerced.
  same([row({ switchRoute: "yes" }), row({ switchRoute: 1 }), row({ switchRoute: undefined }),
    row({ source: "vendor-pkg", switchRoute: null })].map(app => m.switchRoute(app)), [false, false, false, false])
})

test("switchClause: by the row's switchRoute when it has one", () => {
  same([m.switchClause(tr, Object.assign({}, renamed, { switchRoute: true })), m.switchClause(tr, Object.assign({}, renamed, { switchRoute: false })),
    m.switchClause(tr, Object.assign({}, renamed, { source: "indicator", switchRoute: true }))],
    ["Installed as chatgpt-desktop, Update switches to chatgpt", "", "Installed as chatgpt-desktop, Update switches to chatgpt"])
})

test("rowPlace: each section's edges, with all three sections", () => {
  const layout = m.panelLayout([row({ pkg: "a" }), row({ pkg: "b" }), row({ pkg: "mise:c", source: "mise" }),
    row({ pkg: "mise:d", source: "mise" }), self({ updateAvailable: true })])
  same([0, 1, 2, 3, 4].map(i => m.rowPlace(layout, i)), [
    { section: "desktop", index: 0, first: true }, { section: "desktop", index: 1, first: false },
    { section: "cli", index: 0, first: true }, { section: "cli", index: 1, first: false },
    { section: "plugin", index: 0, first: true }])
})

test("rowPlace: empty sections are passed over", () => {
  // No desktop apps: row 0 is the first CLI.
  const noDesktop = m.panelLayout([row({ pkg: "mise:c", source: "mise" }), self({ error: "x" })])
  same([0, 1].map(i => m.rowPlace(noDesktop, i)),
    [{ section: "cli", index: 0, first: true }, { section: "plugin", index: 0, first: true }])
  // No CLIs: the self row follows the desktop apps.
  const noCli = m.panelLayout([row({ pkg: "a" }), self({ error: "x" })])
  same([0, 1].map(i => m.rowPlace(noCli, i)),
    [{ section: "desktop", index: 0, first: true }, { section: "plugin", index: 0, first: true }])
  // Only the self row.
  same(m.rowPlace(m.panelLayout([self({ updateAvailable: true })]), 0), { section: "plugin", index: 0, first: true })
})

test("rowPlace: past the last row, or with no rows, no section's first row", () => {
  const layout = m.panelLayout([row({ pkg: "a" }), row({ pkg: "mise:c", source: "mise" })])
  same(m.rowPlace(layout, 2), { section: "plugin", index: 0, first: false })
  same(m.rowPlace(layout, 3), { section: "plugin", index: 1, first: false })
  same(m.rowPlace(m.panelLayout([]), 0), { section: "plugin", index: 0, first: false })
})

test("settingsLayout: the interval, the toggles, then the quiet line while it lists any", () => {
  same([m.settingsLayout(0, false), m.settingsLayout(0, true), m.settingsLayout(3, false), m.settingsLayout(3, true)], [
    { intervalRow: 0, toggleOffset: 1, quietRow: 1, lastRow: 0 },
    { intervalRow: 0, toggleOffset: 1, quietRow: 1, lastRow: 1 },
    { intervalRow: 0, toggleOffset: 1, quietRow: 4, lastRow: 3 },
    { intervalRow: 0, toggleOffset: 1, quietRow: 4, lastRow: 4 }])
})

// --- panel text ----------------------------------------------------------------------------

test("clamp", () => {
  same([m.clamp(5, 0, 3), m.clamp(-1, 0, 3), m.clamp(2, 0, 3)], [3, 0, 2])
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
})

test("hintText: the keys the cursor's row takes", () => {
  same([m.hintText(tr, true, update, 3, [], {}), m.hintText(tr, false, update, 3, [], {}), m.hintText(tr, false, update, 3, ["claude-desktop"], { "claude-desktop": "1.1.0" }),
    m.hintText(tr, false, indicator, 3, [], {}), m.hintText(tr, false, sameVersion, 3, [], {}), m.hintText(tr, false, row({}), 3, [], {}),
    m.hintText(tr, false, null, 3, [], {}), m.hintText(tr, false, null, 0, [], {})], [
    "Space change · Esc back", "Enter update · K skip · m mute · Esc close", "Enter update · K unskip · m unmute · Esc close",
    "↑↓ select · r refresh · s settings · K skip · m mute", "w switch package · m mute · Esc close",
    "↑↓ select · r refresh · s settings · m mute", "↑↓ select · r refresh · s settings", "r refresh · s settings"])
})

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

test("uk: a note with arguments, from its parts", () => {
  const app = row({ installable: false, note: "Update off: broken", noteParts: [{ key: "note.updateOff", args: ["broken"] },
    { key: "note.misePinned", args: ["0.97", "0.97.1"] }] })
  same([m.checkerNote(uk, app), m.extraLine(uk, app, null)],
    ["Оновлення вимкнено: broken; Закріплено на 0.97, є 0.97.1", "Оновлення вимкнено: broken"])
  same(m.noteText(uk, m.skipToggled({}, row({ latest: "1..2", updateAvailable: true })).note),
    "Не вдається пропустити 1..2: Omabump не зберігає таку версію")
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

test("parts a panel cannot word leave the English field", () => {
  const row = (parts, english) => m.clauses(tr, parts, english, false, false)
  // Fewer arguments than the string has holes (a hold without its date).
  same(row([{ key: "build.hold", args: ["24"] }], "the English hold"), ["the English hold"])
  same(row([{ key: "note.updateOff", args: ["why"] }], "x"), ["Update off: why"])
  // A list-like object is no list of parts.
  same(row({ length: 0 }, "the English note"), ["the English note"])
  // A translation that holds no usable value for the key does not hide it.
  const broken = m.catalogTranslator([{ strings: { "note.notInRepo": { few: "x" } }, plural: () => "one" }], String)
  same(broken.has("note.notInRepo"), false)
  same(m.clauses(broken, [{ key: "note.notInRepo", args: [] }], "Not in Omarchy's repo yet", false, false), ["Not in Omarchy's repo yet"])
})

console.log(`done\t${total}`)
process.exitCode = failed > 0 ? 1 : 0
