# shellcheck shell=bash
# Sourced by tests/run.sh (its helpers, $root and bash_files): every bash
# script of the checkout parses (bash -n) and passes shellcheck, with the
# checkout's .shellcheckrc. CI's lint job runs the same shellcheck, pinned,
# on the same list (tests/run.sh --bash-files).

: "${root:?}"
mapfile -t lint_files < <(bash_files)
check "the checkout has bash scripts to lint" test "${#lint_files[@]}" -gt 0
for f in "${lint_files[@]}"; do
  if lint_err=$(bash -n "$root/$f" 2>&1); then pass "bash -n $f"; else fail "bash -n $f" "$lint_err"; fi
done
if ! command -v shellcheck >/dev/null 2>&1; then
  # CI's lint job runs shellcheck in its own container.
  echo "SKIP - shellcheck: not installed"
else
  for f in "${lint_files[@]}"; do
    if lint_err=$(cd "$root" && shellcheck "$f" 2>&1 </dev/null); then
      pass "shellcheck $f"
    else
      fail "shellcheck $f" "$(head -c 600 <<<"$lint_err")"
    fi
  done
fi
