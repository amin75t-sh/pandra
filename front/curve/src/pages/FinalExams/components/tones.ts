import { tokens } from '../../../theme/tokens'

/** Status colours of the final-exam screens, as theme roles. */
export type Tone = 'success' | 'pale' | 'warning' | 'error' | 'neutral' | 'solid'

export const TONES: Record<Tone, { bg: string; fg: string; border: string }> = {
  success: { bg: tokens.accentSoft, fg: tokens.accentStrong, border: tokens.accent },
  pale: { bg: tokens.accentPale, fg: tokens.accentStrong, border: tokens.accentSoft },
  warning: { bg: tokens.warningSoft, fg: tokens.warningText, border: tokens.warning },
  error: { bg: tokens.errorPale, fg: tokens.error, border: tokens.errorLight },
  neutral: { bg: tokens.surfaceSunk, fg: tokens.muted, border: tokens.border },
  solid: { bg: tokens.accent, fg: tokens.accentOn, border: tokens.accent },
}

export const iconBtnSx = {
  width: 44, height: 44, flexShrink: 0, border: 'none', bgcolor: 'transparent', borderRadius: '12px', color: tokens.fg,
  display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer',
} as const

