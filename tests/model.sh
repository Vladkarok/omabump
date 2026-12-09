# shellcheck shell=bash disable=SC2154 # root and the helpers come from tests/run.sh
# Sourced by tests/run.sh: Model.js under node (tests/model.test.mjs, which
# prints TAP). What a row shows is the checker's, tested in Python
# (tests/py/test_view.py); where the panel and the checker share a protocol
# (status.json, the exits, the lock), tests/qml.sh runs one against the other.

if ! command -v node >/dev/null 2>&1; then
  # A skip there would pass unseen: CI must install node.
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    fail "Model.js tests run on CI" "node is not installed"
  else
    echo "SKIP - Model.js tests: node is not installed"
  fi
else
  model_out=$(timeout 300 node "$root/tests/model.test.mjs" </dev/null 2>&1)
  tap_part "Model.js" "$model_out" $?
fi
