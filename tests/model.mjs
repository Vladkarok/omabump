// Loads Model.js (or Scheduler.js) the way QML does, as a .pragma
// library: one copy in a context of its own. Its first line, ".pragma
// library", is QML's and not JavaScript, so it becomes a blank line (line
// numbers stay right).
//
//   node tests/model.mjs [Scheduler.js] <function> [<language>] <lines
//
// calls a Model.js (or Scheduler.js) function once per line of stdin, each
// line a JSON array of its arguments (after the translator for <language>,
// tests/strings.mjs's, when one is named: for a function that words text),
// and prints each answer as one line of JSON. For a value that is no
// function, it prints that value as JSON and reads no stdin. How
// tests/qml.sh runs the command lines Scheduler.js builds, and reads the
// exits and words it expects, against the checker.
import fs from "node:fs"
import path from "node:path"
import vm from "node:vm"
import { fileURLToPath } from "node:url"

export const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..")

export function loadModel(name = "Model.js") {
  const file = path.join(root, name)
  const source = fs.readFileSync(file, "utf8").replace(/^\.pragma library$/m, "")
  const context = vm.createContext({})
  vm.runInContext(source, context, { filename: file })
  return context
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2)
  const script = args[0] && args[0].endsWith(".js") ? args.shift() : "Model.js"
  const model = loadModel(script)
  const name = args[0]
  if (!Object.prototype.hasOwnProperty.call(model, name) || model[name] === undefined) {
    console.error(`model.mjs: ${script} defines no ${name}`)
    process.exit(2)
  }
  if (typeof model[name] !== "function") {
    process.stdout.write(JSON.stringify(model[name]) + "\n")
    process.exit(0)
  }
  const lead = []
  if (args[1]) lead.push((await import("./strings.mjs")).translator(model, args[1]))
  const out = []
  for (const line of fs.readFileSync(0, "utf8").split("\n")) {
    if (line !== "") out.push(JSON.stringify(model[name](...lead, ...JSON.parse(line))))
  }
  process.stdout.write(out.length > 0 ? out.join("\n") + "\n" : "")
}
