# shellcheck shell=bash
# The Python checker (lib/omabump, bin/omabump-check-py), sourced by
# tests/run.sh (its helpers and $root): its unit tests (tests/py/run), then
# every check case of the contract suite run against omabump-check-py, the
# same cases the contract part runs against bin/omabump-check. Both runners
# print TAP; each line is one test here.

: "${root:?}"
# tap_part <label> <output> <exit>: one test per TAP line, a failure with
# its reasons, and the runner itself failing (no line, fewer lines than its
# plan) as a failure too.
tap_part() {
  local label=$1 out=$2 rc=$3 line="" why="" count=0 plan
  flush_tap() {
    [[ -n $line ]] || return 0
    if [[ $line == ok* ]]; then pass "$label: ${line#ok * - }"; else fail "$label: ${line#not ok * - }" "$why"; fi
    line="" why=""
  }
  while IFS= read -r l; do
    case $l in
      "ok "*|"not ok "*) flush_tap; line=$l count=$((count + 1)) ;;
      "#   kept "*) ;;
      "#   "*) why+=${why:+; }${l#\#   } ;;
    esac
  done <<<"$out"
  flush_tap
  plan=$(sed -n 's/^1\.\.\([0-9]*\)$/\1/p' <<<"$out" | head -n1)
  if (( count == 0 )); then
    fail "$label: the runner ran tests" "exit $rc: $(tail -n 5 <<<"$out")"
  elif [[ $plan != "$count" ]]; then
    fail "$label: the runner reported every test" "$count of ${plan:-?}: $(tail -n 5 <<<"$out")"
  elif (( rc != 0 )) && ! grep -q '^not ok ' <<<"$out"; then
    fail "$label: the runner ended well" "exit $rc: $(tail -n 5 <<<"$out")"
  fi
}

py_out=$(timeout 600 python3 -I "$root/tests/py/run" </dev/null 2>&1)
tap_part "py unit" "$py_out" $?
py_out=$(timeout 1800 python3 -I "$root/tests/contract/run" --check-cmd omabump-check-py check/ </dev/null 2>&1)
tap_part "py contract" "$py_out" $?
