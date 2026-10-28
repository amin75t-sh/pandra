import { createElement } from 'react'
import { SUBJECT_GLYPHS, UI_GLYPHS, type GlyphPart, type UiGlyph } from './lineGlyphs'
import { subjectGlyph } from './subjectGlyph'

function Glyph({ parts, size, strokeWidth, label }: { parts: GlyphPart[]; size: number; strokeWidth: number; label?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth}
      strokeLinecap="round" strokeLinejoin="round" style={{ flexShrink: 0, display: 'block' }}
      {...(label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': true })}>
      {parts.map(([tag, attrs], i) => createElement(tag, { key: i, ...attrs }))}
    </svg>
  )
}

/** One of the app's line glyphs (lineGlyphs.ts), in the current text colour. */
export function LineIcon({ name, size = 20, strokeWidth = 1.75, label }: { name: UiGlyph; size?: number; strokeWidth?: number; label?: string }) {
  return <Glyph parts={UI_GLYPHS[name]} size={size} strokeWidth={strokeWidth} label={label} />
}

/** A subject's glyph, from its code, label or titled label («فیزیک ۳»). */
export function SubjectIcon({ subject, size = 20, strokeWidth = 1.75 }: { subject: string | null | undefined; size?: number; strokeWidth?: number }) {
  return <Glyph parts={SUBJECT_GLYPHS[subjectGlyph(subject)]} size={size} strokeWidth={strokeWidth} />
}
