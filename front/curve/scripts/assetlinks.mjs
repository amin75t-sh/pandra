/**
 * Writes the real signing fingerprint into `public/.well-known/assetlinks.json`.
 *
 *   export ASSETLINKS_STOREPASS=...            # keystore password
 *   pnpm assetlinks --keystore ../../android/hamdars.jks --alias hamdars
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
 * integrity, not from any local keystore. This script cannot produce that one.)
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
const target = path.join(here, '..', 'public', '.well-known', 'assetlinks.json')

/** Minimal `--flag value` parsing; no dependency is worth pulling for four flags. */
function parseArgs(argv) {
  const out = {}
  for (let i = 0; i < argv.length; i += 2) {
    if (!argv[i].startsWith('--')) fail(`unexpected argument: ${argv[i]}`)
    out[argv[i].slice(2)] = argv[i + 1]
  }
  return out
}

function fail(message) {
  console.error(`assetlinks: ${message}`)
  process.exit(1)
}

const args = parseArgs(process.argv.slice(2))
const keystore = args.keystore
const alias = args.alias
// Kept as a flag so the ID lives in one place per invocation, but it must match
// twa-manifest.json's `packageId` exactly or verification silently fails.
const packageName = args.package ?? 'ir.hamdars.app'

if (!keystore || !alias) {
  fail('usage: pnpm assetlinks --keystore <path.jks> --alias <name> [--package <id>]')
}
if (!fs.existsSync(keystore)) fail(`keystore not found: ${keystore}`)
if (!process.env.ASSETLINKS_STOREPASS) {
  fail('set ASSETLINKS_STOREPASS to the keystore password first')
}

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
  fail(`keytool failed:\n${error.stderr || error.message}`)
}

// `keytool -list -v` prints one "SHA256: AA:BB:.." line per certificate in the
// chain. The leaf comes first, and that is the one Chrome compares against.
const match = listing.match(/^\s*SHA256:\s*([0-9A-F:]{95})\s*$/mi)
if (!match) fail('no SHA-256 fingerprint in keytool output')
const fingerprint = match[1].toUpperCase()

const statement = [
  {
    relation: ['delegate_permission/common.handle_all_urls'],
    target: {
      namespace: 'android_app',
      package_name: packageName,
      sha256_cert_fingerprints: [fingerprint],
    },
  },
]

fs.writeFileSync(target, `${JSON.stringify(statement, null, 2)}\n`)
console.log(`assetlinks: wrote ${packageName} / ${fingerprint.slice(0, 17)}… to`)
console.log(`  ${target}`)
console.log('assetlinks: rebuild and redeploy for this to reach the server.')
