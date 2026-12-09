# shellcheck shell=bash disable=SC2154 # root and the helpers come from tests/part.sh
# Sourced by tests/part.sh for tests/run's model part: Model.js and
# Scheduler.js under node (tests/model.test.mjs and
# tests/scheduler.test.mjs, which print TAP), each of their tests one of
# this part's. What a row shows is the checker's, tested in Python
# (tests/py/test_view.py); where the panel and the checker share a protocol
# (status.json, the exits, the lock), tests/qml.sh runs one against the other.

if ! command -v node >/dev/null 2>&1; then
  # A skip there would pass unseen: CI must install node.
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    fail "Model.js tests run on CI" "node is not installed"
  else
    echo "SKIP - Model.js and Scheduler.js tests: node is not installed"
  fi
else
  # node_tests <label> <file>: the file's TAP, each test one of this
  # part's, named after the label.
  node_tests() {
    local label=$1 file=$2 out rc line="" why="" seen=0 plan l
    out=$(timeout 300 node "$root/tests/$file" </dev/null 2>&1)
    rc=$?
    # A result line, with the "#   " lines after it as its why.
    flush() {
      [[ -n $line ]] || return 0
      if [[ $line == ok* ]]; then pass "$label: ${line#ok * - }"
      else fail "$label: ${line#not ok * - }" "$why"; fi
      line="" why=""
    }
    while IFS= read -r l; do
      case $l in
        "ok "*|"not ok "*) flush; line=$l seen=$((seen + 1)) ;;
        "#   "*) why+=${why:+$'\n'}${l#\#   } ;;
      esac
    done <<<"$out"
    flush
    plan=$(sed -n 's/^1\.\.\([0-9]*\)$/\1/p' <<<"$out" | head -n1)
    if (( seen == 0 )); then
      fail "$label: tests/$file ran tests" "exit $rc: $(tail -n 5 <<<"$out")"
    elif [[ $plan != "$seen" ]]; then
      fail "$label: tests/$file reported every test" "$seen of ${plan:-?}: $(tail -n 5 <<<"$out")"
    elif (( rc != 0 )) && ! grep -q '^not ok ' <<<"$out"; then
      fail "$label: tests/$file ended well" "exit $rc: $(tail -n 5 <<<"$out")"
    fi
  }
  node_tests Model.js model.test.mjs
  node_tests Scheduler.js scheduler.test.mjs
fi
