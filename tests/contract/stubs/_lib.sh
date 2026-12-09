# shellcheck shell=bash
# Sourced by every stub of tests/contract. The runner copies the stubs into
# <scratch>/stubs and compiles the case's world into <scratch>/world, so a
# stub finds its world next to itself and needs no environment variable.
# Each call is one line of world/calls.log: the command's name and its
# arguments joined by blanks, a line break in an argument written as \n.
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/../world" && pwd)
# The stub's own name, for the stubs that answer under several (rules).
# shellcheck disable=SC2034 # read by the stubs that source this
me=${0##*/}

# log <words...>: one line of the call log. With world/logenv/<stub>, a
# list of variable names, one line of world/env.log too: the call and
# NAME=value for each of them that is set.
log() {
  local IFS=' ' line name
  line="$*"
  line=${line//$'\n'/\\n}
  printf '%s\n' "$line" >>"$W/calls.log"
  if [[ -f $W/logenv/$1 ]]; then
    while IFS= read -r name; do
      [[ -n $name && -v $name ]] && line+=" $name=${!name}"
    done <"$W/logenv/$1"
    printf '%s\n' "$line" >>"$W/env.log"
  fi
}

# under_root <path>: the path lies in the case's scratch directory or its
# machine's root (sys, a directory of its own under /tmp), with no ..
# component: the only places a stub that writes may touch.
under_root() {
  local root sys
  root=$(<"$W/root")
  sys=$(<"$W/sys")
  [[ ($1 == "$root"/* || $1 == "$sys"/*) && /$1/ != */../* ]]
}

# rules <name> <args...>: answers from world/rules/<name>/, whose rule
# directories (in name order, then default) each hold: match, kind (exact
# or glob, against the arguments joined by blanks), exit, and optionally
# stdout, stderr, stdout-from (a file to print instead), writes (lines of
# "<destination>\t<source file>", copied before the answer) and appends
# (the same, appended), and hang (the answer printed, it sleeps until it is
# stopped). Returns 98 when no rule matches, and 200 for a rule with real
# (realGit's: the real git answers; RULE_DIR names the rule).
rules() {
  local name=$1 dir rule pat kind dest src
  shift
  local args="$*"
  dir=$W/rules/$name
  [[ -d $dir ]] || return 98
  for rule in "$dir"/[0-9]* "$dir"/default; do
    [[ -d $rule ]] || continue
    if [[ ${rule##*/} != default ]]; then
      pat=$(<"$rule/match") kind=$(<"$rule/kind")
      if [[ $kind == exact ]]; then
        [[ $args == "$pat" ]] || continue
      else
        # shellcheck disable=SC2053 # a glob on purpose
        [[ $args == $pat ]] || continue
      fi
    fi
    # A rule of realGit's that hands the call to the real git (as it is,
    # or as realargs says).
    if [[ -f $rule/real ]]; then
      # shellcheck disable=SC2034 # read by realgit
      RULE_DIR=$rule
      return 200
    fi
    if [[ -f $rule/writes ]]; then
      while IFS=$'\t' read -r dest src; do
        [[ -n $dest ]] || continue
        mkdir -p -- "${dest%/*}" && cp -- "$src" "$dest"
      done <"$rule/writes"
    fi
    if [[ -f $rule/appends ]]; then
      while IFS=$'\t' read -r dest src; do
        [[ -n $dest ]] || continue
        mkdir -p -- "${dest%/*}" && cat -- "$src" >>"$dest"
      done <"$rule/appends"
    fi
    if [[ -f $rule/stdout-from ]]; then
      src=$(<"$rule/stdout-from")
      [[ ! -f $src ]] || cat -- "$src"
    elif [[ -f $rule/stdout ]]; then
      cat -- "$rule/stdout"
    fi
    [[ ! -f $rule/stderr ]] || cat -- "$rule/stderr" >&2
    if [[ -f $rule/hang ]]; then
      # Hangs, as a stuck command does, until something stops it: its pid
      # in world/hang.pid tells the runner it got here.
      echo "$$" >"$W/hang.pid.part" && mv -f -- "$W/hang.pid.part" "$W/hang.pid"
      exec sleep 300
    fi
    return "$(<"$rule/exit")"
  done
  return 98
}

# stop_point <when> <words...>: the case's "stop" points (world/stop/<n>/),
# each once: when one's moment (before or after the stub acts) and pattern
# (a glob on the call as logged) match, the stub sends its signal to the
# run (the command's pid, world/run.pid) or, with group, to the run's whole
# process group as a terminal does (the stub itself ignores it), then
# waits: until the run has ended ("end", at most 10 s) or that many
# seconds. Then, by "then": run (the stub goes on), fail (exit 1) or die
# (by the signal itself, as a command a terminal's Ctrl-C reached).
stop_point() {
  local when=$1 dir sig pid line n
  shift
  line="$*"
  line=${line//$'\n'/\\n}
  for dir in "$W"/stop/[0-9]*; do
    [[ -d $dir && ! -e $dir/done ]] || continue
    [[ $(<"$dir/when") == "$when" ]] || continue
    # shellcheck disable=SC2053 # a glob on purpose
    [[ $line == $(<"$dir/match") ]] || continue
    : >"$dir/done"
    sig=$(<"$dir/signal")
    for (( n = 0; n < 100; n++ )); do [[ ! -s $W/run.pid ]] || break; sleep 0.05; done
    pid=$(<"$W/run.pid")
    trap '' "$sig"
    if [[ -e $dir/group ]]; then kill -s "$sig" -- "-$pid"; else kill -s "$sig" -- "$pid"; fi
    echo "$sig" >"$W/stop.sent"
    case $(<"$dir/wait") in
      end) for (( n = 0; n < 200; n++ )); do run_ended "$pid" && break; sleep 0.05; done ;;
      *) sleep "$(<"$dir/wait")" ;;
    esac
    case $(<"$dir/then") in
      fail) exit 1 ;;
      die) trap - "$sig"; kill -s "$sig" -- "$$"; sleep 1; exit 1 ;;
    esac
    return 0
  done
  return 0
}

# run_ended <pid>: the process is gone, or a zombie its parent (the runner)
# has not reaped yet.
run_ended() {
  local stat
  stat=$(cat "/proc/$1/stat" 2>/dev/null) || return 0
  stat=${stat##*) }
  [[ ${stat%% *} == Z ]]
}
