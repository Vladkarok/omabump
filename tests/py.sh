# shellcheck shell=bash
# The Python checker's unit tests (tests/py/run, of lib/omabump), sourced by
# tests/run.sh (its helpers and $root). The runner prints TAP; each line is
# one test here. Its whole runs, bin/omabump-check, are the contract part's.

: "${root:?}"
py_out=$(timeout 600 python3 -I "$root/tests/py/run" </dev/null 2>&1)
tap_part "py unit" "$py_out" $?
