# shellcheck shell=bash disable=SC2154 # root and the helpers come from tests/part.sh
# Sourced by tests/part.sh for tests/run's panel part: Main.qml itself,
# with Model.js and Scheduler.js, in a headless quickshell (offscreen, its
# own XDG directories, no Wayland and no session bus), running a stub
# bin/omabump-check that notes each run's arguments and plays a plan.
# tests/scheduler.test.mjs plays the scheduler's events alone; this plays
# real timers, processes and file watches through Main.qml, so it catches
# wiring the scheduler cannot see: an event not forwarded, a process not
# started, a binding that throws. Skipped without quickshell (CI has none).
# Then the header and the footer drawn by Omarchy's own shell, when it is
# here: none of their text is cut, in any language.

qs_bin=$(command -v quickshell || command -v qs || true)
if [[ -z $qs_bin ]]; then
  echo "SKIP - Main.qml in quickshell: quickshell is not installed"
else
  panel=$scratch/panel
  plugin=$panel/plugin
  stub=$panel/stub
  mkdir -p "$plugin/bin" "$panel/home" "$stub"
  # quickshell's IPC socket lives under XDG_RUNTIME_DIR, and a socket's
  # path may not pass 107 bytes: the scratch directory is too deep for it.
  qs_run=$(mktemp -d "${TMPDIR:-/tmp}/omabump-qs.XXXXXX")
  trap 'rm -rf "$qs_run"' EXIT
  cp "$root/Main.qml" "$root/Model.js" "$root/Scheduler.js" "$plugin/"
  # The panel's side as Panel.qml drives it: the settings in, and Refresh,
  # IPC refresh, the panel opening and Show CLI tools from outside.
  cat >"$plugin/shell.qml" <<'QML'
import QtQuick
import Quickshell
import Quickshell.Io

ShellRoot {
  Main {
    id: checker
    settingsReady: true
    settings: ({ refreshIntervalSec: 3600, notify: false, showCli: true })
  }
  IpcHandler {
    target: "omabump-test"
    function refresh(): void { checker.refresh() }
    function ipcRefresh(): string { return checker.ipcRefresh() }
    function opened(): void { checker.panelOpened() }
    function cli(on: bool): void { checker.settings = { refreshIntervalSec: 3600, notify: false, showCli: on } }
    function checking(): string { return String(checker.checking) }
    function error(): string { return checker.checkError }
  }
}
QML
  # The stub checker: one line per run in $stub/log, its kind (if-due,
  # local, check) and its arguments; with --follow, the word that its wait
  # is over (no check holds the lock); then the next line of $stub/<kind>,
  # run as bash, or its default (none due; a run that completes).
  cat >"$plugin/bin/omabump-check" <<'STUB'
#!/bin/bash
kind=check follow=
for a; do case $a in --if-due) kind=if-due ;; --local) kind=local ;; --follow) follow=1 ;; esac; done
echo "$kind $*" >>"$OMABUMP_STUB/log"
[[ -n $follow ]] && echo started
step="exit 0"
[[ $kind == if-due ]] && step="exit 76"
if [[ -s $OMABUMP_STUB/$kind ]]; then
  step=$(head -n1 "$OMABUMP_STUB/$kind")
  sed -i 1d "$OMABUMP_STUB/$kind"
fi
eval "$step"
STUB
  chmod +x "$plugin/bin/omabump-check"
  # The state directory, as a first check leaves it: the watch on
  # status.json needs it.
  state_dir=$panel/state/omarchy/plugins/io.github.vladkarok.omabump
  mkdir -p "$state_dir"
  qs_env=(HOME="$panel/home" PATH="$PATH" LANG=C.UTF-8 XDG_RUNTIME_DIR="$qs_run" XDG_STATE_HOME="$panel/state"
    XDG_CONFIG_HOME="$panel/config" XDG_CACHE_HOME="$panel/cache" XDG_DATA_HOME="$panel/data"
    QT_QPA_PLATFORM=offscreen OMABUMP_STUB="$stub")
  # qs_call <function> [<argument>]: the test's IPC target, its answer.
  qs_call() { env -i "${qs_env[@]}" timeout 10 "$qs_bin" ipc -p "$plugin/shell.qml" call omabump-test "$@" </dev/null 2>&1; }
  # runs: the runs so far, one per line. until_runs <n>: waits up to 10 s
  # for n of them.
  runs() { cat "$stub/log" 2>/dev/null; }
  until_runs() { local _; for _ in {1..200}; do (( $(runs | wc -l) >= $1 )) && return; sleep 0.05; done; }
  # plan <kind> <step...>: the next runs of that kind.
  plan() { local kind=$1; shift; printf '%s\n' "$@" >>"$stub/$kind"; }
  # until_idle: waits up to 10 s for the panel to show no check.
  until_idle() { local _; for _ in {1..100}; do [[ $(qs_call checking) == false ]] && return; sleep 0.1; done; }

  # The first poll's run asks whether a check is due; it leaves on the lock
  # (another bar's check) while the panel opens: a local refresh follows.
  plan if-due "sleep 1; exit 75"
  : >"$stub/log"
  env -i "${qs_env[@]}" timeout -k 5 120 "$qs_bin" -p "$plugin/shell.qml" </dev/null >"$panel/qs.log" 2>&1 &
  qs_pid=$!
  until_runs 1
  same "panel: at start, the poll's run asks whether a check is due" "if-due --no-notify --if-due --interval 3600" "$(runs)"
  same "panel: it is no check yet" "false" "$(qs_call checking)"
  qs_call opened >/dev/null
  until_runs 2
  same "panel: opened during that run, which leaves on the lock: a local refresh follows it" \
    "local --local" "$(runs | sed -n 2p)"

  # Refresh: a check that waits for any check holding the lock; IPC
  # refresh right after it is throttled.
  : >"$stub/log"
  qs_call refresh >/dev/null
  until_runs 1
  until_idle
  same "panel: Refresh runs a check that waits for any check first" "check --follow --no-notify" "$(runs)"
  same "panel: an IPC refresh right after it is throttled" "throttled" "$(qs_call ipcRefresh)"

  # Refresh while a check runs: it shows as one, and one more runs after it.
  : >"$stub/log"
  plan check "sleep 1" "exit 0"
  qs_call cli false >/dev/null
  until_runs 1
  same "panel: Show CLI tools off checks again, with --no-cli" "check --follow --no-notify --no-cli" "$(runs)"
  same "panel: that check shows as one" "true" "$(qs_call checking)"
  qs_call refresh >/dev/null
  until_runs 2
  same "panel: Refresh during it runs one more after it" "check --no-notify --no-cli" "$(runs | sed -n 2p)"

  # A failed check says so; a file of an older schema gets a check at once.
  until_idle
  : >"$stub/log"
  plan check "exit 3"
  echo '{"schemaVersion": 1, "apps": []}' >"$state_dir/status.json"
  until_runs 1
  until_idle
  same "panel: a status.json of an older schema gets a check at once" "check --no-notify --no-cli" "$(runs)"
  # Without a translator, the error is its outcome's word.
  same "panel: that check failed, and the panel says so" "failed" "$(qs_call error)"

  kill "$qs_pid" 2>/dev/null
  wait "$qs_pid" 2>/dev/null
  # What the shell logged of the widget: no warning, no binding error.
  same "panel: the shell logged no warning or error of the widget" "" \
    "$(sed 's/\x1b\[[0-9;]*m//g' "$panel/qs.log" | grep -iE 'warn|error|crit|fatal' \
      | grep -vE 'qt\.qpa|dbus|portal|outside of the config folder' | head -5)"

  # tests/layout/shell.qml, with the shell's qs.Commons and qs.Ui.
  shell_dir=${OMARCHY_PATH:-/usr/share/omarchy}/shell
  if [[ ! -f $shell_dir/Ui/qmldir || ! -f $shell_dir/Commons/Translations.qml ]]; then
    echo "SKIP - the header and the footer drawn: no Omarchy shell at $shell_dir"
  else
    layout=$panel/layout
    mkdir -p "$layout/plugin"
    ln -s "$shell_dir/Commons" "$shell_dir/Ui" "$layout/"
    cp "$root/tests/layout/shell.qml" "$layout/"
    cp -r "$root"/*.qml "$root"/*.js "$root/i18n" "$layout/plugin/"
    env -i "${qs_env[@]}" XDG_CONFIG_HOME="$panel/layout-config" OMARCHY_PATH="${shell_dir%/shell}" QT_QUICK_BACKEND=software \
      timeout -k 5 60 "$qs_bin" -p "$layout/shell.qml" </dev/null 2>&1 | sed 's/\x1b\[[0-9;]*m//g' >"$layout/log"
    same "panel: the header's state and the footer's keys are cut in no language, narrow or mirrored" "" \
      "$(grep -o 'CUT .*' "$layout/log" | head -5)"
    # Every case was drawn, and no binding of the widget's threw.
    check "panel: every state and row was drawn" grep -qE 'DRAWN ([0-9]{3,}) of \1$' "$layout/log"
    same "panel: drawing them logged no error of the widget" "" "$(grep -E 'plugin/|shell\.qml|ERROR' "$layout/log" | grep -v 'INFO' | head -5)"
  fi
fi
