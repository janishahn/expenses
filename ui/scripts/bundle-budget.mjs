import { readFileSync, readdirSync } from "node:fs"
import { gzipSync } from "node:zlib"

const FIRST_LOAD_GZIP_KB = 280
const CHUNK_GZIP_KB = 200
// A cold visit loads the app shell and preloads the dashboard, the landing route.
const FIRST_LOAD_ENTRIES = ["index.html", "src/pages/DashboardPage.tsx"]

const dist = new URL("../dist/", import.meta.url)
const gzipKb = (file) => gzipSync(readFileSync(new URL(file, dist))).length / 1024
const manifest = JSON.parse(readFileSync(new URL(".vite/manifest.json", dist), "utf8"))

const firstLoad = new Set()
const visit = (key) => {
  const chunk = manifest[key]
  if (!chunk || firstLoad.has(chunk.file)) return
  firstLoad.add(chunk.file)
  for (const css of chunk.css ?? []) firstLoad.add(css)
  for (const imported of chunk.imports ?? []) visit(imported)
}
for (const entry of FIRST_LOAD_ENTRIES) {
  if (!manifest[entry]) throw new Error(`${entry} is not in the Vite manifest; update FIRST_LOAD_ENTRIES.`)
  visit(entry)
}

const firstLoadKb = [...firstLoad].reduce((total, file) => total + gzipKb(file), 0)
const problems = []
if (firstLoadKb > FIRST_LOAD_GZIP_KB)
  problems.push(`First load is ${firstLoadKb.toFixed(1)} kB gzip, over ${FIRST_LOAD_GZIP_KB} kB: load the new code with a lazy import().`)
for (const file of readdirSync(new URL("assets/", dist))) {
  if (!/\.(js|css)$/.test(file)) continue
  const kb = gzipKb(`assets/${file}`)
  if (kb > CHUNK_GZIP_KB) problems.push(`assets/${file} is ${kb.toFixed(1)} kB gzip, over ${CHUNK_GZIP_KB} kB: split it or drop the dependency.`)
}

for (const problem of problems) console.error(problem)
if (problems.length) process.exit(1)
process.stdout.write(`Bundle budget: first load ${firstLoadKb.toFixed(1)} of ${FIRST_LOAD_GZIP_KB} kB gzip.\n`)
