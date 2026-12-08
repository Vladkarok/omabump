# shellcheck shell=bash
# Omabump's own Update from the last release with the bash installer to
# this tree (tests/contract/self-switch), sourced by tests/run.sh (its
# helpers and $root). The runner prints TAP; each scenario is one test.

: "${root:?}"
switch_out=$(timeout 600 python3 -I "$root/tests/contract/self-switch" </dev/null 2>&1)
tap_part self-switch "$switch_out" $?
