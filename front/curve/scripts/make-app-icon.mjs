/**
 * Generates the PWA launcher icons in `public/` from the panda logo.
 *
 *   pnpm make-app-icon
 *
 * The outputs are committed, so a normal `pnpm build` (and the Dockerfile's)
 * never runs this — rerun it only when the logo artwork changes.
 *
 * Why this instead of `@vite-pwa/assets-generator`: that package is driven
 * through its `pwa-assets-generator` binary, and `pnpm exec` exits non-zero
 * here because the generator pins sharp@0.33.5, whose install script pnpm
 * blocks by default. Calling sharp directly needs no `pnpm exec`. (The
 * generator itself is still in the tree — vite-plugin-pwa lists it as a
 * non-optional peer, so pnpm installs it either way.)
 *
 * The logo source is an opaque, full-bleed square (the face fills the frame
 * edge to edge, ears touching the corners), unlike the old transparent
 * mascot cutout — so `any`-purpose icons (favicon, apple-touch, pwa-*) are a
 * plain resize with no trim or background composite needed.
 *
 * `maskable-icon` is the exception: the OS crops it to a circle/squircle, so
 * the artwork is scaled to 80% and padded with the logo's own background
 * color, which clears the maskable safe zone (the inscribed square of the
 * 80%-diameter circle is ~57%) without introducing a seam.
 */
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

const require = createRequire(import.meta.url)
const sharp = require('sharp')

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const source = path.join(root, 'src/assets/mascot/pandra-logo.jpg')
const publicDir = path.join(root, 'public')

// Sampled from the logo's own corner pixels — used only as maskable padding.
const LOGO_BG = { r: 247, g: 244, b: 239 }
const MASTER = 1024
const MASKABLE_INSET = 0.8

const anyOutputs = ['pwa-64x64.png', 'pwa-192x192.png', 'pwa-512x512.png', 'apple-touch-icon-180x180.png']

const master = await sharp(source).resize(MASTER, MASTER, { kernel: 'lanczos3' }).png().toBuffer()

for (const name of anyOutputs) {
  const size = Number(name.match(/(\d+)x\d+/)[1])
  await sharp(master).resize(size, size, { kernel: 'lanczos3' }).png().toFile(path.join(publicDir, name))
  console.log(`${name} — ${size}x${size}`)
}

const maskableInner = await sharp(master)
  .resize(Math.round(MASTER * MASKABLE_INSET), Math.round(MASTER * MASKABLE_INSET), { kernel: 'lanczos3' })
  .toBuffer()

const maskableMaster = await sharp({ create: { width: MASTER, height: MASTER, channels: 3, background: LOGO_BG } })
  .composite([{ input: maskableInner, gravity: 'centre' }])
  .png()
  .toBuffer()

await sharp(maskableMaster).resize(512, 512, { kernel: 'lanczos3' }).toFile(path.join(publicDir, 'maskable-icon-512x512.png'))
console.log('maskable-icon-512x512.png — 512x512')
