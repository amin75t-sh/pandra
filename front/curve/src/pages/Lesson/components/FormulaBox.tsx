import { Box, Typography } from '@mui/material'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { formulaBoxItems } from '../formulaBox'

/** «فرمول کلیدی»: each field (see `formulaBoxItems`) in its own direction —
 * Persian lines RTL and start-aligned, a Persian-free formula as an LTR
 * island (display LaTeX centred by KaTeX), variables as symbol — meaning. */
export function FormulaBox({ data, accent }: { data: Record<string, unknown>; accent: string }) {
  const items = formulaBoxItems(data)
  if (items.length === 0) return null
  const label = (text: string | null) => text && (
    <Typography sx={{ fontSize: 11.5, fontWeight: 700, color: accent, mb: '2px' }}>{text}</Typography>
  )
  return (
    <Box sx={{ display: 'grid', gap: '10px' }}>
      {items.map((it, i) => it.kind === 'text' ? (
        <Box key={i}>
          {label(it.label)}
          <MarkdownText dir={it.ltr ? 'ltr' : 'rtl'} sx={{ fontSize: 13.5, lineHeight: 1.9, textAlign: 'start' }}>
            {it.markdown}
          </MarkdownText>
        </Box>
      ) : (
        <Box key={i}>
          {label(it.label)}
          <Box component="ul" sx={{ m: 0, ps: '18px', display: 'grid', gap: '4px' }}>
            {it.rows.map((r, j) => (
              <Box component="li" key={j} sx={{ fontSize: 13, lineHeight: 1.9 }}>
                {r.symbol && (
                  <Box component="span" dir="ltr" sx={{ fontWeight: 700, unicodeBidi: 'isolate' }}>
                    <MarkdownText variant="inline" dir="ltr" color="inherit" sx={{ fontSize: 'inherit' }}>{r.symbol}</MarkdownText>
                  </Box>
                )}
                {r.symbol && r.meaning ? ' — ' : ''}
                {r.meaning && (
                  <MarkdownText variant="inline" dir="rtl" color="inherit" sx={{ fontSize: 'inherit' }}>{r.meaning}</MarkdownText>
                )}
              </Box>
            ))}
          </Box>
        </Box>
      ))}
    </Box>
  )
}
