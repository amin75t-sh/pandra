#!/usr/bin/env node
/**
 * Downloads the pinned tinyasr WebAssembly build and language models into
 * `web-pwa/deploy/asr/` and writes `manifest.json` (filenames, byte sizes,
 * SHA-256) for the browser's progress bar and cache validation.
 *
 * The directory is gitignored (~75 MB of binaries) and bind-mounted into
 * nginx and the Vite dev server. Re-run after bumping TINYASR_COMMIT.
 *
 *   node front/curve/scripts/fetch-asr-assets.mjs [--out <dir>]
 *
 * tinyasr is GPL-3.0-or-later — see src/shared/voice/tinyasr-LICENSE.txt.
 */
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const TINYASR_COMMIT = 'fe093cb214523821999dc66caca0a5ba0d87c07e'
const RAW_BASE = `https://raw.githubusercontent.com/dkaraush/tinyasr/${TINYASR_COMMIT}/`

/** key in manifest -> { upstream path, filename served under /asr/ } */
const ASSETS = {
  wasm: { src: 'web/tinyasr.wasm', file: 'tinyasr.wasm' },
  vad: { src: 'models/silero_vad.onnx.gz', file: 'silero_vad.onnx.gz' },
  tinylid: { src: 'models/tinylid.bin.gz', file: 'tinylid.bin.gz' },
  fa: { src: 'models/fa.tzf.gz', file: 'fa.tzf.gz' },
  en: { src: 'models/en-fa.tzf.gz', file: 'en-fa.tzf.gz' },
}

const scriptDir = dirname(fileURLToPath(import.meta.url))
const args = process.argv.slice(2)
const outIdx = args.indexOf('--out')
const outDir = resolve(
  outIdx >= 0 && args[outIdx + 1] ? args[outIdx + 1] : join(scriptDir, '../../../deploy/asr'),
)

function sha256(bytes) {
  return createHash('sha256').update(bytes).digest('hex')
}

async function download(url) {
  const res = await fetch(url)
  if (!res.ok) throw new Error(`${url}: ${res.status} ${res.statusText}`)
  return Buffer.from(await res.arrayBuffer())
}

mkdirSync(outDir, { recursive: true })
const files = {}

for (const [key, asset] of Object.entries(ASSETS)) {
  const target = resolve(outDir, asset.file)
  let bytes
  if (existsSync(target)) {
    bytes = readFileSync(target)
    console.log(`✓ ${key}: ${asset.file} (cached, ${bytes.length} bytes)`)
  } else {
    process.stdout.write(`↓ ${key}: ${asset.src} ... `)
    bytes = await download(RAW_BASE + asset.src)
    writeFileSync(target, bytes)
    console.log(`${bytes.length} bytes`)
  }
  files[key] = {
    file: asset.file,
    bytes: bytes.length,
    sha256: sha256(bytes),
  }
}

const manifest = {
  version: `tinyasr-${TINYASR_COMMIT.slice(0, 7)}`,
  commit: TINYASR_COMMIT,
  files,
}
writeFileSync(resolve(outDir, 'manifest.json'), `${JSON.stringify(manifest, null, 2)}\n`)
console.log(`wrote ${resolve(outDir, 'manifest.json')}`)
