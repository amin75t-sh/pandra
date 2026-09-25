import { useEffect, useState } from 'react'
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Box,
  Drawer,
  Typography,
} from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { AppIcon } from '../../../shared/icons/AppIcon'
import type { EvidenceSource } from '../../../shared/api/tutorApi'
import { toFa } from '../../../utils/faDigits'

interface TutorSourcesSheetProps {
  open: boolean
  sources: EvidenceSource[]
  onClose: () => void
}

function pageLabel(source: EvidenceSource): string | null {
  if (source.page_start == null && source.page_end == null) return null
  if (source.page_start != null && source.page_end != null && source.page_end !== source.page_start) {
    return `صفحه‌های ${toFa(source.page_start)} تا ${toFa(source.page_end)}`
  }
  return `صفحهٔ ${toFa(source.page_start ?? source.page_end ?? '')}`
}

function sourceSummary(source: EvidenceSource): string {
  const parts = [source.grade ? `پایهٔ ${toFa(source.grade)}` : null, pageLabel(source)]
  return parts.filter(Boolean).join(' · ')
}

/** Textbook chunks backing one tutor answer, kept separate from the chat text. */
export function TutorSourcesSheet({ open, sources, onClose }: TutorSourcesSheetProps) {
  const [expanded, setExpanded] = useState<number | false>(0)

  useEffect(() => {
    if (open && sources.length > 0) setExpanded(0)
    if (open && sources.length === 0) onClose()
  }, [open, sources.length, onClose])

  return (
    <Drawer
      anchor="bottom"
      open={open}
      onClose={onClose}
      aria-labelledby="tutor-sources-title"
      slotProps={{
        paper: {
          sx: {
            width: '100%',
            maxWidth: 430,
            maxHeight: '80svh',
            mx: 'auto',
            borderTopLeftRadius: '24px',
            borderTopRightRadius: '24px',
            overflow: 'hidden',
            bgcolor: tokens.bg,
            display: 'flex',
            flexDirection: 'column',
          },
        },
      }}
    >
      <Box sx={{ flex: 'none', px: '18px', pt: '10px', pb: '13px', borderBottom: `1px solid ${tokens.border}` }}>
        <Box aria-hidden="true" sx={{ width: 40, height: 4, borderRadius: '99px', bgcolor: tokens.border, mx: 'auto', mb: '12px' }} />
        <Box sx={{ display: 'grid', gridTemplateColumns: '36px 1fr 36px', alignItems: 'center' }}>
          <Box
            component="button"
            type="button"
            aria-label="بستن مراجع"
            onClick={onClose}
            sx={{
              width: 34,
              height: 34,
              border: `1px solid ${tokens.border}`,
              borderRadius: '11px',
              bgcolor: tokens.surface,
              color: tokens.navySoft,
              fontSize: 22,
              lineHeight: 1,
              cursor: 'pointer',
              '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
            }}
          >
            ×
          </Box>
          <Box sx={{ textAlign: 'center' }}>
            <Typography id="tutor-sources-title" component="h2" sx={{ m: 0, fontSize: 16, fontWeight: 850, color: tokens.fg }}>
              مراجع این پاسخ
            </Typography>
            <Typography sx={{ mt: '2px', fontSize: 11.5, color: tokens.muted }}>
              {toFa(sources.length)} بخش از کتاب‌های درسی
            </Typography>
          </Box>
          <Box aria-hidden="true" />
        </Box>
      </Box>

      <Box sx={{ flex: 1, minHeight: 0, overflowY: 'auto', overscrollBehavior: 'contain', p: '12px 14px 22px' }}>
        {sources.map((source, index) => {
          const summary = sourceSummary(source)
          const metadata = [source.chapter, source.section_title, pageLabel(source)].filter(Boolean)
          return (
            <Accordion
              key={source.chunk_id ?? `${source.book ?? 'source'}-${index}`}
              expanded={expanded === index}
              onChange={(_, next) => setExpanded(next ? index : false)}
              disableGutters
              elevation={0}
              sx={{
                mb: '8px',
                border: `1px solid ${expanded === index ? tokens.primaryLow : tokens.border}`,
                borderRadius: '14px !important',
                overflow: 'hidden',
                bgcolor: tokens.surface,
                '&::before': { display: 'none' },
              }}
            >
              <AccordionSummary
                expandIcon={<AppIcon name="chevron" sx={{ color: tokens.accent, transition: 'transform .2s ease' }} />}
                sx={{
                  minHeight: 58,
                  px: '12px',
                  '& .MuiAccordionSummary-content': { my: '10px', minWidth: 0 },
                  '& .MuiAccordionSummary-expandIconWrapper.Mui-expanded': { transform: 'rotate(-90deg)' },
                }}
              >
                <Box sx={{ display: 'grid', gridTemplateColumns: '32px minmax(0, 1fr)', gap: '9px', alignItems: 'center', width: '100%' }}>
                  <Box sx={{ width: 32, height: 32, borderRadius: '10px', display: 'grid', placeItems: 'center', bgcolor: tokens.aquaPale, color: tokens.accent, fontSize: 12, fontWeight: 900 }}>
                    {toFa(index + 1)}
                  </Box>
                  <Box sx={{ minWidth: 0 }}>
                    <Typography sx={{ fontSize: 12.5, fontWeight: 800, color: tokens.fg }}>
                      منبع {toFa(index + 1)}{source.book ? ` · ${source.book}` : ''}
                      {source.source_kind === 'supplementary' ? (
                        // PRD §5.2: a guide page must say it is not the textbook,
                        // whatever the book happens to be named.
                        <Box
                          component="span"
                          sx={{
                            ms: '6px', px: '6px', py: '1px', borderRadius: '6px',
                            border: `1px solid ${tokens.warningBorder}`,
                            bgcolor: tokens.warningPale, color: tokens.warningText,
                            fontSize: 10.5, fontWeight: 700, verticalAlign: 'middle',
                          }}
                        >
                          کمک‌درسی
                        </Box>
                      ) : null}
                    </Typography>
                    {summary ? (
                      <Typography noWrap sx={{ mt: '2px', fontSize: 11.5, color: tokens.muted }}>
                        {summary}
                      </Typography>
                    ) : null}
                  </Box>
                </Box>
              </AccordionSummary>
              <AccordionDetails sx={{ px: '13px', pt: 0, pb: '14px' }}>
                {metadata.length > 0 ? (
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: '5px', mb: '10px' }}>
                    {metadata.map((item, metadataIndex) => (
                      <Box key={`${item}-${metadataIndex}`} component="span" sx={{ px: '8px', py: '4px', borderRadius: '8px', bgcolor: tokens.aquaPale, color: tokens.navySoft, fontSize: 11.5 }}>
                        {item}
                      </Box>
                    ))}
                  </Box>
                ) : null}
                <Box
                  dir="auto"
                  sx={{
                    p: '11px 12px',
                    borderRadius: '11px',
                    bgcolor: tokens.aquaPale,
                    borderInlineStart: `3px solid ${tokens.teal}`,
                    color: tokens.navySoft,
                    fontSize: 12,
                    lineHeight: 2,
                    whiteSpace: 'pre-wrap',
                    overflowWrap: 'anywhere',
                  }}
                >
                  {source.content.trim() || 'متن این منبع در دسترس نیست.'}
                </Box>
              </AccordionDetails>
            </Accordion>
          )
        })}
      </Box>
    </Drawer>
  )
}
