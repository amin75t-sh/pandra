import { access, readFile } from 'node:fs/promises'
import process from 'node:process'

const files = {
  providers: 'src/app/providers.tsx',
  settings: 'src/pages/Profile/SettingsPage.tsx',
  themeVars: 'src/theme/ThemeVars.tsx',
  theme: 'src/theme/theme.ts',
  schemes: 'src/theme/schemes.ts',
  html: 'index.html',
  icons: 'src/shared/icons/AppIcon.tsx',
}

const removedFiles = [
  'src/theme/colorScheme.tsx',
  'src/pages/Profile/components/ThemeSettingButton.tsx',
]

const source = Object.fromEntries(
  await Promise.all(Object.entries(files).map(async ([key, path]) => [key, await readFile(path, 'utf8')])),
)

const failures = []
const forbid = (key, pattern, message) => {
  if (pattern.test(source[key])) failures.push(`${files[key]}: ${message}`)
}

for (const path of removedFiles) {
  await access(path)
    .then(() => failures.push(`${path}: dark-theme module must be removed`))
    .catch(() => undefined)
}

forbid('providers', /ColorScheme/, 'color-scheme provider must be removed')
forbid('settings', /ThemeSetting|ظاهر برنامه|تغییر تم/, 'theme setting UI must be removed')
forbid('themeVars', /prefers-color-scheme|data-theme|schemeVars\(['"]dark/, 'dark CSS-variable branches must be removed')
forbid('theme', /colorSchemeSelector|colorSchemes|paletteFor\(['"]dark/, 'MUI dark palette must be removed')
forbid('schemes', /SCHEME_INDEX|SchemeName|#010508|#1A0A00/, 'dark palette data must be removed')
forbid('html', /prefers-color-scheme|data-theme|ta-color-scheme/, 'first-paint dark-mode bootstrap must be removed')
forbid('icons', /\| 'theme'|\btheme:\s*\(/, 'unused theme selector icon must be removed')

if (failures.length) {
  console.error(failures.join('\n'))
  process.exitCode = 1
} else {
  console.log('Light-only theme audit passed')
}
