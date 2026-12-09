// Tests for Scheduler.js, when this shell runs bin/omabump-check: scripts
// of events as Main.qml forwards them (the settings, status.json read, the
// timers, Refresh, IPC, the panel opening, a run's words and its exit),
// each with what the scheduler starts. Where its command lines, exits and
// words meet the real checker is tests/qml.sh's. Prints TAP, which
// tests/model.sh hands to tests/run; exits non-zero when any test fails.
import assert from "node:assert/strict"
import fs from "node:fs"
import path from "node:path"
import { loadModel, root } from "./model.mjs"
import { test, same, done } from "./tap.mjs"

const s = loadModel("Scheduler.js")
const T0 = Date.parse("2026-12-09T12:00:00Z")
const config = { checkScript: "/c" }

// status.json as Model.parseStatus reads it: a check's that completed,
// with fields over it.
function status(fields) {
  return Object.assign({ current: true, older: false, checking: false, startedMs: 0, inventoryMs: 0, runError: "" }, fields)
}

// What a step started, in a word: "-" for nothing, "local", or "check"
// with "wait" (--follow) and "if-due" (--if-due); for ipc, its
// answer first ("ok: check wait").
function word(r) {
  let w = "-"
  if (r.start && r.start.process === "local") w = "local"
  else if (r.start) {
    const c = Array.from(r.start.command)
    w = ["check", c.includes("--follow") ? "wait" : "", c.includes("--if-due") ? "if-due" : ""].filter(Boolean).join(" ")
  }
  return r.answer ? r.answer + (r.start ? ": " + w : "") : w
}

// A step of a script, as Main.qml would send it:
//   ready, cli on, cli off, notify off, interval <sec>   a settings event
//   status [old|newer|none|checking|failed]              status.json read
//   tick, localTick, refresh, ipc, opened                the timers, the keys
//   said <line>, exit <code>, local exit <code>          the processes
// A leading "+<n>s " or "+<n>m " moves the clock by that much first (1 s
// otherwise); an object is the event itself, its nowMs filled in.
function eventOf(step, w) {
  if (typeof step === "object") return Object.assign({}, step)
  let m
  if (step === "ready") w.settings.ready = true
  else if ((m = /^cli (on|off)$/.exec(step))) w.settings.showCli = m[1] === "on"
  else if (step === "notify off") w.settings.notify = false
  else if ((m = /^interval (\d+)$/.exec(step))) w.settings.intervalSec = Number(m[1])
  if (/^(ready|cli |notify |interval )/.test(step)) return Object.assign({ type: "settings" }, w.settings)
  if ((m = /^status ?(.*)$/.exec(step))) {
    const kinds = {
      "": status({ startedMs: w.now - 5000 }),
      old: status({ current: false, older: true }),
      newer: status({ current: false, older: false }),
      none: null,
      checking: status({ checking: true, startedMs: w.now }),
      failed: status({ startedMs: w.now - 5000, runError: "killed" })
    }
    assert.ok(m[1] in kinds, `no status ${m[1]}`)
    return { type: "status", status: kinds[m[1]] }
  }
  if (["tick", "localTick", "refresh", "panelOpened"].includes(step)) return { type: step }
  if (step === "ipc") return { type: "ipcRefresh" }
  if (step === "opened") return { type: "panelOpened" }
  if ((m = /^said (.*)$/.exec(step))) return { type: "checkSaid", line: m[1] }
  if ((m = /^exit (-?\d+)$/.exec(step))) return { type: "checkExited", code: Number(m[1]) }
  if ((m = /^local exit (-?\d+)$/.exec(step))) return { type: "localExited", code: Number(m[1]) }
  throw new Error(`no step ${step}`)
}

// A world: the scheduler's state, the clock and the settings Main.qml
// would send. step() plays one event and returns the scheduler's whole
// answer; play() a script of [step, word] pairs, flat, checked as a whole
// so that a failure shows every step.
function world() {
  const w = {
    state: s.initial(config), now: T0,
    settings: { ready: false, showCli: true, notify: true, intervalSec: 3600 },
    step(step) {
      let m = typeof step === "string" && /^\+(\d+)([sm]) (.*)$/.exec(step)
      w.now += m ? Number(m[1]) * (m[2] === "m" ? 60000 : 1000) : 1000
      const event = eventOf(m ? m[3] : step, w)
      event.nowMs = w.now
      const before = JSON.stringify(w.state)
      const r = s.schedule(w.state, event)
      assert.equal(JSON.stringify(w.state), before, "schedule() left the state it was given as it was")
      w.state = r.state
      return r
    },
    play(script) {
      const steps = script.filter((_, i) => i % 2 === 0), want = script.filter((_, i) => i % 2 === 1)
      same(steps.map(step => `${typeof step === "string" ? step : step.type} → ${word(w.step(step))}`),
        steps.map((step, i) => `${typeof step === "string" ? step : step.type} → ${want[i]}`))
      return w
    },
    checking() { return s.checking(w.state, w.now) }
  }
  // The settings as they are at the start: Main.qml's Component.onCompleted.
  w.step({ type: "settings", ready: false, showCli: true, notify: true, intervalSec: 3600 })
  return w
}
// A world past its start: the settings in, status.json read, the poll's
// first run found no check due.
function started() {
  return world().play(["ready", "-", "status", "-", "tick", "check if-due", "exit 76", "-"])
}

// --- the checker's protocol ---------------------------------------------------------

test("the checker's protocol: its exits, its words, and a deadline that ends a check before anyone stops waiting for it", () => {
  same([s.lockBusyExit, s.notDueExit, s.answeredExit, s.noStartExit, s.localFullExit, s.localNoStatusExit,
    s.localRetryExit], [75, 76, 77, -1, 80, 81, 82])
  // --follow's answer, whether it said startedWord or not, is the check
  // that started after the request: nothing ran, and that one answers.
  same([s.checkOutcome(77, true), s.checkOutcome(77, false)], ["left", "left"])
  same([s.startedWord, s.dueWord, s.checkDeadlineSec, s.killAfterSec, s.lockWaitSec, s.localDeadlineSec],
    ["started", "due", 600, 10, 660, 120])
  same([s.pollSec, s.localIntervalSec, s.ipcThrottleMs, s.staleMs], [60, 300, 60000, 600000])
  assert.ok(s.checkDeadlineSec + s.killAfterSec <= s.lockWaitSec)
})

test("checkCommand: the checker under the deadline, its flags by the settings", () => {
  const o = { follow: false, ifDue: false, intervalSec: 3600, notify: true, showCli: true }
  same(s.checkCommand("/c", o), ["timeout", "-k", "10", "600", "/c"])
  same(s.checkCommand("/c", Object.assign({}, o, { notify: false, showCli: false })),
    ["timeout", "-k", "10", "600", "/c", "--no-notify", "--no-cli"])
  same(s.checkCommand("/c", Object.assign({}, o, { ifDue: true, intervalSec: 900 })),
    ["timeout", "-k", "10", "600", "/c", "--if-due", "--interval", "900"])
})

test("checkCommand: a wait for the lock is the checker's (--follow), which sets the deadline after it; never --wait", () => {
  const o = { follow: true, ifDue: false, intervalSec: 3600, notify: true, showCli: false }
  same(s.checkCommand("/c", o), ["/c", "--follow", "--no-cli"])
  for (const follow of [false, true]) for (const ifDue of [false, true]) for (const flag of [false, true]) {
    const command = s.checkCommand("/c", { follow, ifDue, intervalSec: 60, notify: flag, showCli: flag })
    assert.ok(!command.includes("--wait"), JSON.stringify(command))
    assert.equal(command[0] === "timeout", !follow, JSON.stringify(command))
    assert.ok(!(command.includes("--follow") && command.includes("--if-due")), JSON.stringify(command))
  }
})

test("localCommand: the local refresh under its own deadline", () => {
  same([s.localCommand("/c", true), s.localCommand("/c", false)],
    [["timeout", "-k", "10", "120", "/c", "--local"], ["timeout", "-k", "10", "120", "/c", "--local", "--no-cli"]])
})

// --- the poll -----------------------------------------------------------------------

test("start: nothing before the settings and status.json are in; then the poll's run asks whether a check is due", () => {
  world().play(["tick", "-", "refresh", "-", "ipc", "ok", "opened", "-", "localTick", "-", "status", "-", "tick", "-",
    "ready", "-", "tick", "check if-due"])
})

test("start: status.json missing reads as read, and the poll then runs", () => {
  world().play(["ready", "-", "status none", "-", "tick", "check if-due"])
})

test("poll: the run is no check until it says due, then shows as one until it ends", () => {
  const w = started()
  w.play(["+59s tick", "check if-due"])
  assert.equal(w.checking(), false)
  w.play(["said due", "-"])
  assert.equal(w.checking(), true)
  w.play(["+20s tick", "-", "exit 0", "-"])
  assert.equal(w.checking(), false)
  w.play(["+1m tick", "check if-due", "exit 76", "-"])
})

test("poll: the commands carry the settings as the last settings event had them", () => {
  const w = started()
  w.play(["notify off", "-", "interval 900", "-"])
  same(w.step("+1m tick").start, { process: "check",
    command: ["timeout", "-k", "10", "600", "/c", "--no-notify", "--if-due", "--interval", "900"] })
  w.play(["exit 76", "-"])
  same(w.step("refresh").start.command,
    ["/c", "--follow", "--no-notify"])
})

test("poll: a failed check is retried by the checker's --if-due, every poll asks", () => {
  const w = started().play(["+1m tick", "check if-due", "said due", "-", "exit 1", "-"])
  same([w.state.errorOutcome, w.state.errorExit], ["failed", 1])
  w.play(["+1m tick", "check if-due", "exit 76", "-", "+4m tick", "check if-due", "said due", "-", "exit 0", "-"])
  same(w.state.errorOutcome, "")
})

// --- the panel and the local refresh --------------------------------------------------

test("panel: opened during the poll's run, which leaves on the lock (exit 75): a local refresh follows", () => {
  started().play(["+1m tick", "check if-due", "opened", "-", "exit 75", "local", "local exit 0", "-"])
})

test("panel: opened during the poll's run that finds none due: a local refresh follows; one that completed a check: none", () => {
  started().play(["+1m tick", "check if-due", "opened", "-", "exit 76", "local"])
  started().play(["+1m tick", "check if-due", "opened", "-", "said due", "-", "exit 0", "-"])
})

test("panel: opened during the poll's run that fails, maybe before it read the versions: a local refresh follows", () => {
  started().play(["+1m tick", "check if-due", "opened", "-", "said due", "-", "exit 124", "local"])
  started().play(["+1m tick", "check if-due", "opened", "-", `exit ${s.noStartExit}`, "local"])
})

test("panel: the request waits while the failed run's file still says checking, and runs once it says otherwise", () => {
  const w = started().play(["+1m tick", "check if-due", "opened", "-", "said due", "-"])
  const runStart = w.now - 2000
  // The run's own writes while it checks keep the last inventoryAt.
  w.play([{ type: "status", status: status({ checking: true, startedMs: runStart }) }, "-", "exit 1", "-",
    { type: "status", status: status({ startedMs: runStart, inventoryMs: runStart, runError: "exit 1" }) }, "local"])
})

test("panel: opened during the poll's run that leaves on another bar's check: after it, unless that one read later", () => {
  // The other bar's check started before the panel opened: it may have
  // read the versions before; a local refresh follows it.
  let w = started().play(["+1m tick", "check if-due", "opened", "-"])
  const opened = w.now
  w.play([{ type: "status", status: status({ checking: true, startedMs: opened - 3000 }) }, "-", "exit 75", "-",
    { type: "status", status: status({ startedMs: opened - 3000, inventoryMs: opened - 3000 }) }, "local"])
  // It started after: it read them later, and answers the request.
  w = started().play(["+1m tick", "check if-due", "opened", "-"])
  const after = w.now + 2000
  w.play([{ type: "status", status: status({ checking: true, startedMs: after }) }, "-", "exit 75", "-",
    { type: "status", status: status({ startedMs: after, inventoryMs: after }) }, "-", "+5m localTick", "local"])
})

// A pseudo-random generator, seeded, so that a failure plays again.
function random(seed) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

test("random scripts: a local refresh asked for runs once nothing stands in its way, or is answered by a later read", () => {
  const steps = ["tick", "localTick", "refresh", "ipc", "opened", "said due", "said started", "exit 0", "exit 1",
    "exit 75", "exit 76", `exit ${s.noStartExit}`, "local exit 0", "local exit 80", "local exit 75", "local exit 82",
    "cli off", "cli on", "status", "status old", "status none", "+5m localTick", "+2m tick"]
  for (let n = 0; n < 300; n++) {
    const next = random(n + 1)
    const w = started()
    const script = []
    for (let i = 0; i < 40; i++) {
      let step = steps[Math.floor(next() * steps.length)]
      // status.json as a run of some bar wrote it: in progress or done,
      // started and its versions read a little before or after now.
      if (step === "status" && next() < 0.7) {
        const at = w.now + Math.round((next() - 0.5) * 20) * 1000
        step = { type: "status", status: status({ checking: next() < 0.5, startedMs: at, inventoryMs: at }) }
      }
      script.push(typeof step === "string" ? step : JSON.stringify(step.status))
      const asked = w.state.localAskedMs
      const r = w.step(step)
      const st = w.state
      const where = `script ${n + 1}: ${script.join(", ")}`
      // Nothing stands in its way: it runs now.
      assert.ok(!(st.localAskedMs && st.settingsReady && st.statusRead && !st.localRunning && st.check === "idle"
        && !s.checking(st, w.now)), `a local refresh waits for nothing: ${where}`)
      // A request ends only by running, by this shell's check completing,
      // or by a read of the versions after it.
      if (asked && !st.localAskedMs) {
        const ran = r.start && r.start.process === "local"
        const checked = step === "exit 0"
        const read = typeof step === "object" && step.status && step.status.inventoryMs > asked
        assert.ok(ran || checked || read, `a local refresh was dropped: ${where}`)
      }
    }
  }
})

test("panel: opened with nothing running asks for the due check, then reads the installed versions when none was due", () => {
  started().play(["opened", "check if-due", "exit 76", "local", "local exit 0", "-"])
  started().play(["opened", "check if-due", "said due", "-", "exit 0", "-"])
})

test("panel: opened while a check runs (this shell's or one status.json marks): nothing", () => {
  started().play(["+1m tick", "check if-due", "said due", "-", "opened", "-", "exit 0", "-"])
  started().play(["status checking", "-", "opened", "-", "localTick", "-"])
})

test("panel: a mark of a run in progress older than staleMs no longer counts", () => {
  const w = started().play(["status checking", "-"])
  assert.equal(w.checking(), true)
  w.play(["+10m opened", "check if-due"])
})

test("local: due unless run_recent has the last inventory recent (tests/shared-rules.json)", () => {
  const shared = JSON.parse(fs.readFileSync(path.join(root, "tests", "shared-rules.json"), "utf8"))
  same(shared.recent.map(c => {
    const w = started()
    w.now = c.nowSec * 1000 - 1000
    w.play([{ type: "status", status: status({ inventoryMs: c.lastSec !== null ? c.lastSec * 1000 : 0 }) }, "-"])
    w.now = c.nowSec * 1000 - 1000
    return word(w.step("localTick")) === "local"
  }), shared.recent.map(c => !c.recent))
})

test("local: a request while one runs gets one more after it", () => {
  started().play(["localTick", "local", "+5m localTick", "-", "opened", "check if-due", "local exit 0", "-",
    "exit 76", "local", "local exit 0", "-"])
  started().play(["localTick", "local", "+5m localTick", "-", "local exit 0", "local", "local exit 0", "-"])
})

test("local: asked for while one runs and a check is under way: the check, which read before, does not answer it", () => {
  started().play(["localTick", "local", "refresh", "check wait", "said started", "-", "+5m localTick", "-",
    "exit 0", "-", "local exit 0", "local"])
  // Asked for before the check was under way: the check answers it.
  started().play(["localTick", "local", "refresh", "check wait", "+5m localTick", "-", "said started", "-",
    "exit 0", "-", "local exit 0", "-"])
})

test("local: exit 80 or 81 asks for a full check, which runs at once with no wait", () => {
  started().play(["localTick", "local", "local exit 80", "check", "exit 0", "-"])
  started().play(["localTick", "local", "local exit 81", "check", "exit 75", "-"])
})

test("local: done, retry (pacman mid-transaction), left and failed ask for nothing", () => {
  for (const code of [0, 82, 75, 1, 124])
    started().play(["localTick", "local", `local exit ${code}`, "-", "tick", "check if-due"])
})

test("local: exit 80 behind the poll's undecided run waits for its answer; none due, the check runs after it, waiting", () => {
  started().play(["localTick", "local", "+1m tick", "check if-due", "local exit 80", "-", "exit 76", "check wait", "exit 0", "-"])
})

test("local: exit 80 behind a run that turned out a check needs nothing more: that one read after the refresh", () => {
  started().play(["localTick", "local", "+1m tick", "check if-due", "local exit 80", "-", "said due", "-", "exit 0", "-"])
  started().play(["localTick", "local", "+1m tick", "check if-due", "said due", "-", "local exit 80", "-", "exit 0", "-"])
  started().play(["localTick", "local", "+1m tick", "check if-due", "local exit 80", "-", "exit 75", "-"])
})

test("local: exit 80 with a pending request: the check runs, and the request is dropped (the check reads the versions)", () => {
  started().play(["localTick", "local", "+5m localTick", "-", "local exit 80", "check", "exit 0", "-"])
})

test("local: the command follows Show CLI tools", () => {
  const w = started().play(["cli off", "check wait", "said started", "-", "exit 0", "-"])
  same(w.step("+5m localTick").start, { process: "local", command: ["timeout", "-k", "10", "120", "/c", "--local", "--no-cli"] })
})

// --- Refresh ------------------------------------------------------------------------

test("refresh: with nothing running, a check that waits for any check holding the lock", () => {
  const w = started().play(["refresh", "check wait"])
  assert.equal(w.checking(), true)
  w.play(["said started", "-", "exit 0", "-"])
})

test("refresh: pressed while the poll's run runs, one more after it; it waits unless that one completed a check", () => {
  started().play(["+1m tick", "check if-due", "refresh", "-", "said due", "-", "exit 0", "check", "exit 0", "-"])
  started().play(["+1m tick", "check if-due", "refresh", "-", "exit 76", "check wait", "exit 0", "-"])
  started().play(["+1m tick", "check if-due", "refresh", "-", "exit 75", "check wait", "exit 0", "-"])
  started().play(["+1m tick", "check if-due", "refresh", "-", "said due", "-", "exit 1", "check wait"])
})

test("refresh: pressed again while its run still waits for another check: nothing more, that run starts after it", () => {
  started().play(["refresh", "check wait", "refresh", "-", "refresh", "-", "said started", "-", "exit 0", "-"])
})

test("refresh: pressed while its run checks: one more after it, once", () => {
  started().play(["refresh", "check wait", "said started", "-", "refresh", "-", "refresh", "-", "exit 0", "check", "exit 0", "-"])
})

test("refresh: a wait that gave up (exit 75 before started) ran nothing, and says so until a later run completes", () => {
  const w = started().play(["refresh", "check wait"])
  const asked = w.now
  w.play(["+11m exit 75", "-"])
  same([w.state.errorOutcome, w.state.errorExit, w.state.errorAfterMs], ["notRun", 75, asked])
  // The check that held the lock started before the Refresh: no answer.
  w.play([{ type: "status", status: status({ startedMs: asked - 60000 }) }, "-"])
  same(w.state.errorOutcome, "notRun")
  // Still running, or killed: no answer either.
  w.play([{ type: "status", status: status({ startedMs: asked + 1000, checking: true }) }, "-"])
  w.play([{ type: "status", status: status({ startedMs: asked + 1000, runError: "killed" }) }, "-"])
  same(w.state.errorOutcome, "notRun")
  // A run in the same second as the request does not count; one after it does.
  w.play([{ type: "status", status: status({ startedMs: asked }) }, "-"])
  same(w.state.errorOutcome, "notRun")
  w.play([{ type: "status", status: status({ startedMs: asked + 1000 }) }, "-"])
  same(w.state.errorOutcome, "")
})

test("refresh: answered by a check that started after it (exit 77) ran nothing: no error, no log, the last check stands", () => {
  const w = started().play(["refresh", "check wait"])
  const before = [w.state.lastCheckEndMs, w.state.errorOutcome]
  const out = w.step("+2m exit 77")
  same([out.log, w.state.check, w.state.lastCheckEndMs, w.state.errorOutcome], [false, "idle", ...before])
  // A Refresh pressed while it waited runs after it, and waits in turn:
  // the check that answered the first may have started before it. So does
  // an IPC refresh. One the run's own check answers (it said started after
  // the press) runs nothing more, and neither does one after a wait that
  // gave up.
  started().play(["refresh", "check wait", "refresh", "-", "exit 77", "check wait", "said started", "-", "exit 0", "-"])
  started().play(["refresh", "check wait", "ipc", "ok", "exit 77", "check wait"])
  started().play(["refresh", "check wait", "refresh", "-", "said started", "-", "exit 77", "-"])
  started().play(["refresh", "check wait", "refresh", "-", "+11m exit 75", "-"])
})

test("errors: a failed check says so until a check completes; a run that left on the lock or found none due keeps it", () => {
  const w = started().play(["refresh", "check wait", "said started", "-", "exit 3", "-"])
  same([w.state.errorOutcome, w.state.errorExit], ["failed", 3])
  w.play(["+1m tick", "check if-due", "exit 75", "-", "+1m tick", "check if-due", "exit 76", "-"])
  same(w.state.errorOutcome, "failed")
  w.play(["+5m tick", "check if-due", "said due", "-", "exit 0", "-"])
  same([w.state.errorOutcome, w.state.errorExit], ["", 0])
})

test("errors: only a run that read nothing keeps its stderr out of the log; a local refresh logs only a failure", () => {
  const logged = (w, steps) => steps.map(step => w.step(step).log)
  same(logged(started(), ["+1m tick", "exit 75", "+1m tick", "exit 76", "+1m tick", "exit 0", "+1m tick", "exit 1",
    "refresh", "+11m exit 75"]), [false, false, false, false, false, true, false, true, false, true])
  same(logged(started(), ["localTick", "local exit 1", "localTick", "local exit 75", "localTick", "local exit 82",
    "localTick", "local exit 0"]), [false, true, false, false, false, false, false, false])
})

// --- IPC refresh ----------------------------------------------------------------------

test("ipc: never checked, a Refresh; its run still waiting answers the next call; past its wait it is throttled", () => {
  started().play(["ipc", "ok: check wait", "ipc", "ok", "said started", "-", "ipc", "throttled"])
})

test("ipc: throttled for ipcThrottleMs after this shell's last check ended, with none running", () => {
  const w = started().play(["refresh", "check wait", "said started", "-", "exit 0", "-"])
  w.now += 60000 - 3000
  w.play(["ipc", "throttled", "ipc", "throttled", "ipc", "ok: check wait"])
})

test("ipc: a clock set back reads as just now", () => {
  const w = started().play(["refresh", "check wait", "exit 0", "-"])
  w.now -= 60000
  w.play(["ipc", "throttled"])
})

test("ipc: a run that left on the lock or found none due does not throttle it", () => {
  started().play(["+1m tick", "check if-due", "exit 75", "-", "ipc", "ok: check wait"])
})

test("ipc: during another check (status.json's mark) it refreshes, inside the window too", () => {
  started().play(["refresh", "check wait", "exit 0", "-", "status checking", "-", "ipc", "ok: check wait"])
})

test("ipc: during the poll's run it queues one, and a second call finds it on its way", () => {
  started().play(["+1m tick", "check if-due", "ipc", "ok", "ipc", "ok", "said due", "-", "exit 0", "check", "ipc", "throttled"])
})

// --- Show CLI tools -------------------------------------------------------------------

test("cli: a change before the poll's first tick starts nothing; that tick reads the setting as it is", () => {
  const w = world().play(["cli off", "-", "ready", "-", "cli on", "-", "cli off", "-", "status", "-"])
  same(w.step("tick").start.command, ["timeout", "-k", "10", "600", "/c", "--no-cli", "--if-due", "--interval", "3600"])
})

test("cli: a change with nothing running checks again after any check holding the lock", () => {
  const w = started()
  same(w.step("cli off").start.command,
    ["/c", "--follow", "--no-cli"])
})

test("cli: a change while this shell's check runs is queued behind it; a change of another setting starts nothing", () => {
  started().play(["+1m tick", "check if-due", "cli off", "-", "notify off", "-", "said due", "-", "exit 0", "check", "exit 0", "-"])
  started().play(["+1m tick", "check if-due", "cli off", "-", "exit 76", "check wait"])
})

test("cli: its run is no Refresh's: an IPC refresh past its wait still gets one after it", () => {
  started().play(["cli off", "check wait", "ipc", "ok", "said started", "-", "ipc", "ok", "exit 0", "check"])
})

// --- status.json of an older schema ---------------------------------------------------

test("schema: a file of an older schema gets one check at once, with no wait", () => {
  started().play(["status old", "check", "said x", "-", "exit 0", "-", "status", "-"])
})

test("schema: the migration leaves on a busy lock (an older checker holds it); the next poll's --if-due run writes it", () => {
  started().play(["status old", "check", "exit 75", "-", "status old", "-", "+1m tick", "check if-due",
    "said due", "-", "exit 0", "-", "status", "-"])
})

test("schema: once a current file was read, another older one gets its check again", () => {
  started().play(["status old", "check", "exit 0", "-", "status", "-", "status old", "check"])
})

test("schema: before the settings are in, the check waits for them; while a check runs, it waits for the next read", () => {
  world().play(["status old", "-", "ready", "check"])
  started().play(["+1m tick", "check if-due", "status old", "-", "exit 75", "-", "status old", "check"])
})

test("schema: a file of a newer schema gets no check", () => {
  started().play(["status newer", "-", "status newer", "-"])
})

test("no start: a process that could not start ends as a failed run, and the next one starts", () => {
  const w = started().play(["refresh", "check wait", `exit ${s.noStartExit}`, "-"])
  same([w.state.errorOutcome, w.state.errorExit], ["failed", -1])
  w.play(["refresh", "check wait", "said started", "-", "exit 0", "-", "localTick", "local"])
  assert.equal(w.step(`local exit ${s.noStartExit}`).log, true)
  w.play(["+5m localTick", "local", "local exit 0", "-"])
})

// --- what no event may do -------------------------------------------------------------

test("spurious: an exit or a word with nothing running changes nothing", () => {
  const w = started()
  const before = JSON.stringify(w.state)
  w.play(["exit 0", "-", "local exit 80", "-", "said due", "-", "said started", "-"])
  same(JSON.parse(JSON.stringify(w.state)), JSON.parse(before))
})

test("never two of a process: every script's starts alternate with their exits", () => {
  // A long script mixing every event: each check or local refresh started
  // ends before another of its kind starts.
  const w = started()
  const script = ["opened", "refresh", "ipc", "localTick", "cli off", "said due", "+5m localTick", "exit 0", "local exit 80",
    "refresh", "said started", "ipc", "exit 75", "status old", "+1m tick", "exit 0", "status", "opened", "exit 76",
    "local exit 81", "cli on", "exit 1", "+5m localTick", "local exit 0"]
  const running = { check: false, local: false }
  for (const step of script) {
    const r = w.step(step)
    if (/exit/.test(step)) running[step.startsWith("local") ? "local" : "check"] = false
    if (r.start) {
      assert.ok(!running[r.start.process], `${step} started a second ${r.start.process}`)
      running[r.start.process] = true
    }
    same([w.state.check !== "idle", w.state.localRunning], [running.check, running.local])
  }
})

done()
