# shellcheck shell=bash disable=SC2154,SC2016 # root, scratch and the helpers come from tests/run.sh; single quotes hold the fixtures' own code
# Every place Omabump runs something as root, against the reviewed
# inventory in docs/sudo-surface.md, sourced by tests/run.sh (its helpers,
# $root and $scratch). tests/sudo-surface.py reads lib/omabump with
# Python's parser (privileged.py's commands and every call of them; any
# other way to root fails outright): a call is its file, its enclosing
# function and its command as written (no line numbers), and a call the
# code makes that the inventory does not list fails, named, as does a row
# whose call is gone. Change a sudo call and its row together, guard
# included. bin/ holds only the launchers, which name no way to root.

surface() { python3 -I "$root/tests/sudo-surface.py" "$@"; }

ss_dir=$scratch/sudo-surface
mkdir -p "$ss_dir"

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
# The launchers only exec python3: no word of theirs names a way to root.
ss_bin=$(cd "$root" && grep -lwE 'sudo|doas|pkexec|run0|su|makepkg' bin/*)
same "sudo surface: no script in bin/ names sudo, doas, pkexec, run0, su or makepkg" "" "$ss_bin"
: >"$ss_calls"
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
  fail "sudo surface: docs/sudo-surface.md lists $file $func: $cmd" "no such call in lib/omabump, or more rows than calls: update or drop the row"
done

# --- tests/verify-review: each reviewer its own files, both runs both --------------

# A repository of its own holding the script, its prompt, the reader and
# a lib/omabump with one privileged command and one caller, so that the
# script's .tests/ is in the scratch directory; codex and agy are stubs on
# PATH. STUB_CODEX=refuse makes codex answer as OpenAI's filter does.
vr=$scratch/verify-review
mkdir -p "$vr/repo/tests" "$vr/repo/lib/omabump" "$vr/bin"
cp "$root/tests/verify-review" "$root/tests/verify-review.prompt" "$root/tests/sudo-surface.py" "$vr/repo/tests/"
printf 'from . import procs\n\n\ndef rm(p):\n    procs.fg(["sudo", "rm", "-f", "--", p])\n' >"$vr/repo/lib/omabump/privileged.py"
printf 'from . import privileged\n\n\ndef f(p):\n    privileged.rm(p)\n' >"$vr/repo/lib/omabump/staging.py"
printf 'def g():\n    return 1\n' >"$vr/repo/lib/omabump/text.py"
git -C "$vr/repo" -c init.defaultBranch=main init -q
git -C "$vr/repo" add -A
git -C "$vr/repo" -c user.name=t -c user.email=t@localhost -c commit.gpgsign=false commit -q --no-verify -m fixture </dev/null
vr_sha=$(git -C "$vr/repo" rev-parse HEAD)
vr_out=$vr/repo/.tests/verify-review/${vr_sha:0:12}
cat >"$vr/bin/codex" <<'EOF'
#!/bin/bash
echo "codex ran" >>"$VR_CALLS"
[[ -z ${VR_PROMPT:-} ]] || printf '%s\n' "${@: -1}" >"$VR_PROMPT"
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
check "verify-review: names the modules that reach root, and no other" \
  grep -qF 'lib/omabump/privileged.py lib/omabump/staging.py; log in' "$vr/err"

# A module that reaches root outside privileged.py is reviewed too, and
# named on its own, in the prompt as well.
printf 'from . import procs\n\n\ndef b():\n    procs.fg(["sudo", "id"])\n' >"$vr/repo/lib/omabump/bad.py"
git -C "$vr/repo" add -A
git -C "$vr/repo" -c user.name=t -c user.email=t@localhost -c commit.gpgsign=false commit -q --no-verify -m outside </dev/null
vr_sha=$(git -C "$vr/repo" rev-parse HEAD)
VR_PROMPT=$vr/prompt vr_run
check "verify-review: a module reaching root outside privileged.py is reviewed" \
  grep -qF 'lib/omabump/bad.py lib/omabump/privileged.py lib/omabump/staging.py; log in' "$vr/err"
check "verify-review: and named as such" grep -qxF '  lib/omabump/bad.py: sudo id' "$vr/err"
check "verify-review: in the prompt too" grep -qxF -- '- lib/omabump/bad.py: sudo id' "$vr/prompt"

# A commit from before lib/omabump/privileged.py (0.4.0's bin/) is
# reviewed by the review of its time, d57ca0d's, from a copy of this
# checkout's history; its findings land where this script keeps them.
vr_tag=$(git -C "$root" rev-parse -q --verify 'refs/tags/v0.4.0^{commit}' 2>/dev/null) || vr_tag=""
if [[ -z $vr_tag ]] || ! git -C "$root" cat-file -e d57ca0d 2>/dev/null; then
  echo "SKIP - verify-review of a bash-era commit: no v0.4.0 or d57ca0d in this checkout"
else
  git clone -q --shared --no-checkout "$root" "$vr/clone" </dev/null
  mkdir -p "$vr/clone/tests"
  cp "$root/tests/verify-review" "$vr/clone/tests/"
  rm -f "$vr/calls"
  vr_stdout=$(PATH="$vr/bin:$PATH" VR_CALLS="$vr/calls" timeout 60 "$vr/clone/tests/verify-review" v0.4.0 2>"$vr/err" </dev/null)
  same "verify-review: a bash-era commit: Codex reviews, its findings printed" $'0|codex ran|# Codex\n\ncodex findings' \
    "$?|$(paste -sd' ' "$vr/calls")|$vr_stdout"
  check "verify-review: a bash-era commit: says so" grep -qF "${vr_tag:0:12} has no lib/omabump/privileged.py: reviewing its bin/ as d57ca0d did" "$vr/err"
  check "verify-review: a bash-era commit: the review names its bin/" grep -qF 'bin/omabump-install' "$vr/err"
  same "verify-review: a bash-era commit: its findings and log beside the others, nothing else left" \
    "${vr_tag:0:12}.codex.log ${vr_tag:0:12}.codex.md" "$(cd "$vr/clone/.tests/verify-review" && shopt -s nullglob dotglob && printf '%s\n' * | sort | paste -sd' ')"
fi
