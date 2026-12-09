# shellcheck shell=bash disable=SC2154 # root and the helpers come from tests/part.sh
# Sourced by tests/part.sh for tests/run's model part: Model.js under node
# (tests/model.test.mjs, which prints TAP), each of its tests one of this
# part's. What a row shows is the checker's, tested in Python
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
  model_rc=$? model_line="" model_why="" model_seen=0
  # A result line, with the "#   " lines after it as its why.
  model_flush() {
    [[ -n $model_line ]] || return 0
    if [[ $model_line == ok* ]]; then pass "Model.js: ${model_line#ok * - }"
    else fail "Model.js: ${model_line#not ok * - }" "$model_why"; fi
    model_line="" model_why=""
  }
  while IFS= read -r l; do
    case $l in
      "ok "*|"not ok "*) model_flush; model_line=$l model_seen=$((model_seen + 1)) ;;
      "#   "*) model_why+=${model_why:+$'\n'}${l#\#   } ;;
    esac
  done <<<"$model_out"
  model_flush
  model_plan=$(sed -n 's/^1\.\.\([0-9]*\)$/\1/p' <<<"$model_out" | head -n1)
  if (( model_seen == 0 )); then
    fail "Model.js: tests/model.test.mjs ran tests" "exit $model_rc: $(tail -n 5 <<<"$model_out")"
  elif [[ $model_plan != "$model_seen" ]]; then
    fail "Model.js: tests/model.test.mjs reported every test" "$model_seen of ${model_plan:-?}: $(tail -n 5 <<<"$model_out")"
  elif (( model_rc != 0 )) && ! grep -q '^not ok ' <<<"$model_out"; then
    fail "Model.js: tests/model.test.mjs ended well" "exit $model_rc: $(tail -n 5 <<<"$model_out")"
  fi
fi
