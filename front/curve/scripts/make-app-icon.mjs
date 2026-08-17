/**
 * Generates the PWA launcher icons in `public/` from the panda mascot.
 *
 *   pnpm make-app-icon
 *
 * The outputs are committed, so a normal `pnpm build` (and the Dockerfile's)
 * never runs this — rerun it only when the mascot or brand color changes.
 *
 * Why this instead of `@vite-pwa/assets-generator`: that package is driven
 * through its `pwa-assets-generator` binary, and `pnpm exec` exits non-zero
 * here because the generator pins sharp@0.33.5, whose install script pnpm
 * blocks by default. Calling sharp directly needs no `pnpm exec`. (The
 * generator itself is still in the tree — vite-plugin-pwa lists it as a
 * non-optional peer, so pnpm installs it either way.)
 *
 * The mascot ships as a 120px transparent webp whose face fills only ~74x61 of
 * it, so it gets trimmed before scaling — otherwise the inset below would size
 * mostly-empty canvas. Compositing onto an opaque square also matters: a
 * transparent source handed straight to a resizer keeps its interior alpha, and
 * Android would render the panda's surroundings as a see-through hole.
 *
 * Every icon is drawn from one master where the mascot is inset to 55% of the
 * canvas. That clears the maskable safe zone (the inscribed square of the
 * 80%-diameter circle is ~57%), which is why `maskable` and `any` can share
 * artwork and no size needs its own padding.
 */
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const require = createRequire(import.meta.url)
const sharp = require('sharp')

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const source = path.join(root, 'src/assets/mascot/panda-avatar.webp')
const publicDir = path.join(root, 'public')

// tokens.ts `primary1` — the Ham-Zajr brand green.
const BRAND = '#143A34'
const MASTER = 1024
const INSET = 0.55

const outputs = [
  'pwa-64x64.png',
  'pwa-192x192.png',
  'pwa-512x512.png',
  'maskable-icon-512x512.png',
  'apple-touch-icon-180x180.png',
]

const mascot = await sharp(source)
  .trim()
  .resize(Math.round(MASTER * INSET), Math.round(MASTER * INSET), {
    fit: 'inside',
    kernel: 'lanczos3',
    background: { r: 0, g: 0, b: 0, alpha: 0 },
  })
  // Upscaling this far is soft by nature; the mascot's flat shading carries a
  // light unsharp pass without picking up halos.
  .sharpen({ sigma: 1.2, m1: 0, m2: 2 })
  .png()
  .toBuffer()

const master = await sharp({
  create: { width: MASTER, height: MASTER, channels: 4, background: BRAND },
})
  .composite([{ input: mascot, gravity: 'centre' }])
  .png()
  .toBuffer()

for (const name of outputs) {
  const size = Number(name.match(/(\d+)x\d+/)[1])
  await sharp(master).resize(size, size, { kernel: 'lanczos3' }).png().toFile(path.join(publicDir, name))
  console.log(`${name} — ${size}x${size}`)
}
