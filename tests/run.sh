#!/bin/bash
# The helpers (pass, fail, check, ...) are for the parts this file
# sources: read without those, they have no caller here.
# shellcheck disable=SC2329
# Omabump's tests: the one entry that runs them all. Plain bash: one line
# per test, every test runs, and any failure makes the exit non-zero.
# Nothing touches the network, and every XDG directory points into a
# scratch directory.
#
#   tests/run.sh               every part, in order
#   tests/run.sh <part>...     only those parts
#   tests/run.sh --list        the parts
#   tests/run.sh --bash-files  the bash scripts the lint part checks
#
# Each part is tests/<part>.sh: contract (the black-box cases of
# bin/omabump-check and bin/omabump-install), py (lib/omabump's unit
# tests), self-switch (Omabump's own Update from the last bash release to
# this tree), model (Model.js under node, and where it repeats a rule of
# lib/omabump), qml, sudo-surface, pin-watch, apps-watch, live-canary (the
# workflows' scripts) and lint (bash -n and shellcheck of every bash
# script).
set -uo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
parts=(contract py self-switch model qml sudo-surface pin-watch apps-watch live-canary lint)

# The bash scripts of the checkout: tracked files whose first line names
# bash or sh, or shellcheck's shell=bash for a sourced part.
bash_files() {
  local f line
  # safe.directory: CI's container runs as root on a checkout its runner
  # user owns.
  git -c safe.directory="$root" -C "$root" ls-files -z | while IFS= read -r -d '' f; do
    [[ -f $root/$f && ! -L $root/$f ]] || continue
    IFS= read -r line <"$root/$f" || [[ -n $line ]] || continue
    case $line in
      '#!/bin/bash'*|'#!/usr/bin/env bash'*|'#!/bin/sh'*|'# shellcheck shell=bash'*) printf '%s\n' "$f" ;;
    esac
  done
}
if [[ ${1:-} == --bash-files ]]; then bash_files; exit; fi

# Each part runs in a bash of its own, from the setup below and nothing an
# earlier part left, so one part can run alone. The counts file carries the
# test number on from part to part.
if [[ ${1:-} != --part ]]; then
  if [[ ${1:-} == --list ]]; then printf '%s\n' "${parts[@]}"; exit 0; fi
  (( $# )) || set -- "${parts[@]}"
  for p; do
    [[ " ${parts[*]} " == *" $p "* ]] || { echo "tests/run.sh: no part '$p'; --list names them" >&2; exit 2; }
  done
  mkdir -p "$root/.tests"
  counts=$(mktemp -p "$root/.tests")
  trap 'rm -f "$counts"; rmdir "$root/.tests" 2>/dev/null' EXIT
  # secs <start>: the seconds since $EPOCHREALTIME was <start>.
  secs() { local us=$(( ${EPOCHREALTIME//[!0-9]/} - ${1//[!0-9]/} )); printf '%d.%d' $(( us / 1000000 )) $(( us % 1000000 / 100000 )); }
  n=0 failed=0 run_start=$EPOCHREALTIME
  for p; do
    echo "# $p"
    part_start=$EPOCHREALTIME
    echo "$n" >"$counts"
    OMABUMP_TEST_COUNTS=$counts bash "$root/tests/run.sh" --part "$p"
    rc=$?
    # A part that stopped half way never marked its count as the end: that
    # is a failure too, after the tests it ran.
    part_n="" part_failed="" part_end=""
    read -r part_n part_failed part_end <"$counts"
    if [[ $part_end == end ]]; then
      n=$part_n failed=$(( failed + part_failed ))
    else
      n=$(( ${part_n:-$n} + 1 )) failed=$(( failed + ${part_failed:-0} + 1 ))
      echo "FAIL $n - $p ran to the end: exit $rc"
    fi
    echo "# $p: $(secs "$part_start") s"
  done
  if (( failed )); then
    echo "$failed of $n tests failed ($(secs "$run_start") s)"
    exit 1
  fi
  echo "all $n tests passed ($(secs "$run_start") s)"
  exit 0
fi
part=$2

# Scratch space inside the checkout, never the system temp directory.
mkdir -p "$root/.tests"
scratch=$(mktemp -d -p "$root/.tests")
trap 'rm -rf "$scratch"; rmdir "$root/.tests" 2>/dev/null' EXIT
export XDG_CONFIG_HOME=$scratch/config XDG_STATE_HOME=$scratch/state XDG_CACHE_HOME=$scratch/cache
# The notifications' language is the scratch config's, never the one the
# shell running the tests points at.
unset OMARCHY_LANGUAGE_FILE
mkdir -p "$XDG_CONFIG_HOME/omarchy/omabump"

counts=${OMABUMP_TEST_COUNTS:-/dev/null}
n=$(<"$counts") failed=0
n=${n:-0}
# Each test writes the count, so a part that stops half way still hands on
# the number and the failures it reached.
pass() { n=$((n + 1)); echo "ok $n - $1"; echo "$n $failed" >"$counts"; }
fail() { n=$((n + 1)) failed=$((failed + 1)); echo "FAIL $n - $1${2:+: $2}"; echo "$n $failed" >"$counts"; }
# check <name> <command...>: the command must succeed.
check() { local name=$1; shift; if "$@" >/dev/null; then pass "$name"; else fail "$name"; fi; }
# refuse <name> <command...>: the command must fail.
refuse() { local name=$1; shift; if "$@" >/dev/null 2>&1; then fail "$name" "expected a failure"; else pass "$name"; fi; }
# same <name> <expected> <actual>
same() { if [[ $3 == "$2" ]]; then pass "$1"; else fail "$1" "expected '$2', got '$3'"; fi; }
# tap_part <label> <output> <exit>: a runner's TAP (tests/contract/run,
# tests/py/run) as tests here, one per TAP line, a failure with its reasons,
# and the runner itself failing (no line, fewer lines than its plan) as a
# failure too.
tap_part() {
  local label=$1 out=$2 rc=$3 line="" why="" count=0 plan l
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

# The part's last test number and its failures, for the run that started it.
finish() { echo "$n $failed end" >"$counts"; exit $(( failed > 0 )); }
[[ " ${parts[*]} " == *" $part "* ]] || { echo "tests/run.sh: no part '$part'" >&2; exit 2; }
# shellcheck source=/dev/null # tests/<part>.sh, each one in parts
source "$root/tests/$part.sh"
finish
