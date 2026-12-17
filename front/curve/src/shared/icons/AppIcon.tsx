import Box from '@mui/material/Box'
import type { SxProps } from '@mui/material'
import type { Theme } from '@mui/material/styles'
import { stroke } from '../../theme/tokens'

/**
 * The product icon set — one typed component covering every glyph used in
 * `desin/app-ta/app.js`. Paths are ported verbatim so screens match the
 * source pixel-for-pixel; strokes use `currentColor` so icons inherit text
 * color and theme.
 *
 * Usage: `<AppIcon name="home" sx={{ width: 20, height: 20 }} />`
 */
export type IconName =
  | 'menu'
  | 'back'
  | 'home'
  | 'map'
  | 'robot'
  | 'focus'
  | 'profile'
  | 'send'
  | 'check'
  | 'close'
  | 'lock'
  | 'book'
  | 'flask'
  | 'target'
  | 'pause'
  | 'play'
  | 'stop'
  | 'settings'
  | 'flame'
  | 'medal'
  | 'bolt'
  | 'correct'
  | 'chart'
  | 'calendar'
  | 'flashlight'
  | 'camera'
  | 'mic'
  | 'chevron'
  | 'chevronDown'
  | 'plus'
  | 'trash'
  | 'chat'
  | 'bell'
  | 'globe'
  | 'shield'

const STROKE_DEFAULTS = {
  fill: 'none',
  stroke: 'currentColor',
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
}

const ICONS: Record<IconName, React.ReactElement> = {
  menu: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M4 7h16M4 12h16M4 17h10" />
    </svg>
  ),
  back: (
    <svg viewBox="0 0 20 20" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M7.5 5C7.5 5 12.49999 8.68242 12.5 10C12.50001 11.3177 7.5 15 7.5 15" />
    </svg>
  ),
  home: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="m3.5 10 8.5-7 8.5 7v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z" />
      <path d="M9 21v-7h6v7" />
    </svg>
  ),
  map: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="m3 6 5-3 8 3 5-3v15l-5 3-8-3-5 3z" />
      <path d="M8 3v15M16 6v15" />
    </svg>
  ),
  // Robot lives in a 40×40 box (the mascot); other icons are 24×24.
  robot: (
    <svg viewBox="0 0 40 40" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M20 6v4" />
      <circle cx="20" cy="4" r="2" />
      <rect x="7" y="10" width="26" height="22" rx="8" />
      <path d="M7 20H4v7h3M33 20h3v7h-3" />
      <circle cx="15" cy="20" r="2" fill="currentColor" stroke="none" />
      <circle cx="25" cy="20" r="2" fill="currentColor" stroke="none" />
      <path d="M15 27c3 2 7 2 10 0" />
    </svg>
  ),
  focus: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="12" r="8" />
      <path d="M12 8v4l3 2M9 2h6" />
    </svg>
  ),
  profile: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c1-5 4-7 8-7s7 2 8 7" />
    </svg>
  ),
  send: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M5 12 20 5 14 12 20 19 5 12Z" />
    </svg>
  ),
  check: (
    <svg viewBox="0 0 24 24" strokeWidth={2} {...STROKE_DEFAULTS}>
      <path d="m5 12 4 4L19 6" />
    </svg>
  ),
  close: (
    <svg viewBox="0 0 24 24" strokeWidth={2} {...STROKE_DEFAULTS}>
      <path d="M6 6l12 12M18 6 6 18" />
    </svg>
  ),
  lock: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <rect x="5" y="10" width="14" height="11" rx="3" />
      <path d="M8 10V7a4 4 0 0 1 8 0v3" />
    </svg>
  ),
  book: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M4 5a3 3 0 0 1 3-3h5v17H7a3 3 0 0 0-3 3zM20 5a3 3 0 0 0-3-3h-5v17h5a3 3 0 0 1 3 3z" />
    </svg>
  ),
  flask: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M9 3h6M10 3v6l-6 10a2 2 0 0 0 2 3h12a2 2 0 0 0 2-3L14 9V3" />
      <path d="M7 16h10" />
    </svg>
  ),
  target: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="12" r="9" />
      <circle cx="12" cy="12" r="5" />
      <circle cx="12" cy="12" r="1.5" />
    </svg>
  ),
  pause: (
    <svg viewBox="0 0 24 24" fill="currentColor">
      <rect x="6" y="4" width="4" height="16" rx="1" />
      <rect x="14" y="4" width="4" height="16" rx="1" />
    </svg>
  ),
  play: (
    <svg viewBox="0 0 24 24" fill="currentColor">
      <path d="m7 4 13 8-13 8z" />
    </svg>
  ),
  stop: (
    <svg viewBox="0 0 24 24" fill="currentColor">
      <rect x="5" y="5" width="14" height="14" rx="2" />
    </svg>
  ),
  settings: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="12" r="3" />
      <path d="M19 12a7 7 0 0 0-.1-1l2-1.5-2-3.4-2.4 1A8 8 0 0 0 15 6l-.3-2.6h-4L10.4 6A8 8 0 0 0 8.6 7L6.2 6.1l-2 3.4L6.2 11a7 7 0 0 0 0 2l-2 1.5 2 3.4 2.4-1A8 8 0 0 0 10 18l.4 2.6h4L15 18a8 8 0 0 0 1.6-1l2.4 1 2-3.4-2-1.5a7 7 0 0 0 0-1z" />
    </svg>
  ),
  flame: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M13 2s1 5-2 7c-2-2-4-2-4-2s-3 4-2 8a7 7 0 0 0 14 0c0-5-6-8-6-13z" />
      <path d="M12 13s-3 2-2 5a3 3 0 0 0 5-2c0-2-3-3-3-3z" />
    </svg>
  ),
  medal: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="15" r="6" />
      <path d="m8 10-3-8h5l2 7 2-7h5l-3 8" />
      <path d="m12 12 1 2 2 .3-1.5 1.5.4 2.2-1.9-1-2 1 .4-2.2L9 14.3l2-.3z" />
    </svg>
  ),
  bolt: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M13 2 4 14h7l-1 8 9-12h-7z" />
    </svg>
  ),
  correct: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12 3 3 5-6" />
    </svg>
  ),
  chart: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    </svg>
  ),
  calendar: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <rect x="3" y="5" width="18" height="16" rx="3" />
      <path d="M7 2v6M17 2v6M3 10h18" />
    </svg>
  ),
  flashlight: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M8 2h8l-1 6H9zM9 8h6l2 14H7z" />
      <path d="M9 13h6" />
    </svg>
  ),
  camera: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M4 7h4l2-3h4l2 3h4a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z" />
      <circle cx="12" cy="14" r="4" />
    </svg>
  ),
  mic: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8" />
    </svg>
  ),
  // Both arrows are `public/arrow-Icons.svg`: `chevron` is its path verbatim,
  // `back` the same path reflected about x=10 so it points right for RTL. The
  // source file's #143A34 stroke is dropped on purpose — these render on the
  // dark primary bar as well as on light cards, so they inherit currentColor.
  chevron: (
    <svg viewBox="0 0 20 20" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M12.5 5C12.5 5 7.50001 8.68242 7.5 10C7.49999 11.3177 12.5 15 12.5 15" />
    </svg>
  ),
  chevronDown: (
    <svg viewBox="0 0 20 20" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M5 7.5C5 7.5 8.68242 12.5 10 12.5C11.3177 12.5 15 7.5 15 7.5" />
    </svg>
  ),
  plus: (
    <svg viewBox="0 0 24 24" strokeWidth={2.2} {...STROKE_DEFAULTS}>
      <path d="M12 5v14M5 12h14" />
    </svg>
  ),
  trash: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M4 7h16M10 11v6M14 11v6M5 7l1 12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2l1-12M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
    </svg>
  ),
  chat: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12z" />
    </svg>
  ),
  bell: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M18 9a6 6 0 1 0-12 0c0 6-2 7-2 7h16s-2-1-2-7" />
      <path d="M13.7 20a2 2 0 0 1-3.4 0" />
    </svg>
  ),
  globe: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18z" />
    </svg>
  ),
  shield: (
    <svg viewBox="0 0 24 24" strokeWidth={stroke.md} {...STROKE_DEFAULTS}>
      <path d="M12 3l7 3v6c0 4.5-3 8.2-7 9-4-.8-7-4.5-7-9V6z" />
    </svg>
  ),
}

export interface AppIconProps {
  name: IconName
  /** MUI `sx` — style the wrapper and/or the inner `svg` via `& svg`. */
  sx?: SxProps<Theme>
  className?: string
}

/**
 * Renders the glyph inside a `display: inline-flex` wrapper. Pass sizing
 * through `sx` — either on the wrapper or via `& svg` selectors:
 *   <AppIcon name="home" sx={{ '& svg': { width: 20, height: 20 } }} />
 */
export function AppIcon({ name, sx, className }: AppIconProps) {
  return (
    <Box
      component="span"
      aria-hidden="true"
      className={className}
      sx={{ display: 'inline-flex', lineHeight: 0, ...sx }}
    >
      {ICONS[name]}
    </Box>
  )
}
