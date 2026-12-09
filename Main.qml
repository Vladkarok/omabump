import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model
import "Scheduler.js" as Scheduler

// The display side of the plugin. bin/omabump-check does all the work and
// writes status.json, each row with its view, what the panel shows of it;
// this file runs it (and its local refresh between checks) and watches the
// result, so a check started from a terminal (or by omabump-install) lands
// here too. When it runs which is Scheduler.js's: this file forwards every
// event (send) and starts the process the answer names. What the settings
// change between checks is Model.js's.
Item {
  id: root
  visible: false

  property var settings: ({})
  // The translator the panel words its text with (Panel.qml's tr): this
  // file words only checkError with it.
  property var tr: null
  // A check started at creation would run with the defaults (mise rows
  // listed, notifications on): the bar injects the real settings later. The
  // owner sets this once they have arrived; checks wait for it.
  property bool settingsReady: false

  readonly property string home: Quickshell.env("HOME") || ""
  // Env.state_dir in lib/omabump/env.py.
  readonly property string stateDir: (Quickshell.env("XDG_STATE_HOME") || home + "/.local/state")
    + "/omarchy/plugins/io.github.vladkarok.omabump"
  readonly property string statusPath: stateDir + "/status.json"
  // The lock bin/omabump-check holds while it runs.
  readonly property string lockPath: stateDir + "/.check.lock"
  // A file URL percent-encodes spaces and non-ASCII characters in the path.
  readonly property string binDir: decodeURIComponent(String(Qt.resolvedUrl("bin"))
    .replace(/^file:\/\//, "").replace(/[?#].*$/, ""))
  readonly property string checkScript: binDir + "/omabump-check"
  readonly property string installScript: binDir + "/omabump-install"

  readonly property int refreshIntervalSec: Model.refreshIntervalSec(settings)
  readonly property bool notify: Model.boolSetting(settings, "notify", true)
  readonly property bool showCli: Model.showCli(settings)
  // Build now runs only while this is on (Model.buildStep); the checker
  // and the installer read it from shell.json themselves.
  readonly property bool buildAhead: Model.buildAhead(settings)
  // Rows the user muted (pkg ids): no badge, no count, no notification.
  // Their update stays visible in the panel and installable. And {pkg:
  // version} the user skipped. The checker reads the same two settings from
  // shell.json itself (load_quiet) and writes whether each row's skip
  // applies, which Model.isSkipped reads.
  readonly property var mutedApps: Model.mutedApps(settings)
  readonly property var skippedVersions: Model.skippedVersions(settings)

  // The scheduler's state (Scheduler.initial lists it): only send()
  // replaces it.
  property var sched: Scheduler.initial({ checkScript: checkScript, lockPath: lockPath })

  // The rows, each its view with its pkg (Model.parseStatus).
  property var apps: []
  // The rows apps was last set from, as JSON: see parse().
  property string appsJson: ""
  property string checkedAt: ""
  // The user opted out of the pinned omarchy-pkgs commit (pins.json).
  property bool pkgsFollowing: false
  // omarchy-pkgs' note, as parts (Model.partsText).
  property var pkgsNoteParts: []
  // Why the check failed as a whole (Model.failureText).
  property var failures: []
  // This shell's own check failed, or gave up waiting for the lock
  // (Scheduler.js's errorOutcome), worded in a binding so that a change of
  // language words it again. Panel.qml always hands tr over; were it
  // missing, the outcome word still marks the check as failed
  // (checkFailed).
  readonly property string checkError: tr
    ? Model.checkErrorText(tr, sched.errorOutcome, sched.errorExit, Scheduler.lockWaitSec) : sched.errorOutcome
  property double nowMs: Date.now()
  readonly property bool checking: Scheduler.checking(sched, nowMs)
  // Why no summary may read as up to date, for the line under the panel's
  // header; checkFailed while there is one.
  readonly property string failureText: Model.failureText(checkError, failures, apps, mutedApps)
  readonly property bool checkFailed: failureText !== ""
  readonly property int updateCount: Model.updateCount(apps, mutedApps, skippedVersions)
  readonly property int aheadCount: Model.aheadCount(apps, mutedApps, skippedVersions)
  readonly property int waitingCount: Model.waitingCount(apps, mutedApps, skippedVersions)
  readonly property int quietCount: Model.quietCount(apps, mutedApps, skippedVersions)
  readonly property int errorCount: Model.errorCount(apps, mutedApps)
  readonly property int mutedErrorCount: Model.mutedErrorCount(apps, mutedApps)
  readonly property int uncheckedCount: Model.uncheckedCount(apps)
  readonly property int staleCount: Model.staleCount(apps, mutedApps)
  // What the hero, the bar tooltip and IPC status summarise (Model.heroMeta,
  // Model.tooltipText).
  readonly property var summary: ({
    checking: checking, checkFailed: checkFailed, checkedAt: checkedAt, appCount: apps.length,
    updateCount: updateCount, aheadCount: aheadCount, waitingCount: waitingCount, quietCount: quietCount,
    errorCount: errorCount, mutedErrorCount: mutedErrorCount, uncheckedCount: uncheckedCount,
    staleCount: staleCount, pkgsFollowing: pkgsFollowing
  })

  // Hands an event to the scheduler and starts what it says to: the only
  // way a check or a local refresh starts. The state is kept first, so an
  // event the start itself sends (a process that cannot start) finds it.
  // Quickshell has let go of a process by the time it reports the exit, so
  // its onExited may start it again. Returns the scheduler's answer.
  function send(type, fields) {
    var event = fields || {}
    event.type = type
    event.nowMs = Date.now()
    var result = Scheduler.schedule(sched, event)
    sched = result.state
    nowMs = event.nowMs
    if (result.start && result.start.process === "check") startCheck(result.start.command)
    else if (result.start) startLocal(result.start.command)
    return result
  }
  function startCheck(command) {
    checkProcess.command = command
    checkProcess.running = true
  }
  function startLocal(command) {
    localProcess.command = command
    localProcess.running = true
  }

  // The settings as they are now: once at the start, then after each
  // change, once the bindings it sets off have settled (Panel.qml sets
  // settingsReady from the same signal that moves settings).
  function sendSettings() {
    send("settings", { ready: settingsReady, showCli: showCli, notify: notify, intervalSec: refreshIntervalSec })
  }
  Component.onCompleted: sendSettings()
  onSettingsReadyChanged: Qt.callLater(sendSettings)
  onNotifyChanged: Qt.callLater(sendSettings)
  onRefreshIntervalSecChanged: Qt.callLater(sendSettings)
  // The rows read again: the CLI section shows or hides at once.
  onShowCliChanged: {
    parse(statusFile.text())
    Qt.callLater(sendSettings)
  }

  // Refresh (click, r, a middle or right click on the bar icon).
  function refresh() { send("refresh") }
  // IPC refresh: "ok" when a check that starts after the call is on its
  // way or starts now, else "throttled".
  function ipcRefresh() { return send("ipcRefresh").answer }
  // The panel opened: what is installed may have moved since the last
  // check (an omarchy update, a wrapper's mise up).
  function panelOpened() { send("panelOpened") }

  // The file's rows and summary for the panel; its answer, or null.
  function parse(content) {
    try {
      var status = Model.parseStatus(content, showCli)
      if (!status) return null
      // A check rewrites the file once per row, and the file watch and the
      // end of the check both read it. A new array re-runs everything bound
      // to apps, in each monitor's copy of the widget, so rows that did not
      // change keep the old one.
      var json = JSON.stringify(status.apps)
      if (json !== appsJson) {
        appsJson = json
        apps = status.apps
      }
      checkedAt = status.checkedAt
      pkgsFollowing = status.pkgsFollowing
      pkgsNoteParts = status.pkgsNoteParts
      failures = status.failures
      return status
    } catch (e) {
      console.warn("omabump", "Ignoring bad status file", statusPath, e)
      return null
    }
  }

  FileView {
    id: statusFile
    path: root.statusPath
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.send("status", { status: root.parse(text()) })
    onLoadFailed: root.send("status", { status: null })
  }

  Process {
    id: checkProcess
    running: false
    // A run that left on the lock, or found no check due, has lines on
    // stderr for a terminal; here they are no news (the scheduler's log).
    // The checker replaces status.json with a rename, which a watch on the
    // old inode can miss; reading it back here covers that.
    onExited: function(exitCode) {
      var err = checkStderr.text.trim()
      var result = root.send("checkExited", { code: exitCode })
      if (err !== "" && result.log) console.warn("omabump", err)
      statusFile.reload()
    }
    // A run that could not start (Quickshell logs why) reports no exit.
    onRunningChanged: if (!running && root.sched.check !== "idle") root.send("checkExited", { code: Scheduler.noStartExit })

    // waitScript's word that the wait is over, and the checker's that a
    // check is due (--if-due).
    stdout: SplitParser {
      onRead: function(line) { root.send("checkSaid", { line: line }) }
    }

    // Logged by onExited: Quickshell ends the stream before it reports the
    // exit, so the whole text is there by then.
    stderr: StdioCollector {
      id: checkStderr
      waitForEnd: true
    }
  }

  Process {
    id: localProcess
    running: false
    // Only a failure is logged.
    onExited: function(exitCode) {
      var err = localStderr.text.trim()
      var result = root.send("localExited", { code: exitCode })
      if (result.log)
        console.warn("omabump", "local refresh failed (exit " + exitCode + ")" + (err !== "" ? ": " + err : ""))
      statusFile.reload()
    }
    onRunningChanged: if (!running && root.sched.localRunning) root.send("localExited", { code: Scheduler.noStartExit })

    stderr: StdioCollector {
      id: localStderr
      waitForEnd: true
    }
  }

  // A mark of a run in progress goes stale (Scheduler.staleMs) with time.
  Timer {
    interval: 60000
    running: root.sched.fileChecking
    repeat: true
    onTriggered: root.nowMs = Date.now()
  }

  // A host that never injects settings still gets checks, with the defaults.
  Timer {
    interval: 5000
    running: !root.settingsReady
    onTriggered: root.settingsReady = true
  }

  // Asks every minute whether a check, or a failed one's retry, is due.
  Timer {
    interval: Scheduler.pollSec * 1000
    running: root.sched.settingsReady && root.sched.statusRead
    repeat: true
    triggeredOnStart: true
    onTriggered: root.send("tick")
  }

  // Each bar's local refresh, between the checks, only while the bar
  // counts an update or a release ahead of the repo: that is what a
  // refresh can take back when the app was updated elsewhere. With none,
  // the icon has nothing to get wrong, and no process starts until the
  // next check or until the panel opens.
  Timer {
    interval: Scheduler.localIntervalSec * 1000
    running: root.sched.settingsReady && root.sched.statusRead && (root.updateCount > 0 || root.aheadCount > 0)
    repeat: true
    onTriggered: root.send("localTick")
  }
}
