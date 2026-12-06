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
  rm -f "$lc/state"
  lc_out=$(timeout 60 "$root/.github/scripts/live-canary" report --now "$lc/now" --previous "$lc/previous" \
    --state "$lc/state" --run-url https://github.com/o/r/actions/runs/7 2>&1 </dev/null)
  lc_rc=$?
  lc_state=$(cat "$lc/state" 2>/dev/null)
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
