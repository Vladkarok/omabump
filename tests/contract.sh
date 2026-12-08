# shellcheck shell=bash
# The black-box contract suite (tests/contract), sourced by tests/run.sh
# (its helpers and $root): each case one test, run against this checkout's
# bin/omabump-check (the Python checker) and bin/omabump-install (the bash
# installer) as commands. Then the check cases once more against
# bin/omabump-check-bash, the checker's bash fallback, which the contract
# holds as long as it ships, and the install cases once more against
# bin/omabump-install-py, the installer in Python. The runner prints TAP; a case that fails is a FAIL here, with the
# runner's reasons after it.

: "${root:?}"
contract_out=$(timeout 1800 python3 -I "$root/tests/contract/run" </dev/null 2>&1)
tap_part contract "$contract_out" $?
contract_out=$(timeout 1800 python3 -I "$root/tests/contract/run" --check-cmd omabump-check-bash check/ </dev/null 2>&1)
tap_part "contract (bash)" "$contract_out" $?
contract_out=$(timeout 1800 python3 -I "$root/tests/contract/run" --install-cmd omabump-install-py install/ </dev/null 2>&1)
tap_part "contract (Python installer)" "$contract_out" $?
