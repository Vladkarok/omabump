.pragma library

// When this shell runs bin/omabump-check, and with what: its checks and its
// local refreshes, as one state machine. Main.qml forwards every event that
// can start or end one to schedule(), keeps the state it returns and starts
// the process it names; it decides nothing itself. tests/scheduler.test.mjs
// drives it with scripts of events under node. Values in, values out:
// nothing here may touch QML types or Quickshell.
//
//   initial(config)          the state before any event; config holds
//                            checkScript (Main.qml's)
//   schedule(state, event)   {state, start, answer, log}
//   checking(state, nowMs)   whether a check runs, as the panel shows it
//
// Every event has a type and nowMs (Date.now() as it came):
//   settings      {ready, showCli, notify, intervalSec}: the settings as
//                 they are now, sent once at the start and on each change
//   status        {status}: status.json was read (Model.parseStatus's
//                 answer), or found missing or unreadable (null)
//   tick          the poll timer, every pollSec
//   localTick     the local timer, every localIntervalSec
//   refresh       Refresh: the button, r, a middle or right click
//   ipcRefresh    IPC refresh, throttled (answer)
//   panelOpened   the panel opened
//   checkSaid     {line}: a line the check's run said on stdout
//   checkExited   {code}: the check's run ended (noStartExit: it could
//                 not start)
//   localExited   {code}: the local refresh ended (or could not start)
//
// What schedule() returns: the new state (the old one is left as it was);
// start, the process to start now, or null: {process: "check" or "local",
// command}, never more than one, and never one that runs already; answer,
// for ipcRefresh, "ok" (a check that starts after the call is on its way,
// or starts now) or "throttled"; log, for checkExited and localExited,
// whether the run's stderr is news for the shell's log.
//
// What the state holds (initial() lists every field): the settings as the
// last settings event had them; whether status.json has been read
// (statusRead) and what it last said of a run (fileChecking, fileStartedMs,
// inventoryMs, outdated); whether the poll has ticked once (timerTicked);
// this shell's check as one phase (check: idle, deciding, waiting,
// checking), the one queued behind it (queued), the local refresh
// (localRunning) and the one asked for (localAskedMs), which waits until
// nothing stands in its way; and this shell's last check (lastCheckEndMs) and
// why it failed (errorOutcome, errorExit, errorAfterMs), which Main.qml
// words in the user's language (Model.checkErrorText).
//
// The rules, each where its event is handled below:
// - The poll's run (tick) asks bin/omabump-check --if-due, which runs a
//   check only when one is due; until it says dueWord it is no check
//   (checking), so the panel shows no "Checking…" every minute. It stays
//   out while this shell's own check runs.
// - Refresh always gets a check that starts after it: one more is queued
//   behind this shell's running check, unless that one still waits for
//   another check and so starts later anyway; otherwise the checker waits
//   for the lock (--follow), so that a check from before the request
//   (another monitor's bar, a terminal, the installer) is followed, not
//   left on.
// - A local refresh (bin/omabump-check --local) rereads the installed
//   versions offline, when the panel opens and on the local timer. A check
//   reads them too, so none is asked for while one runs; one asked for
//   otherwise runs once no check and no poll run stands in its way, unless
//   a check completes or a read of the versions comes after it meanwhile.
// - A change of Show CLI tools checks again, after this shell's own check;
//   a file of an older schema gets one check at once.

// --- the checker's protocol ---------------------------------------------------------

// How often each bar asks whether a check is due (tick).
var pollSec = 60

// How long after this shell's last check ended an IPC refresh starts none.
var ipcThrottleMs = 60000

// What bin/omabump-check exits with when it ran no check for the lock:
// it found the lock taken, or (--follow, --wait) held past its wait.
var lockBusyExit = 75

// What bin/omabump-check --if-due exits with when no check is due
// (NOT_DUE_EXIT in lib/omabump/check.py): it ran nothing and wrote nothing.
var notDueExit = 76

// What bin/omabump-check --follow exits with when a check that started
// after it was asked for, and read the CLI tools if it would, answers it
// (ANSWERED_EXIT in lib/omabump/check_lock.py):
// one that completed by the time it held the lock, or, when its wait ran
// out, the one holding the lock. It ran nothing.
var answeredExit = 77

// What Main.qml reports as the exit of a process that could not start
// (Quickshell reports none): a failed run.
var noStartExit = -1

// The words a check's run says on stdout (checkSaid): bin/omabump-check
// --follow's that its wait is over and the check starts, and --if-due's
// that a check is due and runs.
var startedWord = "started"
var dueWord = "due"

// A check's overall deadline: checkDeadlineSec, then TERM, then KILL
// killAfterSec later (timeout -k). Other waiters count on a check ending by
// then: the installer's refresh (bin/omabump-check --wait) and another
// bar's --follow run wait lockWaitSec for it, which is longer. A --follow
// run puts its check under the same deadline itself once its wait is over,
// so the deadline bounds the check alone, and a wait that gives up says so
// (lockBusyExit) instead of ending in the deadline's kill. These deadlines
// and waits are the checker's (lib/omabump/check_lock.py: CHECK_DEADLINE_SEC,
// KILL_AFTER_SEC, CHECK_WAIT_SEC, LOCAL_DEADLINE_SEC), which tests/qml.sh
// holds these copies to.
var checkDeadlineSec = 600
var killAfterSec = 10
// How long a --follow run waits for a check holding the lock: as long as
// --wait does.
var lockWaitSec = 660

// The command line of this shell's check. o.follow: wait for a check that
// holds the lock first (--follow), instead of leaving at once on it; the
// checker then runs the check under the deadline itself. Otherwise the
// run is under the deadline from the start. o.ifDue: run only when a check
// is due, by o.intervalSec (--if-due); never with o.follow, which follows
// a check that just ran (the checker refuses the two together). o.notify
// and o.showCli false pass --no-notify and --no-cli. The panel never
// passes --wait.
function checkCommand(checkScript, o) {
  var command = o.follow ? [checkScript, "--follow"]
    : ["timeout", "-k", String(killAfterSec), String(checkDeadlineSec), checkScript]
  if (!o.notify) command.push("--no-notify")
  if (!o.showCli) command.push("--no-cli")
  if (o.ifDue && !o.follow) command.push("--if-due", "--interval", String(o.intervalSec))
  return command
}

// What a check's exit means. Both "notRun" and "left" ran nothing.
// "notRun": --follow gave up on the lock (waited: it had not said
// startedWord), held past its wait by checks from before the request.
// "left": a check that started after the request answers it. A --follow
// run says so (answeredExit); a run that does not wait (the poll's, a
// queued one after a check that completed) found the lock taken, by a
// check that therefore started after the request. "notDue": the poll's or
// the panel's run found no check due. "ok" or "failed" otherwise.
function checkOutcome(exitCode, waited) {
  if (exitCode === answeredExit) return "left"
  if (exitCode === lockBusyExit) return waited ? "notRun" : "left"
  if (exitCode === notDueExit) return "notDue"
  return exitCode === 0 ? "ok" : "failed"
}

// How often each bar reads the installed versions again (localTick).
var localIntervalSec = 300

// What bin/omabump-check --local exits with besides 0 and lockBusyExit
// (full_check_exit, no_status_exit and pacman_busy_exit there).
var localFullExit = 80
var localNoStatusExit = 81
var localRetryExit = 82

// A local refresh's deadline, then KILL killAfterSec later: a check that
// finds one holding the lock waits for it that long, the KILL included.
var localDeadlineSec = 120

// The command line of a local refresh.
function localCommand(checkScript, showCli) {
  var command = ["timeout", "-k", String(killAfterSec), String(localDeadlineSec), checkScript, "--local"]
  if (!showCli) command.push("--no-cli")
  return command
}

// What a local refresh's exit means: "done"; "full", a row changed in a
// way only a check reads, or there is no status.json of a check to start
// from; "retry", pacman was in the middle of a transaction, so nothing
// changed and the next tick reads it all again (never a check meanwhile,
// which would read pacman half way); "left", a check or another local
// refresh held the lock; else "failed", which is only logged.
function localOutcome(exitCode) {
  if (exitCode === 0) return "done"
  if (exitCode === localFullExit || exitCode === localNoStatusExit) return "full"
  if (exitCode === localRetryExit) return "retry"
  return exitCode === lockBusyExit ? "left" : "failed"
}

// The slack every bar allows a run that started at about the same time
// (DUE_SLACK_SEC and run_recent in lib/omabump/state.py, which decide when a
// check is due).
var dueSlackSec = 30

// Whether the local timer's refresh is due. Every monitor's bar runs one,
// so installed versions read less than an interval (less dueSlackSec)
// ago, by another bar's refresh or by a check (inventoryAt), are recent
// enough. A time ahead of the clock proves nothing.
function localDue(nowMs, inventoryMs, intervalSec) {
  var age = nowMs - inventoryMs
  return !(inventoryMs > 0 && age >= 0 && age < (intervalSec - dueSlackSec) * 1000)
}

// A run from a terminal marks status.json as in progress too. A run killed
// half way leaves that mark behind, so one older than staleMs no longer
// counts and Refresh comes back.
var staleMs = 10 * 60 * 1000

// --- the state ----------------------------------------------------------------------

function initial(config) {
  return {
    checkScript: String(config.checkScript),
    // The settings, as the last settings event had them. showCli is null
    // until the first, which no change of it can precede.
    settingsReady: false, showCli: null, notify: true, intervalSec: 3600,
    // status.json has been read, or found missing: the poll, the panel and
    // the local refresh wait for it. What it last said of a run: one in
    // progress since fileStartedMs, and when the installed versions were
    // last read (inventoryAt), by a check or a local refresh.
    statusRead: false, fileChecking: false, fileStartedMs: 0, inventoryMs: 0,
    // It is of an older schemaVersion, and the one check that writes it
    // anew was started (outdatedAsked).
    outdated: false, outdatedAsked: false,
    // The poll has ticked once, with the settings the bar handed over.
    timerTicked: false,
    // This shell's check: "idle"; "deciding", the poll's or the panel's
    // run before it says dueWord (it may find none due); "waiting", a
    // --follow run that has not said startedWord (another check holds the
    // lock); "checking", a check under way since checkingMs, when it is
    // about to read the installed versions. Asked for at checkAskedMs, for
    // a Refresh or not (checkForRefresh).
    check: "idle", checkForRefresh: false, checkAskedMs: 0, checkingMs: 0,
    // One more check to run after it: "refresh" for a Refresh, "other" for
    // Show CLI tools or a local refresh alone, "" for none.
    queued: "",
    // A Refresh (or IPC refresh) came while the run waited: the check it
    // starts answers that one, but a check that answers the run (it started
    // after the run was asked for, answeredExit) may have started before
    // it, and then one more Refresh runs after it.
    refreshWhileWaiting: false,
    // The check a local refresh asked for while the run was deciding: it
    // runs after that run only when none was due.
    checkAfterDue: false,
    // The local refresh runs, and when one was asked for that has not run
    // yet (localAskedMs, 0 for none).
    localRunning: false, localAskedMs: 0,
    // When this shell's last check ended, not counting a run that never
    // took the lock; IPC refresh is throttled on it.
    lastCheckEndMs: 0,
    // This shell's own check failed, or gave up waiting for the lock: the
    // outcome (checkOutcome's) and the exit of the run that did, "" for
    // none, until a run that started after errorAfterMs completes, from
    // here or anywhere else (the status event).
    errorOutcome: "", errorExit: 0, errorAfterMs: 0
  }
}

// Whether a check runs, as the panel shows it: this shell's, once it is
// one (not while it decides), or one status.json marks as in progress,
// unless that mark is older than staleMs.
function checking(state, nowMs) {
  return state.check === "waiting" || state.check === "checking"
    || state.fileChecking && nowMs - state.fileStartedMs < staleMs
}

function schedule(state, event) {
  var s = {}
  for (var key in state) s[key] = state[key]
  var out = { state: s, start: null, answer: "", log: false }
  var now = event.nowMs
  switch (event.type) {
  case "settings": onSettings(s, out, now, event); break
  case "status": onStatus(s, out, now, event.status); break
  case "tick":
    // The poll runs only once the settings and status.json are in.
    if (!s.settingsReady || !s.statusRead) break
    s.timerTicked = true
    if (s.check === "idle") runDue(s, out, now)
    break
  case "localTick":
    // Unless another bar's local refresh or a check read the versions
    // recently.
    if (localDue(now, s.inventoryMs, localIntervalSec)) localRefresh(s, out, now)
    break
  case "refresh": refresh(s, out, now); break
  case "ipcRefresh": onIpcRefresh(s, out, now); break
  case "panelOpened": onPanelOpened(s, out, now); break
  case "checkSaid":
    if (s.check === "waiting" && event.line === startedWord || s.check === "deciding" && event.line === dueWord) {
      s.check = "checking"
      s.checkingMs = now
      // The check starting now answers a Refresh that came while it waited.
      s.refreshWhileWaiting = false
    }
    break
  case "checkExited": onCheckExited(s, out, now, event.code); break
  case "localExited": onLocalExited(s, out, now, event.code); break
  }
  return out
}

// --- the events ---------------------------------------------------------------------

// A check started before a change of Show CLI tools runs with the old
// setting: this shell's own, and one from a terminal or the installer too,
// since bin/omabump-check reads showCli from shell.json itself. Turned on,
// such a run lists no CLI rows, so one more starts after it: behind this
// shell's own check it is queued; otherwise it waits for the lock. Each
// monitor's copy of the widget does the same, and their checkers then reach
// the lock together: the first to take it runs for all and the others
// leave on it. It is not a Refresh's run: an IPC refresh during it still
// gets one after it. Turned off, the run keeps status.json free of CLI
// rows; Model.parseStatus leaves them out meanwhile. Before the poll's
// first tick (the bar is still handing the settings over), that tick reads
// the setting as it is then.
function onSettings(s, out, now, e) {
  var wasReady = s.settingsReady, cliWas = s.showCli
  s.settingsReady = !!e.ready
  s.showCli = !!e.showCli
  s.notify = !!e.notify
  s.intervalSec = Number(e.intervalSec)
  if (s.settingsReady && !wasReady) checkOutdated(s, out, now)
  if (cliWas !== null && s.showCli !== cliWas && s.settingsReady && s.timerTicked) {
    if (s.check !== "idle") queue(s, "other")
    else startCheck(s, out, now, "waiting", false)
  }
}

// status.json was read (status, Model.parseStatus's answer) or found
// missing or unreadable (null).
function onStatus(s, out, now, status) {
  s.statusRead = true
  if (!status) return
  s.fileChecking = status.checking === true
  s.fileStartedMs = Number(status.startedMs) || 0
  s.inventoryMs = Number(status.inventoryMs) || 0
  // A run that started after this shell's failed one, and completed, has
  // the answer that one could not give. startedAt has whole seconds, so a
  // run in that same second does not count.
  if (s.errorOutcome !== "" && !status.checking && status.runError === "" && s.fileStartedMs > s.errorAfterMs)
    s.errorOutcome = ""
  // The installed versions were read after the local refresh was asked
  // for (inventoryAt has whole seconds too): that one is answered.
  if (s.localAskedMs && s.inventoryMs > s.localAskedMs) s.localAskedMs = 0
  s.outdated = !status.current && status.older === true
  if (status.current) s.outdatedAsked = false
  checkOutdated(s, out, now)
  runLocal(s, out, now)
}

// A status.json of an older schemaVersion (the release before this one
// left it) gets one check, which writes it anew, once the settings are in,
// rather than wait for a due one: the last attempt the older checker noted
// can put that an interval off. It takes no wait for the lock: a check
// holding it (another bar's, on the same file) writes the file anew
// itself, and this one leaves on it. When the one holding it is an older
// checker (still running when this release came in), the file it writes is
// of the older schema again: the poll's --if-due run finds such a file due
// at once, whatever the last attempt says, so a check of this release
// writes it within a minute of the lock going free. A file of a newer
// schemaVersion (a checker newer than this panel, until the shell
// restarts) gets none: the check would write the same.
function checkOutdated(s, out, now) {
  if (!s.outdated || s.outdatedAsked || !s.settingsReady || s.check !== "idle") return
  s.outdatedAsked = true
  startCheck(s, out, now, "checking", false)
}

// Refresh (click, r, IPC) always gets a check that starts after it. While
// this shell's own check runs, one more is queued for when it ends, unless
// that one is still waiting for another check and so starts later anyway.
// Otherwise it waits for the lock: a check already running (another
// monitor's bar, a terminal, the installer) may have read versions from
// before the request, and this one then runs after it instead of leaving
// at once on the lock. With the lock free it runs at once.
function refresh(s, out, now) {
  if (!s.settingsReady) return
  if (s.check === "idle") startCheck(s, out, now, "waiting", true)
  else if (s.check === "waiting") s.refreshWhileWaiting = true
  else queue(s, "refresh")
}

// Anything on the session bus can call IPC refresh, so it may not keep
// this shell checking back to back. A check that starts after the call is
// on its way already (queued, or the run waiting for another check to end,
// with one more after it when that run is answered: refreshWhileWaiting):
// that one answers it. Throttled, starting nothing: this shell's own check for a
// Refresh runs past its wait, or its last check ended less than
// ipcThrottleMs ago with none running now (a clock set back reads as just
// now). Else as Refresh: queued behind the poll's check or one for a Show
// CLI tools change, and after another's (a terminal's, another monitor's)
// when one runs.
function onIpcRefresh(s, out, now) {
  out.answer = "ok"
  if (s.queued !== "") return
  if (s.check === "waiting") {
    s.refreshWhileWaiting = true
    return
  }
  if (s.check !== "idle" && s.checkForRefresh
      || !checking(s, now) && now - s.lastCheckEndMs < ipcThrottleMs) {
    out.answer = "throttled"
    return
  }
  refresh(s, out, now)
}

// The panel opened: it shows what is installed now, by the poll's check
// when one is due, else by a local refresh after it. Nothing while a
// check runs, which reads the installed versions too.
function onPanelOpened(s, out, now) {
  if (!s.settingsReady || !s.statusRead) return
  if (checking(s, now)) return
  if (s.check === "idle") runDue(s, out, now)
  localRefresh(s, out, now)
}

// The checker replaces status.json with a rename, which a watch on the old
// inode can miss: Main.qml reads it back after every run.
function onCheckExited(s, out, now, code) {
  if (s.check === "idle") return
  var outcome = checkOutcome(code, s.check === "waiting")
  var check = s.checkAfterDue
  // Answered before it said startedWord, by a check that may have started
  // before a Refresh that came while it waited: one more for that one.
  var again = s.refreshWhileWaiting && outcome === "left"
  s.refreshWhileWaiting = false
  s.check = "idle"
  s.checkForRefresh = false
  s.checkAfterDue = false
  if (outcome === "notRun") {
    // Nothing ran: this shell's last check and when it ended stand, and
    // the Refresh says it was not done rather than pass for one that was.
    // The check that held the lock started before it was asked for, so
    // only a later one clears that.
    s.errorOutcome = outcome
    s.errorExit = code
    s.errorAfterMs = s.checkAskedMs
  } else if (outcome !== "left" && outcome !== "notDue") {
    // A check that completed clears it ("ok" words as none).
    s.errorOutcome = outcome === "ok" ? "" : outcome
    s.errorExit = code
    s.lastCheckEndMs = now
    s.errorAfterMs = now
  }
  // A run that left on the lock, or found no check due, changes neither
  // the error nor lastCheckEndMs: the check holding the lock answers, and
  // clears an error by the same rule as any other's (onStatus). Its lines
  // on stderr are for a terminal; here they are no news (with two bars,
  // one copy leaves on every tick), so they stay out of the shell's log.
  out.log = outcome !== "left" && outcome !== "notDue"
  // A check that completed read the installed versions after a local
  // refresh asked for before it was under way (while it decided, or
  // before it started); one asked for later (while a local refresh ran)
  // still runs.
  if (outcome === "ok" && s.localAskedMs && s.localAskedMs <= s.checkingMs) s.localAskedMs = 0
  // The check a local refresh asked for while this run decided, when it
  // found none due.
  if (check && outcome === "notDue") queue(s, "other")
  // The queued run waits for the lock unless this check completed: that
  // one's checker took the lock with none held (it never waits) and kept it
  // until it ended, which was after the request that queued the run, so a
  // check holding the lock now took it later and answers that; the queued
  // run then leaves on it instead of running a second check after it.
  // After any other end, a check from before the request may hold the
  // lock (one that failed may have failed before it took it).
  if (again) queue(s, "refresh")
  if (s.queued !== "") startCheck(s, out, now, outcome === "ok" ? "checking" : "waiting", s.queued === "refresh")
  runLocal(s, out, now)
}

// A failure is only logged: a refresh that left on the lock, or found
// pacman mid-transaction, has its next tick. The check a refresh asks for
// ("full") runs as the poll's would, with the lock deciding who runs it,
// unless this shell's own check runs: that one takes the lock after the
// refresh let go of it (a check that finds a local refresh holding the
// lock waits for it), so it reads what the refresh found. Behind the
// poll's run, which may find none due, it waits for that one's answer
// (checkAfterDue). Never one per bar: the other bars' refreshes left on
// the lock, or ran after this one and found the rows as it left them.
function onLocalExited(s, out, now, code) {
  if (!s.localRunning) return
  var outcome = localOutcome(code)
  s.localRunning = false
  out.log = outcome === "failed"
  if (outcome === "full") {
    if (s.check === "idle") startCheck(s, out, now, "checking", false)
    else if (s.check === "deciding") s.checkAfterDue = true
  }
  runLocal(s, out, now)
}

// --- the transitions ----------------------------------------------------------------

// The poll's check, or the retry of one that failed, when one is due:
// bin/omabump-check --if-due decides, under its lock, from status.json's
// times, which every bar shares, and exits notDueExit otherwise. A check
// holding the lock is the one that was due, and this one leaves on it.
function runDue(s, out, now) {
  startCheck(s, out, now, "deciding", false)
}

// A run of this shell's check, in its first phase: "waiting" waits for a
// check that holds the lock now (--follow) instead of leaving at once on
// it, as the poll's run does; "deciding" is the poll's or the panel's
// (runDue), which the checker runs only when one is due; "checking" neither.
// forRefresh: a Refresh's, with or without the wait. The check never waits
// for another after that (no --wait): a --follow run that finds, once it
// holds the lock, that a check started after the request has completed
// (another bar's Refresh, or the poll's) leaves the answer to that one
// (answeredExit, checkOutcome's "left"); else it checks, under the lock it
// waited for, so that every other run waiting with it finds this check
// done. A local refresh holding the lock is no check: the checker waits
// for it to end.
function startCheck(s, out, now, phase, forRefresh) {
  s.queued = ""
  s.refreshWhileWaiting = false
  s.check = phase
  s.checkForRefresh = forRefresh
  s.checkAskedMs = now
  s.checkingMs = phase === "checking" ? now : 0
  out.start = { process: "check", command: checkCommand(s.checkScript,
    { follow: phase === "waiting", ifDue: phase === "deciding", intervalSec: s.intervalSec, notify: s.notify,
      showCli: s.showCli }) }
}

// One more check after the running one; a Refresh's stays a Refresh's.
function queue(s, kind) {
  if (s.queued !== "refresh") s.queued = kind
}

// A local refresh reads the installed versions again, from pacman and
// mise, without the network, in a second or so. Apps are updated outside
// Omabump (Omarchy's wrappers run mise up on launch, omarchy update runs
// pacman), and until the next check a row would offer an Update that is
// already installed. It holds the checker's lock, so no check runs beside
// it, and leaves at once when the lock is taken (lockBusyExit). It never
// moves checkedAt or startedAt, so the poll's check stays due as it was,
// and it is none of this shell's checks: the error, lastCheckEndMs and
// Refresh do not see it.
//
// A request while a check runs is none: the check reads the installed
// versions too. Otherwise it stands (localAskedMs) until it runs, or until
// the versions are read after it: by this shell's check that completes, or
// by any run whose inventoryAt comes later (onStatus). A request while one
// runs gets one more after it.
function localRefresh(s, out, now) {
  if (!s.settingsReady || !s.statusRead) return
  if (!s.localRunning && checking(s, now)) return
  if (!s.localAskedMs) s.localAskedMs = now
  runLocal(s, out, now)
}

// The local refresh asked for, once nothing is in its way: none runs, no
// check runs (as status.json last said), and this shell's poll run, which
// holds the lock or is about to, has ended (it may run a check, which
// answers the request).
function runLocal(s, out, now) {
  if (!s.localAskedMs || !s.settingsReady || !s.statusRead || s.localRunning
      || s.check !== "idle" || checking(s, now)) return
  s.localAskedMs = 0
  s.localRunning = true
  out.start = { process: "local", command: localCommand(s.checkScript, s.showCli) }
}
