// The TAP that tests/model.test.mjs and tests/scheduler.test.mjs print,
// which tests/model.sh hands to tests/run: test(name, fn) runs one test,
// done() prints the plan and sets the exit status.
import assert from "node:assert/strict"

let total = 0, failed = 0
export function test(name, fn) {
  total++
  try {
    fn()
    console.log(`ok ${total} - ${name}`)
  } catch (e) {
    failed++
    console.log(`not ok ${total} - ${name}`)
    for (const line of String(e && e.message || e).split("\n").slice(0, 20)) console.log(`#   ${line}`)
  }
}

// Objects made inside a .pragma library's context have its prototypes,
// which deepStrictEqual tells apart from this file's: compare them as JSON.
export function same(actual, expected) {
  assert.deepStrictEqual(actual === undefined ? undefined : JSON.parse(JSON.stringify(actual)), expected)
}

export function done() {
  console.log(`1..${total}`)
  process.exitCode = failed > 0 ? 1 : 0
}
