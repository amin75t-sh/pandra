import { Box, Typography } from '@mui/material'
import { tokens } from '../../../theme/tokens'
import { PrimaryButton } from '../../../shared/components/Buttons'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { sourceCitationLabel, stageKindLabel } from '../../../shared/api/adaptiveLearningMappers'
import type { LessonStageOut, SourcePackEntry } from '../../../shared/types/adaptiveLearning'

interface Props {
  stage: LessonStageOut
  sources: SourcePackEntry[]
  selectedChoice: number | null
  dontKnowSelected: boolean
  onSelectChoice: (index: number) => void
  onToggleDontKnow: () => void
  onPrimary: () => void
  primaryLabel: string
  primaryDisabled: boolean
  busy: boolean
  /** Set after a wrong attempt (or a proactive tap) — «راهنمایی» /
   * «ساده‌تر توضیح بده» have no dedicated generation endpoint, so this is a
   * fixed, honest nudge rather than fabricated AI-personalized content. */
  helpMessage: string | null
  onRequestHint: () => void
  onRequestSimpler: () => void
  wrongBanner: boolean
}

/** One lesson stage (explanation/example/question/remedial/summary), shown
 * alone with a sticky primary action and a collapsed source disclosure. */
export function LessonStageCard({
  stage,
  sources,
  selectedChoice,
  dontKnowSelected,
  onSelectChoice,
  onToggleDontKnow,
  onPrimary,
  primaryLabel,
  primaryDisabled,
  busy,
  helpMessage,
  onRequestHint,
  onRequestSimpler,
  wrongBanner,
}: Props) {
  const isQuestion = stage.kind === 'question'
  const header = typeof stage.content.header === 'string' ? stage.content.header : null
  const explanation = typeof stage.content.explanation === 'string' ? stage.content.explanation : null
  const prompt = typeof stage.content.prompt === 'string' ? stage.content.prompt : null
  const options = Array.isArray(stage.content.options) ? (stage.content.options as string[]) : []
  const summaryText = typeof stage.content.text === 'string' ? stage.content.text : null

  return (
    <Box sx={{ display: 'grid', gap: '14px' }}>
      <Typography sx={{ fontSize: 11, fontWeight: 700, color: tokens.muted }}>{stageKindLabel(stage.kind)}</Typography>

      {(header || explanation) && (
        <Box sx={{ p: '18px', borderRadius: '16px', border: `1px solid ${tokens.border}`, backgroundColor: tokens.surface }}>
          {header && <MarkdownText component="h2" variant="inline" sx={{ fontSize: 15, fontWeight: 800, mb: explanation ? '8px' : 0 }}>{header}</MarkdownText>}
          {explanation && <MarkdownText sx={{ fontSize: 13, lineHeight: 2 }}>{explanation}</MarkdownText>}
        </Box>
      )}

      {stage.kind === 'example' && (
        <Box sx={{ p: '18px', borderRadius: '16px', border: `1px solid ${tokens.border}`, backgroundColor: tokens.aquaPale }}>
          {Object.entries(stage.content).map(([key, value]) =>
            typeof value === 'string' && value.trim() ? (
              <MarkdownText key={key} sx={{ fontSize: 13, lineHeight: 2, mb: '6px' }}>
                {value}
              </MarkdownText>
            ) : null,
          )}
          <Box
            component="button"
            type="button"
            disabled
            aria-disabled="true"
            sx={{
              mt: '8px', fontSize: 11, fontWeight: 700, px: '10px', py: '5px', borderRadius: '99px',
              border: `1px dashed ${tokens.border}`, backgroundColor: 'transparent', color: tokens.muted,
              cursor: 'not-allowed',
            }}
          >
            یک مثال دیگر (به‌زودی)
          </Box>
        </Box>
      )}

      {summaryText && (
        <Box sx={{ p: '18px', borderRadius: '16px', border: `1px solid ${tokens.teal}`, backgroundColor: tokens.aquaPale }}>
          <MarkdownText sx={{ fontSize: 13, fontWeight: 700, lineHeight: 2 }}>{summaryText}</MarkdownText>
        </Box>
      )}

      {isQuestion && prompt && (
        <Box sx={{ display: 'grid', gap: '10px' }}>
          <Box sx={{ p: '18px', borderRadius: '16px', border: `1px solid ${tokens.border}`, backgroundColor: tokens.surface }}>
            <MarkdownText sx={{ fontSize: 14, fontWeight: 700, lineHeight: 1.9 }}>{prompt}</MarkdownText>
          </Box>

          <Box role="radiogroup" aria-label="گزینه‌ها" sx={{ display: 'grid', gap: '8px' }}>
            {options.map((opt, i) => {
              const active = selectedChoice === i
              return (
                <Box
                  key={i}
                  component="button"
                  type="button"
                  role="radio"
                  aria-checked={active}
                  disabled={busy}
                  onClick={() => onSelectChoice(i)}
                  sx={{
                    textAlign: 'start',
                    p: '13px',
                    border: `1px solid ${active ? tokens.teal : tokens.border}`,
                    borderRadius: '14px',
                    backgroundColor: active ? tokens.aquaPale : tokens.surface,
                    color: tokens.fg,
                    fontFamily: 'inherit',
                    fontSize: 13,
                    cursor: busy ? 'default' : 'pointer',
                    '&:focus-visible': { outline: `2px solid ${tokens.teal}`, outlineOffset: 2 },
                  }}
                >
                  <MarkdownText component="span" variant="inline" color="inherit" sx={{ fontSize: 'inherit' }}>{opt}</MarkdownText>
                </Box>
              )
            })}
            <Box
              component="button"
              type="button"
              role="radio"
              aria-checked={dontKnowSelected}
              disabled={busy}
              onClick={onToggleDontKnow}
              sx={{
                textAlign: 'start',
                p: '13px',
                border: `1px dashed ${dontKnowSelected ? tokens.teal : tokens.border}`,
                borderRadius: '14px',
                backgroundColor: dontKnowSelected ? tokens.aquaPale : tokens.surface,
                color: tokens.muted,
                fontFamily: 'inherit',
                fontSize: 13,
                cursor: busy ? 'default' : 'pointer',
              }}
            >
              نمی‌دانم
            </Box>
          </Box>

          <Box sx={{ display: 'flex', gap: '6px' }}>
            <Box component="button" type="button" onClick={onRequestHint} disabled={busy} sx={secondarySx}>
              راهنمایی
            </Box>
            <Box component="button" type="button" onClick={onRequestSimpler} disabled={busy} sx={secondarySx}>
              ساده‌تر توضیح بده
            </Box>
          </Box>

          {wrongBanner && (
            <Typography role="alert" sx={{ fontSize: 12, color: tokens.error1, fontWeight: 700 }}>
              پاسخ درست نبود. دوباره تلاش کن.
            </Typography>
          )}
          {helpMessage && (
            <MarkdownText variant="compact" color={tokens.tealDark} sx={{ fontSize: 12, backgroundColor: tokens.aquaPale, p: '10px', borderRadius: '10px' }}>
              {helpMessage}
            </MarkdownText>
          )}
        </Box>
      )}

      {sources.length > 0 && (
        <Box
          component="details"
          sx={{ '& summary': { cursor: 'pointer', fontSize: 12, fontWeight: 700, color: tokens.muted } }}
        >
          <Box component="summary">از کجای کتاب؟</Box>
          <Box sx={{ mt: '8px', display: 'grid', gap: '4px' }}>
            {sources.map((s) => (
              <Typography key={s.chunk_id} sx={{ fontSize: 11, color: tokens.muted }}>
                {sourceCitationLabel(s)}
              </Typography>
            ))}
          </Box>
        </Box>
      )}

      {/* Fixed, centered on the 430px device column — same pattern as the
          tutor composer (TutorPage.tsx), since `position: sticky` has no
          scrolling ancestor to stick within here. */}
      <Box
        sx={{
          position: 'fixed',
          insetInlineStart: '50%',
          transform: 'translateX(-50%)',
          bottom: '90px',
          width: 'min(100% - 36px, 394px)',
          zIndex: 25,
        }}
      >
        <PrimaryButton disabled={primaryDisabled || busy} onClick={onPrimary}>
          {busy ? 'در حال ثبت…' : primaryLabel}
        </PrimaryButton>
      </Box>
      {/* Spacer so fixed-position content above never covers the button. */}
      <Box sx={{ height: 64 }} aria-hidden="true" />
    </Box>
  )
}

const secondarySx = {
  flex: 1,
  fontSize: 11,
  fontWeight: 700,
  px: '10px',
  py: '8px',
  borderRadius: '10px',
  border: `1px solid ${tokens.border}`,
  backgroundColor: tokens.surface,
  color: tokens.navySoft,
  cursor: 'pointer',
  fontFamily: 'inherit',
}
