import { readdir, readFile } from 'node:fs/promises'
import { extname, join, relative } from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'

const sourceRoot = fileURLToPath(new URL('../src/', import.meta.url))
const extensions = new Set(['.ts', '.tsx', '.css'])
const allowlist = new Set([
  'theme/theme.ts:69:sx-direction',
  // Element.scrollBy({ left }) is the native ScrollToOptions key, not a CSS
  // physical inset — there is no logical equivalent in the Web API.
  'shared/components/AchievementCarousel.tsx:59:physical-inset',
  // Same native ScrollToOptions key, via el.scrollTo() for the onboarding carousel.
  'pages/Splash/SplashPage.tsx:119:physical-inset',
])
const rules = [
  ['sx-direction', /\bdirection\s*:\s*['"](?:rtl|ltr)['"]/, 'use inherited RTL or a DOM dir attribute for an LTR island'],
  ['physical-text-align', /\btextAlign\s*:\s*['"](?:left|right)['"]/, 'use start, end, center, or inherited alignment'],
  ['rtl-row-reverse', /\bflexDirection\s*:\s*['"]row-reverse['"]/, 'use semantic DOM order with natural RTL flow'],
  ['physical-inset', /\b(?:left|right)\s*:/, 'use insetInlineStart or insetInlineEnd'],
]

async function collect(directory) {
  const entries = await readdir(directory, { withFileTypes: true })
  const nested = await Promise.all(
    entries.map((entry) => {
      const path = join(directory, entry.name)
      return entry.isDirectory() ? collect(path) : extensions.has(extname(path)) ? [path] : []
    }),
  )
  return nested.flat()
}

const failures = []
for (const file of await collect(sourceRoot)) {
  const path = relative(sourceRoot, file)
  const lines = (await readFile(file, 'utf8')).split('\n')
  lines.forEach((line, index) => {
    for (const [rule, pattern, message] of rules) {
      const key = `${path}:${index + 1}:${rule}`
      if (pattern.test(line) && !allowlist.has(key)) failures.push(`${key} ${message}`)
    }
  })
}

if (failures.length > 0) {
  console.error(failures.join('\n'))
  process.exitCode = 1
} else {
  console.log('RTL audit passed')
}
