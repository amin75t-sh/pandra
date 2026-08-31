import { readFile } from 'node:fs/promises'
import process from 'node:process'

const files = {
  appLayout: 'src/layouts/AppLayout.tsx',
  authLayout: 'src/layouts/AuthLayout.tsx',
  bottomNav: 'src/shared/components/BottomNav.tsx',
  layout: 'src/theme/layout.ts',
  css: 'src/index.css',
}

const source = Object.fromEntries(
  await Promise.all(
    Object.entries(files).map(async ([key, path]) => [
      key,
      await readFile(path, 'utf8').catch(() => ''),
    ]),
  ),
)

const failures = []
const requireMatch = (key, pattern, message) => {
  if (!pattern.test(source[key])) failures.push(`${files[key]}: ${message}`)
}

for (const name of [
  'APP_MAX_WIDTH',
  'APP_INLINE_GUTTER',
  'FIXED_APP_SURFACE_WIDTH',
  'BOTTOM_NAV_HEIGHT',
  'BOTTOM_SAFE_AREA',
]) {
  requireMatch('layout', new RegExp(`export const ${name}\\b`), `missing ${name}`)
}

for (const key of ['appLayout', 'authLayout', 'bottomNav']) {
  requireMatch(
    key,
    /from ['"]\.\.\/theme\/layout['"]|from ['"]\.\.\/\.\.\/theme\/layout['"]/,
    'must consume shared layout values',
  )
  if (/maxWidth:\s*360\b/.test(source[key])) {
    failures.push(`${files[key]}: fixed 360px shell is forbidden`)
  }
}

requireMatch('css', /overflow-x:\s*clip/, 'root viewport must clip accidental paint overflow')

if (failures.length) {
  console.error(failures.join('\n'))
  process.exitCode = 1
} else {
  console.log('Responsive audit passed')
}
