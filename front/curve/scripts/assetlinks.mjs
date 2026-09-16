/**
 * Writes the signing fingerprints into a Digital Asset Links statement.
 *
 *   export ASSETLINKS_STOREPASS=...            # keystore password
 *   pnpm assetlinks --keystore release.jks --alias release
 *
 * Digital Asset Links is the only thing that makes a Trusted Web Activity drop
 * the URL bar: Chrome fetches this file from the site the TWA points at and
 * checks that it names the APK's package and signing certificate. A wrong or
 * missing fingerprint is indistinguishable from no file at all — the app still
 * runs, just with a permanent address bar across the top.
 *
 * The fingerprint is a property of the *signing* key, so it has to be read from
 * the keystore rather than written by hand. Cafe Bazaar, Myket and direct-APK
 * distribution all ship the APK exactly as you signed it, so the key below is
 * the final one. (Google Play is the exception — Play App Signing re-signs the
 * upload, and the fingerprint must then be copied from Play Console → App
 * integrity; pass that one with `--fingerprint`.)
 *
 * ## Rotating a key
 *
 * `sha256_cert_fingerprints` is a list, and every entry in it verifies. Drop
 * the old key the day you switch and every user still on the old APK sees the
 * URL bar until they update, so publish both and remove the old one only once
 * the old build is gone:
 *
 *   pnpm assetlinks --keystore new.jks --alias new --fingerprint <old SHA-256>
 *
 * `--keystore`/`--alias` may also be repeated in pairs when you hold both
 * keystores, though they must share one password — otherwise read the second
 * fingerprint yourself and pass it with `--fingerprint`.
 *
 * ## Where it writes
 *
 * `--out` defaults to `public/.well-known/`, which is baked into the frontend
 * image and acts as the fallback. Production serves the mounted copy in
 * `web-pwa/deploy/well-known/` instead — see that directory's README.
 *
 * The password comes from ASSETLINKS_STOREPASS via keytool's `-storepass:env`
 * rather than an argument: anything in argv lands in shell history and is
 * readable from `ps` while keytool runs.
 */
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import fs from 'node:fs'
import path from 'node:path'

const here = path.dirname(fileURLToPath(import.meta.url))
const defaultOut = path.join(here, '..', 'public', '.well-known', 'assetlinks.json')

const USAGE = `usage: pnpm assetlinks --keystore <path.jks> --alias <name> [options]

  --keystore <path>     keystore holding the signing key (repeatable, pairs with --alias)
  --alias <name>        key alias within the preceding keystore
  --fingerprint <hex>   an already-known SHA-256, e.g. the outgoing key (repeatable)
  --package <id>        applicationId to name (default: ir.pandra.bot)
  --out <path>          file to write (default: public/.well-known/assetlinks.json)`

function fail(message) {
  console.error(`assetlinks: ${message}`)
  process.exit(1)
}

/**
 * Minimal `--flag value` parsing. Flags are kept in order and repeats are
 * preserved rather than overwritten, which is what lets --keystore/--alias
 * pair up positionally.
 */
function parseArgs(argv) {
  const out = []
  for (let i = 0; i < argv.length; i += 2) {
    if (!argv[i].startsWith('--')) fail(`unexpected argument: ${argv[i]}\n\n${USAGE}`)
    if (argv[i + 1] === undefined) fail(`${argv[i]} needs a value\n\n${USAGE}`)
    out.push([argv[i].slice(2), argv[i + 1]])
  }
  return out
}

const valuesOf = (args, flag) => args.filter(([k]) => k === flag).map(([, v]) => v)

/** keytool prints `SHA256: AA:BB:...` — 32 hex pairs, colon-separated. */
const FINGERPRINT = /^[0-9A-F]{2}(:[0-9A-F]{2}){31}$/

/**
 * Reads the leaf certificate's SHA-256 out of `keytool -list -v`. The leaf
 * comes first in the chain, and that is the one Chrome compares against.
 */
function fingerprintOf(keystore, alias) {
  if (!fs.existsSync(keystore)) fail(`keystore not found: ${keystore}`)
  let listing
  try {
    listing = execFileSync(
      'keytool',
      [
        '-list',
        '-v',
        '-keystore', keystore,
        '-alias', alias,
        '-storepass:env', 'ASSETLINKS_STOREPASS',
      ],
      { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] },
    )
  } catch (error) {
    // keytool reports a bad password and a missing alias the same way (non-zero
    // plus a message on stderr), so surface its own text instead of guessing.
    fail(`keytool failed for ${keystore} / ${alias}:\n${error.stderr || error.message}`)
  }
  const match = listing.match(/^\s*SHA256:\s*([0-9A-F:]{95})\s*$/mi)
  if (!match) fail(`no SHA-256 fingerprint for alias "${alias}" in ${keystore}`)
  return match[1].toUpperCase()
}

const args = parseArgs(process.argv.slice(2))
const unknown = args.map(([k]) => k).find((k) => !['keystore', 'alias', 'fingerprint', 'package', 'out'].includes(k))
if (unknown) fail(`unknown flag: --${unknown}\n\n${USAGE}`)

const keystores = valuesOf(args, 'keystore')
const aliases = valuesOf(args, 'alias')
// Must match the APK's applicationId exactly or verification silently fails —
// see `applicationId` in app/pandra_bot/android/app/build.gradle.kts.
const packageName = valuesOf(args, 'package').at(-1) ?? 'ir.pandra.bot'
const out = valuesOf(args, 'out').at(-1) ?? defaultOut

const literals = valuesOf(args, 'fingerprint').map((f) => f.trim().toUpperCase())
for (const f of literals) {
  if (!FINGERPRINT.test(f)) fail(`not a SHA-256 fingerprint: ${f}\n  expected 32 colon-separated hex pairs`)
}

if (keystores.length !== aliases.length) {
  fail(`each --keystore needs its own --alias (got ${keystores.length} and ${aliases.length})\n\n${USAGE}`)
}
if (keystores.length === 0 && literals.length === 0) fail(USAGE)
if (keystores.length > 0 && !process.env.ASSETLINKS_STOREPASS) {
  fail('set ASSETLINKS_STOREPASS to the keystore password first')
}

const fromKeystores = keystores.map((keystore, i) => fingerprintOf(keystore, aliases[i]))
// Order is stable (keystores first, then literals) and duplicates are dropped,
// so re-running with an old fingerprint that matches a keystore is harmless.
const fingerprints = [...new Set([...fromKeystores, ...literals])]

const statement = [
  {
    relation: ['delegate_permission/common.handle_all_urls'],
    target: {
      namespace: 'android_app',
      package_name: packageName,
      sha256_cert_fingerprints: fingerprints,
    },
  },
]

fs.mkdirSync(path.dirname(out), { recursive: true })
fs.writeFileSync(out, `${JSON.stringify(statement, null, 2)}\n`)

console.log(`assetlinks: ${packageName} → ${out}`)
for (const f of fingerprints) console.log(`  ${f}`)
if (fingerprints.length > 1) {
  console.log('assetlinks: every listed fingerprint verifies; drop the outgoing one once that build is gone.')
}
console.log('assetlinks: redeploy (or replace the mounted file) for this to reach the server.')
