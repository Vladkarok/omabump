.pragma library

// The widget's rules, apart from the QML that shows them: Main.qml and
// Panel.qml bind to these, and tests/model.test.mjs runs them under node.
// Nothing here may touch QML types or Quickshell; values in, values out.
//
// The checker decides what each row shows and offers, and writes it into
// status.json as the row's view (lib/omabump/view.py, docs/internals.md's
// status.json): its section, its actions, its second line, its card, the
// newer version it shows and its colour, the release notes link and whether K may
// skip that version. What is left here is the panel's own: the words, in
// the user's language;
// what the user's settings change between checks (mute, skip, Show CLI
// tools, Build now's setting), which no check has read yet; the layout,
// the keys and the cursor; and why this shell's checks failed. When this
// shell runs a check is Scheduler.js's.
//
// The bar hands lists over as a QVariantList, and a list kept in a QML
// property reads back as a QML sequence, which Array.isArray does not
// accept: lists are read by index (isList), never by Array's methods.

// --- text --------------------------------------------------------------------

// Every word the panel shows comes from the catalogs in i18n/, one flat
// JSON file per Omarchy language code; i18n/en.json is English's one home.
// A function here that returns text takes a translator tr first, which
// Panel.qml builds over Omarchy's Commons.Translations (or, on a shell
// without it, catalogTranslator over en.json):
//   tr.t(key)       the string for key (a plural entry's "other" form)
//   tr.tn(key, n)   the form of a plural entry for the count n
//   tr.num(n)       the number n written the language's way
//   tr.date(sec)    the moment sec (epoch seconds) written the language's way
// Model.js picks the key and the arguments; fill puts them in the string's
// %1..%n holes. A key is always written out whole here, never put together
// from pieces, so that tests/model.test.mjs finds every key in use.

// text with its %1..%n holes filled from args, in one pass: an argument
// that holds "%1" itself stays as it is. A hole with no argument stays.
function fill(text, args) {
  var list = args || []
  return String(text).replace(/%([0-9]+)/g, function(hole, n) {
    var i = Number(n) - 1
    return i >= 0 && i < list.length ? String(list[i]) : hole
  })
}

// The string for key, filled with args.
function say(tr, key, args) { return fill(tr.t(key), args) }

// The form of the plural entry key for the count n, n (in the language's
// digits) its %1, args after it.
function sayCount(tr, key, n, args) { return fill(tr.tn(key, n), [tr.num(n)].concat(args || [])) }

// A text the checker wrote, or a note the panel made itself (skipToggled's,
// buildOffNote's), in the language: a string as it is, or a part {key,
// args}. An argument is a string, {date: epoch seconds}, or {parts: [...]}
// (a whole note). "" for none.
function partText(tr, part) {
  if (typeof part === "string") return part
  if (!part || typeof part !== "object" || typeof part.key !== "string") return ""
  var args = []
  var list = isList(part.args) ? part.args : []
  for (var i = 0; i < list.length; i++) {
    var arg = list[i]
    if (typeof arg === "string") args.push(arg)
    else if (arg && typeof arg === "object" && isList(arg.parts)) args.push(partsText(tr, arg.parts))
    else if (arg && typeof arg === "object") args.push(tr.date(Number(arg.date)))
  }
  return say(tr, part.key, args)
}

// What a note's clauses are joined with, as the checker joins them in its
// English fields: each clause is a whole sentence of its own.
var clauseJoin = "; "

// A note, a list of parts, in the language: its clauses joined.
function partsText(tr, parts) {
  var out = []
  if (isList(parts)) for (var i = 0; i < parts.length; i++) out.push(partText(tr, parts[i]))
  return out.join(clauseJoin)
}

// A catalog's text as an object, {} for anything else: what
// Commons.Translations makes of a file it cannot read.
function parseCatalog(text) {
  try {
    var parsed = JSON.parse(String(text || "{}"))
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {}
  } catch (e) {
    return {}
  }
}

// English's plural rule: the CLDR category of the count n.
function englishPlural(n) { return Math.abs(Math.trunc(Number(n) || 0)) === 1 ? "one" : "other" }

// A translator over catalogs, nearest first, by the rules
// Commons.Translations follows: layers is a list of {strings, plural},
// strings a parsed catalog and plural(n) its language's CLDR category for
// a count. A key no layer has is itself. The fallback Panel.qml uses on a
// shell without Commons.Translations (Omarchy before 4.5.0): en.json alone,
// by englishPlural, numbers as JavaScript writes them; date is the
// panel's. tests/model.test.mjs builds its translators with it too.
function catalogTranslator(layers, date) {
  function value(layer, key) {
    var v = layer.strings ? layer.strings[key] : undefined
    return typeof v === "string" || (v && typeof v === "object") ? v : undefined
  }
  return {
    t: function(key) {
      for (var i = 0; i < layers.length; i++) {
        var v = value(layers[i], key)
        if (v === undefined) continue
        if (v && typeof v === "object") v = v.other
        return typeof v === "string" && v.length > 0 ? v : key
      }
      return key
    },
    tn: function(key, n) {
      for (var i = 0; i < layers.length; i++) {
        var v = value(layers[i], key)
        if (v && typeof v === "object") {
          var form = v[layers[i].plural(n)]
          v = typeof form === "string" && form.length > 0 ? form : v.other
        }
        if (typeof v === "string" && v.length > 0) return v
      }
      return key
    },
    num: function(n) { return String(n) },
    date: date
  }
}

// --- settings ----------------------------------------------------------------

function isList(value) {
  return !!value && typeof value === "object" && typeof value.length === "number"
}

function setting(settings, name, fallback) {
  var value = settings ? settings[name] : undefined
  return value === undefined || value === null ? fallback : value
}

// `omarchy bar set <id> notify false` without --json stores the string
// "false", so "true" and "false" in any case count as the booleans, as
// load_quiet in lib/omabump/settings.py reads them. Anything else is the fallback.
function boolSetting(settings, name, fallback) {
  var value = setting(settings, name, fallback)
  if (typeof value === "string") value = value.trim().toLowerCase()
  if (value === true || value === "true") return true
  if (value === false || value === "false") return false
  return fallback
}

// Frontend setting defaults and interval bounds (kept in sync with
// manifest.json and Python's checker by tests/py/test_audit_fixes.py).
var defaults = {
  refreshIntervalSec: 3600,
  refreshIntervalMin: 300,
  refreshIntervalMax: 86400,
  showCli: true,
  barIconOnlyWithUpdates: false,
  notify: true,
  buildAhead: false
}

// Show CLI tools (default on) and Build now (default off).
function showCli(settings) { return boolSetting(settings, "showCli", defaults.showCli) }
function buildAhead(settings) { return boolSetting(settings, "buildAhead", defaults.buildAhead) }

// Between five minutes and a day, whatever shell.json holds: a check asks
// every feed, and nothing they say changes faster than that.
function refreshIntervalSec(settings) {
  var d = defaults.refreshIntervalSec
  return Math.min(defaults.refreshIntervalMax, Math.max(defaults.refreshIntervalMin, Number(setting(settings, "refreshIntervalSec", d)) || d))
}

// --- mute and skip settings ----------------------------------------------------

// load_quiet reads only the first quietMax strings of each setting, and
// drops the ones it refuses after that cut, not before. The bar may hand
// the skips over in another key order than shell.json has, so only past
// the cap could the two keep different ones.
var quietMax = 200

// Rows the user muted (pkg ids): no badge, no count, no notification. Only
// listed rows are looked up in it, and every row's id is one load_quiet
// accepts, so the strings need no check of their own.
function mutedApps(settings) {
  var list = setting(settings, "mutedApps", [])
  var out = []
  if (!isList(list)) return out
  for (var i = 0, n = 0; i < list.length && n < quietMax; i++) {
    if (typeof list[i] !== "string") continue
    n++
    if (out.indexOf(list[i]) === -1) out.push(list[i])
  }
  return out
}

// {pkg: version} the user skipped, whatever the version: which versions a
// skip may hold is the checker's (skip_version_ok, by which load_quiet
// ignores the rest). A skip quiets a row only while the checker applied
// the row's skip (its skipped: until the next check reads a skip changed
// by hand, as for any other version) or while it is the row's newest
// version and one a skip may hold (its skippable): K stores no other
// (isSkipped).
function skippedVersions(settings) {
  var map = setting(settings, "skippedVersions", {})
  var out = {}
  if (!map || typeof map !== "object" || isList(map)) return out
  var n = 0
  for (var pkg in map) {
    if (typeof map[pkg] !== "string") continue
    if (n++ >= quietMax) break
    out[pkg] = map[pkg]
  }
  return out
}

// --- mute and skip -------------------------------------------------------------

// The row the last check listed for pkg, or null.
function appFor(apps, pkg) {
  for (var i = 0; i < apps.length; i++) if (apps[i].pkg === pkg) return apps[i]
  return null
}

function isMuted(muted, app) { return !!app && muted.indexOf(String(app.pkg)) !== -1 }

// The version skipped for this row, if any.
function skippedVersion(skipped, app) {
  return app && Object.prototype.hasOwnProperty.call(skipped, app.pkg) ? skipped[app.pkg] : ""
}

// A row whose newer version the user skipped. The checker decides
// whether the skip it read applies (row_skipped in lib/omabump/rules.py,
// by vercmp or by string) and writes the answer as the row's skipped; the
// panel compares no versions. Until a check has read a new skip, the
// row's skip target (app.skip, else app.latest) being the skipped one
// stands in for that answer: K stores exactly that (of a version a skip
// may hold: skippable), so a skip shows at once. A newer release comes
// with skipped false and another target version, and an install of the
// skipped one with no newer version, so either ends the skip. There is a
// skip only while the settings as they are now hold one, so an unskip
// shows at once too.
function skipTarget(app) { return app ? String(app.skip || app.latest || "") : "" }

function isSkipped(skipped, app) {
  var version = skippedVersion(skipped, app)
  var target = skipTarget(app)
  return !!app && app.newer !== "" && version !== ""
    && (app.skipped === true || version === target && app.skippable === true)
}

// A row that signals nothing: muted, or at a skipped version.
function isQuiet(muted, skipped, app) { return isMuted(muted, app) || isSkipped(skipped, app) }

// Whether the settings keep the skip of version for pkg: until the last
// check or local refresh read that very skip and found it over (the row's
// skipOver), so a skip no run has read yet stays whatever its version, and
// so does one for a row the last check did not list (hidden by Show CLI
// tools, not installed now).
function skipKept(apps, pkg, version) {
  var app = appFor(apps, pkg)
  return !app || app.skipOver !== String(version)
}

// mutedApps after m on app: unmuted if it was muted, else muted.
function mutedToggled(muted, app) {
  var list = muted.filter(function(pkg) { return pkg !== app.pkg })
  if (!isMuted(muted, app)) list.push(app.pkg)
  return list
}

// skippedVersions after K on app, as { skips }; { note } when its newest
// version is not one a skip may hold (the row's skippable), the note as
// partText reads it; null with nothing to skip.
function skipToggled(skipped, app) {
  var skips = {}
  for (var pkg in skipped) if (pkg !== app.pkg) skips[pkg] = skipped[pkg]
  if (!isSkipped(skipped, app)) {
    var target = skipTarget(app)
    if (app.newer === "" || target === "") return null
    if (app.skippable !== true) return { note: { key: "row.skipRefused", args: [target] } }
    skips[app.pkg] = target
  }
  return { skips: skips }
}

// The settings line under the toggles. Only rows the last check listed: a
// mute or skip for a row hidden by Show CLI tools (or not installed now)
// is kept but not shown. Only skips the settings keep (skipKept): one that
// no longer applies is dropped on the next write, not listed as active
// until then.
function quietText(tr, apps, muted, skipped) {
  var names = []
  for (var i = 0; i < muted.length; i++) {
    var app = appFor(apps, muted[i])
    if (app !== null) names.push(String(app.label))
  }
  var skips = []
  for (var pkg in skipped) {
    var row = appFor(apps, pkg)
    if (row !== null && skipKept(apps, pkg, skipped[pkg])) skips.push(String(row.label) + " " + skipped[pkg])
  }
  var parts = []
  if (names.length > 0) parts.push(say(tr, "settings.muted", [names.join(", ")]))
  if (skips.length > 0) parts.push(say(tr, "settings.skipped", [skips.join(", ")]))
  return parts.join(" · ")
}

// What Clear leaves: it clears what the quiet line lists, nothing more, so
// a mute or skip for a row the line leaves out (hidden by Show CLI tools,
// not installed now) stays.
function quietCleared(apps, muted, skipped) {
  var keepMuted = muted.filter(function(pkg) { return appFor(apps, pkg) === null })
  var keepSkips = {}
  for (var pkg in skipped) if (appFor(apps, pkg) === null) keepSkips[pkg] = skipped[pkg]
  return { mutedApps: keepMuted, skippedVersions: keepSkips }
}

// The widget's whole shell.json entry after changes: shell.json
// hot-reloads and the bar injects the new settings, so the controls bind
// to settings and a change writes the merged entry. Every write also drops
// the skips that no longer apply: one goes once a run found it over (a
// newer release than the skipped one, or that version or a later one
// installed); one the last check cannot judge stays (skipKept).
function settingsEntry(id, settings, changes, apps, skipped) {
  var entry = { id: id }
  for (var existing in settings) if (existing !== "id") entry[existing] = settings[existing]
  for (var key in changes) entry[key] = changes[key]
  var from = changes.skippedVersions !== undefined ? changes.skippedVersions : skipped
  var skips = {}
  for (var pkg in from) if (skipKept(apps, pkg, from[pkg])) skips[pkg] = from[pkg]
  if (Object.keys(skips).length > 0 || entry.skippedVersions !== undefined) entry.skippedVersions = skips
  return entry
}

// --- counts --------------------------------------------------------------------

// The counts of the rows (apps), in one walk, by name, as the summaries
// read them (Main.qml's summary, heroMeta, tooltipText, barIconShown):
//   updateCount, aheadCount, waitingCount  rows by the newer version they
//     have (the row's newer): one Update installs, one only the vendor has
//     (Omarchy's repo does not have it yet, and there is no Update
//     meanwhile: the second level, in the theme's warning colour), or one
//     with no install path (an indicator-only app, a feed that failed with
//     a newer version known); quiet rows left out
//   quietCount       the newer versions quiet rows hold back
//   errorCount       failed rows. Mute takes a row out of every signal,
//     its failure too: that shows on its own row, and in mutedErrorCount
//     for the status text. A skip silences one version, not the row, so a
//     skipped row's failure still counts
//   uncheckedCount   rows whose newest version is unknown (a mise tool on
//     no backend Omabump queries, a self-updating app whose version is
//     unknown or a pre-release): no summary may call them current, muted
//     or not (mute silences an update, it does not make an unknown state
//     known)
//   staleCount       rows showing the version from an earlier run because
//     this one failed; muted ones count in mutedErrorCount (a stale row
//     has its error)
// fields, the rest of the summary, come first in the answer.
function summary(fields, apps, muted, skipped) {
  var s = { updateCount: 0, aheadCount: 0, waitingCount: 0, quietCount: 0, errorCount: 0, mutedErrorCount: 0,
    uncheckedCount: 0, staleCount: 0 }
  for (var key in fields) s[key] = fields[key]
  for (var i = 0; i < apps.length; i++) {
    var app = apps[i], mutedRow = isMuted(muted, app)
    if (app.newer !== "") {
      if (mutedRow || isSkipped(skipped, app)) s.quietCount++
      else if (app.newer === "update") s.updateCount++
      else if (app.newer === "ahead") s.aheadCount++
      else if (app.newer === "waiting") s.waitingCount++
    }
    if (app.error !== "") {
      if (mutedRow) s.mutedErrorCount++
      else s.errorCount++
    }
    if (app.unchecked === true) s.uncheckedCount++
    if (app.stale === true && !mutedRow) s.staleCount++
  }
  return s
}

// Whether the bar shows its icon (Panel.qml's visible), s being Main.qml's
// summary. Like the system update icon, it can stay out of the bar until
// there is something to install (onlyWithUpdates). A failed check shows it
// too, or a broken check would be invisible (a muted row's failure
// does not, as mute promises). A release only the vendor has shows it too.
// While the panel is open (IPC open/toggle) it shows, so the panel has an
// anchor.
function barIconShown(s, onlyWithUpdates, panelOpen) {
  return !onlyWithUpdates || s.updateCount > 0 || s.aheadCount > 0 || s.checkFailed || s.errorCount > 0 || !!panelOpen
}

// The bar icon's colour, by level: "urgent" while an update exists,
// "warning" while only releases the repo does not have yet do, else "" (the
// bar's foreground). Panel.qml maps the level to the theme's colours.
function barIconLevel(s) {
  if (s.updateCount > 0) return "urgent"
  return s.aheadCount > 0 ? "warning" : ""
}

// --- status.json -----------------------------------------------------------------

// The status.json schema this panel reads (STATUS_SCHEMA in
// lib/omabump/state.py). A file of an older one, from a checker before
// the rows' views, is no check to this panel: Scheduler.js starts one, which
// writes the file anew.
var schemaVersion = 2

// Each field of a row's view (VIEW_TYPES in lib/omabump/view.py, which
// tests/qml.sh holds this to), and its value when the view lacks it or
// holds a value of another kind (kind): a damaged or hand-made file shows
// a row with nothing to say, never an update or a failure it does not
// have. A view an older checker wrote (0.6.0's, within schema 2) lacks
// the fields added since, until the next write: its newest version reads
// plain, and K stores it, for the checker to judge; without offered (up to
// 0.8.0), the row shows its newest (offeredVersion).
var emptyView = {
  label: "", section: "desktop", listed: false, icon: "", iconLight: "", installed: "", latest: "", newer: "",
  checking: false, stale: false, unchecked: false, error: "", skipped: false, skipOver: "", line: [], actions: [],
  tips: {}, notes: "", rollback: "", card: { versions: [], lines: [] }, latestTone: "plain", skippable: true,
  offered: "", skip: ""
}
// The fields that may hold a part where a string may be (VIEW_TYPES'
// "text"), which the panel words by partText (installedText).
var textFields = ["installed"]
// A value's kind: "list", "part" (an object with a key), "object", "null"
// or its type.
function kind(x) {
  if (x === null) return "null"
  if (Array.isArray(x)) return "list"
  if (typeof x === "object") return typeof x.key === "string" ? "part" : "object"
  return typeof x
}
function viewOf(v) {
  var out = {}
  for (var key in emptyView) {
    var want = kind(emptyView[key]), got = kind(v[key])
    var ok = got === want || got === "part" && textFields.indexOf(key) !== -1
    out[key] = ok ? v[key] : JSON.parse(JSON.stringify(emptyView[key]))
  }
  return out
}

// status.json as the widget reads it, or null while it is empty. A file
// of another schemaVersion reads as no check (current false), from an
// older checker (older) or a newer one. The rows
// are their views, each with its pkg; a check that ran before Show CLI
// tools was turned off still lists the CLI rows and mise's failure, which
// the panel leaves out. Throws on text that is not JSON.
function parseStatus(text, showCli) {
  if (String(text || "").trim() === "") return null
  var parsed = JSON.parse(String(text))
  var file = parsed && typeof parsed === "object" ? parsed : {}
  var version = typeof file.schemaVersion === "number" ? file.schemaVersion : 0
  if (version !== schemaVersion)
    return { current: false, older: version < schemaVersion, apps: [], hiddenCliCount: 0, failures: [], checkedAt: "",
      checking: false, startedMs: 0, inventoryMs: 0, pkgsFollowing: false, pkgsNoteParts: [], runError: "" }
  var apps = []
  var hiddenCliCount = 0
  var rows = Array.isArray(file.apps) ? file.apps : []
  for (var i = 0; i < rows.length; i++) {
    var row = rows[i]
    if (!row || typeof row !== "object" || typeof row.pkg !== "string" || !row.view || typeof row.view !== "object") continue
    var app = viewOf(row.view)
    app.pkg = row.pkg
    if (showCli || app.section !== "cli") apps.push(app)
    else if (app.listed === true) hiddenCliCount++
  }
  var failures = []
  var listed = Array.isArray(file.failures) ? file.failures : []
  for (var j = 0; j < listed.length; j++) {
    var f = listed[j]
    if (f && typeof f === "object" && typeof f.text === "string" && (showCli || f.cli !== true)) failures.push(f)
  }
  var started = file.startedAt ? new Date(file.startedAt).getTime() : NaN
  // When the installed versions were last read, by a check or a local
  // refresh.
  var inventory = file.inventoryAt ? new Date(file.inventoryAt).getTime() : NaN
  var pkgs = file.omarchyPkgs && typeof file.omarchyPkgs === "object" ? file.omarchyPkgs : {}
  return {
    current: true,
    apps: apps,
    hiddenCliCount: hiddenCliCount,
    failures: failures,
    checkedAt: file.checkedAt ? String(file.checkedAt) : "",
    checking: file.checking === true,
    startedMs: isFinite(started) ? started : 0,
    inventoryMs: isFinite(inventory) ? inventory : 0,
    // The user opted out of the pinned omarchy-pkgs commit (pins.json).
    pkgsFollowing: pkgs.following === true,
    pkgsNoteParts: isList(pkgs.noteParts) ? pkgs.noteParts : [],
    runError: String(file.runError || "")
  }
}

// --- this shell's checks ------------------------------------------------------------

// checkError for a run that took the lock, or for "notRun": "" once a check
// of this shell's ran. A run that left keeps the error it had.
// outcome is Scheduler.checkOutcome's answer for this shell's last check
// that set it, "" for none (Scheduler.js keeps the outcome and the exit,
// and Main.qml words them here, so a change of language words them again).
function checkErrorText(tr, outcome, exitCode, lockWaitSec) {
  if (outcome === "" || outcome === "ok") return ""
  if (outcome === "notRun") return sayCount(tr, "error.notRun", Math.round(lockWaitSec / 60))
  if (exitCode === -1) return say(tr, "error.checkNoStart")
  return say(tr, "error.checkFailed", [String(exitCode)])
}

// Whether a failure of the check (parseStatus's failures, as the checker
// writes them: failures in lib/omabump/state.py) counts: it does
// unless it names rows and every one of them is muted or not listed. The
// rule the checker retries a failed check by (check_failed in
// lib/omabump/state.py).
function failureCounts(failure, apps, muted) {
  var rows = isList(failure.rows) ? failure.rows : []
  if (rows.length === 0) return true
  for (var i = 0; i < rows.length; i++) {
    var app = appFor(apps, rows[i])
    if (app && !isMuted(muted, app)) return true
  }
  return false
}

// Why no summary may read as up to date, or "": this shell's own check
// failed (checkError), else the first failure of the check that counts
// (the run itself; omarchy-pkgs, which a check fetches only for a row the
// vendor is ahead on; mise's inventory). A failure only muted rows share
// signals nothing, like their own failures.
function failureText(checkError, failures, apps, muted) {
  if (checkError !== "") return checkError
  for (var i = 0; i < failures.length; i++)
    if (failureCounts(failures[i], apps, muted)) return String(failures[i].text)
  return ""
}

// --- rows ------------------------------------------------------------------------

// A row (app) is its view as the checker wrote it, with its pkg: the
// fields of emptyView (docs/internals.md, status.json).

// Whether the row offers action: "update", "build" or "switch".
function offers(app, action) {
  if (!app || !isList(app.actions)) return false
  for (var i = 0; i < app.actions.length; i++) if (app.actions[i] === action) return true
  return false
}

function updatable(app) { return offers(app, "update") }
function switchable(app) { return offers(app, "switch") }
function rollbackable(app) { return !!app && String(app.rollback || "") !== "" }

// Non-quiet, non-plugin rows that Update can install now (Update all).
// Excludes muted/skipped rows, Build now (ahead-only), and Omabump's own row.
function batchUpdatable(apps, muted, skipped) {
  var out = []
  if (!isList(apps)) return out
  for (var i = 0; i < apps.length; i++) {
    var app = apps[i]
    if (!app || app.section === "plugin") continue
    if (updatable(app) && !isQuiet(muted, skipped, app)) out.push(app)
  }
  return out
}

// Whether the panel offers Update all for count rows (batchUpdatable's):
// for one row, its own Update does.
function updateAllShown(count) { return count >= 2 }

// What Enter does: "update" when the plugin can install the row, else
// nothing.
function primaryAction(app) {
  return updatable(app) ? "update" : ""
}

// What b, or the row's Build now button, does: "" on a row Build now
// cannot build; "build", in a terminal, while the buildAhead setting is on;
// with it off, "explain" first, which says in the row what Build now does
// and that it is off (buildOffNote), then, once explained (explainedPkg is
// the pkg of the row it was explained on), "enable", which turns the
// setting on: the next press builds.
function buildStep(app, buildAheadOn, explainedPkg) {
  if (!offers(app, "build")) return ""
  if (buildAheadOn) return "build"
  return explainedPkg === app.pkg ? "enable" : "explain"
}

// Minimum quiet pause after the Build now warning appears before a second press
// enables the setting (blocks accidental double-clicks and held-key auto-repeat).
var buildEnableDelayMs = 500

// Pure state transition for pressing Build now (b or button). Slides the
// explainedAt timestamp forward on ignored rapid presses so holding `b`
// cannot break through the warning.
function buildPress(app, buildAheadOn, explainedPkg, explainedAt, nowMs) {
  var step = buildStep(app, buildAheadOn, explainedPkg)
  if (step === "explain") {
    return { action: "explain", explainedPkg: app.pkg, explainedAt: nowMs }
  }
  if (step === "enable") {
    if (nowMs - explainedAt < buildEnableDelayMs) {
      return { action: "ignore", explainedPkg: explainedPkg, explainedAt: nowMs }
    }
    return { action: "enable", explainedPkg: "", explainedAt: 0 }
  }
  return { action: step, explainedPkg: explainedPkg, explainedAt: explainedAt }
}

// The row's note while Build now is off and was asked for, as partText
// reads it; null without a row. Short: the row has five narrow lines
// beside the button. The button's card says the rest (card).
function buildOffNote(app) {
  return app ? { key: "build.offNote", args: [] } : null
}

// The Build now button's text, by buildStep.
function buildButtonText(tr, step) { return say(tr, step === "enable" ? "build.buttonEnable" : "build.button") }

// The newer version the row shows after its arrow, in latestTone's colour:
// the one Update installs, though the vendor has a newer one (the row's
// latest) that only Build now makes.
function offeredVersion(app) { return app ? String(app.offered || app.latest) : "" }

// How the version after the row's arrow reads: "dim" on a quiet row, else the
// checker's colour for it (the row's latestTone): "urgent" for an update
// Update installs, "warning" for a release only the vendor has, else
// "plain". RowVersions.qml and RowCard.qml map it to the theme's colours.
function latestTone(app, quiet) {
  if (quiet) return "dim"
  return app ? String(app.latestTone) : "plain"
}

// The link to the release notes of the row's newer version (n, or the
// row's button), or "". The checker writes only a link notes_url_ok takes
// (docs/internals.md, Release notes); whatever a file says, the panel
// hands the browser nothing but an https link.
function notesUrl(app) { return app && String(app.notes).indexOf("https://") === 0 ? app.notes : "" }

// The row's note when the browser could not be asked to open the link
// (Qt.openUrlExternally failed), as partText reads it.
function notesFailedNote(app) { return app ? { key: "row.notesFailed", args: [] } : null }

// A fresh list puts the cursor on the first row with something to do (else
// the first row), so Enter acts without an arrow key first.
function firstActionIndex(rows, muted, skipped) {
  for (var i = 0; i < rows.length; i++) {
    var actions = rows[i].actions
    if (isList(actions) && actions.length > 0 && !isQuiet(muted, skipped, rows[i])) return i
  }
  return 0
}

// The cursor's row once the list changes (a check or a local refresh wrote
// it, say the one the panel starts on open): the app pkg while it is listed
// and the cursor was moved there by hand (moved), else the first row with
// something to do, as on a fresh list. So Enter never lands on another app
// than the one highlighted, nor on a row that lost its action meanwhile.
function cursorIndex(rows, pkg, moved, muted, skipped) {
  if (moved)
    for (var i = 0; i < rows.length; i++)
      if (rows[i].pkg === pkg) return i
  return firstActionIndex(rows, muted, skipped)
}

// The installed version as the row shows it.
function installedText(tr, app) { return app ? partText(tr, app.installed) : "" }

// The second line of a row: exceptions only. A row being checked says so;
// actionNote is why the last Skip did nothing (skipToggled's note), or
// what Build now does while it is off (buildOffNote), or that the browser
// could not be opened; else the checker's line.
function extraLine(tr, app, actionNote) {
  if (!app) return ""
  if (app.checking === true) return say(tr, "common.checking")
  if (actionNote) return partText(tr, actionNote)
  return partsText(tr, app.line)
}

// --- the row's card ------------------------------------------------------------

// What the items of a list on one line are joined with ("2 updates, check
// failed"; "last known, skipped"): each item is whole on its own.
var listJoin = ", "

// What the card beside the panel shows (RowCard.qml) for a row under the
// pointer (button ""), or for one of its buttons (button "update",
// "build", "switch", "notes", "skip" or "mute"), as
//   { title, tag, versions: [{ label, value, tone, tag }], lines: [{ key, text }] }
// title: the row's name ("" on a button's card); tag: "muted" beside it;
// versions: a small table of the versions known, each in a tone (the
// colours latestTone names); lines: plain sentences, a key first on one
// that names what the key does (the footer's keys: never in a catalog).
// null without a row, and for a button with nothing to say.
//
// The row's card is the checker's (the row's card), in the language, with
// what the settings change: a muted row's tag, the tones of a quiet row
// (its update and vendor release dim), and on the newest version's line
// that it is from an earlier check (stale) or skipped.
//
// A button's card is one short line, its key first. Update, Switch and
// the release notes say what the checker wrote for them (the row's tips);
// Build now by its step (buildStep's answer, step), Skip and Mute by the
// settings.
function card(tr, app, button, muted, skipped, step) {
  if (!app) return null
  function one(key, text) { return { title: "", tag: "", versions: [], lines: [{ key: key, text: text }] } }
  function tip(key, name) {
    var tips = app.tips && typeof app.tips === "object" ? app.tips : {}
    return tips[name] ? one(key, partText(tr, tips[name])) : null
  }
  if (button === "update") return tip("Enter", "update")
  if (button === "switch") return tip("w", "switch")
  if (button === "notes") return notesUrl(app) !== "" ? tip("n", "notes") : null
  if (button === "rollback") return rollbackable(app) ? tip("u", "rollback") : null
  if (button === "build") {
    if (step === "") return null
    if (step === "enable") return one("b", say(tr, "build.tooltipEnable", [app.latest]))
    if (step === "explain") return one("b", say(tr, "build.tooltipExplain"))
    return one("b", say(tr, "build.tooltip", [app.latest]))
  }
  if (button === "skip")
    return one("K", isSkipped(skipped, app) ? say(tr, "row.unskipTip", [skippedVersion(skipped, app)])
      : say(tr, "row.skipTip", [skipTarget(app)]))
  if (button === "mute") return one("m", say(tr, isMuted(muted, app) ? "row.unmuteTip" : "row.muteTip"))
  var quiet = isQuiet(muted, skipped, app)
  var tags = []
  if (app.stale === true) tags.push(say(tr, "tip.tagLastKnown"))
  if (isSkipped(skipped, app)) tags.push(say(tr, "row.skipped"))
  var made = app.card && typeof app.card === "object" ? app.card : {}
  var versions = [], lines = []
  var vs = isList(made.versions) ? made.versions : []
  for (var i = 0; i < vs.length; i++) {
    var tone = vs[i].tone === "latest" ? latestTone(app, quiet)
      : quiet && (vs[i].tone === "urgent" || vs[i].tone === "warning") ? "dim" : String(vs[i].tone)
    versions.push({ label: say(tr, vs[i].label), value: partText(tr, vs[i].value), tone: tone,
      tag: vs[i].newest === true ? tags.join(listJoin) : "" })
  }
  var ls = isList(made.lines) ? made.lines : []
  for (var j = 0; j < ls.length; j++) lines.push({ key: String(ls[j].key), text: partsText(tr, ls[j].text) })
  return { title: String(app.label), tag: isMuted(muted, app) ? say(tr, "tip.tagMuted") : "", versions: versions,
    lines: lines }
}

// Where the card goes (RowCard.qml), in the window's pixels (the
// panel's window covers the screen): beside the panel's card on the side
// of the screen with more room, its top level with the row's, never over
// the panel; as wide as its text wants (natural) up to maxWidth, narrower
// when that side has less room but at least minWidth. Neither side with
// that much: below the row, inside the panel's content. g holds
// screenWidth, margin (kept clear at the screen's edge), gap (between the
// card and the panel), cardLeft and cardRight (the panel's outer edges),
// contentLeft and contentRight (its content's), rowTop and rowBottom.
// Answers { side: "left", "right" or "below", x, y, width }.
function cardPlace(g) {
  var want = Math.min(g.natural, g.maxWidth)
  var left = g.cardLeft - g.gap - g.margin
  var right = g.screenWidth - g.margin - g.gap - g.cardRight
  var side = left >= right ? "left" : "right"
  var room = Math.max(left, right)
  if (room >= Math.min(want, g.minWidth)) {
    var width = Math.min(want, room)
    return { side: side, x: side === "left" ? g.cardLeft - g.gap - width : g.cardRight + g.gap, y: g.rowTop, width: width }
  }
  return { side: "below", x: g.contentLeft, y: g.rowBottom + g.gap, width: Math.min(want, g.contentRight - g.contentLeft) }
}

// The row's mark, relative to the plugin, or "". White marks ship a dark
// twin for light themes, the same convention the first-party agents panel
// uses. Only relative paths inside this plugin load: an absolute path, a
// URL or a ".." component shows the fallback.
function iconPath(app, lightSurface) {
  if (!app) return ""
  var path = String(app.icon || "")
  var light = String(app.iconLight || "")
  if (light !== "" && lightSurface) path = light
  var ok = path !== "" && path.charAt(0) !== "/" && path.indexOf(":") === -1
    && path.indexOf("\\") === -1 && path.split("/").indexOf("..") === -1
  return ok ? path : ""
}

// Relative luminance of a color's r, g and b (0 to 1).
function luminance(c) {
  function channel(v) { return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4) }
  return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b)
}

// WCAG 2.1 contrast ratio between two {r, g, b} colors (1 to 21).
function contrastRatio(a, b) {
  var la = luminance(a), lb = luminance(b)
  var hi = Math.max(la, lb), lo = Math.min(la, lb)
  return (hi + 0.05) / (lo + 0.05)
}

function mixRgb(a, b, t) {
  return { r: a.r + (b.r - a.r) * t, g: a.g + (b.g - a.g) * t, b: a.b + (b.b - a.b) * t }
}

// Adjusts color fg toward the higher-contrast extreme (black or white,
// whichever gives more contrast against bg) until contrastRatio(result, bg) >= minRatio.
// Keeps fg unchanged when it already passes.
function ensureContrast(fg, bg, minRatio) {
  var base = { r: fg.r, g: fg.g, b: fg.b }
  if (contrastRatio(base, bg) >= minRatio) return base
  var black = { r: 0, g: 0, b: 0 }, white = { r: 1, g: 1, b: 1 }
  var target = contrastRatio(black, bg) >= contrastRatio(white, bg) ? black : white
  if (contrastRatio(target, bg) < minRatio) return target
  var lo = 0, hi = 1
  for (var i = 0; i < 16; i++) {
    var mid = (lo + hi) / 2
    if (contrastRatio(mixRgb(base, target, mid), bg) >= minRatio) hi = mid
    else lo = mid
  }
  return mixRgb(base, target, hi)
}

// Muted/secondary text color blended from bg toward fg at 0.6, then raised
// toward fg until it meets minRatio against bg (capped at fg's own contrast
// so secondary text never becomes brighter than primary text on custom themes).
function dimColor(fg, bg, minRatio) {
  var start = mixRgb(bg, fg, 0.6)
  var fgRatio = contrastRatio(fg, bg)
  var target = Math.min(minRatio, fgRatio)
  if (contrastRatio(start, bg) >= target) return start
  if (fgRatio >= target) {
    var lo = 0.6, hi = 1
    for (var i = 0; i < 16; i++) {
      var mid = (lo + hi) / 2
      if (contrastRatio(mixRgb(bg, fg, mid), bg) >= target) hi = mid
      else lo = mid
    }
    return mixRgb(bg, fg, hi)
  }
  return { r: fg.r, g: fg.g, b: fg.b }
}

// --- the panel's layout ------------------------------------------------------------

// The panel's rows by section (AppList.qml's three Repeaters): desktop apps,
// then the CLI tools, then Omabump's own row, each the rows the checker
// lists (a row's listed: Omabump's own row hides while it is current).
// rows is all of them in that order, the one the keyboard cursor walks
// across sections, and offsets says where each section starts in it. Only
// the rows apps holds: parseStatus already left out the CLI rows while
// Show CLI tools is off.
function panelLayout(apps) {
  var desktop = [], cli = [], plugin = []
  for (var i = 0; i < apps.length; i++) {
    var app = apps[i]
    if (app.listed !== true) continue
    if (app.section === "cli") cli.push(app)
    else if (app.section === "plugin") plugin.push(app)
    else desktop.push(app)
  }
  return {
    desktop: desktop, cli: cli, plugin: plugin,
    rows: desktop.concat(cli).concat(plugin),
    offsets: { desktop: 0, cli: desktop.length, plugin: desktop.length + cli.length }
  }
}

// Where the cursor's row (index into layout.rows) sits: its section, its
// index there, and whether it is that section's first row, whose header
// comes into view with it. An index past the end lands past the end of the
// last section.
function rowPlace(layout, index) {
  var section = index < layout.offsets.cli ? "desktop" : index < layout.offsets.plugin ? "cli" : "plugin"
  var local = index - layout.offsets[section]
  return { section: section, index: local, first: local === 0 && layout[section].length > 0 }
}

// The settings view's rows: the check interval dropdown, then the toggles
// (toggleCount of them, from toggleOffset), then the quiet line with its
// Clear button, shown only while it lists something (quietShown). lastRow
// is the last row the cursor may reach.
function settingsLayout(toggleCount, quietShown) {
  return {
    intervalRow: 0,
    toggleOffset: 1,
    quietRow: toggleCount + 1,
    lastRow: toggleCount + (quietShown ? 1 : 0)
  }
}

// --- panel text ------------------------------------------------------------------

function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)) }

// Count of user-facing rows (desktop + CLI), excluding the hidden plugin row
// so bar.noneInstalled triggers accurately when no apps/CLIs are installed.
function installedAppCount(apps) {
  var n = 0
  for (var i = 0; i < apps.length; i++) if (apps[i].section !== "plugin") n++
  return n
}

// Qt modifiers the key catcher passes.
var shiftModifier = 0x02000000
var altModifier = 0x08000000
var metaModifier = 0x10000000

// Map Russian/Ukrainian JCUKEN letters to their physical QWERTY Latin keys so
// single-letter shortcuts keep working when a ru/uk XKB layout is active.
var nonLatinKeys = {
  "о": "j", "О": "J",
  "л": "k", "Л": "K",
  "к": "r", "К": "R",
  "ы": "s", "Ы": "S", "і": "s", "І": "S",
  "ь": "m", "Ь": "M",
  "и": "b", "И": "B",
  "ц": "w", "Ц": "W",
  "т": "n", "Т": "N",
  "ф": "a", "Ф": "A",
  "г": "u", "Г": "U"
}

// What a key the panel's catcher hands over as text does (Panel.qml's
// onTextKey), or "". k moves the cursor up (PanelKeyCatcher intercepts Latin
// j/k before textKey), so skip is Shift+K, a settings write. With CapsLock on,
// j and k arrive as J and K without Shift and move the cursor; non-Latin ru/uk
// letters map to their physical QWERTY keys (including CapsLock+Shift+л -> "k"
// with Shift to skip). Alt/Meta chords are ignored.
function keyAction(text, modifiers, settingsOpen, cursorActive) {
  var mods = modifiers === undefined || modifiers === null ? 0 : modifiers
  if ((mods & (altModifier | metaModifier)) !== 0) return ""
  var shifted = modifiers === undefined || modifiers === null || (mods & shiftModifier) !== 0
  var ch = Object.prototype.hasOwnProperty.call(nonLatinKeys, text) ? nonLatinKeys[text] : text
  if (ch === "j" && !shifted) return "down"
  if (ch === "k" && !shifted) return "up"
  if ((ch === "J" || ch === "K") && !shifted) return ch === "J" ? "down" : "up"
  if (ch === "s" || ch === "S") return "settings"
  if (ch === "\b") return settingsOpen ? "back" : ""
  if (settingsOpen) return ""
  if (ch === "r" || ch === "R") return "refresh"
  if (ch === "a" || ch === "A") return "updateAll"
  if (!cursorActive) return ""
  if (ch === "w" || ch === "W") return "switch"
  if (ch === "b" || ch === "B") return "build"
  if (ch === "m" || ch === "M") return "mute"
  if (ch === "n" || ch === "N") return "notes"
  if (ch === "u" || ch === "U") return "rollback"
  return (ch === "K" || (ch === "k" && shifted)) ? "skip" : ""
}

// What the footer's key hints are joined with: each is whole on its own.
var hintJoin = " · "

// The most keys the footer's two lines hold in every language
// (tests/layout draws them): a row with one more leaves out Esc, which
// closes every panel.
var hintMax = 6

// The footer's hint as it wraps: between two keys, never inside one's.
function hintWrapped(hint) {
  return hint.split(hintJoin).map(function(one) { return one.replace(/ /g, "\u00a0") }).join("\u00a0· ")
}

// The footer's keys for the cursor's row. buildStepNow is buildStep's
// answer for it: b is listed only on a row that offers Build now. a is
// listed while the header has its Update all button (updateAllCount, the
// rows it updates), u on a row with a version to roll back to. Not n: the
// footer has no room for it on a row with every other key, and the row's
// card, which follows the cursor, names it.
function hintText(tr, settingsOpen, app, rowCount, muted, skipped, buildStepNow, updateAllCount) {
  if (settingsOpen) return say(tr, "hint.settings")
  var quiet = []
  if (app && app.newer !== "") quiet.push(say(tr, isSkipped(skipped, app) ? "hint.unskip" : "hint.skip"))
  if (app) quiet.push(say(tr, isMuted(muted, app) ? "hint.unmute" : "hint.mute"))
  var build = !buildStepNow ? [] : [say(tr, buildStepNow === "enable" ? "hint.buildEnable" : "hint.build")]
  var all = updateAllShown(updateAllCount) ? [say(tr, "hint.updateAll")] : []
  var back = rollbackable(app) ? [say(tr, "hint.rollback")] : []
  var first = updatable(app) ? [say(tr, "hint.update")] : switchable(app) ? [say(tr, "hint.switch")] : []
  if (first.length + build.length > 0)
    return first.concat(build, all, back, quiet, [say(tr, "hint.close")]).slice(0, hintMax).join(hintJoin)
  return (rowCount > 0 ? [say(tr, "hint.select")] : [])
    .concat(all, back, [say(tr, "hint.refresh"), say(tr, "hint.openSettings")], quiet).join(hintJoin)
}

function checkedText(tr, checking, checkedAt, nowMs) {
  if (checking) return say(tr, "checked.checking")
  if (checkedAt === "") return say(tr, "checked.never")
  var ms = new Date(checkedAt).getTime()
  if (!isFinite(ms)) return ""
  var minutes = Math.floor(Math.max(0, nowMs - ms) / 60000)
  if (minutes < 1) return say(tr, "checked.justNow")
  if (minutes < 60) return sayCount(tr, "checked.minutes", minutes)
  var hours = Math.floor(minutes / 60)
  if (hours < 24) return sayCount(tr, "checked.hours", hours)
  return sayCount(tr, "checked.days", Math.floor(hours / 24))
}

// The check interval's choices, each labelled in hours, minutes or
// seconds. A value set by hand that is not one of the choices stays
// selectable.
function intervalOptions(tr, choices, current) {
  function label(sec) {
    if (sec % 3600 === 0) return say(tr, "unit.hours", [tr.num(sec / 3600)])
    if (sec % 60 === 0) return say(tr, "unit.minutes", [tr.num(sec / 60)])
    return say(tr, "unit.seconds", [tr.num(sec)])
  }
  var list = choices.slice()
  if (list.indexOf(current) === -1) {
    list.push(current)
    list.sort(function(a, b) { return a - b })
  }
  return list.map(function(sec) { return { value: String(sec), label: label(sec) } })
}

// The summaries below read s, the checker's state (Main.qml's summary):
// checking, checkFailed, checkedAt, appCount, the counts (summary) by name
// and pkgsFollowing.

// "1 ahead of the repo": the releases only the vendor has (aheadCount).
function aheadText(tr, s) { return s.aheadCount > 0 ? sayCount(tr, "count.ahead", s.aheadCount) : "" }

// What the header's two counts are joined with ("2 updates · 1 ahead of
// the repo"); a summary list's items are joined by listJoin.
var headerJoin = " · "

// What quiet rows hold back, in one wording for the header, the tooltip
// and IPC status: "+N muted/skipped" for their updates. The tooltip and
// IPC status (withFailures) also say when a muted row's check failed; the
// header and the bar leave that out, as they leave out its update. ""
// when there is nothing to say; withQuiet puts it beside the summary.
function quietNote(tr, s, withFailures) {
  var parts = []
  if (s.quietCount > 0) parts.push(sayCount(tr, "quiet.count", s.quietCount))
  var failed = withFailures ? s.mutedErrorCount : 0
  if (failed > 0) parts.push(sayCount(tr, "quiet.mutedFailed", failed))
  return parts.join(listJoin)
}

// A summary with what quiet rows hold back beside it.
function withQuiet(tr, text, quiet) { return quiet !== "" ? say(tr, "summary.withQuiet", [text, quiet]) : text }

// The hero says one thing, then what quiet rows hold back: Settings,
// Checking…, or its one state. checked is checkedText's answer.
//
// The state, as { kind, text }: kind "" (nothing to say), "notChecked" or
// "state". All current, N updates, check failed, or last known (rows from
// an earlier run because this one failed for them). "N updates" counts
// what the bar icon counts, the rows with an Update (updateCount); newer
// releases Omabump does not install (waitingCount) are named apart, and
// only when there is no update to say first.
function heroMeta(tr, s, settingsOpen, checked) {
  if (settingsOpen) return say(tr, "hero.settings")
  if (s.checking) return say(tr, "common.checking")
  var state = heroState(tr, s, checked)
  return state.kind === "state" ? withQuiet(tr, state.text, quietNote(tr, s, false)) : state.text
}
function heroState(tr, s, checked) {
  function state(text) { return { kind: "state", text: text } }
  if (s.checkFailed) return state(say(tr, "hero.checkFailed"))
  var ahead = aheadText(tr, s)
  if (s.updateCount > 0) {
    var updates = sayCount(tr, "count.updates", s.updateCount)
    return state(ahead !== "" ? updates + headerJoin + ahead : updates)
  }
  if (ahead !== "") return state(ahead)
  if (s.waitingCount > 0) return state(sayCount(tr, "hero.waiting", s.waitingCount))
  if (s.staleCount > 0) return state(say(tr, "hero.lastKnown", [checked]))
  if (s.errorCount > 0) return state(say(tr, "hero.checkFailed"))
  if (s.checkedAt === "") return { kind: "notChecked", text: say(tr, "hero.notChecked") }
  if (s.uncheckedCount > 0) return state(sayCount(tr, "summary.allCheckedCurrent", s.uncheckedCount))
  return s.appCount > 0 ? state(say(tr, "summary.allCurrent")) : { kind: "", text: "" }
}

// What the panel says in place of its app rows while there are none, as
// { title, hint } (hint "" for none): that none is installed only once a
// check has said so. Before the first one ended, or once the last one
// failed, nothing is known to be missing. hiddenCliCount: the CLI tools
// Show CLI tools hides.
function emptyText(tr, s, hiddenCliCount) {
  function text(title, hint) { return { title: say(tr, title), hint: hint !== "" ? say(tr, hint) : "" } }
  if (s.checking) return text("panel.checkingEmpty", "")
  if (hiddenCliCount > 0) return text("panel.cliHidden", "panel.cliHiddenHint")
  if (s.checkFailed) return text("panel.emptyFailed", "panel.emptyFailedHint")
  if (s.checkedAt === "") return text("panel.emptyNotChecked", "panel.emptyNotCheckedHint")
  return text("panel.empty", "panel.emptyHint")
}

function followingText(tr, s) { return s.pkgsFollowing ? say(tr, "bar.following") : "" }

// The bar icon's tooltip, which the status IPC call answers too: the full
// count (every item, joined), else all current, all checked current, not
// checked yet or none installed; with what quiet rows hold back beside it,
// and the footer's line under it.
function tooltipText(tr, s) {
  var quiet = quietNote(tr, s, true)
  var parts = []
  if (s.updateCount > 0) parts.push(sayCount(tr, "count.updates", s.updateCount))
  if (s.aheadCount > 0) parts.push(aheadText(tr, s))
  if (s.waitingCount > 0) parts.push(sayCount(tr, "summary.waiting", s.waitingCount))
  if (s.checkFailed) parts.push(say(tr, "summary.checkFailed"))
  else if (s.errorCount > 0) parts.push(sayCount(tr, "summary.failedApps", s.errorCount))
  if (s.staleCount > 0) parts.push(sayCount(tr, "summary.staleApps", s.staleCount))
  if (parts.length > 0 && s.uncheckedCount > 0) parts.push(sayCount(tr, "summary.unchecked", s.uncheckedCount))
  var text = parts.length > 0 ? say(tr, "bar.summary", [withQuiet(tr, parts.join(listJoin), quiet)])
    : s.checkedAt === "" ? say(tr, "bar.notChecked")
    : s.appCount === 0 ? say(tr, "bar.noneInstalled")
    : s.uncheckedCount > 0
      ? say(tr, "bar.summary", [withQuiet(tr, sayCount(tr, "summary.allCheckedCurrent", s.uncheckedCount), quiet)])
    : quiet !== "" ? say(tr, "bar.upToDateQuiet", [quiet]) : say(tr, "bar.upToDate")
  var following = followingText(tr, s)
  if (following !== "") text += "\n" + following
  return text
}
