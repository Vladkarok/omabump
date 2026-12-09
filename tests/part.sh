#!/bin/bash
# The helpers and scratch are for the part this file sources: read without
# it, they have no use here.
# shellcheck disable=SC2034,SC2329
# A bash part of tests/run: tests/<part>.sh, sourced with the helpers below,
# its tests printed as TAP and the plan last, so a part that stops half way
# has none and counts as failed. tests/run starts it, with the part's
# scratch directory in OMABUMP_TEST_SCRATCH and XDG pointing into it.
#
#   bash tests/part.sh <part>
#
# Bash only for the parts that are still bash (model, qml, panel): their checks
# are lines of shell around node, jq, quickshell and the checker.
set -uo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
part=${1:?usage: tests/part.sh <part>}
[[ $part =~ ^[a-z][a-z-]*$ && $part != part && -f $root/tests/$part.sh ]] || { echo "tests/part.sh: no part '$part'" >&2; exit 2; }
scratch=${OMABUMP_TEST_SCRATCH:?run the part through tests/run}

n=0 failed=0
pass() { n=$((n + 1)); echo "ok $n - $1"; }
# fail <name> [<why>]: the why, each of its lines, after the test's.
fail() {
  local line
  n=$((n + 1)) failed=$((failed + 1))
  echo "not ok $n - $1"
  [[ -z ${2:-} ]] || while IFS= read -r line; do printf '#   %s\n' "$line"; done <<<"$2"
}
# check <name> <command...>: the command must succeed.
check() { local name=$1; shift; if "$@" >/dev/null; then pass "$name"; else fail "$name"; fi; }
# refuse <name> <command...>: the command must fail.
refuse() { local name=$1; shift; if "$@" >/dev/null 2>&1; then fail "$name" "expected a failure"; else pass "$name"; fi; }
# same <name> <expected> <actual>
same() { if [[ $3 == "$2" ]]; then pass "$1"; else fail "$1" "expected '$2', got '$3'"; fi; }

# shellcheck source=/dev/null # tests/<part>.sh
source "$root/tests/$part.sh"
# A part that got to its end with no test skipped all of it (model without
# node): its own SKIP line says why, and the plan says it was meant.
if (( n == 0 )); then echo "1..0 # SKIP"; else echo "1..$n"; fi
exit $(( failed > 0 ))
