# shellcheck shell=bash disable=SC2154,SC2016 # root, scratch and the helpers come from tests/run.sh; single quotes hold the stub's code and the report's Markdown
# Sourced by tests/run.sh: the reporting half of .github/scripts/live-canary
# (which failures are news, the issue body, the step output, the previous
# run's state) against results and a gh of its own, so nothing reaches the
# network. The checks themselves run only against the real world, in the
# workflow.

# --- .github/scripts/live-canary --------------------------------------------------

lc=$scratch/live-canary
mkdir -p "$lc/now" "$lc/bin"
# lc_set <check> <outcome> [log line...]: that check's result in $lc/now.
lc_set() {
  local c=$1 o=$2
  shift 2
  printf '%s\n' "$o" >"$lc/now/$c.outcome"
  if (( $# )); then printf '%s\n' "$@" >"$lc/now/$c.log"; else : >"$lc/now/$c.log"; fi
}
lc_green() { lc_set mise success 'mise_row: state update'; lc_set feeds success 'ok a 1.0'; lc_set build success 'Built: crush-bin 1-1'; }
# lc_report [previous ids...]: the report against them, its exit in lc_rc,
# its body in lc_out and the state it wrote in lc_state.
lc_report() {
  printf '%s\n' "$@" >"$lc/previous"
  rm -f "$lc/state" "$lc/twice"
  lc_out=$(timeout 60 "$root/.github/scripts/live-canary" report --now "$lc/now" --previous "$lc/previous" \
    --state "$lc/state" --twice "$lc/twice" --run-url https://github.com/o/r/actions/runs/7 2>&1 </dev/null)
  lc_rc=$?
  lc_state=$(cat "$lc/state" 2>/dev/null)
  lc_twice=$(cat "$lc/twice" 2>/dev/null)
}

lc_green
lc_report
same "live-canary: every check passed: no body, exit 0" '0|' "$lc_rc|$lc_out"
same "live-canary: and nothing failing is remembered" '' "$lc_state"
check "live-canary: the state file is written all the same" test -f "$lc/state"

lc_report mise feed:a
same "live-canary: a pass after failures closes: exit 0" 0 "$lc_rc"

lc_set mise failure 'mise: 2026.12.2' 'FAIL mise: mise_backend_error: mise ls --backend failed' 'FAIL mise: crush is not in mise_safe_json' 'END mise'
lc_report
same "live-canary: a check failing for the first time is no news" 4 "$lc_rc"
same "live-canary: its id is remembered, once" mise "$lc_state"
check "live-canary: the body says it failed in this run only" grep -qF '**Failed in this run only**' <<<"$lc_out"
refuse "live-canary: and not that it failed twice" grep -qF 'and the scheduled run before it' <<<"$lc_out"
check "live-canary: the body names the run" grep -qF '[this run](https://github.com/o/r/actions/runs/7)' <<<"$lc_out"
check "live-canary: the body starts with its marker" test "$(head -n1 <<<"$lc_out")" = '<!-- live-canary -->'
check "live-canary: the failing check has a section" grep -qxF '### `mise`' <<<"$lc_out"
check "live-canary: with its FAIL lines" grep -qxF 'FAIL mise: mise_backend_error: mise ls --backend failed' <<<"$lc_out"
refuse "live-canary: a passing check has none" grep -qF '### `feeds`' <<<"$lc_out"

lc_report mise
same "live-canary: the same check failing in two runs in a row is news" 3 "$lc_rc"
check "live-canary: the body says so" grep -qF '**Failed in this run and the scheduled run before it:** `mise`.' <<<"$lc_out"

lc_report build feed:a
same "live-canary: another check failing before is no news" 4 "$lc_rc"

# Feeds count one by one: another feed failing each week is a network, not
# a feed that broke.
lc_set mise success
lc_set feeds failure 'ok a 1.0' 'retry b in 30s: could not fetch' 'FAIL feed:b: {"type":"json"}: could not fetch https://b (curl exit 22)' \
  'FAIL feed:c: {"type":"regex"}: feed returned no version' 'END feeds'
lc_report feed:a
same "live-canary: feeds failing that did not fail before: no news" 4 "$lc_rc"
same "live-canary: each failing feed is remembered" $'feed:b\nfeed:c' "$lc_state"
lc_report feed:c feed:x
same "live-canary: a feed failing twice in a row is news" 3 "$lc_rc"
same "live-canary: --twice holds only the ids that failed twice" feed:c "$lc_twice"
check "live-canary: it is named as failing twice" grep -qF '**Failed in this run and the scheduled run before it:** `feed:c`.' <<<"$lc_out"
check "live-canary: the other as failing once" grep -qF '(once is not news, a network error can do that): `feed:b`.' <<<"$lc_out"
# Stopped half way (the step's time limit): the feeds it reached, and the
# check itself.
lc_set feeds failure 'FAIL feed:b: could not fetch' 'retry c in 30s: could not fetch'
lc_report
same "live-canary: a check stopped half way counts as failed beside its FAIL lines" $'4|feed:b\nfeeds' "$lc_rc|$lc_state"

# A check that failed without saying what: the job died before the check
# ran, or the check stopped half way.
lc_set feeds success
lc_set build failure 'Running: bin/omabump-install --build crush-bin' 'Killed'
lc_report
same "live-canary: a failure with no FAIL line counts as the check's" '4|build' "$lc_rc|$lc_state"
lc_set build '' ; rm -f "$lc/now/build.log"
lc_report build
same "live-canary: a job that ended before its check counts as failed, twice is news" '3|build' "$lc_rc|$lc_state"
check "live-canary: the body says there is no log" grep -qF 'No log: the job ended before the check ran (outcome: none).' <<<"$lc_out"
rm -f "$lc/now/build.outcome"
lc_report
same "live-canary: no outcome file at all is a failure too" '4|build' "$lc_rc|$lc_state"

# A passing check's FAIL lines do not count: the outcome decides.
lc_green
lc_set feeds success 'FAIL feed:z: printed by a check that passed'
lc_report feed:z
same "live-canary: FAIL lines of a passing check are not failures" '0|' "$lc_rc|$lc_state"

# Ids are read only in their own shape: no line of a log, nor of the state
# file, gets into the body's id lists or the state as anything else.
lc_set feeds failure 'FAIL feed:a`@someone: x' 'FAIL Feed:B: x' 'END feeds'
lc_report 'feed:a`@someone'
same "live-canary: lines with odd ids are not ids: the check's name counts" '4|feeds' "$lc_rc|$lc_state"
lc_green

# The logs are text: a fence or a mention in one stays inside the block.
lc_set build failure 'FAIL build: the run did not reach the staging' '```' '@vladkarok see ````' 'END build'
lc_report build
fence=$(grep -m1 -E '^`{3,}$' <<<"$lc_out")
same "live-canary: the log's fence is one longer than its longest run of backticks" '`````' "$fence"
same "live-canary: and closes the block" 2 "$(grep -cxF -- "$fence" <<<"$lc_out")"
check "live-canary: the mention is inside it" awk -v f="$fence" '$0 == f { n++ } /@vladkarok/ { exit !(n == 1) }' <<<"$lc_out"
lc_green

# Logs of any size: the body stays below GitHub's 65536 characters.
for c in mise feeds build; do
  { for i in $(seq 1 3000); do printf 'FAIL %s: line %d %s\n' "$c" "$i" "$(printf '%0100d' 0)"; done; echo "END $c"; } >"$lc/now/$c.log"
  printf 'failure\n' >"$lc/now/$c.outcome"
done
lc_report mise feeds build
same "live-canary: huge logs, still news" 3 "$lc_rc"
check "live-canary: the body stays under 65536 characters" test "${#lc_out}" -lt 65536
check "live-canary: each log keeps its FAIL lines' start" grep -qF 'FAIL build: line 1 ' <<<"$lc_out"
check "live-canary: and its end" grep -qF 'FAIL build: line 3000 ' <<<"$lc_out"
lc_green

same "live-canary: report with a --now that is no directory is a usage error" 2 "$(timeout 30 "$root/.github/scripts/live-canary" report --now "$lc/none" >/dev/null 2>&1 </dev/null; echo $?)"
same "live-canary: an unknown command is a usage error" 2 "$(timeout 30 "$root/.github/scripts/live-canary" nonsense >/dev/null 2>&1 </dev/null; echo $?)"

# --- output: the log as a step output ------------------------------------------------

printf 'first\nsecond\n' >"$lc/small.log"
lc_out=$(timeout 60 "$root/.github/scripts/live-canary" output "$lc/small.log" </dev/null)
delim=$(sed -n '1s/^log<<//p' <<<"$lc_out")
check "live-canary output: a random delimiter" grep -qE '^live-canary-[0-9a-f]{32}$' <<<"$delim"
same "live-canary output: a small log whole, between the delimiters" "log<<$delim"$'\nfirst\nsecond\n'"$delim" "$lc_out"
{ for i in $(seq 1 2000); do printf 'line %04d %s\n' "$i" "$(printf '%040d' 0)"; done; } >"$lc/big.log"
lc_out=$(timeout 60 "$root/.github/scripts/live-canary" output "$lc/big.log" </dev/null)
check "live-canary output: a big one cut to about 30000 bytes" test "$(wc -c <<<"$lc_out")" -le 30200
same "live-canary output: from a line start, to its end" "$(sed -n 2p <<<"$lc_out" | cut -c1-5)|$(tail -n2 <<<"$lc_out" | head -n1 | cut -c1-9)" "line |line 2000"
lc_out=$(timeout 60 "$root/.github/scripts/live-canary" output "$lc/missing.log" </dev/null)
same "live-canary output: no log, an empty output" 2 "$(wc -l <<<"$lc_out")"

# --- previous: the last scheduled run's state, through gh ---------------------------

# gh: run list prints $lc/runs; run download writes $lc/artifact/failing
# into --dir, or fails when there is none. Every call goes to $lc/gh.log.
cat >"$lc/bin/gh" <<'EOF'
#!/bin/bash
printf '%s\n' "$*" >>"$LC/gh.log"
case "$1 $2" in
  "run list") [[ -f $LC/runs ]] || exit 1; cat "$LC/runs" ;;
  "run download")
    [[ -f $LC/artifact/failing ]] || { echo "no artifact matches" >&2; exit 1; }
    while (( $# )); do [[ $1 == --dir ]] && cp "$LC/artifact/failing" "$2/failing"; shift; done ;;
  *) exit 1 ;;
esac
EOF
chmod +x "$lc/bin/gh"
lc_prev() {
  lc_out=$(LC=$lc PATH=$lc/bin:$PATH GITHUB_REPOSITORY=o/r GITHUB_RUN_ID=9 timeout 60 "$root/.github/scripts/live-canary" previous 2>/dev/null </dev/null)
  lc_rc=$?
}
mkdir -p "$lc/artifact"
printf '9\n8\n7\n' >"$lc/runs"
printf 'mise\nfeed:b\nnot an id\n' >"$lc/artifact/failing"
lc_prev
same "live-canary previous: the ids of the run before this one" $'0|mise\nfeed:b' "$lc_rc|$lc_out"
check "live-canary previous: asks only scheduled, completed runs of this workflow" \
  grep -qxF 'run list --repo o/r --workflow live-canary.yml --event schedule --status completed --limit 10 --json databaseId --jq .[].databaseId' "$lc/gh.log"
check "live-canary previous: downloads run 8's state, not this run's" grep -qE '^run download 8 --repo o/r --name live-canary-state --dir ' "$lc/gh.log"
rm -f "$lc/artifact/failing"
lc_prev
same "live-canary previous: a run without the state: nothing failed before" '0|' "$lc_rc|$lc_out"
printf '9\n' >"$lc/runs"
lc_prev
same "live-canary previous: no earlier run: nothing failed before" '0|' "$lc_rc|$lc_out"
rm -f "$lc/runs"
lc_prev
same "live-canary previous: gh failing: nothing failed before" '0|' "$lc_rc|$lc_out"

# --- build: its argument -------------------------------------------------------------

same "live-canary build: a commit that is not 40-hex is a usage error" 2 "$(timeout 30 "$root/.github/scripts/live-canary" build HEAD >/dev/null 2>&1 </dev/null; echo $?)"
same "live-canary mise: takes no commit" 2 "$(timeout 30 "$root/.github/scripts/live-canary" mise "$(printf 'a%.0s' {1..40})" >/dev/null 2>&1 </dev/null; echo $?)"
same "live-canary build: one commit at most" 2 "$(timeout 30 "$root/.github/scripts/live-canary" build "$(printf 'a%.0s' {1..40})" x >/dev/null 2>&1 </dev/null; echo $?)"

# --- the pin repair ------------------------------------------------------------------

lc_c=$(printf 'c%.0s' {1..40}) lc_p=$(printf 'a%.0s' {1..40})

# report --pin: build fails twice only at the same pin.
lc_pinned() {  # <pin> [previous ids...]
  local pin=$1; shift
  printf '%s\n' "$@" >"$lc/previous"
  lc_out=$(timeout 60 "$root/.github/scripts/live-canary" report --now "$lc/now" --previous "$lc/previous" \
    --state "$lc/state" --twice "$lc/twice" --pin "$pin" 2>&1 </dev/null)
  lc_rc=$?
  lc_state=$(cat "$lc/state" 2>/dev/null) lc_twice=$(cat "$lc/twice" 2>/dev/null)
}
lc_green
lc_set build failure 'FAIL build: x' 'END build'
lc_pinned "$lc_p"
same "report --pin: a failing build leaves the pin it built in the state" $'build\npin:'"$lc_p" "$lc_state"
lc_pinned "$lc_p" build "pin:$lc_p"
same "report --pin: build failing twice at the same pin is news" "3|build" "$lc_rc|$lc_twice"
lc_pinned "$lc_c" build "pin:$lc_p"
same "report --pin: at a pin that moved since, it failed once" "4|" "$lc_rc|$lc_twice"
lc_pinned "$lc_p" build
same "report --pin: a state without the pin (before --pin) counts as another pin" "4|" "$lc_rc|$lc_twice"
lc_set feeds failure 'FAIL feed:a: x' 'END feeds'
lc_pinned "$lc_c" build feed:a "pin:$lc_p"
same "report --pin: other ids repeat as before" "3|feed:a" "$lc_rc|$lc_twice"
lc_green
lc_set mise failure 'FAIL mise: x' 'END mise'
lc_pinned "$lc_p"
same "report --pin: no pin in the state while build passes" mise "$lc_state"
same "report --pin: takes only a 40-hex commit" 2 "$(timeout 30 "$root/.github/scripts/live-canary" report --now "$lc/now" --pin HEAD >/dev/null 2>&1 </dev/null; echo $?)"
lc_green
# lc_pin_state <event> [try]: pin-state of $lc/now and $lc/twice.
lc_pin_state() {
  lc_out=$(timeout 30 "$root/.github/scripts/live-canary" pin-state --now "$lc/now" --twice "$lc/twice" --event "$1" --try "${2:-false}" 2>&1 </dev/null)
  lc_rc=$?
}
lc_green
lc_set build failure 'FAIL build: the run did not reach the staging' 'END build'
lc_report build
lc_pin_state schedule
same "pin-state: build failing in two scheduled runs in a row: broken" '0|broken' "$lc_rc|$lc_out"
lc_pin_state workflow_dispatch
same "pin-state: a manual run never says broken" '0|' "$lc_rc|$lc_out"
lc_report
lc_pin_state schedule
same "pin-state: build failing once: nothing to do yet" '0|' "$lc_rc|$lc_out"
lc_set feeds failure 'FAIL feed:a: x' 'END feeds'
lc_report feed:a
lc_pin_state schedule
same "pin-state: another check failing twice is not the pin's business" '0|' "$lc_rc|$lc_out"
lc_green
lc_set mise failure 'FAIL mise: x' 'END mise'
lc_report mise
lc_pin_state schedule
same "pin-state: build passing in a scheduled run: works" '0|works' "$lc_rc|$lc_out"
lc_pin_state workflow_dispatch
same "pin-state: a manual run that passes closes nothing" '0|' "$lc_rc|$lc_out"
lc_pin_state workflow_dispatch true
same "pin-state: a manual run asking for a candidate: try" '0|try' "$lc_rc|$lc_out"
lc_pin_state schedule true
same "pin-state: --try counts only on a manual run" '0|works' "$lc_rc|$lc_out"
lc_set build ''; rm -f "$lc/now/build.log"
lc_report
lc_pin_state schedule
same "pin-state: a build job that never ran is no pass" '0|' "$lc_rc|$lc_out"
lc_green

lc_action() { timeout 30 "$root/.github/scripts/live-canary" pin-action "$@" 2>&1 </dev/null; }
same "pin-action: broken, a candidate that builds: pr" pr "$(lc_action broken success "$lc_c" success)"
same "pin-action: try, a candidate that builds: pr" pr "$(lc_action try success "$lc_c" success)"
same "pin-action: a candidate that fails: candidate-failed" candidate-failed "$(lc_action broken success "$lc_c" failure)"
same "pin-action: a candidate build that never ran: candidate-failed" candidate-failed "$(lc_action broken success "$lc_c" '')"
same "pin-action: no candidate old enough: no-candidate" no-candidate "$(lc_action broken success '' '')"
same "pin-action: the candidate job failed: pick-failed" pick-failed "$(lc_action broken failure '' '')"
same "pin-action: a candidate that is not 40-hex: pick-failed" pick-failed "$(lc_action broken success 'abc; rm -rf /' success)"
same "pin-action: works: close" close "$(lc_action works skipped '' '')"
same "pin-action: nothing to do: none" none "$(lc_action '' skipped '' '')"
same "pin-action: wants four arguments" 2 "$(lc_action broken success >/dev/null; echo $?)"

lc_note() { lc_out=$(timeout 30 "$root/.github/scripts/live-canary" pin-note "$@" 2>&1 </dev/null); lc_rc=$?; }
lc_note candidate-failed --commit "$lc_c" --date 2026-12-03T17:59:15Z --run-url https://github.com/o/r/actions/runs/7
same "pin-note: a failed candidate, linked, in one line" \
  "0|**Pin repair:** the candidate, omarchy-pkgs [\`ccccccc\`](https://github.com/omacom/omarchy-pkgs/commit/$lc_c) (2026-12-03T17:59:15Z), was built too and failed as well, so there is no pull request ([the run](https://github.com/o/r/actions/runs/7))." \
  "$lc_rc|$lc_out"
lc_note candidate-failed --commit "$lc_c"
same "pin-note: a failed candidate needs its date" 2 "$lc_rc"
lc_note no-candidate
check "pin-note: no candidate yet" grep -qF 'is old enough to try yet' <<<"$lc_out"
lc_note pick-failed --run-url https://github.com/o/r/actions/runs/7
check "pin-note: the pick failed" grep -qF 'no candidate could be picked, so there is no pull request ([the run]' <<<"$lc_out"
lc_note pr
same "pin-note: no note for a pull request" 2 "$lc_rc"

# pin-body: the two builds and the report.
mkdir -p "$lc/old" "$lc/new"
printf 'failure\n' >"$lc/old/build.outcome"
printf '%s\n' 'Pin: aaaa' 'FAIL build: the run did not reach the staging of a built crush-bin package' '```' '@vladkarok look' 'END build' >"$lc/old/build.log"
printf 'success\n' >"$lc/new/build.outcome"
printf '%s\n' 'Pin: cccc' 'Built: crush-bin 0.105.0-1 (103M)' 'END build' >"$lc/new/build.log"
printf '<!-- pin-watch -->\nreport line\n````diff\n+x\n````\n' >"$lc/report.md"
lc_body() { lc_out=$(timeout 60 "$root/.github/scripts/live-canary" pin-body --pin "$lc_p" --commit "$lc_c" --date 2026-12-03T17:59:15Z \
  --old "$lc/old" --new "$lc/new" --run-url https://github.com/o/r/actions/runs/7 "$@" 2>&1 </dev/null); lc_rc=$?; }
lc_body --state broken --report "$lc/report.md"
same "pin-body: made" 0 "$lc_rc"
same "pin-body: starts with the marker the close step looks for" '<!-- pin-repair:broken -->' "$(head -n1 <<<"$lc_out")"
check "pin-body: says why" grep -qF 'failed in two scheduled runs in a row' <<<"$lc_out"
check "pin-body: from the old pin" grep -qF -- "- From [\`aaaaaaa\`](https://github.com/omacom/omarchy-pkgs/commit/$lc_p)" <<<"$lc_out"
check "pin-body: to the candidate, with its date" grep -qF -- "- To [\`ccccccc\`](https://github.com/omacom/omarchy-pkgs/commit/$lc_c) (2026-12-03T17:59:15Z)" <<<"$lc_out"
check "pin-body: the old pin's failure" grep -qxF 'FAIL build: the run did not reach the staging of a built crush-bin package' <<<"$lc_out"
check "pin-body: the candidate's build" grep -qxF 'Built: crush-bin 0.105.0-1 (103M)' <<<"$lc_out"
check "pin-body: the report" grep -qxF 'report line' <<<"$lc_out"
check "pin-body: the sections in order" awk '/^### Build at the old pin$/ { a = NR } /^### Build at the candidate$/ { b = NR } /^### Changes between the pins$/ { c = NR } END { exit !(a && a < b && b < c) }' <<<"$lc_out"
fence=$(grep -m1 -E '^`{3,}$' <<<"$lc_out")
same "pin-body: a log's fence outlasts its backticks" '````' "$fence"
check "pin-body: the mention stays inside the block" awk -v f="$fence" '$0 == f { n++ } /@vladkarok/ { exit !(n == 1) }' <<<"$lc_out"
check "pin-body: says how to run CI" grep -qF 'close and reopen it to run CI' <<<"$lc_out"
lc_body --state try --report "$lc/report.md"
same "pin-body: a run a person asked for has its own marker" '<!-- pin-repair:try -->' "$(head -n1 <<<"$lc_out")"
: >"$lc/empty.md"
lc_body --state broken --report "$lc/empty.md"
check "pin-body: an empty report: nothing worth a look" grep -qF 'Nothing Build now runs changed' <<<"$lc_out"
lc_body --state broken --report "$lc/missing.md"
check "pin-body: no report: how to make it" grep -qF "run \`.github/scripts/pin-watch --to $lc_c\`" <<<"$lc_out"
lc_body --state works --report "$lc/report.md"
same "pin-body: only for broken or try" 2 "$lc_rc"
lc_body --state broken --date 2026-12-03 --report "$lc/report.md"
same "pin-body: a date not as pins.json holds it is refused" 2 "$lc_rc"

# Big logs and a big report: the body stays below 65536 characters, the
# report cut at a line, its open block closed, and a line saying so.
{ for i in $(seq 1 3000); do printf 'FAIL build: line %d %s\n' "$i" "$(printf '%0100d' 0)"; done; echo 'END build'; } >"$lc/old/build.log"
{ for i in $(seq 1 3000); do printf 'line %d %s\n' "$i" "$(printf '%0100d' 0)"; done; echo 'END build'; } >"$lc/new/build.log"
{ printf '<!-- pin-watch -->\n### Code Build now runs\n\n````diff\n'; for i in $(seq 1 3000); do printf '+é line %d %s\n' "$i" "$(printf '%0100d' 0)"; done; printf '````\n'; } >"$lc/report.md"
lc_body --state broken --report "$lc/report.md"
check "pin-body: huge logs and report stay under 65536 characters" test "$(wc -c <<<"$lc_out")" -lt 65536
check "pin-body: the report's open block is closed" test "$(tail -n3 <<<"$lc_out" | head -n1)" = '````'
check "pin-body: and the cut is said" grep -qF "(Cut here to fit the pull request: run \`.github/scripts/pin-watch --to $lc_c\` for all of it.)" <<<"$lc_out"
check "pin-body: the old log keeps its first FAIL line" grep -qF 'FAIL build: line 1 ' <<<"$lc_out"

# bump: commit and date, nothing else.
printf '{\n  "omarchyPkgs": {\n    "commit": "%s",\n    "date": "2026-11-27T09:51:01Z",\n    "ref": "refs/heads/master"\n  }\n}\n' "$lc_p" >"$lc/pins.json"
timeout 30 "$root/.github/scripts/live-canary" bump "$lc/pins.json" "$lc_c" 2026-12-03T17:59:15Z </dev/null
same "bump: pins.json at the candidate, its date, the ref kept, in the file's own layout" \
  "$(printf '{\n  "omarchyPkgs": {\n    "commit": "%s",\n    "date": "2026-12-03T17:59:15Z",\n    "ref": "refs/heads/master"\n  }\n}' "$lc_c")" "$(cat "$lc/pins.json")"
same "bump: a commit that is not 40-hex is refused" 2 "$(timeout 30 "$root/.github/scripts/live-canary" bump "$lc/pins.json" HEAD 2026-12-03T17:59:15Z >/dev/null 2>&1 </dev/null; echo $?)"
same "bump: and a date not as pins.json holds it" 2 "$(timeout 30 "$root/.github/scripts/live-canary" bump "$lc/pins.json" "$lc_c" '2026-12-03"' >/dev/null 2>&1 </dev/null; echo $?)"
check "bump: a refused bump leaves the file alone" grep -qF "\"commit\": \"$lc_c\"" "$lc/pins.json"
