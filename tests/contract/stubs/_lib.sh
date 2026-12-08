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

# under_root <path>: the path lies in the case's scratch directory, with no
# .. component: the only place a stub that writes may touch.
under_root() {
  local root
  root=$(<"$W/root")
  [[ $1 == "$root"/* && /$1/ != */../* ]]
}

# rules <name> <args...>: answers from world/rules/<name>/, whose rule
# directories (in name order, then default) each hold: match, kind (exact
# or glob, against the arguments joined by blanks), exit, and optionally
# stdout, stderr, stdout-from (a file to print instead), writes (lines of
# "<destination>\t<source file>", copied before the answer) and appends
# (the same, appended), and hang (the answer printed, it sleeps until it is
# stopped). Returns 98 when no rule matches.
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
