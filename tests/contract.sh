# shellcheck shell=bash
# The black-box contract suite (tests/contract), sourced by tests/run.sh
# (its helpers and $root): each case one test, run against this checkout's
# bin/omabump-check and bin/omabump-install as commands. The runner prints
# TAP; a case that fails is a FAIL here, with the runner's reasons after it.

: "${root:?}"
contract_out=$(timeout 1800 python3 -I "$root/tests/contract/run" </dev/null 2>&1)
contract_rc=$?
contract_cases=0 contract_why=""
flush_case() {
  [[ -n ${contract_line:-} ]] || return 0
  if [[ $contract_line == ok* ]]; then pass "contract: ${contract_line#ok * - }"; else fail "contract: ${contract_line#not ok * - }" "$contract_why"; fi
  contract_line="" contract_why=""
}
contract_line=""
while IFS= read -r line; do
  case $line in
    "ok "*|"not ok "*) flush_case; contract_line=$line contract_cases=$((contract_cases + 1)) ;;
    "#   kept "*) ;;
    "#   "*) contract_why+=${contract_why:+; }${line#\#   } ;;
  esac
done <<<"$contract_out"
flush_case
# The runner itself failing (no case run, a crash, fewer cases reported
# than its plan of 1..N) is a failure too.
contract_plan=$(sed -n 's/^1\.\.\([0-9]*\)$/\1/p' <<<"$contract_out" | head -n1)
if (( contract_cases == 0 )); then
  fail "contract: the runner ran cases" "exit $contract_rc: $(tail -n 5 <<<"$contract_out")"
elif [[ $contract_plan != "$contract_cases" ]]; then
  fail "contract: the runner reported every case" "${contract_cases} of ${contract_plan:-?}: $(tail -n 5 <<<"$contract_out")"
elif (( contract_rc != 0 )) && ! grep -q '^not ok ' <<<"$contract_out"; then
  fail "contract: the runner ended well" "exit $contract_rc: $(tail -n 5 <<<"$contract_out")"
fi
