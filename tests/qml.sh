# shellcheck shell=bash disable=SC2154 # root and the helpers come from tests/part.sh
# Sourced by tests/part.sh for tests/run's qml part: where Main.qml,
# Model.js and Scheduler.js meet the checker (lib/omabump), the protocol
# between them: the command lines Scheduler.js builds, run against the
# checker; the exits and words it reads; the fields of status.json the
# panel reads; how Main.qml hands the scheduler its events. The QML itself needs
# a shell to run, so the rest reads it, lints it and runs its parts under
# qmltestrunner.

# The widget's QML: Panel.qml (the entry point), the parts it is drawn
# with, Main.qml (the checker's side) and the translator.
qml_files=("$root"/*.qml)

# --- the checker's protocol, run ------------------------------------------------

# Main.qml runs bin/omabump-check by the command lines Scheduler.checkCommand
# and Scheduler.localCommand build, and the scheduler reads its exits and
# its words on stdout by the names Scheduler.js gives them. These run those command lines, and the
# checker directly where the widget never does, against fake tools (no
# network, nothing installed but what $proto/pkgs lists), and set what the
# checker does against what Scheduler.js expects.
if ! command -v node >/dev/null 2>&1; then
  # A skip there would pass unseen: CI must install node.
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    fail "the checker's protocol tests run on CI" "node is not installed"
  else
    echo "SKIP - the checker's protocol against Scheduler.js: node is not installed"
  fi
else
  # model_value <name>: a Model.js value, as JSON; sched_value, a
  # Scheduler.js one. sched_call <function>: its answer to each line of
  # stdin, a JSON array of arguments.
  model_value() { node "$root/tests/model.mjs" "$1" </dev/null; }
  sched_value() { node "$root/tests/model.mjs" Scheduler.js "$1" </dev/null; }
  sched_call() { node "$root/tests/model.mjs" Scheduler.js "$1"; }
  busy_exit=$(sched_value lockBusyExit) not_due_exit=$(sched_value notDueExit)
  local_codes=$(for v in localFullExit localNoStatusExit localRetryExit; do sched_value "$v"; done | paste -sd' ')
  lock_wait=$(sched_value lockWaitSec) kill_after=$(sched_value killAfterSec)
  check_deadline=$(sched_value checkDeadlineSec) local_deadline=$(sched_value localDeadlineSec)
  started_word=$(sched_value startedWord | jq -r .) due_word=$(sched_value dueWord | jq -r .)

  # The fake tools. pacman knows only $proto/pkgs, and its lock is
  # $proto/pacman-db/db.lck.
  proto=$scratch/proto
  mkdir -p "$proto/bin" "$proto/home" "$proto/pacman-db"
  cat >"$proto/bin/pacman" <<'PACMAN'
#!/bin/sh
[ "$1" = -Q ] || exit 1
awk -v n="$3" '$1 == n { print; found = 1 } END { exit !found }' "$OMABUMP_TEST_PKGS"
PACMAN
  printf '#!/bin/sh\necho "%s/pacman-db/"\n' "$proto" >"$proto/bin/pacman-conf"
  printf '#!/bin/sh\nexit 7\n' >"$proto/bin/curl"
  printf '#!/bin/sh\nexit 1\n' | tee "$proto/bin/git" "$proto/bin/sudo" >/dev/null
  printf '#!/bin/sh\necho "{}"\n' >"$proto/bin/mise"
  chmod +x "$proto/bin/"*
  : >"$proto/pkgs"
  proto_env=(HOME="$proto/home" XDG_CONFIG_HOME="$proto/config" XDG_STATE_HOME="$proto/state"
    XDG_CACHE_HOME="$proto/cache" OMARCHY_PATH="$proto/omarchy" OMABUMP_TEST_PKGS="$proto/pkgs")
  # The state directory and the status file as Main.qml names them, under
  # this XDG_STATE_HOME: the file it watches. The checker's lock is beside it.
  qml_dir=$(sed -n 's|^    + "\(/omarchy/plugins/[^"]*\)"$|\1|p' "$root/Main.qml")
  qml_status=$(sed -n 's|^  readonly property string statusPath: stateDir + "\([^"]*\)"$|\1|p' "$root/Main.qml")
  check "Main.qml's state directory and status file are read from it" test -n "$qml_dir" -a -n "$qml_status"
  qml_status=$proto/state$qml_dir$qml_status
  check_lock=$(dirname "$qml_status")/.check.lock
  check_script=$root/bin/omabump-check

  # proto_run <command...>: runs it as the shell would, stdout to
  # $proto/out, stderr to $proto/err; prints its exit.
  proto_run() {
    env "${proto_env[@]}" PATH="$proto/bin:$PATH" timeout -k 5 120 "$@" </dev/null >"$proto/out" 2>"$proto/err"
    echo $?
  }
  # widget_command <function> <arguments as JSON>: the command line
  # Scheduler.js builds, into the array cmd. check_args <options as JSON>
  # and local_args: the scheduler's arguments to checkCommand and to
  # localCommand (Show CLI tools off), with Main.qml's checker.
  widget_command() { mapfile -d '' cmd < <(sched_call "$1" <<<"$2" | jq -j '.[] | ., "\u0000"'); }
  check_args() { jq -nc --arg c "$check_script" --argjson o "$1" '[$c, $o]'; }
  local_args=$(jq -nc --arg c "$check_script" '[$c, false]')
  # The checker's deadlines and waits, and the protocol's other numbers, as
  # it holds them (lib/omabump/check_lock.py, state.py), by name: checker
  # <NAME>. It waits in process, and no mode waits longer than its
  # *_WAIT_SEC (tests/py/test_check_follow.py).
  checker_numbers=$(python3 -I - "$root/lib" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from omabump import check_lock, state
for name in ("CHECK_DEADLINE_SEC", "LOCAL_DEADLINE_SEC", "KILL_AFTER_SEC", "CHECK_WAIT_SEC", "LOCAL_WAIT_SEC",
             "ANSWERED_EXIT"):
    print(name, getattr(check_lock, name))
print("DUE_SLACK_SEC", state.DUE_SLACK_SEC)
PY
  )
  checker() { awk -v n="$1" '$1 == n { print $2 }' <<<"$checker_numbers"; }
  # outcome <function> <exit> [waited]: what Scheduler.js makes of the exit.
  outcome() { sched_call "$1" <<<"[$2${3:+, $3}]" | jq -r .; }
  timer_opts='{"follow": false, "ifDue": true, "intervalSec": 3600, "notify": false, "showCli": false}'

  # Waits up to 5 s for a file to appear.
  until_exists() { local _; for _ in {1..250}; do [[ -e $1 ]] && return; sleep 0.02; done; }
  # hold_lock <lock>: holds it in the background until let_go, and writes
  # "released" just before it lets go. Its waits are bounded, so a holder
  # that breaks fails a test instead of hanging the suite.
  hold_lock() {
    rm -f "$proto/held" "$proto/go" "$proto/released"
    mkdir -p "$(dirname "$1")"
    (exec 8>"$1" && flock 8 && : >"$proto/held" && until_exists "$proto/go"
     echo released >"$proto/released") &
    holder=$!
    until_exists "$proto/held"
  }
  let_go() { : >"$proto/go"; wait "$holder"; }

  # --- a local refresh (Scheduler.localCommand), and the poll's check

  # No check has written status.json yet.
  widget_command localCommand "$local_args"
  rc=$(proto_run "${cmd[@]}")
  same "--local without a check's status.json exits Scheduler.localNoStatusExit, which Scheduler.localOutcome reads as a check wanted" \
    "$(cut -d' ' -f2 <<<"$local_codes")|full" "$rc|$(outcome localOutcome "$rc")"
  : >"$proto/pacman-db/db.lck"
  rc=$(proto_run "${cmd[@]}")
  rm -f "$proto/pacman-db/db.lck"
  same "--local with pacman mid-transaction exits Scheduler.localRetryExit, read as a retry" \
    "$(cut -d' ' -f3 <<<"$local_codes")|retry" "$rc|$(outcome localOutcome "$rc")"

  # The poll's run (Scheduler.js's tick) with no check yet: one is due, and the
  # checker says so before it checks. It writes the file Main.qml watches.
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_run "${cmd[@]}")
  same "--if-due, a check due: the checker's first word on stdout is Scheduler.dueWord, then the check runs" \
    "$due_word|ok" "$(head -1 "$proto/out")|$(outcome checkOutcome "$rc" false)"
  check "the check writes status.json where Main.qml reads it" test -f "$qml_status" -a -s "$qml_status"
  # A check that finds a local refresh holding the lock waits for it as
  # long as the scheduler lets one run: its deadline, then the KILL after it.
  # So does an --if-due run, which takes .local.lock (fd 6) while it decides.
  same "--if-due waits for a local refresh as long as Scheduler.localCommand lets one run" \
    "$(( local_deadline + kill_after ))" "$(checker LOCAL_WAIT_SEC)"
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_run "${cmd[@]}")
  same "--if-due right after it: exits Scheduler.notDueExit, says nothing, read as none due" \
    "$not_due_exit||notDue" "$rc|$(cat "$proto/out")|$(outcome checkOutcome "$rc" false)"

  # A file of an older schema: 0.5.1's checker, still running when this
  # release came in, wrote it after the panel's own check (checkOutdated)
  # left on the lock, and its attempt was a retry, which alone would put
  # the next check an interval off. The poll's run (its tick, every
  # Scheduler.pollSec) finds it due at once, and writes the file anew.
  jq '.schemaVersion = 1' "$qml_status" >"$proto/old-status.json" && mv "$proto/old-status.json" "$qml_status"
  echo "$(date +%s) 1" >"$(dirname "$qml_status")/check-attempt"
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_run "${cmd[@]}")
  same "--if-due over a file of an older schema, a retry just attempted: due at once, and the file written anew" \
    "$due_word|ok|$(model_value schemaVersion)" \
    "$(head -1 "$proto/out")|$(outcome checkOutcome "$rc" false)|$(jq .schemaVersion "$qml_status")"

  # An app installed since that check: only a check can read it.
  echo 'claude-desktop 1.0-1' >"$proto/pkgs"
  widget_command localCommand "$local_args"
  rc=$(proto_run "${cmd[@]}")
  same "--local finding a change only a check reads exits Scheduler.localFullExit, read as a check wanted" \
    "$(cut -d' ' -f1 <<<"$local_codes")|full" "$rc|$(outcome localOutcome "$rc")"
  rc=$(proto_run "${cmd[@]}")
  same "--local with nothing new: exit 0, done" "0|done" "$rc|$(outcome localOutcome "$rc")"

  # --- the checker's lock, held

  # Another check holds the lock (another bar, a terminal): the timer's run
  # leaves on it, as does a local refresh, by the exit Scheduler.js reads as
  # leaving. The checker tries the lock again behind .local.lock, which it
  # waits for as long as a local refresh may run.
  hold_lock "$check_lock"
  widget_command checkCommand "$(check_args "$(jq -c '.ifDue = false' <<<"$timer_opts")")"
  rc=$(proto_run "${cmd[@]}")
  same "a check, the lock held: exits Scheduler.lockBusyExit, read as one that left on it" \
    "$busy_exit|left" "$rc|$(outcome checkOutcome "$rc" false)"
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_run "${cmd[@]}")
  same "--if-due, the lock held: exits Scheduler.lockBusyExit, says nothing" "$busy_exit|" "$rc|$(cat "$proto/out")"
  widget_command localCommand "$local_args"
  rc=$(proto_run "${cmd[@]}")
  same "--local, the lock held: exits Scheduler.lockBusyExit, read as one that left" \
    "$busy_exit|left" "$rc|$(outcome localOutcome "$rc")"
  # The installer's refresh passes --wait, the widget's Refresh --follow
  # (never --wait: see tests/scheduler.test.mjs's checkCommand). Both wait
  # as long (Scheduler.lockWaitSec), and both outlast a check: its deadline
  # and the KILL after it, which --follow sets itself after its wait.
  same "Scheduler.lockWaitSec is as long as the checker's --wait and --follow" "$lock_wait" "$(checker CHECK_WAIT_SEC)"
  same "Scheduler.js's deadlines are the checker's: --follow puts its check under checkCommand's, a local refresh's is localCommand's" \
    "$check_deadline $kill_after $local_deadline" \
    "$(checker CHECK_DEADLINE_SEC) $(checker KILL_AFTER_SEC) $(checker LOCAL_DEADLINE_SEC)"
  answered_exit=$(checker ANSWERED_EXIT)
  same "--follow answered by a later check exits Scheduler.answeredExit, read as one that left" \
    "$(sched_value answeredExit)|left" "$answered_exit|$(outcome checkOutcome "$answered_exit" true)"
  same "Scheduler.dueSlackSec is the checker's DUE_SLACK_SEC: a local refresh is due when a check would be" \
    "$(checker DUE_SLACK_SEC)" "$(sched_value dueSlackSec)"
  check "and a check under Scheduler.checkCommand's deadline ends before that wait gives up" \
    test "$(( check_deadline + kill_after ))" -le "$(checker CHECK_WAIT_SEC)"
  let_go

  # --- a Refresh's run (Scheduler.checkCommand with follow): --follow

  # The lock free: the word at once, then the check under the deadline.
  widget_command checkCommand "$(check_args "$(jq -c '.follow = true | .ifDue = false' <<<"$timer_opts")")"
  rc=$(proto_run "${cmd[@]}")
  same "a Refresh's run, the lock free: Scheduler.startedWord, then a check that completes" "$started_word|ok" \
    "$(head -1 "$proto/out")|$(outcome checkOutcome "$rc" true)"
  # Held by a check that ends: the run waits for it, says the word only
  # then, and checks.
  hold_lock "$check_lock"
  (sleep 0.5; : >"$proto/go") &
  rc=$(proto_run "${cmd[@]}")
  same "a Refresh's run behind a check: waits for it, says Scheduler.startedWord after it, then checks" \
    "released|$started_word|ok" "$(cat "$proto/released")|$(head -1 "$proto/out")|$(outcome checkOutcome "$rc" true)"
  let_go
  check "and the check it ran is after the one it waited for" test "$qml_status" -nt "$proto/released"
fi

# --- Main.qml and the scheduler ---------------------------------------------

# Main.qml itself needs a shell to run, and decides nothing about when a
# check runs: it forwards each event to Scheduler.schedule and starts the
# process the answer names (tests/scheduler.test.mjs plays the events).
# These read its wiring.
# shellcheck disable=SC2016 # the literal text of the QML
sched_events=$(sed -n 's/^  case "\([A-Za-z]*\)":.*/\1/p' "$root/Scheduler.js" | sort -u | paste -sd' ')
same "Main.qml sends every event Scheduler.schedule handles, and no other" "$sched_events" \
  "$(grep -o '\bsend("[A-Za-z]*"' "$root/Main.qml" | sed 's/^send("//; s/"$//' | sort -u | paste -sd' ')"
check "and the scheduler handles some" test "$(wc -w <<<"$sched_events")" -ge 10
same "Main.qml keeps the scheduler's state only from send()" "1" "$(grep -c '\bsched = ' "$root/Main.qml")"
# A process starts only by the scheduler's answer, with the command line
# the scheduler built.
same "Main.qml starts a check or a local refresh only with a command it is handed" \
  "checkProcess.command = command|checkProcess.running = true|localProcess.command = command|localProcess.running = true" \
  "$(grep -oE '(check|local)Process\.(command|running) = .*' "$root/Main.qml" | paste -sd'|')"
same "and only send() hands one over, as the scheduler's start says" "" \
  "$(grep -nE '\bstart(Check|Local)\b' "$root/Main.qml" | grep -vE 'function start(Check|Local)\(command\)|if \(result\.start\b.*\) start(Check|Local)\(result\.start\.command\)$')"
# The settings event carries what the scheduler reads of it, sent on each
# change of one of them.
sched_settings=$(sed -n '/^function onSettings(/,/^}/p' "$root/Scheduler.js" | grep -o '\be\.[A-Za-z]*' \
  | sed 's/^e\.//' | sort -u | paste -sd' ')
main_settings=$(grep -o 'send("settings", {[^}]*}' "$root/Main.qml")
same "Main.qml's settings event has every field the scheduler reads of it" "$sched_settings" \
  "$(grep -oE '[A-Za-z]+:' <<<"$main_settings" | tr -d : | sort -u | paste -sd' ')"
unsent=""
while read -r prop; do
  grep -A3 "^  on${prop^}Changed:" "$root/Main.qml" | grep -q 'Qt.callLater(sendSettings)' || unsent+=" $prop"
done < <(grep -oE ': [A-Za-z]+' <<<"$main_settings" | sed 's/^: //')
same "and sends it again when any of them changes" "" "${unsent# }"
check "and once at the start" grep -q '^  Component.onCompleted: sendSettings()$' "$root/Main.qml"
check "Main.qml shows a check as the scheduler has it" grep -q 'checking: Scheduler.checking(sched, nowMs)$' "$root/Main.qml"
same "Panel.qml forwards Refresh, IPC refresh and the panel opening" \
  "checker.ipcRefresh checker.panelOpened checker.refresh" \
  "$(grep -oE 'checker\.(refresh|ipcRefresh|panelOpened)\(' "$root/Panel.qml" | tr -d '(' | sort -u | paste -sd' ')"

# The panel reads of each row only the view the checker writes
# (lib/omabump/view.py): every field Model.js or the QML reads off a row
# (app.x) is one row_view writes, or the row's pkg.
view_fields=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from omabump import view
print("\n".join(sorted(["pkg", *view.row_view({"pkg": "p"})])))' "$root/lib" </dev/null)
same "the panel reads only the fields of a row's view" "" \
  "$(comm -23 <(grep -ho '\bapp\.[A-Za-z]*' "${qml_files[@]}" "$root/Model.js" | sed 's/^app\.//' | sort -u) \
    <(echo "$view_fields") | paste -sd' ')"
check "and reads some" grep -q 'app\.newer' "$root/Model.js"
# Model.parseStatus reads of the file only what a write of it holds
# (state.Status.to_json, with omarchyPkgs), and of a row its pkg and view.
status_reads=$(sed -n '/^function parseStatus(/,/^}/p' "$root/Model.js")
status_keys=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from omabump import state
doc = state.Status(apps=[{"pkg": "p"}]).to_json()
print("\n".join(sorted(["file." + k for k in doc] + ["pkgs." + k for k in doc["omarchyPkgs"]]
                       + ["row." + k for k in doc["apps"][0] if k in ("pkg", "view")])))' "$root/lib" </dev/null)
same "Model.parseStatus reads only fields status.json has, and of a row its pkg and view" "" \
  "$(comm -23 <(grep -oE '\b(file|pkgs|row)\.[A-Za-z]+' <<<"$status_reads" | sort -u) <(echo "$status_keys") \
    | paste -sd' ')"
check "and reads some" grep -q 'file\.startedAt' <<<"$status_reads"
if command -v node >/dev/null 2>&1; then
  same "Model.emptyView has every field of a row's view, and no other" "$(grep -vx pkg <<<"$view_fields" | paste -sd' ')" \
    "$(model_value emptyView | jq -r 'keys | sort | join(" ")')"
  # Each field read as the kind the checker writes it (view.VIEW_TYPES,
  # which tests/py/test_view.py holds every view it makes to), by the kind
  # of its default: a string for a string or a text, and a part in a text
  # field (Model.textFields), which is read, never blanked.
  view_kinds=$(python3 -I -c 'import json, sys; sys.path.insert(0, sys.argv[1]); from omabump import view
kinds = {"string": "string", "text": "string", "bool": "boolean", "list": "array", "object": "object"}
print(json.dumps({k: kinds[t] for k, t in view.VIEW_TYPES.items()}, sort_keys=True, separators=(",", ":")))' \
    "$root/lib" </dev/null)
  same "and each of its defaults is of the kind view.VIEW_TYPES gives the field" "$view_kinds" \
    "$(model_value emptyView | jq -cS 'map_values(type)')"
  same "and every field of a row's view has its type" "$(grep -vx pkg <<<"$view_fields" | paste -sd' ')" \
    "$(jq -r 'keys | sort | join(" ")' <<<"$view_kinds")"
  same "Model.textFields are the fields view.VIEW_TYPES says may hold a part" \
    "$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from omabump import view
print(" ".join(sorted(k for k, t in view.VIEW_TYPES.items() if t == "text")))' "$root/lib" </dev/null)" \
    "$(model_value textFields | jq -r 'sort | join(" ")')"
fi
refuse "Model.js compares no versions" grep -qiE 'vercmp\(|rpmvercmp' "$root/Model.js"
refuse "Model.js reads no note by its words" grep -qE 'holdNote|Build now from |indexOf\("All current' "$root/Model.js"
# Both read the same shell.json entry: the panel's mutes and skips are
# the checker's while no more than it reads are set.
same "Model.js caps the quiet settings where load_quiet does" \
  "$(sed -n 's/^QUIET_MAX = \([0-9]*\)$/\1/p' "$root/lib/omabump/settings.py")" \
  "$(sed -n 's/^var quietMax = \([0-9]*\)$/\1/p' "$root/Model.js")"

# The link to a row's release notes: the panel opens the view's notes,
# which the checker writes only by notes_url_ok, and only an https one
# (Model.notesUrl), and only from Panel.qml.
check "Panel.qml closes only once the browser has the link" grep -q '^    if (Qt.openUrlExternally(url)) {$' "$root/Panel.qml"
check "the release notes button gives way to two of Update, Build now and Switch" \
  grep -q 'appRow.hasNotes && appRow.textButtons < 2$' "$root/AppRow.qml"
check "and Panel.qml opens only the link Model.notesUrl takes" grep -q '^    var url = Model.notesUrl(app)$' "$root/Panel.qml"
same "and the panel opens no other link" "Panel.qml:1" \
  "$(grep -c 'openUrlExternally' "${qml_files[@]}" | grep -v ':0$' | sed "s|^$root/||" | paste -sd' ')"

# A row without Update has no action at all: the panel starts no agent.
refuse "the widget starts no coding agent" grep -qE 'omarchy-agent' "${qml_files[@]}"

# The widget reads states from status.json's fields, never from the
# checker's wording: no "Update check skipped" prefix for unchecked, no
# pattern that strips a switch clause out of a note.
refuse "the widget recognises no state by the checker's wording" \
  grep -qE 'Update check skipped|\(Update switches\|switch\)|(Update switches|switch) to "\)' \
  "${qml_files[@]}" "$root/Model.js"

# Every Model.x (Scheduler.x) the QML reads is a function or value Model.js
# (Scheduler.js) defines: a typo would show only as a binding error in the
# shell's log.
for js in Model Scheduler; do
  js_missing=$(comm -23 \
    <(grep -ho "\\b$js\\.[A-Za-z]*" "${qml_files[@]}" | grep -vx "$js\\.js" \
      | sed "s/^$js\\.//" | sort -u) \
    <(sed -n 's/^function \([A-Za-z]*\)(.*/\1/p; s/^var \([A-Za-z]*\) = .*/\1/p' "$root/$js.js" | sort -u) | paste -sd' ')
  same "the QML reads only what $js.js defines" "" "$js_missing"
done
check "and they read some" grep -q 'Model\.tooltipText(' "$root/Panel.qml"
check "of both" grep -q 'Scheduler\.schedule(' "$root/Main.qml"

# Panel.qml hands its parts (PanelHeader, AppList, AppRow, SettingsView,
# ...) what they read as properties and hears back by their signals: no
# other file reaches an object of Panel.qml by its id, which would bind it
# to that one parent. The ids each file declares are its own, and a
# catalog key in quotes ("panel.empty") names no id. An id is one on its
# own line or inline ({ id: scrollBar; ... }).
qml_ids() { grep -oE '\bid: *[A-Za-z_][A-Za-z0-9_]*' "$1" | sed 's/^id: *//' | sort -u; }
reached=""
for f in "${qml_files[@]}"; do
  [[ $f == "$root/Panel.qml" ]] && continue
  for id in $(comm -23 <(qml_ids "$root/Panel.qml") <(qml_ids "$f")); do
    grep -v '^ *//' "$f" | grep -qE "(^|[^A-Za-z0-9_.\"])$id\.[A-Za-z]" && reached+=" ${f##*/}:$id"
  done
done
same "no other QML file reaches an object of Panel.qml by its id" "" "${reached# }"
check "and Panel.qml has the ids it asks about" test "$(qml_ids "$root/Panel.qml" | wc -l)" -gt 10

# --- the QML, linted -------------------------------------------------------------

# qmllint (Qt 6's, from qt6-declarative) reads every QML file of the
# widget: each must parse. With Omarchy's shell here, its qs.Commons and
# qs.Ui on the import path as the shell names them, each must also resolve
# every type, name and member it reads, but the members of Style's groups
# (Style.font.body), which qmllint sees as bare QObjects, and the colour
# roles PanelLook.qml and RowCard.qml ask for before they read them
# (Color.warning, Color.tooltip), which an older shell lacks. CI has no
# Omarchy, so there only the parse is checked.
qml_lint=$(command -v /usr/lib/qt6/bin/qmllint || command -v qmllint6 || true)
if [[ -z $qml_lint ]]; then
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    fail "QML is linted on CI" "qmllint is not installed"
  else
    echo "SKIP - QML lint: qmllint is not installed (qt6-declarative)"
  fi
else
  shell_dir=${OMARCHY_PATH:-/usr/share/omarchy}/shell
  lint_imports=()
  if [[ -f $shell_dir/Ui/qmldir && -f $shell_dir/Commons/qmldir ]]; then
    mkdir -p "$scratch/qml-imports"
    ln -sfn "$shell_dir" "$scratch/qml-imports/qs"
    lint_imports=(-I "$scratch/qml-imports")
  else
    echo "SKIP - QML resolved against Omarchy's shell: no shell at $shell_dir"
  fi
  (cd "$root" && timeout 300 "$qml_lint" "${lint_imports[@]}" \
    --json "$scratch/qmllint.json" "${qml_files[@]##*/}" </dev/null >/dev/null 2>&1)
  for f in "${qml_files[@]}"; do
    name=${f##*/}
    # lint_found <jq condition on a warning>: those of this file.
    lint_found() {
      jq -r --arg f "$name" ".files[]? | select(.filename == \$f) | .warnings[] | select($1)
        | \"\(.line):\(.column) \(.id) \(.message | split(\"\n\")[0])\"" "$scratch/qmllint.json" 2>/dev/null | paste -sd';'
    }
    check "QML: qmllint read $name" jq -e --arg f "$name" "any(.files[]; .filename == \$f)" "$scratch/qmllint.json"
    same "QML: $name parses" "" "$(lint_found '.id == "syntax"')"
    if (( ${#lint_imports[@]} )); then
      same "QML: $name resolves what it reads" "" "$(lint_found '.id != "block-scope-var-declaration"
        and (.id != "missing-property" or (.message
          | test("on type \"QObject\"$|^Member \"(warning|tooltip)\" not found on type \"Color\"$") | not))')"
    fi
  done
fi

# --- the cursor under the pointer, in Qt ---------------------------------------

# PointerGate.qml under Panel.qml's rows in miniature (tests/tst_pointer.qml),
# and Translator.qml on a shell with Commons.Translations and on one
# without (tests/tst_strings_new.qml and tests/tst_strings_old.qml, each
# with its stand-in qs.Commons on the import path), offscreen through
# qmltestrunner (qt6-declarative), one line per test. Qt 6's:
# /usr/bin/qmltestrunner is Qt 5's, when qt5-declarative is here.
qml_runner=$(command -v /usr/lib/qt6/bin/qmltestrunner || command -v qmltestrunner6 || true)
if [[ -z $qml_runner ]]; then
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    fail "QML tests run on CI" "qmltestrunner is not installed"
  else
    echo "SKIP - QML tests: qmltestrunner is not installed (qt6-declarative)"
  fi
else
  mkdir -p "$scratch/qt-runtime"
  chmod 700 "$scratch/qt-runtime"
  # qml_test <file> [<qmltestrunner option>...]
  qml_test() {
    local qml_out qml_rc line name
    qml_out=$(env QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software QML_DISABLE_DISK_CACHE=1 \
      XDG_RUNTIME_DIR="$scratch/qt-runtime" timeout 120 "$qml_runner" "${@:2}" -input "$root/tests/$1" </dev/null 2>&1)
    qml_rc=$?
    while IFS= read -r line; do
      name=${line#*::*::}
      case $line in
        "PASS   : "*) [[ $name == initTestCase* || $name == cleanupTestCase* ]] || pass "QML: ${name%%()*}" ;;
        "FAIL!  : "*) fail "QML: ${name%%()*}" "${name#*() }" ;;
      esac
    done <<<"$qml_out"
    grep -q '^Totals: ' <<<"$qml_out" || fail "QML: tests/$1 ran to the end" "exit $qml_rc: $(head -c 400 <<<"$qml_out")"
  }
  qml_test tst_pointer.qml
  qml_test tst_strings_new.qml -import "$root/tests/qs-new"
  qml_test tst_strings_old.qml -import "$root/tests/qs-old"
fi

