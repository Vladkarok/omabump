.pragma library

// The widget's rules, apart from the QML that shows them: Main.qml and
// Panel.qml bind to these, and tests/model.test.mjs runs them under node.
// Nothing here may touch QML types or Quickshell; values in, values out.
//
// The checker decides what each row shows and offers, and writes it into
// status.json as the row's view (lib/omabump/view.py, docs/internals.md's
// status.json): its section, its actions, its second line, its card. What
// is left here is the panel's own: the words, in the user's language;
// what the user's settings change between checks (mute, skip, Show CLI
// tools, Build now's setting), which no check has read yet; the layout,
// the keys and the cursor; and this shell's checks.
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

// Whether the list (an array or a QML sequence) holds value.
function listHas(list, value) {
  if (!isList(list)) return false
  for (var i = 0; i < list.length; i++) if (list[i] === value) return true
  return false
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

// Show CLI tools (default on) and Build now (default off).
function showCli(settings) { return boolSetting(settings, "showCli", true) }
function buildAhead(settings) { return boolSetting(settings, "buildAhead", false) }

// Between five minutes and a day, whatever shell.json holds: a check asks
// every feed, and nothing they say changes faster than that.
function refreshIntervalSec(settings) {
  return Math.min(86400, Math.max(300, Number(setting(settings, "refreshIntervalSec", 3600)) || 3600))
}

// --- mute and skip settings ----------------------------------------------------

// A version as mise or a feed prints it, or a full pacman version with its
// epoch (a repo row's 1:2.0-1): skip_version_ok in lib/omabump/text.py,
// which load_quiet applies to every skip it reads. skippedVersions drops
// one it refuses and skipToggled refuses to store one: the panel would
// show that skip while the checker never applies it.
function versionOk(v) {
  return v.length <= 64 && /^[0-9A-Za-z][A-Za-z0-9._+~]*$/.test(v) && v.indexOf("..") === -1
}
// full_version_ok: [epoch:]pkgver-pkgrel.
function fullVersionOk(v) {
  var m = /^(?:([0-9]{1,9}):)?(.*)-([0-9]+(?:\.[0-9]+)?)$/.exec(v)
  return !!m && versionOk(m[2])
}
function skipVersionOk(v) {
  if (typeof v !== "string") return false
  return v.length <= 64 && /^[0-9A-Za-z][A-Za-z0-9._+~-]*$/.test(v) && v.indexOf("..") === -1 || fullVersionOk(v)
}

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

// {pkg: version} the user skipped. Whether a skip still applies is the
// checker's answer, the row's skipped (isSkipped).
function skippedVersions(settings) {
  var map = setting(settings, "skippedVersions", {})
  var out = {}
  if (!map || typeof map !== "object" || isList(map)) return out
  var n = 0
  for (var pkg in map) {
    if (typeof map[pkg] !== "string") continue
    if (n++ >= quietMax) break
    if (skipVersionOk(map[pkg])) out[pkg] = map[pkg]
  }
  return out
}

// --- mute and skip -------------------------------------------------------------

// The row the last check listed for pkg, or null.
function appFor(apps, pkg) {
  for (var i = 0; i < apps.length; i++) if (apps[i].pkg === pkg) return apps[i]
  return null
}

// A row's label by pkg, from the last check, else the pkg itself.
function appName(apps, pkg) {
  var app = appFor(apps, pkg)
  return app ? String(app.label) : pkg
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
// row's newest version being the skipped one stands in for that answer:
// K stores exactly that, so a skip shows at once. A newer release comes
// with skipped false and another newest version, and an install of the
// skipped one with no newer version, so either ends the skip. There is a
// skip only while the settings as they are now hold one, so an unskip
// shows at once too.
function isSkipped(skipped, app) {
  var version = skippedVersion(skipped, app)
  return !!app && app.newer !== "" && version !== ""
    && (app.skipped === true || version === app.latest)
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

// The skips a settings write keeps: one goes once a run found it no
// longer applies (a newer release than the skipped one, or that version or
// a later one installed); one the last check cannot judge stays.
function liveSkips(apps, skips) {
  var out = {}
  for (var pkg in skips) if (skipKept(apps, pkg, skips[pkg])) out[pkg] = skips[pkg]
  return out
}

// mutedApps after m on app: unmuted if it was muted, else muted.
function mutedToggled(muted, app) {
  var list = muted.filter(function(pkg) { return pkg !== app.pkg })
  if (!isMuted(muted, app)) list.push(app.pkg)
  return list
}

// skippedVersions after K on app, as { skips }; { note } when its newest
// version is not one the checker reads (skipVersionOk), the note as
// partText reads it; null with nothing to skip.
function skipToggled(skipped, app) {
  var skips = {}
  for (var pkg in skipped) if (pkg !== app.pkg) skips[pkg] = skipped[pkg]
  if (!isSkipped(skipped, app)) {
    if (app.newer === "" || app.latest === "") return null
    if (!skipVersionOk(app.latest)) return { note: { key: "row.skipRefused", args: [app.latest] } }
    skips[app.pkg] = app.latest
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
  for (var i = 0; i < muted.length; i++)
    if (appFor(apps, muted[i]) !== null) names.push(appName(apps, muted[i]))
  var skips = []
  for (var pkg in skipped)
    if (appFor(apps, pkg) !== null && skipKept(apps, pkg, skipped[pkg]))
      skips.push(appName(apps, pkg) + " " + skipped[pkg])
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
// skips that no longer apply (liveSkips).
function settingsEntry(id, settings, changes, apps, skipped) {
  var entry = { id: id }
  for (var existing in settings) if (existing !== "id") entry[existing] = settings[existing]
  for (var key in changes) entry[key] = changes[key]
  var skips = liveSkips(apps, changes.skippedVersions !== undefined ? changes.skippedVersions : skipped)
  if (Object.keys(skips).length > 0 || entry.skippedVersions !== undefined) entry.skippedVersions = skips
  return entry
}

// --- counts --------------------------------------------------------------------

function count(apps, test) {
  var n = 0
  for (var i = 0; i < apps.length; i++) if (test(apps[i])) n++
  return n
}

// Counts, the urgent icon and the bar icon's visibility leave quiet rows
// out; quietCount says how many newer versions that hides. Each counts
// rows by the newer version they have (the row's newer): one Update
// installs, one only the vendor has (Omarchy's repo does not have it yet,
// and there is no Update meanwhile: the second level, in the theme's
// warning colour), or one with no install path (an indicator-only app, a
// feed that failed with a newer version known).
function updateCount(apps, muted, skipped) {
  return count(apps, function(app) { return app.newer === "update" && !isQuiet(muted, skipped, app) })
}

function aheadCount(apps, muted, skipped) {
  return count(apps, function(app) { return app.newer === "ahead" && !isQuiet(muted, skipped, app) })
}

function waitingCount(apps, muted, skipped) {
  return count(apps, function(app) { return app.newer === "waiting" && !isQuiet(muted, skipped, app) })
}

function quietCount(apps, muted, skipped) {
  return count(apps, function(app) { return app.newer !== "" && isQuiet(muted, skipped, app) })
}

// Failed rows. Mute takes a row out of every signal, its failure too:
// that shows on its own row, and in mutedErrorCount for the status text.
// A skip silences one version, not the row, so a skipped row's failure
// still counts.
function errorCount(apps, muted) {
  return count(apps, function(app) { return app.error !== "" && !isMuted(muted, app) })
}

function mutedErrorCount(apps, muted) {
  return count(apps, function(app) { return app.error !== "" && isMuted(muted, app) })
}

// Rows whose newest version is unknown (a mise tool on no backend
// Omabump queries, a self-updating app whose version is unknown or a
// pre-release): no summary may call them current, muted or not (mute
// silences an update, it does not make an unknown state known).
function uncheckedCount(apps) {
  return count(apps, function(app) { return app.unchecked === true })
}

// Rows showing the version from an earlier run because this one failed;
// muted ones count in mutedErrorCount (a stale row has its error).
function staleCount(apps, muted) {
  return count(apps, function(app) { return app.stale === true && !isMuted(muted, app) })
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
// the rows' views, is no check to this panel: Main.qml starts one, which
// writes the file anew.
var schemaVersion = 2

// What a file of another schemaVersion reads as: no check (current
// false), from an older checker (older) or a newer one.
function emptyStatus(older) {
  return { current: false, older: older, apps: [], failures: [], checkedAt: "", checking: false, startedMs: 0,
    inventoryMs: 0, pkgsFollowing: false, pkgsNoteParts: [], runError: "" }
}

// What each field of a row's view holds (VIEW_TYPES in
// lib/omabump/view.py, which tests/qml.sh holds this to): "string",
// "text" (a string or a part, worded by partText), "bool", "list" or
// "object".
var viewTypes = {
  label: "string", section: "string", listed: "bool", icon: "string", iconLight: "string", installed: "text",
  latest: "string", newer: "string", checking: "bool", stale: "bool", unchecked: "bool", error: "string",
  skipped: "bool", skipOver: "string", line: "list", actions: "list", tips: "object", notes: "string",
  card: "object"
}
// Each field's value when the view lacks it, or holds it as another type:
// a damaged or hand-made file shows a row with nothing to say, never an
// update or a failure it does not have.
var emptyView = {
  label: "", section: "desktop", listed: false, icon: "", iconLight: "", installed: "", latest: "", newer: "",
  checking: false, stale: false, unchecked: false, error: "", skipped: false, skipOver: "", line: [], actions: [],
  tips: {}, notes: "", card: { versions: [], lines: [] }
}
function isObject(x) { return !!x && typeof x === "object" && !Array.isArray(x) }
function viewValueOk(type, value) {
  if (type === "text") return typeof value === "string" || isObject(value) && typeof value.key === "string"
  if (type === "list") return Array.isArray(value)
  if (type === "object") return isObject(value)
  return typeof value === (type === "bool" ? "boolean" : "string")
}
function viewOf(v) {
  var out = {}
  for (var key in viewTypes)
    out[key] = viewValueOk(viewTypes[key], v[key]) ? v[key] : JSON.parse(JSON.stringify(emptyView[key]))
  return out
}

// status.json as the widget reads it, or null while it is empty. A file
// of another schemaVersion reads as emptyStatus. The rows
// are their views, each with its pkg; a check that ran before Show CLI
// tools was turned off still lists the CLI rows and mise's failure, which
// the panel leaves out. Throws on text that is not JSON.
function parseStatus(text, showCli) {
  if (String(text || "").trim() === "") return null
  var parsed = JSON.parse(String(text))
  var file = parsed && typeof parsed === "object" ? parsed : {}
  var version = typeof file.schemaVersion === "number" ? file.schemaVersion : 0
  if (version !== schemaVersion) return emptyStatus(version < schemaVersion)
  var apps = []
  var rows = Array.isArray(file.apps) ? file.apps : []
  for (var i = 0; i < rows.length; i++) {
    var row = rows[i]
    if (!row || typeof row !== "object" || typeof row.pkg !== "string" || !row.view || typeof row.view !== "object") continue
    var app = viewOf(row.view)
    app.pkg = row.pkg
    if (showCli || app.section !== "cli") apps.push(app)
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

// How often each bar asks whether a check is due (Main.qml's runDue).
var pollSec = 60

// --- this shell's checks ------------------------------------------------------------

// How long after this shell's last check ended an IPC refresh starts none.
var ipcThrottleMs = 60000

// What an IPC refresh does (Panel.qml's ipcRefresh). Anything on the
// session bus can call it, so it may not keep this shell checking back to
// back. "pending": a check that starts after the call is already on its
// way (queued, or waiting for another check to end), and that one answers
// it. "throttled": this shell's own check for a Refresh runs (running), or
// its last check ended (lastEndMs) less than ipcThrottleMs ago with none
// running now; it starts nothing. Else "refresh", as Refresh does: queued
// behind the timer's check or one for a Show CLI tools change, and after
// another's (a terminal's, another monitor's) when one runs. pending,
// running and checking are Main.qml's refreshPending, refreshRunning and
// checking.
function ipcRefreshAction(pending, running, checking, nowMs, lastEndMs) {
  if (pending) return "pending"
  if (running || !checking && nowMs - lastEndMs < ipcThrottleMs) return "throttled"
  return "refresh"
}

// What a run that never took the lock exits with: Main.qml's waitScript
// when the lock stayed held past its wait, and bin/omabump-check when it
// found the lock taken (or, with --wait, held past its own wait).
var lockBusyExit = 75

// What bin/omabump-check --if-due exits with when no check is due
// (NOT_DUE_EXIT in lib/omabump/check.py): it ran nothing and wrote nothing.
var notDueExit = 76

// The words a check's run says on stdout (Main.qml's checkProcess):
// waitScript's that its wait is over and the check starts, and
// bin/omabump-check --if-due's that a check is due and runs.
var startedWord = "started"
var dueWord = "due"

// A check's overall deadline: checkDeadlineSec, then TERM, then KILL
// killAfterSec later (timeout -k). Other waiters count on a check ending by
// then: the installer's refresh (bin/omabump-check --wait) and another
// bar's waitScript wait lockWaitSec for it, which is longer. Every wait for
// the lock comes before the deadline (waitScript), so it bounds the check
// alone, and a wait that gives up says so (lockBusyExit) instead of ending
// in the deadline's kill.
var checkDeadlineSec = 600
var killAfterSec = 10
// How long a run waits for a check holding the lock (waitScript): as long
// as the checker's own --wait (its flock wait in lib/omabump/check.py).
var lockWaitSec = 660

// What a run that waits for the lock runs before the checker's deadline
// (checkCommand): $1 the checker's lock, $2 how long to wait for it, then
// the command. It takes the lock and lets go at once, says startedWord on
// stdout and runs the command. A lock still held after the wait is left
// be, and the script exits lockBusyExit having run nothing; a lock file
// that cannot be opened (no check has made its directory yet) has no check
// behind it. With today's values:
//   flock -E 75 -w "$2" "$1" true 2>/dev/null; (( $? == 75 )) && exit 75; echo started; shift 2; exec "$@"
var waitScript = "flock -E " + lockBusyExit + ' -w "$2" "$1" true 2>/dev/null; (( $? == ' + lockBusyExit
  + " )) && exit " + lockBusyExit + "; echo " + startedWord + '; shift 2; exec "$@"'

// The command line of this shell's check (Main.qml's runCheck), under the
// deadline. o.wait: wait for a check that holds lockPath first
// (waitScript), instead of leaving at once on it; the checker itself never
// gets --wait. o.ifDue: run only when a check is due, by o.intervalSec
// (--if-due). o.notify and o.showCli false pass --no-notify and --no-cli.
function checkCommand(checkScript, lockPath, o) {
  var command = ["timeout", "-k", String(killAfterSec), String(checkDeadlineSec), checkScript]
  if (!o.notify) command.push("--no-notify")
  if (!o.showCli) command.push("--no-cli")
  if (o.ifDue) command.push("--if-due", "--interval", String(o.intervalSec))
  if (o.wait) command = ["bash", "-c", waitScript, "omabump-wait", lockPath, String(lockWaitSec)].concat(command)
  return command
}

// What a check's exit means for this shell (Main.qml's onExited). Both
// "notRun" and "left" ran nothing. "notRun": waitScript gave up on the
// lock (waited: it had not said "started"), held past its wait by checks
// from before the request. "left": the checker found the lock taken and
// left the check to the one holding it. The timer's run does not wait; a
// run that waited lost it, after waitScript's wait, to a check that
// therefore started after the request, and so did a queued run that did
// not wait (queuedRunWaits): either way that check answers it. "notDue":
// the timer's or the panel's run found no check due. "ok" or "failed"
// otherwise.
function checkOutcome(exitCode, waited) {
  if (exitCode === lockBusyExit) return waited ? "notRun" : "left"
  if (exitCode === notDueExit) return "notDue"
  return exitCode === 0 ? "ok" : "failed"
}

// Whether the run queued behind this shell's own check (Main.qml's
// runQueued) waits for the lock, by how that check ended. Not after one
// that completed: its checker took the lock with none held (it never
// waits) and kept it until it ended, which was after the Refresh or Show
// mise tools change that queued the run, so a check holding the lock now
// took it later and answers that. The queued run then leaves on it
// instead of running a second check after it. After any other end, a
// check from before the request may hold the lock: one that failed may
// have failed before it took it.
function queuedRunWaits(outcome) {
  return outcome !== "ok"
}

// checkError for a run that took the lock, or for "notRun": "" once a check
// of this shell's ran. A run that left keeps the error it had.
// outcome is checkOutcome's answer for this shell's last check that set
// it, "" for none (Main.qml keeps the outcome and the exit, and words them
// here, so a change of language words them again).
function checkErrorText(tr, outcome, exitCode, lockWaitSec) {
  if (outcome === "" || outcome === "ok") return ""
  if (outcome === "notRun") return sayCount(tr, "error.notRun", Math.round(lockWaitSec / 60))
  return say(tr, "error.checkFailed", [String(exitCode)])
}

// Whether status.json (parseStatus's answer) holds the answer this shell's
// check could not give: a run that started after afterMs and completed.
// startedAt has whole seconds, so a run in that same second does not count.
function answersError(status, afterMs) {
  return !!status && !status.checking && status.runError === "" && status.startedMs > afterMs
}

// What a change of Show CLI tools starts (Main.qml's onShowCliChanged):
// "" before the timer's first tick, which reads the setting as it is then;
// "queue" behind this shell's own check; else "wait", a run that waits for
// any check holding the lock and starts after it.
function showCliRun(settingsReady, timerTicked, running) {
  if (!settingsReady || !timerTicked) return ""
  return running ? "queue" : "wait"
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

// --- local refreshes ----------------------------------------------------------------

// How often each bar reads the installed versions again
// (bin/omabump-check --local, Main.qml's localTimer).
var localIntervalSec = 300

// What bin/omabump-check --local exits with besides 0 and lockBusyExit
// (full_check_exit, no_status_exit and pacman_busy_exit there).
var localFullExit = 80
var localNoStatusExit = 81
var localRetryExit = 82

// A local refresh's deadline, then KILL killAfterSec later: a check that
// finds one holding the lock waits for it as long as that (its flock wait
// in lib/omabump/check.py).
var localDeadlineSec = 120

// The command line of a local refresh (Main.qml's localRefresh).
function localCommand(checkScript, showCli) {
  var command = ["timeout", "-k", String(killAfterSec), String(localDeadlineSec), checkScript, "--local"]
  if (!showCli) command.push("--no-cli")
  return command
}

// What a local refresh's exit means (Main.qml's localProcess): "done";
// "full", a row changed in a way only a check reads, or there is no
// status.json of a check to start from; "retry", pacman was in the middle
// of a transaction, so nothing changed and the next tick reads it all again
// (never a check meanwhile, which would read pacman half way); "left", a
// check or another local refresh held the lock; else "failed", which is
// only logged.
function localOutcome(exitCode) {
  if (exitCode === 0) return "done"
  if (exitCode === localFullExit || exitCode === localNoStatusExit) return "full"
  if (exitCode === localRetryExit) return "retry"
  return exitCode === lockBusyExit ? "left" : "failed"
}

// Whether a check follows a local refresh: the one it asked for, unless
// this shell's own check runs. That one takes the lock after the refresh
// let go of it (a check that finds a local refresh holding the lock waits
// for it), so it reads what the refresh found. Never one per bar: the
// other bars' refreshes left on the lock, or ran after this one and found
// the rows as it left them, with nothing more to ask.
function localWantsCheck(outcome, checkRunning) {
  return outcome === "full" && !checkRunning
}

// The slack every bar allows a run that started at about the same time
// (DUE_SLACK_SEC and run_recent in lib/omabump/state.py, which decide when a
// check is due).
var dueSlackSec = 30

// Whether the timer's local refresh is due. Every monitor's bar runs one,
// so installed versions read less than an interval (less dueSlackSec)
// ago, by another bar's refresh or by a check (inventoryAt), are recent
// enough. A time ahead of the clock proves nothing.
function localDue(nowMs, inventoryMs, intervalSec) {
  var age = nowMs - inventoryMs
  return !(inventoryMs > 0 && age >= 0 && age < (intervalSec - dueSlackSec) * 1000)
}

// --- rows ------------------------------------------------------------------------

// A row (app) is its view as the checker wrote it, with its pkg: label,
// section, listed, icon, iconLight, installed, latest, newer, checking,
// stale, unchecked, error, skipped, skipOver, line, actions,
// tips, notes and card (docs/internals.md, status.json).

// Whether the row offers action: "update", "build" or "switch".
function offers(app, action) { return !!app && listHas(app.actions, action) }

function updatable(app) { return offers(app, "update") }
function switchable(app) { return offers(app, "switch") }

function hasAction(app) { return !!app && isList(app.actions) && app.actions.length > 0 }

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

// The row's note while Build now is off and was asked for, as partText
// reads it; null without a row. Short: the row has five narrow lines
// beside the button. The button's card says the rest (buildCard).
function buildOffNote(app) {
  return app ? { key: "build.offNote", args: [] } : null
}

// The Build now button's text, by buildStep.
function buildButtonText(tr, step) { return say(tr, step === "enable" ? "build.buttonEnable" : "build.button") }

// How the row's "→ newest" reads: "dim" on a quiet row, "urgent" for an
// update Update installs, "warning" for a release only the vendor has,
// else "plain". RowVersions.qml and RowCard.qml map it to the theme's
// colours.
function latestTone(app, quiet) {
  if (quiet) return "dim"
  if (!app) return "plain"
  if (app.newer === "update") return "urgent"
  return app.newer === "ahead" ? "warning" : "plain"
}

// The tone of a version on the row's card: the checker's, the row's own
// for "latest", and an update's or a vendor's release dim on a quiet row.
function versionTone(app, tone, quiet) {
  if (tone === "latest") return latestTone(app, quiet)
  return quiet && (tone === "urgent" || tone === "warning") ? "dim" : String(tone)
}

// The rule for a release notes link the panel opens, checked again here
// before the browser gets it: notes_url_ok's in lib/omabump/text.py, by
// the same expressions. https, a host name of dotted labels whose last is
// no number, an optional port from 1 to 65535, then a URL's plain
// characters only: no blank, control character, quote, backslash, < or
// >, no user part, and no % but an escape of two hex digits that is not a
// control character, % or \.
var notesUrlMax = 512
function notesUrlOk(url) {
  return typeof url === "string" && url.length <= notesUrlMax
    && /^https:\/\/[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+(?::[0-9]{1,5})?(?:[\/?#][A-Za-z0-9._~%!$&()*+,;=:@\/?#-]*)?$/.test(url)
    && !/^https:\/\/[^:\/?#]*\.(?:[0-9]+|0[Xx][0-9A-Fa-f]*)(?:[:\/?#]|$)/.test(url)
    && !/%(?![0-9A-Fa-f]{2})|%(?:[01][0-9A-Fa-f]|7[Ff]|25|5[Cc])/.test(url)
    && notesPortOk(/^https:\/\/[^:\/?#]*:([0-9]+)/.exec(url))
}
function notesPortOk(port) { return !port || Number(port[1]) >= 1 && Number(port[1]) <= 65535 }

// The link to the release notes of the row's newer version (n, or the
// row's button), or "".
function notesUrl(app) { return app && notesUrlOk(app.notes) ? app.notes : "" }

// The row's note when the browser could not be asked to open the link
// (Qt.openUrlExternally failed), as partText reads it.
function notesFailedNote(app) { return app ? { key: "row.notesFailed", args: [] } : null }

// A fresh list puts the cursor on the first row with something to do (else
// the first row), so Enter acts without an arrow key first.
function firstActionIndex(rows, muted, skipped) {
  for (var i = 0; i < rows.length; i++)
    if (hasAction(rows[i]) && !isQuiet(muted, skipped, rows[i])) return i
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

// What the card beside the panel shows for a row under the pointer or for
// one of its buttons (RowCard.qml), as
//   { title, tag, versions: [{ label, value, tone, tag }], lines: [{ key, text }] }
// title: the row's name ("" on a button's card); tag: "muted" beside it;
// versions: a small table of the versions known, each in a tone (the
// colours latestTone names); lines: plain sentences, a key first on one
// that names what the key does (the footer's keys: never in a catalog).
function card(title, tag, versions, lines) {
  return { title: title, tag: tag, versions: versions, lines: lines }
}
function cardLine(key, text) { return { key: key, text: text } }

// What the items of a list on one line are joined with ("2 updates, check
// failed"; "last known, skipped"): each item is whole on its own.
var listJoin = ", "

// The card of a row under the pointer, the checker's (the row's card), in
// the language, with what the settings change: a muted row's tag, the
// tones of a quiet row, and on the newest version's line that it is from
// an earlier check (stale) or skipped. null without a row.
function rowCard(tr, app, muted, skipped) {
  if (!app) return null
  var quiet = isQuiet(muted, skipped, app)
  var tags = []
  if (app.stale === true) tags.push(say(tr, "tip.tagLastKnown"))
  if (isSkipped(skipped, app)) tags.push(say(tr, "row.skipped"))
  var made = app.card && typeof app.card === "object" ? app.card : {}
  var versions = [], lines = []
  var vs = isList(made.versions) ? made.versions : []
  for (var i = 0; i < vs.length; i++)
    versions.push({ label: say(tr, vs[i].label), value: partText(tr, vs[i].value),
      tone: versionTone(app, vs[i].tone, quiet), tag: vs[i].newest === true ? tags.join(listJoin) : "" })
  var ls = isList(made.lines) ? made.lines : []
  for (var j = 0; j < ls.length; j++) lines.push(cardLine(String(ls[j].key), partsText(tr, ls[j].text)))
  return card(String(app.label), isMuted(muted, app) ? say(tr, "tip.tagMuted") : "", versions, lines)
}

// The cards of a row's buttons: one short line, its key first. Update,
// Switch and the release notes say what the checker wrote for them (the
// row's tips); Build now by buildStep, Skip and Mute by the settings.
function buttonCard(key, text) { return card("", "", [], [cardLine(key, text)]) }
function tipCard(key, app, name, tr) {
  var tip = app && app.tips && typeof app.tips === "object" ? app.tips[name] : undefined
  return tip ? buttonCard(key, partText(tr, tip)) : null
}
function updateCard(tr, app) { return tipCard("Enter", app, "update", tr) }
function buildCard(tr, app, step) {
  if (!app || step === "") return null
  if (step === "enable") return buttonCard("b", say(tr, "build.tooltipEnable", [app.latest]))
  if (step === "explain") return buttonCard("b", say(tr, "build.tooltipExplain"))
  return buttonCard("b", say(tr, "build.tooltip", [app.latest]))
}
function switchCard(tr, app) { return tipCard("w", app, "switch", tr) }
function skipCard(tr, skipped, app) {
  if (!app) return null
  return buttonCard("K", isSkipped(skipped, app) ? say(tr, "row.unskipTip", [skippedVersion(skipped, app)])
    : say(tr, "row.skipTip", [app.latest]))
}
function muteCard(tr, muted, app) { return buttonCard("m", say(tr, isMuted(muted, app) ? "row.unmuteTip" : "row.muteTip")) }
function notesCard(tr, app) { return notesUrl(app) !== "" ? tipCard("n", app, "notes", tr) : null }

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

// White marks ship a dark twin for light themes, the same convention the
// first-party agents panel uses. Only relative paths inside this plugin
// load: an absolute path, a URL or a ".." component shows the fallback.
function iconPathOk(path) {
  return path !== "" && path.charAt(0) !== "/" && path.indexOf(":") === -1
    && path.indexOf("\\") === -1 && path.split("/").indexOf("..") === -1
}

// The row's mark, relative to the plugin, or "".
function iconPath(app, lightSurface) {
  if (!app) return ""
  var path = String(app.icon || "")
  var light = String(app.iconLight || "")
  if (light !== "" && lightSurface) path = light
  return iconPathOk(path) ? path : ""
}

// Relative luminance of a color's r, g and b (0 to 1).
function luminance(c) {
  function channel(v) { return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4) }
  return 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b)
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

// Qt.ShiftModifier, in the modifiers the key catcher passes.
var shiftModifier = 0x02000000

// What a key the panel's catcher hands over as text does (Panel.qml's
// onTextKey), or "". k moves the cursor up (PanelKeyCatcher), so skip is
// Shift+K, a settings write. With CapsLock on, j and k arrive as J and K
// without Shift and move the cursor as j and k do. A shell whose catcher
// passes no modifiers keeps K as skip. b is Build now (buildStep says what
// it does on the row), n the release notes (notesUrl).
function keyAction(text, modifiers, settingsOpen, cursorActive) {
  var shifted = modifiers === undefined || modifiers === null || (modifiers & shiftModifier) !== 0
  if ((text === "J" || text === "K") && !shifted) return text === "J" ? "down" : "up"
  if (text === "s" || text === "S") return "settings"
  if (text === "\b") return settingsOpen ? "back" : ""
  if (settingsOpen) return ""
  if (text === "r" || text === "R") return "refresh"
  if (!cursorActive) return ""
  if (text === "w" || text === "W") return "switch"
  if (text === "b" || text === "B") return "build"
  if (text === "m" || text === "M") return "mute"
  if (text === "n" || text === "N") return "notes"
  return text === "K" ? "skip" : ""
}

// What the footer's key hints are joined with: each is whole on its own.
var hintJoin = " · "

// The footer's keys for the cursor's row. buildStepNow is buildStep's
// answer for it: b is listed only on a row that offers Build now. Not n:
// the footer is full on a row with an update, and the row's card, which
// follows the cursor, names it.
function hintText(tr, settingsOpen, app, rowCount, muted, skipped, buildStepNow) {
  if (settingsOpen) return say(tr, "hint.settings")
  var quiet = []
  if (app && app.newer !== "") quiet.push(say(tr, isSkipped(skipped, app) ? "hint.unskip" : "hint.skip"))
  if (app) quiet.push(say(tr, isMuted(muted, app) ? "hint.unmute" : "hint.mute"))
  var build = !buildStepNow ? [] : [say(tr, buildStepNow === "enable" ? "hint.buildEnable" : "hint.build")]
  var close = [say(tr, "hint.close")]
  if (updatable(app)) return [say(tr, "hint.update")].concat(build, quiet, close).join(hintJoin)
  if (switchable(app)) return [say(tr, "hint.switch")].concat(build, quiet, close).join(hintJoin)
  if (build.length > 0) return build.concat(quiet, close).join(hintJoin)
  return (rowCount > 0 ? [say(tr, "hint.select")] : []).concat([say(tr, "hint.refresh"), say(tr, "hint.openSettings")], quiet)
    .join(hintJoin)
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

function intervalLabel(tr, sec) {
  if (sec % 3600 === 0) return say(tr, "unit.hours", [tr.num(sec / 3600)])
  if (sec % 60 === 0) return say(tr, "unit.minutes", [tr.num(sec / 60)])
  return say(tr, "unit.seconds", [tr.num(sec)])
}

// A value set by hand that is not one of the choices stays selectable.
function intervalOptions(tr, choices, current) {
  var list = choices.slice()
  if (list.indexOf(current) === -1) {
    list.push(current)
    list.sort(function(a, b) { return a - b })
  }
  return list.map(function(sec) { return { value: String(sec), label: intervalLabel(tr, sec) } })
}

// The summaries below read s, the checker's state (Main.qml's summary):
// checking, checkFailed, checkedAt, appCount, the counts above by name
// (updateCount, aheadCount, waitingCount, quietCount, errorCount,
// mutedErrorCount, uncheckedCount, staleCount) and pkgsFollowing.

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

// The hero's one state, as { kind, text }: kind "" (nothing to say),
// "notChecked" or "state". All current, N updates, check failed, or last
// known (rows from an earlier run because this one failed for them). "N
// updates" counts what the bar icon counts, the rows with an Update
// (updateCount); newer releases Omabump does not install (waitingCount)
// are named apart, and only when there is no update to say first.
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

// The hero says one thing (heroState), then what quiet rows hold back.
// checked is checkedText's answer.
function heroMeta(tr, s, settingsOpen, checked) {
  if (settingsOpen) return say(tr, "hero.settings")
  if (s.checking) return say(tr, "common.checking")
  var state = heroState(tr, s, checked)
  return state.kind === "state" ? withQuiet(tr, state.text, quietNote(tr, s, false)) : state.text
}

// What the bar tooltip and the status IPC call summarise, with the full
// count, as { kind, text }: kind "list" (the items, joined), "allCurrent",
// "allCheckedCurrent" or "" (nothing checked, or nothing installed), and
// text without what quiet rows hold back.
function summary(tr, s) {
  var parts = []
  if (s.updateCount > 0) parts.push(sayCount(tr, "count.updates", s.updateCount))
  if (s.aheadCount > 0) parts.push(aheadText(tr, s))
  if (s.waitingCount > 0) parts.push(sayCount(tr, "summary.waiting", s.waitingCount))
  var failed = s.errorCount
  if (s.checkFailed) parts.push(say(tr, "summary.checkFailed"))
  else if (failed > 0) parts.push(sayCount(tr, "summary.failedApps", failed))
  if (s.staleCount > 0) parts.push(sayCount(tr, "summary.staleApps", s.staleCount))
  if (parts.length > 0) {
    if (s.uncheckedCount > 0) parts.push(sayCount(tr, "summary.unchecked", s.uncheckedCount))
    return { kind: "list", text: parts.join(listJoin) }
  }
  if (s.checkedAt === "" || s.appCount === 0) return { kind: "", text: "" }
  if (s.uncheckedCount > 0) return { kind: "allCheckedCurrent", text: sayCount(tr, "summary.allCheckedCurrent", s.uncheckedCount) }
  return { kind: "allCurrent", text: say(tr, "summary.allCurrent") }
}

// The summary as one line, with what quiet rows hold back.
function summaryText(tr, s) {
  var sum = summary(tr, s)
  return sum.kind !== "" ? withQuiet(tr, sum.text, quietNote(tr, s, true)) : ""
}

function followingText(tr, s) { return s.pkgsFollowing ? say(tr, "bar.following") : "" }

function tooltipText(tr, s) {
  var sum = summary(tr, s)
  var quiet = quietNote(tr, s, true)
  var text = sum.kind === "allCurrent" ? (quiet !== "" ? say(tr, "bar.upToDateQuiet", [quiet]) : say(tr, "bar.upToDate"))
    : sum.kind !== "" ? say(tr, "bar.summary", [withQuiet(tr, sum.text, quiet)])
    : s.checkedAt === "" ? say(tr, "bar.notChecked") : say(tr, "bar.noneInstalled")
  var following = followingText(tr, s)
  if (following !== "") text += "\n" + following
  return text
}
