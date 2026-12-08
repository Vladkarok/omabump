# shellcheck shell=bash
# The black-box contract suite (tests/contract), sourced by tests/run.sh
# (its helpers and $root): each case one test, run against this checkout's
# bin/omabump-check and bin/omabump-install as commands. The runner prints
# TAP; a case that fails is a FAIL here, with the runner's reasons after it.

: "${root:?}"
contract_out=$(timeout 1800 python3 -I "$root/tests/contract/run" </dev/null 2>&1)
tap_part contract "$contract_out" $?
