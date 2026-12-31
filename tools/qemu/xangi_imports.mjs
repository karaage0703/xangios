// Inspect static import / export edges only. Never link or evaluate the modules.
import { createHash } from "node:crypto"
import { readFileSync, realpathSync } from "node:fs"
import { isBuiltin } from "node:module"
import { join, relative, sep } from "node:path"
import { fileURLToPath, pathToFileURL } from "node:url"
import * as vm from "node:vm"

if (process.argv.length !== 3 || !vm.SourceTextModule) {
  throw new Error("Usage: node --experimental-vm-modules tools/qemu/xangi_imports.mjs XANGI_ROOT")
}
const root = realpathSync(process.argv[2])
const dist = realpathSync(join(root, "dist"))
const hash = bytes => createHash("sha256").update(bytes).digest("hex")
const lock = readFileSync(join(root, "package-lock.json"))
const versions = JSON.parse(lock).packages
const files = new Map()
const builtins = new Set()
const external = new Set()

function visit(file) {
  const path = realpathSync(file)
  if (!path.startsWith(dist + sep) || !path.endsWith(".js")) {
    throw new Error("Expected a JS module inside dist")
  }
  const id = relative(dist, path).split(sep).join("/")
  if (files.has(id)) return
  const source = readFileSync(path)
  files.set(id, { bytes: source.length, sha256: hash(source) })
  const module = new vm.SourceTextModule(source.toString("utf8"), { identifier: id })
  const deps = module.moduleRequests?.map(r => r.specifier) ?? module.dependencySpecifiers
  for (const name of deps) {
    if (isBuiltin(name)) builtins.add(name.replace(/^node:/, ""))
    else if (name.startsWith("./") || name.startsWith("../")) {
      visit(fileURLToPath(new URL(name, pathToFileURL(path))))
    } else {
      external.add(name.split("/").slice(0, name.startsWith("@") ? 2 : 1).join("/"))
    }
  }
}

visit(join(dist, "index.js"))
const entries = [...files.keys()].sort().map(name => [name, files.get(name)])
console.log(JSON.stringify({
  node: process.version,
  lockSHA256: hash(lock),
  entry: files.get("index.js"),
  modules: files.size,
  bytes: entries.reduce((n, [, f]) => n + f.bytes, 0),
  staticTreeSHA256: hash(JSON.stringify(entries)),
  builtins: [...builtins].sort(),
  packages: Object.fromEntries([...external].sort().map(name => [
    name, versions["node_modules/" + name]?.version ?? null
  ]))
}, null, 2))
