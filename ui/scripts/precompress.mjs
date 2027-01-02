import { readdir, readFile, writeFile } from "node:fs/promises"
import { promisify } from "node:util"
import { brotliCompress, gzip } from "node:zlib"

const MIN_BYTES = 4096
const assets = new URL("../dist/assets/", import.meta.url)
const formats = [
  [".br", promisify(brotliCompress)],
  [".gz", promisify(gzip)],
]

for (const file of await readdir(assets)) {
  if (!/\.(js|css|svg)$/.test(file)) continue
  const source = await readFile(new URL(file, assets))
  if (source.length < MIN_BYTES) continue
  await Promise.all(formats.map(async ([suffix, compress]) => writeFile(new URL(file + suffix, assets), await compress(source))))
}
