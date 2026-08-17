import { tokens } from '../../../theme/tokens'

/**
 * Brand mascot ("دستیار آموزشی" / Study Buddy) for the splash and welcome
 * screens.
 *
 * Every colour comes from the palette. It previously used MUI's stock blues and
 * purples (#1976d2, #ba68c8, #9c27b0 …), which belong to neither Ham-Zajr scheme
 * — visible on the first two screens a learner ever sees.
 *
 * Colours are set through `style` rather than SVG presentation attributes:
 * browsers do not resolve `var()` inside `fill="…"`, so `fill={tokens.accent}`
 * as an attribute would silently render black.
 */
export function Mascot({ size = 96, glow = true }: { size?: number; glow?: boolean }) {
  const id = 'mascot-body'
  return (
    <svg width={size} height={size} viewBox="0 0 120 120" fill="none" style={{ display: 'block' }}>
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" style={{ stopColor: tokens.accent }} />
          <stop offset="1" style={{ stopColor: tokens.accentStrong }} />
        </linearGradient>
      </defs>
      {glow && <circle cx="60" cy="62" r="54" style={{ fill: tokens.accentStrong }} opacity="0.08" />}
      {/* antenna */}
      <line
        x1="60"
        y1="18"
        x2="60"
        y2="33"
        style={{ stroke: tokens.accentStrong }}
        strokeWidth="4"
        strokeLinecap="round"
      />
      {/* the bulb reads as the XP/reward gold rather than a stray orange */}
      <circle cx="60" cy="15" r="7" style={{ fill: tokens.warning }} />
      <path
        d="M60 9 l1.6 3.6 3.9.3 -3 2.6 .9 3.8 -3.4-2 -3.4 2 .9-3.8 -3-2.6 3.9-.3z"
        style={{ fill: tokens.accentOn }}
        opacity=".85"
      />
      {/* body */}
      <rect x="22" y="32" width="76" height="68" rx="22" fill={`url(#${id})`} />
      {/* face screen */}
      <rect x="33" y="44" width="54" height="40" rx="12" style={{ fill: tokens.surface }} />
      {/* eyes */}
      <circle cx="50" cy="62" r="6.5" style={{ fill: tokens.fg }} />
      <circle cx="70" cy="62" r="6.5" style={{ fill: tokens.fg }} />
      <circle cx="52" cy="60" r="2.2" style={{ fill: tokens.surface }} />
      <circle cx="72" cy="60" r="2.2" style={{ fill: tokens.surface }} />
      {/* cheeks */}
      <circle cx="41" cy="71" r="4" style={{ fill: tokens.errorLight }} opacity=".55" />
      <circle cx="79" cy="71" r="4" style={{ fill: tokens.errorLight }} opacity=".55" />
      {/* smile */}
      <path
        d="M53 73 q7 7 14 0"
        style={{ stroke: tokens.fg }}
        strokeWidth="3"
        strokeLinecap="round"
        fill="none"
      />
      {/* arms */}
      <circle cx="20" cy="74" r="7" style={{ fill: tokens.accentStrong }} />
      <circle cx="100" cy="74" r="7" style={{ fill: tokens.accent }} />
    </svg>
  )
}
