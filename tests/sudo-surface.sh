# shellcheck shell=bash disable=SC2154,SC2016 # root, scratch and the helpers come from tests/run.sh; single quotes hold the fixtures' own code
# Every place bin/ and lib/omabump run something as root, against the
# reviewed inventory in docs/sudo-surface.md, sourced by tests/run.sh (its
# helpers, $root and $scratch). tests/sudo-surface.py reads the bash
# scripts and the Python modules (privileged.py's commands and every call
# of them; any other way to root fails outright): a call is its file,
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

# The Python reader, on a module that reaches root every way it can: each
# way but a call of one of privileged's functions is OUTSIDE, which fails
# whatever the inventory says.
mkdir -p "$ss_dir/py"
cat >"$ss_dir/py/fixture.py" <<'FIXTURE'
import os
import shutil
import subprocess

from . import privileged, procs
from .privileged import unstage
from . import privileged as p


def a(x):
    procs.run(["sudo", "id"])
    procs.fg(["/usr/bin/doas", "id"])
    cmd = ["pkexec", "true"]
    procs.run(cmd)
    subprocess.run(["bash", "-c", "sudo id"])
    os.system("sudo id")
    procs.run(["makepkg", "-si"])
    procs.run(["makepkg", "--printsrcinfo"])
    procs.run(x)
    privileged.unstage(x)
    f = privileged.forget
    procs.run([shutil.which("su"), "-c", "id"])
    procs.run(["true"] + [x])
    procs.run(["echo", "sudo rm -rf /"])
    procs.run(["git", *x])
    procs.run(["sudo" if x else "true", "id"])
    procs.run([os.environ["X"], "id"])


def b():
    a(["run0", "id"])


def mk(*args):
    return procs.run(["makepkg", "--config", "c", *args])


def c(y):
    mk("--packagelist")
    mk("-s")
    mk(y)


class K:
    def m(self):
        privileged.make_run_dir("/x")
FIXTURE
same "sudo surface: the Python reader finds every way the fixture reaches root, and a call of privileged as one" "$(cat <<'EOF'
(top level)	OUTSIDE: from .privileged import unstage
(top level)	OUTSIDE: from . import privileged as p
a	OUTSIDE: sudo id
a	OUTSIDE: /usr/bin/doas id
a	OUTSIDE: pkexec true
a	OUTSIDE: a shell string that runs root: bash -c sudo id
a	OUTSIDE: a command this reader cannot follow: os.system('sudo id')
a	OUTSIDE: makepkg -si: makepkg -si
a	OUTSIDE: run0 id
a	privileged.unstage(x)
a	OUTSIDE: privileged used as a value: privileged.forget
a	OUTSIDE: {shutil.which('su')} -c id
a	OUTSIDE: {'sudo' if x else 'true'} id
a	OUTSIDE: a command word this reader cannot follow: {os.environ['X']} id
mk	OUTSIDE: makepkg -s through mk: makepkg --config c {*args}
K.m	privileged.make_run_dir('/x')
EOF
)" "$(surface pycalls "$ss_dir/py/fixture.py" | cut -f2,3)"
printf 'def f(:\n' >"$ss_dir/py/lost.py"
refuse "sudo surface: the Python reader fails on a module it cannot parse" surface pycalls "$ss_dir/py/lost.py"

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
if (cd "$root" && surface pycalls lib/omabump/*.py) >"$ss_dir/pycalls" 2>"$ss_dir/pycalls.err"; then
  pass "sudo surface: every module in lib/omabump parses"
else
  fail "sudo surface: every module in lib/omabump parses" "$(<"$ss_dir/pycalls.err")"
fi
if grep -q $'\tOUTSIDE: ' "$ss_dir/pycalls"; then
  fail "sudo surface: lib/omabump runs nothing as root but through privileged.py" \
    "$(grep $'\tOUTSIDE: ' "$ss_dir/pycalls" | cut -f1-4)"
else
  pass "sudo surface: lib/omabump runs nothing as root but through privileged.py"
fi
grep -v $'\tOUTSIDE: ' "$ss_dir/pycalls" >>"$ss_calls"
if grep -q '^bin/' "$ss_calls"; then
  pass "sudo surface: bin/ has privileged calls to check"
else
  fail "sudo surface: bin/ has privileged calls to check" "the extractor found none"
fi
if grep -q '^lib/omabump/privileged\.py'$'\t' "$ss_calls" && grep -q $'\tprivileged\.' "$ss_calls"; then
  pass "sudo surface: lib/omabump has privileged commands and calls of them to check"
else
  fail "sudo surface: lib/omabump has privileged commands and calls of them to check" "the reader found none"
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
  fail "sudo surface: docs/sudo-surface.md lists $file $func: $cmd" "no such call in bin/ or lib/omabump, or more rows than calls: update or drop the row"
done

# --- tests/verify-review: each reviewer its own files, both runs both --------------

# A repository of its own holding the script, its prompt, the extractor and
# one bin/ file with a sudo call, so that the script's .tests/ is in the
# scratch directory; codex and agy are stubs on PATH. STUB_CODEX=refuse
# makes codex answer as OpenAI's filter does.
vr=$scratch/verify-review
mkdir -p "$vr/repo/tests" "$vr/repo/bin" "$vr/bin"
cp "$root/tests/verify-review" "$root/tests/verify-review.prompt" "$root/tests/sudo-surface.py" "$vr/repo/tests/"
printf '#!/bin/bash\nf() { sudo rm -f -- "$1"; }\n' >"$vr/repo/bin/omabump-install"
git -C "$vr/repo" -c init.defaultBranch=main init -q
git -C "$vr/repo" add -A
git -C "$vr/repo" -c user.name=t -c user.email=t@localhost -c commit.gpgsign=false commit -q --no-verify -m fixture </dev/null
vr_sha=$(git -C "$vr/repo" rev-parse HEAD)
vr_out=$vr/repo/.tests/verify-review/${vr_sha:0:12}
cat >"$vr/bin/codex" <<'EOF'
#!/bin/bash
echo "codex ran" >>"$VR_CALLS"
if [[ ${STUB_CODEX:-} == refuse ]]; then echo "This request was flagged for possible cybersecurity risk."; exit 1; fi
while (( $# )); do [[ $1 == -o ]] && { echo "codex findings" >"$2"; shift; }; shift; done
echo "codex log"
EOF
cat >"$vr/bin/agy" <<'EOF'
#!/bin/bash
echo "agy ran" >>"$VR_CALLS"
echo "neon findings"
echo "neon log" >&2
EOF
chmod +x "$vr/bin/codex" "$vr/bin/agy"
# vr_run [<reviewer>]: a run, its stdout in vr_stdout, stderr in vr_stderr,
# the stubs it ran in vr_ran; the files of earlier runs go first unless
# VR_KEEP is set.
vr_run() {
  [[ -n ${VR_KEEP:-} ]] || rm -rf "$vr/repo/.tests"
  rm -f "$vr/calls"
  vr_stdout=$(PATH="$vr/bin:$PATH" VR_CALLS="$vr/calls" VERIFY_REVIEWER=${1:-} timeout 60 "$vr/repo/tests/verify-review" 2>"$vr/err" </dev/null)
  vr_rc=$?
  vr_stderr=$(<"$vr/err")
  vr_ran=$(paste -sd' ' "$vr/calls" 2>/dev/null)
}
vr_files() { (cd "$vr/repo/.tests/verify-review" && shopt -s nullglob && printf '%s\n' *.md *.log | sort | paste -sd' '); }

vr_run
same "verify-review: Codex alone by default, its findings and log in files of its own" \
  "0|codex ran|${vr_sha:0:12}.codex.log ${vr_sha:0:12}.codex.md" "$vr_rc|$vr_ran|$(vr_files)"
same "verify-review: prints Codex's findings" $'# Codex\n\ncodex findings' "$vr_stdout"
STUB_CODEX=refuse vr_run
same "verify-review: Codex refused by the filter: Neon reviews instead" "0|codex ran agy ran" "$vr_rc|$vr_ran"
same "verify-review: and Codex's log stays beside Neon's own" "flagged|neon log|neon findings" \
  "$(grep -o flagged "$vr_out.codex.log")|$(cat "$vr_out.neon.log")|$(cat "$vr_out.neon.md")"
check "verify-review: the stand-in is said" grep -qF 'asking Neon instead' <<<"$vr_stderr"
vr_run both
same "verify-review: both runs both, each to its own files" \
  "0|codex ran agy ran|${vr_sha:0:12}.codex.log ${vr_sha:0:12}.codex.md ${vr_sha:0:12}.neon.log ${vr_sha:0:12}.neon.md" \
  "$vr_rc|$vr_ran|$(vr_files)"
same "verify-review: both prints both findings" $'# Codex\n\ncodex findings\n\n# Neon\n\nneon findings' "$vr_stdout"
STUB_CODEX=refuse vr_run both
same "verify-review: both, Codex refused: Neon still reviews, and the run fails" "1|codex ran agy ran|# Neon" \
  "$vr_rc|$vr_ran|$(head -n1 <<<"$vr_stdout")"
check "verify-review: both, Codex refused: says so" grep -qF "OpenAI's filter refused Codex's review" <<<"$vr_stderr"
vr_run neon
same "verify-review: neon runs Neon alone" "0|agy ran" "$vr_rc|$vr_ran"
vr_run other
same "verify-review: another reviewer is a usage error, nothing run" "1|" "$vr_rc|$vr_ran"
vr_run neon
VR_KEEP=1 vr_run
same "verify-review: a Codex run keeps Neon's earlier findings for the commit" "0|neon findings" "$vr_rc|$(cat "$vr_out.neon.md")"
