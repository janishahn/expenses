import { readFileSync, readdirSync } from "node:fs"
import { gzipSync } from "node:zlib"

const INITIAL_LOAD_GZIP_KB = 210
const CHUNK_GZIP_KB = 200

const dist = new URL("../dist/", import.meta.url)
const gzipKb = (file) => gzipSync(readFileSync(new URL(file, dist))).length / 1024
const html = readFileSync(new URL("index.html", dist), "utf8")
const initial = [...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.(?:js|css))"/g)].map((match) => match[1])
const initialKb = initial.reduce((total, file) => total + gzipKb(file), 0)
const problems = []

if (initialKb > INITIAL_LOAD_GZIP_KB)
  problems.push(`First load is ${initialKb.toFixed(1)} kB gzip, over ${INITIAL_LOAD_GZIP_KB} kB: load the new code with a lazy import().`)
for (const file of readdirSync(new URL("assets/", dist))) {
  if (!/\.(js|css)$/.test(file)) continue
  const kb = gzipKb(`assets/${file}`)
  if (kb > CHUNK_GZIP_KB) problems.push(`assets/${file} is ${kb.toFixed(1)} kB gzip, over ${CHUNK_GZIP_KB} kB: split it or drop the dependency.`)
}

for (const problem of problems) console.error(problem)
if (problems.length) process.exit(1)
process.stdout.write(`Bundle budget: first load ${initialKb.toFixed(1)} of ${INITIAL_LOAD_GZIP_KB} kB gzip.\n`)
