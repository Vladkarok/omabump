# shellcheck shell=bash disable=SC2154 # root and the helpers come from tests/run.sh
# Sourced by tests/run.sh: where Main.qml or Model.js repeats a rule of the
# checker (lib/omabump), the two must agree. The QML itself needs a shell to run, so these
# run the command lines Model.js builds for it, or read it; tests/model.sh
# runs Model.js under node, and qmllint and the panel's pointer test run
# below.

# The widget's QML: Panel.qml (the entry point), the parts it is drawn
# with, Main.qml (the checker's side) and the translator.
qml_files=("$root"/*.qml)

# --- the checker's protocol, run ------------------------------------------------

# Main.qml runs bin/omabump-check by the command lines Model.checkCommand
# and Model.localCommand build, and reads its exits and its words on stdout
# by the names Model.js gives them. These run those command lines, and the
# checker directly where the widget never does, against fake tools (no
# network, nothing installed but what $proto/pkgs lists), and set what the
# checker does against what Model.js expects.
if ! command -v node >/dev/null 2>&1; then
  # A skip there would pass unseen: CI must install node.
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    fail "the checker's protocol tests run on CI" "node is not installed"
  else
    echo "SKIP - the checker's protocol against Model.js: node is not installed"
  fi
else
  # model_value <name>: a Model.js value, as JSON. model_call <function>:
  # its answer to each line of stdin, a JSON array of arguments.
  model_value() { node "$root/tests/model.mjs" "$1" </dev/null; }
  model_call() { node "$root/tests/model.mjs" "$1"; }
  busy_exit=$(model_value lockBusyExit) not_due_exit=$(model_value notDueExit)
  local_codes=$(for v in localFullExit localNoStatusExit localRetryExit; do model_value "$v"; done | paste -sd' ')
  lock_wait=$(model_value lockWaitSec) kill_after=$(model_value killAfterSec)
  check_deadline=$(model_value checkDeadlineSec) local_deadline=$(model_value localDeadlineSec)
  started_word=$(model_value startedWord | jq -r .) due_word=$(model_value dueWord | jq -r .)
  wait_script=$(model_value waitScript | jq -r .)

  # The fake tools. pacman knows only $proto/pkgs, and its lock is
  # $proto/pacman-db/db.lck. flock, first on PATH only for proto_flock's
  # runs, notes each call's arguments in $proto/flock.log and waits 0.2 s
  # where it was asked to wait longer, so a held lock reads as one held past
  # the wait without the wait.
  proto=$scratch/proto
  mkdir -p "$proto/bin" "$proto/flock" "$proto/home" "$proto/pacman-db"
  cat >"$proto/bin/pacman" <<'PACMAN'
#!/bin/sh
[ "$1" = -Q ] || exit 1
awk -v n="$3" '$1 == n { print; found = 1 } END { exit !found }' "$OMABUMP_TEST_PKGS"
PACMAN
  printf '#!/bin/sh\necho "%s/pacman-db/"\n' "$proto" >"$proto/bin/pacman-conf"
  printf '#!/bin/sh\nexit 7\n' >"$proto/bin/curl"
  printf '#!/bin/sh\nexit 1\n' | tee "$proto/bin/git" "$proto/bin/sudo" >/dev/null
  printf '#!/bin/sh\necho "{}"\n' >"$proto/bin/mise"
  real_flock=$(command -v flock)
  # shellcheck disable=SC2016 # the fake flock's text, expanded by its sh
  printf '#!/bin/sh\necho "$*" >>"%s/flock.log"\nif [ "$1" = -w ]; then shift 2; exec "%s" -w 0.2 "$@"; fi\nexec "%s" "$@"\n' \
    "$proto" "$real_flock" "$real_flock" >"$proto/flock/flock"
  chmod +x "$proto/bin/"* "$proto/flock/flock"
  : >"$proto/pkgs"
  proto_env=(HOME="$proto/home" XDG_CONFIG_HOME="$proto/config" XDG_STATE_HOME="$proto/state"
    XDG_CACHE_HOME="$proto/cache" OMARCHY_PATH="$proto/omarchy" OMABUMP_TEST_PKGS="$proto/pkgs")
  # The state directory and the lock as Main.qml names them, under this
  # XDG_STATE_HOME: the lock a Refresh waits on, the file it watches.
  qml_dir=$(sed -n 's|^    + "\(/omarchy/plugins/[^"]*\)"$|\1|p' "$root/Main.qml")
  qml_lock=$(sed -n 's|^  readonly property string lockPath: stateDir + "\([^"]*\)"$|\1|p' "$root/Main.qml")
  qml_status=$(sed -n 's|^  readonly property string statusPath: stateDir + "\([^"]*\)"$|\1|p' "$root/Main.qml")
  check "Main.qml's state directory, lock and status file are read from it" test -n "$qml_dir" -a -n "$qml_lock" -a -n "$qml_status"
  qml_lock=$proto/state$qml_dir$qml_lock qml_status=$proto/state$qml_dir$qml_status
  check_script=$root/bin/omabump-check

  # proto_run <command...>: runs it as the shell would, stdout to
  # $proto/out, stderr to $proto/err; prints its exit. proto_flock runs it
  # with the noting flock, from an empty $proto/flock.log.
  proto_run() {
    env "${proto_env[@]}" PATH="$proto/bin:$PATH" timeout -k 5 120 "$@" </dev/null >"$proto/out" 2>"$proto/err"
    echo $?
  }
  proto_flock() {
    : >"$proto/flock.log"
    env "${proto_env[@]}" PATH="$proto/flock:$proto/bin:$PATH" timeout -k 5 120 "$@" </dev/null >"$proto/out" 2>"$proto/err"
    echo $?
  }
  # widget_command <function> <arguments as JSON>: the command line Model.js
  # builds, into the array cmd. check_args <options as JSON> and local_args:
  # Main.qml's arguments to checkCommand and to localCommand (Show mise
  # tools off).
  widget_command() { mapfile -d '' cmd < <(model_call "$1" <<<"$2" | jq -j '.[] | ., "\u0000"'); }
  check_args() { jq -nc --arg c "$check_script" --arg l "$qml_lock" --argjson o "$1" '[$c, $l, $o]'; }
  local_args=$(jq -nc --arg c "$check_script" '[$c, false]')
  # The checker locks in process: py_waits <local|check> reads the waits
  # it takes on .local.lock or .check.lock from lib/omabump/check.py.
  py_waits() { sed -n "s/.*flock(self\.$1_fd, \([0-9]*\)).*/\1/p" "$root/lib/omabump/check.py" | sort -u | paste -sd' '; }
  # outcome <function> <exit> [waited]: what Model.js makes of the exit.
  outcome() { model_call "$1" <<<"[$2${3:+, $3}]" | jq -r .; }
  timer_opts='{"wait": false, "ifDue": true, "intervalSec": 3600, "notify": false, "showCli": false}'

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

  # --- a local refresh (Model.localCommand), and the timer's check

  # No check has written status.json yet.
  widget_command localCommand "$local_args"
  rc=$(proto_run "${cmd[@]}")
  same "--local without a check's status.json exits Model.localNoStatusExit, which Model.localOutcome reads as a check wanted" \
    "$(cut -d' ' -f2 <<<"$local_codes")|full" "$rc|$(outcome localOutcome "$rc")"
  : >"$proto/pacman-db/db.lck"
  rc=$(proto_run "${cmd[@]}")
  rm -f "$proto/pacman-db/db.lck"
  same "--local with pacman mid-transaction exits Model.localRetryExit, read as a retry" \
    "$(cut -d' ' -f3 <<<"$local_codes")|retry" "$rc|$(outcome localOutcome "$rc")"

  # The timer's run (runDue) with no check yet: one is due, and the
  # checker says so before it checks. It writes the file Main.qml watches.
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_flock "${cmd[@]}")
  same "--if-due, a check due: the checker's first word on stdout is Model.dueWord, then the check runs" \
    "$due_word|ok" "$(head -1 "$proto/out")|$(outcome checkOutcome "$rc" false)"
  check "the check writes status.json where Main.qml reads it" test -f "$qml_status" -a -s "$qml_status"
  # A check that finds a local refresh holding the lock waits for it as
  # long as Main.qml lets one run: its deadline, then the KILL after it.
  # So does an --if-due run, which takes .local.lock (fd 6) while it decides.
  same "--if-due waits for a local refresh as long as Model.localCommand lets one run" \
    "$(( local_deadline + kill_after ))" "$(py_waits local)"
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_run "${cmd[@]}")
  same "--if-due right after it: exits Model.notDueExit, says nothing, read as none due" \
    "$not_due_exit||notDue" "$rc|$(cat "$proto/out")|$(outcome checkOutcome "$rc" false)"

  # An app installed since that check: only a check can read it.
  echo 'claude-desktop 1.0-1' >"$proto/pkgs"
  widget_command localCommand "$local_args"
  rc=$(proto_run "${cmd[@]}")
  same "--local finding a change only a check reads exits Model.localFullExit, read as a check wanted" \
    "$(cut -d' ' -f1 <<<"$local_codes")|full" "$rc|$(outcome localOutcome "$rc")"
  rc=$(proto_run "${cmd[@]}")
  same "--local with nothing new: exit 0, done" "0|done" "$rc|$(outcome localOutcome "$rc")"

  # --- the lock Main.qml names, held

  # Another check holds the lock (another bar, a terminal): the timer's run
  # leaves on it, as does a local refresh, by the exit Model.js reads as
  # leaving. The checker tries the lock again behind .local.lock, which it
  # waits for as long as a local refresh may run.
  hold_lock "$qml_lock"
  widget_command checkCommand "$(check_args "$(jq -c '.ifDue = false' <<<"$timer_opts")")"
  rc=$(proto_flock "${cmd[@]}")
  same "a check, Main.qml's lock held: exits Model.lockBusyExit, read as one that left on it" \
    "$busy_exit|left" "$rc|$(outcome checkOutcome "$rc" false)"
  widget_command checkCommand "$(check_args "$timer_opts")"
  rc=$(proto_run "${cmd[@]}")
  same "--if-due, Main.qml's lock held: exits Model.lockBusyExit, says nothing" "$busy_exit|" "$rc|$(cat "$proto/out")"
  widget_command localCommand "$local_args"
  rc=$(proto_run "${cmd[@]}")
  same "--local, Main.qml's lock held: exits Model.lockBusyExit, read as one that left" \
    "$busy_exit|left" "$rc|$(outcome localOutcome "$rc")"
  # The installer's refresh passes --wait (the widget never does: see
  # tests/model.test.mjs's checkCommand). The widget's own wait
  # (Model.lockWaitSec) lasts as long as the checker's, and both outlast a
  # check: its deadline and the KILL after it.
  same "Model.lockWaitSec is as long as the checker's --wait" "$lock_wait" "$(py_waits check)"
  check "and a check under Model.checkCommand's deadline ends before that wait gives up" \
    test "$(( check_deadline + kill_after ))" -le "$(py_waits check)"
  let_go

  # --- waitScript (Model.waitScript), as Model.checkCommand runs it

  # Lock, seconds, then the command.
  wait_lock=$proto/wait/.check.lock
  mkdir -p "$proto/wait"
  run_wait() { bash -c "$wait_script" omabump-wait "$@" | paste -sd'|'; }
  same "waitScript: a free lock says Model.startedWord and runs the command at once" "$started_word|a b" \
    "$(run_wait "$wait_lock" 5 echo a b)"
  hold_lock "$wait_lock"
  (sleep 0.3; : >"$proto/go") &
  same "waitScript: a held lock is waited for, then the command runs" "$started_word|released" \
    "$(run_wait "$wait_lock" 5 cat "$proto/released")"
  let_go
  # Its exit for a lock held past the wait is the one Model.js reads as a
  # check that never ran: the -E, the test and the exit in it all count.
  hold_lock "$wait_lock"
  out=$(bash -c "$wait_script" omabump-wait "$wait_lock" 0.2 echo ran); rc=$?
  same "waitScript: a lock held past the wait runs nothing and exits Model.lockBusyExit, read as not run" \
    "|$busy_exit|notRun" "$out|$rc|$(outcome checkOutcome "$rc" true)"
  let_go
  same "waitScript: no lock directory yet, nothing to wait for" "$started_word|ran" \
    "$(run_wait "$proto/wait/none/.check.lock" 5 echo ran)"
  same "waitScript: the command's exit status is the run's" "$started_word|exit 3" \
    "$( { bash -c "$wait_script" omabump-wait "$wait_lock" 5 bash -c 'exit 3'; echo "exit $?"; } | paste -sd'|')"
  # A Refresh's run: the wait, then the check under its deadline.
  widget_command checkCommand "$(check_args "$(jq -c '.wait = true | .ifDue = false' <<<"$timer_opts")")"
  rc=$(proto_run "${cmd[@]}")
  same "a Refresh's run, the lock free: Model.startedWord, then a check that completes" "$started_word|ok" \
    "$(head -1 "$proto/out")|$(outcome checkOutcome "$rc" true)"
fi

# --- Main.qml and the checker ------------------------------------------------

# Main.qml itself needs a shell to run, so where it hands the settings to
# the command lines above, and reads the words they say, these read it.
# shellcheck disable=SC2016 # the literal text of the QML
same "Main.qml runs its checks by Model.checkCommand, with the wait, the due run and the settings as they are" \
  'checkProcess.command = Model.checkCommand(checkScript, lockPath, { wait: wait, ifDue: !!ifDue, intervalSec: refreshIntervalSec, notify: notify, showCli: showCli })' \
  "$(grep -A1 '^    checkProcess.command = ' "$root/Main.qml" | sed 's/^ *//' | paste -sd' ')"
check "Main.qml runs its local refresh by Model.localCommand" \
  grep -qx '    localProcess.command = Model.localCommand(checkScript, showCli)' "$root/Main.qml"
check "Main.qml ends a run's wait on Model.startedWord" \
  grep -qx '        if (line === Model.startedWord) root.runWaiting = false' "$root/Main.qml"
# Until the checker says a check is due, that run shows as none.
check "Main.qml counts the run as a check once the checker says Model.dueWord" \
  grep -qx '        else if (line === Model.dueWord) root.runIfDue = false' "$root/Main.qml"
check "and shows none before" grep -qx '  readonly property bool checking: checkProcess.running && !runIfDue || fileChecking' "$root/Main.qml"

# The checker decides whether a skip applies and writes it as each row's
# skipped; Model.js reads that field and compares no versions itself.
# The contract cases read the fields the checker writes and
# tests/model.test.mjs feeds Model.js rows with them, so only these say
# both use one name. The rows are the checker's own: row_derive and
# row_json, which build every row a check writes, on a repo row the vendor
# is ahead on (the repo has 1.0-1).
# qml_row <installed> <latest> <hold seconds> <jq filter> [<facts>]: that
# row, with a skip of 1.2 in the settings, through the filter; the release
# first seen now, the recipe holding it that long (tests/py/call repoRow).
qml_row() {
  jq -cn --arg i "$1" --arg l "$2" --argjson h "$3" --argjson x "${5:-{\}}" '[$i, $l, $h, $x]' \
    | python3 -I "$root/tests/py/call" repoRow | jq -r "$4"
}
check "Model.js reads the skipped field bin/omabump-check writes" grep -q 'app.skipped === true' "$root/Model.js"
same "the rows a check writes (row_json) carry skipped" true "$(qml_row 1.0-1 1.2 0 .skipped)"
refuse "Model.js compares no versions" grep -qiE 'vercmp\(|rpmvercmp' "$root/Model.js"
# A skip leaves the settings only once a run read it and found it over.
check "Model.js drops a skip by the skipEnded field bin/omabump-check writes" grep -q 'app.skipEnded' "$root/Model.js"
same "the rows a check writes (row_json) carry skipEnded" '1.2|' \
  "$(qml_row 1.0-1 1.3 0 .skipEnded)|$(qml_row 1.0-1 1.2 0 .skipEnded)"
# A row shortens the release-age hold clause by its key (Model.partText's
# build.hold), never by its words, and writes its end from the date.
same "a check (build_hold_parts) writes the hold as build.hold, its end a date" "build.hold|24|$(( 1767225600 + 86400 ))" \
  "$(qml_row 1.0-1 1.3 86400 '.buildNoteParts[0] | "\(.key)|\(.args[0])|\(.args[1].date)"')"
check "and Model.js shortens it by that key" grep -q 'part.key === "build.hold"' "$root/Model.js"
refuse "Model.js reads no note by its words" grep -qE 'holdNote|Build now from |indexOf\("All current' "$root/Model.js"
same "Model.js caps the quiet settings where load_quiet does" "$(python3 -I "$root/tests/py/call" quietMax)" \
  "$(sed -n 's/^var quietMax = \([0-9]*\)$/\1/p' "$root/Model.js")"

# status.json's runError, and a row's selfUpdating, by the same name on
# both sides: the panel offers no Update or Switch for a selfUpdating row.
check "Model.js reads the runError field bin/omabump-check writes" grep -q 'file.runError' "$root/Model.js"
# write_check, which writes every check's status.json, into a file of its
# own.
same "a check (write_check) writes runError into status.json" "The check stopped early (exit 143)" \
  "$(jq -cn '["The check stopped early (exit 143)"]' | python3 -I "$root/tests/py/call" runErrorWritten | jq -r .)"
check "Model.js reads the selfUpdating field bin/omabump-check writes" \
  grep -q 'function selfUpdating(app) { return !!app && app.selfUpdating === true }' "$root/Model.js"
same "the rows a check writes (row_json) carry selfUpdating" false "$(qml_row 1.0-1 1.2 0 .selfUpdating)"

# The link to a row's release notes: the checker writes releaseNotes and
# releaseNotesVersion, and the panel opens the link only by the rule the
# checker built it by (notes_url_ok, Model.notesUrlOk), for the version
# the row offers.
same "the rows a check writes (row_json) carry releaseNotes, releaseNotesVersion and releaseNotesChangelog" \
  'https://ex.com/n/1.3?a=1&b=2|1.3|true' \
  "$(qml_row 1.0-1 1.3 0 '"\(.releaseNotes)|\(.releaseNotesVersion)|\(.releaseNotesChangelog)"' \
    '{"release_notes": "https://ex.com/n/1.3?a=1&b=2", "release_notes_version": "1.3", "release_notes_changelog": true}')"
check "Model.js reads them" grep -q 'app.releaseNotesVersion' "$root/Model.js"
check "and the changelog field" grep -q 'app.releaseNotesChangelog === true' "$root/Model.js"
check "Panel.qml closes only once the browser has the link" grep -q '^    if (Qt.openUrlExternally(url)) {$' "$root/Panel.qml"
check "the release notes button gives way to two of Update, Build now and Switch" \
  grep -q 'appRow.hasNotes && appRow.textButtons < 2$' "$root/AppRow.qml"
check "and Panel.qml opens only the link Model.notesUrl takes" grep -q '^    var url = Model.notesUrl(app)$' "$root/Panel.qml"
same "and the panel opens no other link" "Panel.qml:1" \
  "$(grep -c 'openUrlExternally' "${qml_files[@]}" | grep -v ':0$' | sed "s|^$root/||" | paste -sd' ')"
if command -v node >/dev/null 2>&1; then
  notes_samples=(https://ex.com https://ex.com:8443/a?b=1\&c=2#d https://github.com/o/r/releases/tag/v1.2%2B3
    https://github.com/MoonshotAI/kimi-code/releases/tag/@moonshot-ai/kimi-code@2.9.1 https://ex.com/%2e
    http://ex.com/ https://localhost/ https://1.2.3.4/ https://ex.0x7f/ https://ex.08/ https://u@ex.com/ 'https://ex.com/a b'
    "https://ex.com/'" 'https://ex.com/"' 'https://ex.com/<x>' 'https://ex.com/\x' $'https://ex.com/\t' https://ex.com/%
    https://ex.com/%2 https://ex.com/%25 https://ex.com/%1f https://ex.com/%7F https://ex.com/é 'https://ex.com/{version}'
    https://-ex.com/ https://ex-.com/ https://ex.com.:1/ "https://ex.com/$(printf 'a%.0s' {1..497})" "https://ex.com/$(printf 'a%.0s' {1..498})" ''
    https://ex.com:0/ https://ex.com:00 https://ex.com:1 https://ex.com:65535/x https://ex.com:65536 https://ex.com:99999/
    https://ex.com:00443/)
  notes_json=$(for u in "${notes_samples[@]}"; do jq -cn --arg u "$u" '[$u]'; done)
  notes_py=$(python3 -I "$root/tests/py/call" notesUrlOk <<<"$notes_json" | paste -sd' ')
  notes_js=$(model_call notesUrlOk <<<"$notes_json" | paste -sd' ')
  same "Model.notesUrlOk takes the links notes_url_ok takes, and no other" "$notes_py" "$notes_js"
  check "and takes some, refuses some" test "${notes_py//true}" != "$notes_py" -a "${notes_py//false}" != "$notes_py"
fi

# A row without Update has no action at all: the panel starts no agent.
refuse "the widget starts no coding agent" grep -qE 'omarchy-agent' "${qml_files[@]}"

# The widget reads states from status.json's fields, never from the
# checker's wording: no "Update check skipped" prefix for unchecked, no
# pattern that strips a switch clause out of a note.
refuse "the widget recognises no state by the checker's wording" \
  grep -qE 'Update check skipped|\(Update switches\|switch\)|(Update switches|switch) to "\)' \
  "${qml_files[@]}" "$root/Model.js"

# Every Model.x the QML reads is a function or value Model.js defines: a
# typo would show only as a binding error in the shell's log.
model_missing=$(comm -23 \
  <(grep -ho 'Model\.[A-Za-z]*' "${qml_files[@]}" | grep -vx 'Model\.js' \
    | sed 's/^Model\.//' | sort -u) \
  <(sed -n 's/^function \([A-Za-z]*\)(.*/\1/p; s/^var \([A-Za-z]*\) = .*/\1/p' "$root/Model.js" | sort -u) | paste -sd' ')
same "the QML reads only what Model.js defines" "" "$model_missing"
check "and they read some" grep -q 'Model\.tooltipText(' "$root/Panel.qml"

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

