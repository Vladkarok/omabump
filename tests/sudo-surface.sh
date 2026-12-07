# shellcheck shell=bash disable=SC2154,SC2016 # root, scratch and the helpers come from tests/run.sh; single quotes hold the fixtures' own code
# Every place bin/ runs something as root, against the reviewed inventory in
# docs/sudo-surface.md, sourced by tests/run.sh (its helpers, $root and
# $scratch). tests/sudo-surface.py reads the scripts: a call is its file,
# its enclosing function and its command as written (no line numbers), and
# a call the code makes that the inventory does not list fails, named, as
# does a row whose call is gone. Change a sudo call and its row together,
# guard included.

surface() { python3 -I "$root/tests/sudo-surface.py" "$@"; }

# The extractor first, on a script that hides sudo every way it can: what
# runs as root is found, text that only names sudo is not.
ss_dir=$scratch/sudo-surface
mkdir -p "$ss_dir"
cat >"$ss_dir/fixture" <<'FIXTURE'
f() {
  echo "Would run: sudo rm -rf $x"
  echo 'remove it with: sudo rm -f -- x'
  # sudo rm in a comment
  cat <<'EOF'
sudo rm -rf /
EOF
  command -v sudo >/dev/null || die "Missing: sudo"
  run_unlocked sudo rm -f -- "$a"
  if ! sudo -n true 2>/dev/null </dev/null; then :; fi
  out="$(sudo cat /etc/shadow)"
  cmd=(sudo pacman -Syu)
  printf '%s\0' "$a" | xargs -0 sudo rm -f
  env -u X timeout 5 sudo install -d "$d" || return 1
  bash -c 'sudo id'
  cat <<EOF
$(sudo id -u)
EOF
  case $a in
    x) pkexec true ;;
  esac
}
as_root() { sudo "$@"; }
g() {
  as_root chown root "$f"
  makepkg --printsrcinfo
  makepkg -sfC
  mk --packagelist
  mk -si
}
mk() { makepkg --config c "$@"; }
sudo true
a() { as_root "$@"; }
w() { sudo "$*"; }
mk2() { makepkg "${@}"; }
h() {
  /usr/bin/sudo id
  local priv=sudo
  ${SUDO:-sudo} id
  sudo$x id
  a rm -rf /
  w rm
  mk2 -s
  mk2 --printsrcinfo
  makepkg "${arr[@]}"
  x=$(case $y in (a) sudo three ;; esac)
  run_unlocked bash -c 'sudo id'
  timeout 5 eval "sudo id"
  x=$(timeout 5 sh -c "sudo id")
  cat <<\EOF
$(
sudo four
EOF
}
p() ( sudo b )
function q() { sudo c; }
function r { sudo d; }
FIXTURE
ss_fixture() { surface calls "$ss_dir/fixture" | cut -f2,3 | sort; }
same "sudo surface: the extractor finds every way the fixture runs sudo, and no text that names it" "$(sort <<'EOF'
f	sudo rm -f -- "$a"
f	sudo -n true 2>/dev/null </dev/null
f	sudo cat /etc/shadow
f	sudo pacman -Syu
f	sudo rm -f
f	sudo install -d "$d"
f	bash -c 'sudo id'
f	sudo id -u
f	pkexec true
as_root	sudo "$@"
g	as_root chown root "$f"
g	makepkg -sfC
g	mk -si
(top level)	sudo true
a	as_root "$@"
w	sudo "$*"
h	/usr/bin/sudo id
h	local priv=sudo
h	${SUDO:-sudo} id
h	sudo$x id
h	a rm -rf /
h	w rm
h	mk2 -s
h	makepkg "${arr[@]}"
h	sudo three
h	run_unlocked bash -c 'sudo id'
h	timeout 5 eval "sudo id"
h	timeout 5 sh -c "sudo id"
p	sudo b
q	sudo c
r	sudo d
EOF
)" "$(ss_fixture)"
printf 'f() {\n  echo "$(\n}\n' >"$ss_dir/lost"
refuse "sudo surface: the extractor fails on a script it cannot follow to its end" surface calls "$ss_dir/lost"

# The inventory's rows, and the code's calls, as "file<TAB>function<TAB>command".
ss_rows=$scratch/sudo-surface/rows ss_calls=$scratch/sudo-surface/calls
if surface inventory "$root/docs/sudo-surface.md" >"$ss_rows" 2>"$ss_dir/rows.err"; then
  pass "sudo surface: docs/sudo-surface.md reads"
else
  fail "sudo surface: docs/sudo-surface.md reads" "$(<"$ss_dir/rows.err")"
fi
if (cd "$root" && surface calls bin/*) >"$ss_calls" 2>"$ss_dir/calls.err"; then
  pass "sudo surface: every script in bin/ reads to its end"
else
  fail "sudo surface: every script in bin/ reads to its end" "$(<"$ss_dir/calls.err")"
fi
if [[ -s $ss_calls ]]; then
  pass "sudo surface: bin/ has privileged calls to check"
else
  fail "sudo surface: bin/ has privileged calls to check" "the extractor found none"
fi

# Each call the code makes must have a row, once per call: two identical
# calls in one function need two rows.
declare -A ss_listed=()
while IFS=$'\t' read -r file func cmd guard; do
  ss_listed["$file"$'\t'"$func"$'\t'"$cmd"]=$(( ${ss_listed["$file"$'\t'"$func"$'\t'"$cmd"]:-0} + 1 ))
  if [[ -n ${guard// /} ]]; then
    pass "sudo surface: the row for $file $func: $cmd says its guard"
  else
    fail "sudo surface: the row for $file $func: $cmd says its guard" "the guard column is empty"
  fi
done <"$ss_rows"
while IFS=$'\t' read -r file func cmd line; do
  key=$file$'\t'$func$'\t'$cmd
  if (( ${ss_listed["$key"]:-0} > 0 )); then
    ss_listed["$key"]=$(( ss_listed["$key"] - 1 ))
    pass "sudo surface: $file $func runs $cmd, listed in docs/sudo-surface.md"
  else
    fail "sudo surface: $file $func runs $cmd, listed in docs/sudo-surface.md" \
      "not listed (line $line): add its row, with the guard that makes it safe, and have it reviewed"
  fi
done <"$ss_calls"
ss_keys=()
(( ! ${#ss_listed[@]} )) || mapfile -t ss_keys < <(printf '%s\n' "${!ss_listed[@]}" | sort)
for key in "${ss_keys[@]}"; do
  (( ss_listed["$key"] > 0 )) || continue
  IFS=$'\t' read -r file func cmd <<<"$key"
  fail "sudo surface: docs/sudo-surface.md lists $file $func: $cmd" "no such call in bin/, or more rows than calls: update or drop the row"
done
